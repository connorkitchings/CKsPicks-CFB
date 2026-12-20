"""Comprehensive N1a test suite for local prepared season-release archives.

Exercises exclusively synthetic fixtures and pytest temporary directories without
connecting to Neon, Cloudflare R2, research lab directories, or 2026 datasets.
"""

from __future__ import annotations

import gzip
import json
import multiprocessing as mp
import struct
from pathlib import Path
from typing import Any

import pytest

from cks_picks_cfb.season.archive import (
    ARCHIVE_SCHEMA_VERSION,
    INVENTORY_CONTRACT_VERSION,
    N1A_CAPABILITIES,
    AmbiguousRunArchiveError,
    ArchiveCapability,
    ArchiveCodecError,
    ArchiveIntegrityError,
    ArchiveInventoryError,
    ArchiveJsonError,
    ArchiveNotFoundError,
    ArchivePathSafetyError,
    ArchiveResourceLimitError,
    ArchiveResourceLimits,
    ArchiveSchemaError,
    ArchiveValidationError,
    IncompleteBundleRegistrationError,
    IncompleteRunPublicationError,
    LocalArchiveStore,
    ProvenanceVariantError,
    ReadOnlyArchiveStore,
    ReleaseBundleConflictError,
    RunUriVariantError,
    ScientificPayloadDivergenceError,
    TrustedArchiveAnchor,
    TrustStatus,
    UnsupportedCodecError,
    UntrustedArchiveError,
    bind_release_to_bundle,
    canonical_json_bytes,
    compute_event_id,
    compute_release_id,
    create_prepared_archive,
    extract_archive_bundle,
    inspect_archive_bundle,
    resolve_run_bundle,
    strict_json_loads,
    verify_archive_bundle,
)
from cks_picks_cfb.season.archive.codecs import (
    build_gzip_codec_metadata,
    decompress_stream,
)
from cks_picks_cfb.season.archive.fs_safety import validate_relative_posix_path
from cks_picks_cfb.season.archive.store import (
    archive_manifest_rel_path,
    blob_rel_path,
    bundle_registration_rel_path,
    scientific_identity_rel_path,
)
from tests.season_archive_fixtures import (
    SCORE_EXCEPTIONS_REL_URI,
    PreparedRunFixture,
    write_synthetic_prepared_run,
)
from tests.season_candidates import rename_venue


def _assert_extracted_matches_fixture_bytes(
    extracted_dir: Path,
    fixture: PreparedRunFixture,
) -> None:
    actual_rel_files = sorted(
        str(p.relative_to(extracted_dir)).replace("\\", "/")
        for p in extracted_dir.rglob("*")
        if p.is_file()
    )
    assert actual_rel_files == sorted(fixture.original_bytes)
    for rel_path, expected_bytes in fixture.original_bytes.items():
        restored_bytes = (extracted_dir / rel_path).read_bytes()
        assert restored_bytes == expected_bytes, f"byte mismatch on {rel_path}"


def _assert_no_temp_files(root: Path) -> None:
    if not root.exists():
        return
    leftovers = [p for p in root.rglob("*") if p.name.startswith(".tmp.")]
    assert leftovers == [], f"temporary files left behind: {leftovers}"


# ---------------------------------------------------------------------------
# Multiprocessing spawn worker entrypoints
# ---------------------------------------------------------------------------


def _spawn_publish_worker(
    prepared_dir_str: str,
    store_dir_str: str,
    allow_uri_variant: bool,
    ready_event: Any,
    go_event: Any,
    conn_send: Any,
) -> None:
    store = LocalArchiveStore(Path(store_dir_str))
    ready_event.set()
    go_event.wait(timeout=15.0)
    try:
        res = create_prepared_archive(
            Path(prepared_dir_str),
            store,
            allow_uri_variant=allow_uri_variant,
        )
        conn_send.send(("ok", res.bundle_id, res.archive_manifest_sha256))
    except BaseException as exc:
        conn_send.send(("err", type(exc).__name__, str(exc)))
    finally:
        conn_send.close()


def _spawn_bind_release_worker(
    store_dir_str: str,
    environment: str,
    bundle_id: str,
    ready_event: Any,
    go_event: Any,
    conn_send: Any,
) -> None:
    store = LocalArchiveStore(Path(store_dir_str))
    ready_event.set()
    go_event.wait(timeout=15.0)
    try:
        binding = bind_release_to_bundle(
            store,
            environment=environment,
            bundle_id=bundle_id,
        )
        conn_send.send(("ok", binding.bundle_id, binding.release_id))
    except BaseException as exc:
        conn_send.send(("err", type(exc).__name__, str(exc)))
    finally:
        conn_send.close()


def _run_two_spawned_workers(
    target: Any,
    args_a: tuple[Any, ...],
    args_b: tuple[Any, ...],
) -> tuple[tuple[Any, ...], tuple[Any, ...]]:
    ctx = mp.get_context("spawn")
    ready_a = ctx.Event()
    ready_b = ctx.Event()
    go = ctx.Event()
    recv_a, send_a = ctx.Pipe(duplex=False)
    recv_b, send_b = ctx.Pipe(duplex=False)

    proc_a = ctx.Process(target=target, args=(*args_a, ready_a, go, send_a))
    proc_b = ctx.Process(target=target, args=(*args_b, ready_b, go, send_b))
    proc_a.start()
    proc_b.start()
    send_a.close()
    send_b.close()

    assert ready_a.wait(timeout=15.0), "worker A failed to initialize"
    assert ready_b.wait(timeout=15.0), "worker B failed to initialize"
    go.set()

    out_a = recv_a.recv()
    out_b = recv_b.recv()
    recv_a.close()
    recv_b.close()
    proc_a.join(timeout=15.0)
    proc_b.join(timeout=15.0)
    assert proc_a.exitcode == 0
    assert proc_b.exitcode == 0
    return out_a, out_b


# ---------------------------------------------------------------------------
# 1. Historical & staging projection-set coverage + byte-exact recovery
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("projection_set", "pre_0029", "include_exceptions"),
    [
        ("core_v1", False, False),
        ("charts_v1", False, False),
        ("charts_v2", True, False),
        ("charts_v2", False, False),
        ("charts_v3", False, False),
        ("resume_v1", False, False),
        ("resume_v2", False, False),
        ("resume_v2", False, True),
    ],
)
def test_complete_valid_archive_across_all_projection_sets_and_byte_exact_recovery(
    tmp_path: Path,
    projection_set: str,
    pre_0029: bool,
    include_exceptions: bool,
) -> None:
    fixture = write_synthetic_prepared_run(
        tmp_path / "prep",
        label=f"{projection_set}-{pre_0029}-{include_exceptions}",
        projection_set=projection_set,
        pre_0029_team_game_stats=pre_0029,
        include_score_exceptions=include_exceptions,
        uri_prefix=f"/synthetic/host/runs/{projection_set}",
    )
    store = LocalArchiveStore(tmp_path / "store")

    result = create_prepared_archive(
        fixture.run_dir,
        store,
        pinned_root=fixture.pinned_root,
    )
    expected_count = 19 if include_exceptions else 18
    assert result.season == 2026
    assert result.run_id == fixture.run_id
    assert result.projection_set == projection_set
    assert result.reused_existing_manifest is False
    assert result.verification_report.artifact_count == expected_count
    assert result.verification_report.capabilities == N1A_CAPABILITIES
    assert (
        result.verification_report.trust_status
        == TrustStatus.SELF_CONSISTENT_UNANCHORED
    )
    assert result.verification_report.registered is True

    # Inspect, resolve, verify, and extract strictly via read-only ArchiveStoreReader
    reader = ReadOnlyArchiveStore(store)
    resolved_id = resolve_run_bundle(reader, 2026, fixture.run_id)
    assert resolved_id == result.bundle_id

    summary = inspect_archive_bundle(reader, result.bundle_id)
    assert summary.manifest.schema_version == ARCHIVE_SCHEMA_VERSION
    assert summary.manifest.inventory_contract_version == INVENTORY_CONTRACT_VERSION
    assert summary.projection_set == projection_set
    assert summary.registered is True
    assert len(summary.artifact_keys) == expected_count
    assert summary.capabilities == (
        ArchiveCapability.EXACT_PREPARED_PRESERVATION,
        ArchiveCapability.SERVING_PAYLOAD_VERIFIED,
    )

    extract_dir = tmp_path / "extracted"
    extraction = extract_archive_bundle(reader, result.bundle_id, extract_dir)
    assert len(extraction.extracted_paths) == expected_count
    _assert_extracted_matches_fixture_bytes(extract_dir, fixture)

    # Verify original local URI fields inside run-manifest.json and verification.json are preserved
    restored_manifest = json.loads((extract_dir / "run-manifest.json").read_bytes())
    assert restored_manifest["verification_uri"] == (
        f"/synthetic/host/runs/{projection_set}/verification.json"
    )
    assert restored_manifest["output_refs"]["schedule"]["uri"] == (
        f"/synthetic/host/runs/{projection_set}/schedule.parquet"
    )

    # Re-archiving the extracted directory (including embedded pinned/ when 19-file) yields identical bundle_id
    second_store = LocalArchiveStore(tmp_path / "store_roundtrip")
    roundtrip = create_prepared_archive(extract_dir, second_store)
    assert roundtrip.bundle_id == result.bundle_id
    assert roundtrip.bundle_sha256 == result.bundle_sha256
    _assert_no_temp_files(tmp_path)
    assert store.temp_tracker.active_bytes == 0


def test_five_level_identity_separation_and_event_determinism(tmp_path: Path) -> None:
    fixture = write_synthetic_prepared_run(tmp_path / "prep", label="identities")
    store = LocalArchiveStore(tmp_path / "store")
    res = create_prepared_archive(fixture.run_dir, store)

    preview_rel = compute_release_id("preview", res.run_id)
    prod_rel = compute_release_id("production", res.run_id)
    assert preview_rel == f"preview-{res.run_id}"
    assert prod_rel == f"production-{res.run_id}"
    assert len({res.run_id, res.bundle_id, preview_rel, prod_rel}) == 4

    binding = bind_release_to_bundle(
        store, environment="preview", bundle_id=res.bundle_id
    )
    assert binding.release_id == preview_rel
    assert binding.bundle_id == res.bundle_id
    assert binding.archive_manifest_sha256 == res.archive_manifest_sha256

    # Idempotent re-bind of exact same bundle succeeds without overwrite
    binding_again = bind_release_to_bundle(
        store, environment="preview", bundle_id=res.bundle_id
    )
    assert binding_again == binding

    # Conflicting URI-variant bundle for same run_id cannot rebind preview-<run_id>
    uri_variant = write_synthetic_prepared_run(
        tmp_path / "prep_uri_var",
        label="identities",
        uri_prefix="/other/path/identities",
    )
    res_var = create_prepared_archive(
        uri_variant.run_dir, store, allow_uri_variant=True
    )
    with pytest.raises(ReleaseBundleConflictError):
        bind_release_to_bundle(
            store, environment="preview", bundle_id=res_var.bundle_id
        )

    ev1 = compute_event_id(
        environment="preview",
        season=2026,
        action="activate",
        release_id=preview_rel,
        prior_release_id=None,
        decision_ref="auto-gate-pass",
        readback_sha256=res.verification_report.projection_checks_sha256,
        sequence_key=1,
    )
    ev1_dup = compute_event_id(
        environment="preview",
        season=2026,
        action="activate",
        release_id=preview_rel,
        prior_release_id=None,
        decision_ref="auto-gate-pass",
        readback_sha256=res.verification_report.projection_checks_sha256,
        sequence_key=1,
    )
    ev2 = compute_event_id(
        environment="production",
        season=2026,
        action="activate",
        release_id=prod_rel,
        prior_release_id=None,
        decision_ref="auto-gate-pass",
        readback_sha256=res.verification_report.projection_checks_sha256,
        sequence_key=1,
    )
    assert ev1 == ev1_dup
    assert ev1.startswith("event-preview-2026-")
    assert ev2.startswith("event-production-2026-")
    assert ev1 != ev2


# ---------------------------------------------------------------------------
# 2. Idempotent reuse and legitimate cross-encoder / cross-zlib reuse
# ---------------------------------------------------------------------------


def test_idempotent_resubmission_and_cross_encoder_gzip_level_reuse(
    tmp_path: Path,
) -> None:
    fixture = write_synthetic_prepared_run(tmp_path / "prep", label="cross-zlib")
    store = LocalArchiveStore(tmp_path / "store")

    # First publish with gzip compresslevel=1
    first = create_prepared_archive(fixture.run_dir, store, compresslevel=1)
    assert first.reused_existing_manifest is False

    manifest_path = store.root / archive_manifest_rel_path(first.bundle_id)
    claim_path = store.root / scientific_identity_rel_path(2026, first.run_id)
    reg_path = store.root / bundle_registration_rel_path(
        2026, first.run_id, first.bundle_id
    )
    manifest_ino_before = manifest_path.stat().st_ino
    claim_ino_before = claim_path.stat().st_ino
    reg_ino_before = reg_path.stat().st_ino

    first_summary = inspect_archive_bundle(store, first.bundle_id)
    proj_rec_1 = first_summary.manifest.artifacts["serving_projections"]
    assert proj_rec_1.codec.codec_params["compresslevel"] == 1
    assert "zlib_version" in proj_rec_1.codec.codec_implementation
    assert "zlib_runtime_version" in proj_rec_1.codec.codec_implementation
    blob_path = store.root / blob_rel_path(proj_rec_1.stored_sha256)
    blob_ino_before = blob_path.stat().st_ino

    # Prove compresslevel=9 in an isolated store produces different stored_sha256 & manifest sha,
    # YET the exact same raw-content bundle_id and bundle_sha256!
    other_store = LocalArchiveStore(tmp_path / "other_store")
    different_level = create_prepared_archive(
        fixture.run_dir, other_store, compresslevel=9
    )
    assert different_level.bundle_id == first.bundle_id
    assert different_level.bundle_sha256 == first.bundle_sha256
    other_proj_rec = inspect_archive_bundle(
        other_store, different_level.bundle_id
    ).manifest.artifacts["serving_projections"]
    assert other_proj_rec.raw_sha256 == proj_rec_1.raw_sha256
    assert other_proj_rec.stored_sha256 != proj_rec_1.stored_sha256
    assert different_level.archive_manifest_sha256 != first.archive_manifest_sha256

    # Now submit with compresslevel=9 to the FIRST store: must verify and reuse existing
    # compresslevel=1 manifest & blobs without overwriting a single inode!
    reused = create_prepared_archive(fixture.run_dir, store, compresslevel=9)
    assert reused.bundle_id == first.bundle_id
    assert reused.bundle_sha256 == first.bundle_sha256
    assert reused.archive_manifest_sha256 == first.archive_manifest_sha256
    assert reused.reused_existing_manifest is True

    assert manifest_path.stat().st_ino == manifest_ino_before
    assert claim_path.stat().st_ino == claim_ino_before
    assert reg_path.stat().st_ino == reg_ino_before
    assert blob_path.stat().st_ino == blob_ino_before


# ---------------------------------------------------------------------------
# 3. Three-way difference classification (Class A, Class B, Class C)
# ---------------------------------------------------------------------------


def test_class_a_local_uri_variant_refused_by_default_and_disambiguated_when_allowed(
    tmp_path: Path,
) -> None:
    fix_a = write_synthetic_prepared_run(
        tmp_path / "host_a",
        label="same-run",
        uri_prefix="/mnt/machine_a/prepared/run1",
    )
    fix_b = write_synthetic_prepared_run(
        tmp_path / "host_b",
        label="same-run",
        uri_prefix="/mnt/machine_b/prepared/run1",
    )
    assert fix_a.run_id == fix_b.run_id

    store = LocalArchiveStore(tmp_path / "store")
    res_a = create_prepared_archive(fix_a.run_dir, store)

    # Default allow_uri_variant=False -> RunUriVariantError
    with pytest.raises(RunUriVariantError) as exc_info:
        create_prepared_archive(fix_b.run_dir, store)
    assert exc_info.value.run_id == fix_a.run_id
    assert exc_info.value.existing_bundle_id == res_a.bundle_id

    # Explicit allow_uri_variant=True -> distinct bundle_id registered under same run_id
    res_b = create_prepared_archive(fix_b.run_dir, store, allow_uri_variant=True)
    assert res_b.run_id == res_a.run_id
    assert res_b.bundle_id != res_a.bundle_id
    assert (
        res_b.verification_report.scientific_content_sha256
        == res_a.verification_report.scientific_content_sha256
    )

    # Unanchored lookup now fails closed with AmbiguousRunArchiveError
    with pytest.raises(AmbiguousRunArchiveError):
        resolve_run_bundle(store, 2026, fix_a.run_id)

    # Explicit bundle_id resolves cleanly
    assert (
        resolve_run_bundle(store, 2026, fix_a.run_id, bundle_id=res_a.bundle_id)
        == res_a.bundle_id
    )
    assert (
        resolve_run_bundle(store, 2026, fix_a.run_id, bundle_id=res_b.bundle_id)
        == res_b.bundle_id
    )

    # TrustedArchiveAnchor disambiguates cleanly to exact URI variant
    anchor_b = TrustedArchiveAnchor(
        run_id=fix_b.run_id,
        season=2026,
        run_manifest_sha256=res_b.verification_report.run_manifest_sha256,
        verification_sha256=res_b.verification_report.verification_sha256,
        projection_payload_sha256=res_b.verification_report.projection_payload_sha256,
    )
    assert (
        resolve_run_bundle(store, 2026, fix_b.run_id, anchor=anchor_b)
        == res_b.bundle_id
    )

    # Both bundles extract their own exact original local URIs byte-for-byte
    ext_a = tmp_path / "ext_a"
    ext_b = tmp_path / "ext_b"
    extract_archive_bundle(store, res_a.bundle_id, ext_a)
    extract_archive_bundle(store, res_b.bundle_id, ext_b, anchor=anchor_b)
    _assert_extracted_matches_fixture_bytes(ext_a, fix_a)
    _assert_extracted_matches_fixture_bytes(ext_b, fix_b)


def test_class_b_provenance_variants_refused_even_when_allow_uri_variant_true(
    tmp_path: Path,
) -> None:
    base_fix = write_synthetic_prepared_run(
        tmp_path / "base",
        label="prov-run",
        previous_revision_sha256=None,
    )
    # 1. Changed correction-report.json (predecessor provenance differs, scientific outputs identical)
    corr_fix = write_synthetic_prepared_run(
        tmp_path / "corr_variant",
        label="prov-run",
        previous_revision_sha256="b" * 64,
    )
    # 2. Changed non-URI control field in run-manifest.json
    ctrl_fix = write_synthetic_prepared_run(
        tmp_path / "ctrl_variant",
        label="prov-run",
        mutate_run_manifest=lambda doc: doc.__setitem__(
            "evidence_class", "live_override"
        ),
    )
    # 3. Changed prepare check observation in verification.json
    ver_fix = write_synthetic_prepared_run(
        tmp_path / "ver_variant",
        label="prov-run",
        mutate_verification=lambda rep: rep["checks"]["score_reconciliation"][
            "observed"
        ].__setitem__("team_games", 999),
    )

    store = LocalArchiveStore(tmp_path / "store")
    create_prepared_archive(base_fix.run_dir, store)

    with pytest.raises(ProvenanceVariantError) as exc_corr:
        create_prepared_archive(corr_fix.run_dir, store, allow_uri_variant=True)
    assert "correction_report" in exc_corr.value.differing_fields

    with pytest.raises(ProvenanceVariantError) as exc_ctrl:
        create_prepared_archive(ctrl_fix.run_dir, store, allow_uri_variant=True)
    assert any("evidence_class" in f for f in exc_ctrl.value.differing_fields)

    with pytest.raises(ProvenanceVariantError) as exc_ver:
        create_prepared_archive(ver_fix.run_dir, store, allow_uri_variant=True)
    assert any("score_reconciliation" in f for f in exc_ver.value.differing_fields)


def test_class_c_scientific_divergence_unconditionally_refused(tmp_path: Path) -> None:
    fix_1 = write_synthetic_prepared_run(tmp_path / "sci_1", label="sci-run")
    fix_2 = write_synthetic_prepared_run(
        tmp_path / "sci_2",
        label="sci-run",
        mutate_payload=rename_venue,
    )
    assert fix_1.run_id == fix_2.run_id

    store = LocalArchiveStore(tmp_path / "store")
    create_prepared_archive(fix_1.run_dir, store)

    with pytest.raises(ScientificPayloadDivergenceError) as exc_info:
        create_prepared_archive(fix_2.run_dir, store, allow_uri_variant=True)
    assert "projection_payload_sha256" in exc_info.value.differing_fields


# ---------------------------------------------------------------------------
# 4. Independent OS-process concurrency (multiprocessing spawn)
# ---------------------------------------------------------------------------


def test_multiprocess_concurrent_identical_submissions(tmp_path: Path) -> None:
    fixture = write_synthetic_prepared_run(tmp_path / "prep", label="mp-identical")
    store_dir = tmp_path / "store"

    out_a, out_b = _run_two_spawned_workers(
        _spawn_publish_worker,
        (str(fixture.run_dir), str(store_dir), False),
        (str(fixture.run_dir), str(store_dir), False),
    )
    assert out_a[0] == "ok", f"worker A failed: {out_a}"
    assert out_b[0] == "ok", f"worker B failed: {out_b}"
    assert out_a[1] == out_b[1]

    store = LocalArchiveStore(store_dir)
    assert store.list_registered_bundle_ids(2026, fixture.run_id) == (out_a[1],)
    verify_archive_bundle(store, out_a[1], require_registered=True)
    _assert_no_temp_files(store_dir)


def test_multiprocess_concurrent_scientific_divergence(tmp_path: Path) -> None:
    fix_a = write_synthetic_prepared_run(tmp_path / "a", label="mp-sci")
    fix_b = write_synthetic_prepared_run(
        tmp_path / "b", label="mp-sci", mutate_payload=rename_venue
    )
    store_dir = tmp_path / "store"

    out_a, out_b = _run_two_spawned_workers(
        _spawn_publish_worker,
        (str(fix_a.run_dir), str(store_dir), True),
        (str(fix_b.run_dir), str(store_dir), True),
    )
    statuses = sorted([out_a[0], out_b[0]])
    assert statuses == ["err", "ok"], (
        f"unexpected concurrent outcomes: {out_a}, {out_b}"
    )
    winner = out_a if out_a[0] == "ok" else out_b
    loser = out_b if out_a[0] == "ok" else out_a
    assert loser[1] == "ScientificPayloadDivergenceError"

    store = LocalArchiveStore(store_dir)
    assert store.list_registered_bundle_ids(2026, fix_a.run_id) == (winner[1],)
    verify_archive_bundle(store, winner[1], require_registered=True)
    _assert_no_temp_files(store_dir)


def test_multiprocess_concurrent_uri_variants_default_refused(tmp_path: Path) -> None:
    fix_a = write_synthetic_prepared_run(
        tmp_path / "a", label="mp-uri", uri_prefix="/host_1/run"
    )
    fix_b = write_synthetic_prepared_run(
        tmp_path / "b", label="mp-uri", uri_prefix="/host_2/run"
    )
    store_dir = tmp_path / "store"

    out_a, out_b = _run_two_spawned_workers(
        _spawn_publish_worker,
        (str(fix_a.run_dir), str(store_dir), False),
        (str(fix_b.run_dir), str(store_dir), False),
    )
    statuses = sorted([out_a[0], out_b[0]])
    assert statuses == ["err", "ok"], (
        f"unexpected concurrent outcomes: {out_a}, {out_b}"
    )
    winner = out_a if out_a[0] == "ok" else out_b
    loser = out_b if out_a[0] == "ok" else out_a
    assert loser[1] == "RunUriVariantError"

    store = LocalArchiveStore(store_dir)
    assert store.list_registered_bundle_ids(2026, fix_a.run_id) == (winner[1],)
    verify_archive_bundle(store, winner[1], require_registered=True)
    _assert_no_temp_files(store_dir)


def test_multiprocess_concurrent_conflicting_release_bindings(tmp_path: Path) -> None:
    fix_a = write_synthetic_prepared_run(
        tmp_path / "a", label="mp-bind", uri_prefix="/host_1/run"
    )
    fix_b = write_synthetic_prepared_run(
        tmp_path / "b", label="mp-bind", uri_prefix="/host_2/run"
    )
    store_dir = tmp_path / "store"
    store = LocalArchiveStore(store_dir)
    res_a = create_prepared_archive(fix_a.run_dir, store, allow_uri_variant=True)
    res_b = create_prepared_archive(fix_b.run_dir, store, allow_uri_variant=True)
    assert res_a.bundle_id != res_b.bundle_id

    out_a, out_b = _run_two_spawned_workers(
        _spawn_bind_release_worker,
        (str(store_dir), "preview", res_a.bundle_id),
        (str(store_dir), "preview", res_b.bundle_id),
    )
    statuses = sorted([out_a[0], out_b[0]])
    assert statuses == ["err", "ok"], f"unexpected binding outcomes: {out_a}, {out_b}"
    winner = out_a if out_a[0] == "ok" else out_b
    loser = out_b if out_a[0] == "ok" else out_a
    assert loser[1] == "ReleaseBundleConflictError"

    release_id = compute_release_id("preview", fix_a.run_id)
    recorded = json.loads(store.read_release_binding_bytes("preview", release_id))
    assert recorded["bundle_id"] == winner[1]
    _assert_no_temp_files(store_dir)


# ---------------------------------------------------------------------------
# 5. Interruption & crash-recovery semantics
# ---------------------------------------------------------------------------


class _InterruptingStoreWrapper:
    """Deliberately aborts publication after a chosen atomic step to test recovery."""

    def __init__(
        self,
        inner: LocalArchiveStore,
        *,
        fail_on: str,
    ) -> None:
        self._inner = inner
        self._fail_on = fail_on

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def publish_archive_manifest_once(self, bundle_id: str, raw_bytes: bytes) -> bool:
        if self._fail_on == "before_manifest":
            raise RuntimeError("simulated crash after scientific-identity.json claim")
        return self._inner.publish_archive_manifest_once(bundle_id, raw_bytes)

    def publish_bundle_registration_once(
        self, season: int, run_id: str, bundle_id: str, raw_bytes: bytes
    ) -> bool:
        if self._fail_on == "before_registration":
            raise RuntimeError(
                "simulated crash after archive-manifest.json publication"
            )
        return self._inner.publish_bundle_registration_once(
            season, run_id, bundle_id, raw_bytes
        )


def test_interruption_after_scientific_claim_fails_closed_blocks_conflict_and_recovers(
    tmp_path: Path,
) -> None:
    fixture = write_synthetic_prepared_run(tmp_path / "prep", label="crash-step2")
    divergent = write_synthetic_prepared_run(
        tmp_path / "div", label="crash-step2", mutate_payload=rename_venue
    )
    store = LocalArchiveStore(tmp_path / "store")
    faulty = _InterruptingStoreWrapper(store, fail_on="before_manifest")

    with pytest.raises(RuntimeError, match="simulated crash after scientific-identity"):
        create_prepared_archive(fixture.run_dir, faulty)  # type: ignore[arg-type]

    assert store.has_scientific_identity(2026, fixture.run_id) is True
    assert store.list_registered_bundle_ids(2026, fixture.run_id) == ()

    # Fails closed on read
    with pytest.raises(IncompleteRunPublicationError):
        resolve_run_bundle(store, 2026, fixture.run_id)

    # Still blocks conflicting scientific writer even before Step 3/4 finish!
    with pytest.raises(ScientificPayloadDivergenceError):
        create_prepared_archive(divergent.run_dir, store)

    # Clean recovery on retry without overwriting scientific-identity.json
    claim_path = store.root / scientific_identity_rel_path(2026, fixture.run_id)
    claim_ino = claim_path.stat().st_ino
    recovered = create_prepared_archive(fixture.run_dir, store)
    assert claim_path.stat().st_ino == claim_ino
    assert resolve_run_bundle(store, 2026, fixture.run_id) == recovered.bundle_id


def test_interruption_after_manifest_before_registration_fails_closed_and_recovers(
    tmp_path: Path,
) -> None:
    fixture = write_synthetic_prepared_run(tmp_path / "prep", label="crash-step3")
    store = LocalArchiveStore(tmp_path / "store")
    faulty = _InterruptingStoreWrapper(store, fail_on="before_registration")

    with pytest.raises(RuntimeError, match="simulated crash after archive-manifest"):
        create_prepared_archive(fixture.run_dir, faulty)  # type: ignore[arg-type]

    # Discover uncommitted bundle_id from bundles/ directory
    uncommitted_bundles = [
        p.name for p in (store.root / "bundles").iterdir() if p.is_dir()
    ]
    assert len(uncommitted_bundles) == 1
    bundle_id = uncommitted_bundles[0]

    # Fails closed when require_registered=True (default) and on resolve_run_bundle
    with pytest.raises(IncompleteBundleRegistrationError):
        verify_archive_bundle(store, bundle_id, require_registered=True)
    with pytest.raises(IncompleteRunPublicationError):
        resolve_run_bundle(store, 2026, fixture.run_id)
    with pytest.raises(IncompleteBundleRegistrationError):
        extract_archive_bundle(store, bundle_id, tmp_path / "blocked_extract")

    # Retrying recovers cleanly, reusing existing verified archive-manifest.json
    manifest_path = store.root / archive_manifest_rel_path(bundle_id)
    manifest_ino = manifest_path.stat().st_ino
    recovered = create_prepared_archive(fixture.run_dir, store)
    assert recovered.bundle_id == bundle_id
    assert recovered.reused_existing_manifest is True
    assert manifest_path.stat().st_ino == manifest_ino
    assert resolve_run_bundle(store, 2026, fixture.run_id) == bundle_id


# ---------------------------------------------------------------------------
# 6. Negative, corruption, malformed JSON/Parquet, and codec failure battery
# ---------------------------------------------------------------------------


def test_strict_json_rejects_duplicate_keys_bom_and_nonfinite_values() -> None:
    with pytest.raises(ArchiveJsonError, match="duplicate JSON object key"):
        strict_json_loads(b'{"a": 1, "b": {"x": 1, "x": 2}}', max_bytes=1024)

    for bad in (b'{"v": NaN}', b'{"v": Infinity}', b'{"v": -Infinity}'):
        with pytest.raises(ArchiveJsonError, match="non-finite JSON constant"):
            strict_json_loads(bad, max_bytes=1024)

    with pytest.raises(ArchiveJsonError, match="UTF-8 BOM"):
        strict_json_loads(b'\xef\xbb\xbf{"a": 1}', max_bytes=1024)

    with pytest.raises(ArchiveJsonError, match="cannot encode canonical JSON"):
        canonical_json_bytes({"bad": float("nan")})


def test_missing_extra_and_duplicate_logical_uri_fail_closed(tmp_path: Path) -> None:
    store = LocalArchiveStore(tmp_path / "store")

    # Missing required artifact
    fix_missing = write_synthetic_prepared_run(tmp_path / "missing", label="m1")
    (fix_missing.run_dir / "offsets.parquet").unlink()
    with pytest.raises(ArchiveInventoryError, match="missing=\\['offsets.parquet'\\]"):
        create_prepared_archive(fix_missing.run_dir, store)

    # Extra unexpected artifact
    fix_extra = write_synthetic_prepared_run(tmp_path / "extra", label="m2")
    (fix_extra.run_dir / "unexpected.txt").write_text("rogue")
    with pytest.raises(
        ArchiveInventoryError, match="unexpected=\\['unexpected.txt'\\]"
    ):
        create_prepared_archive(fix_extra.run_dir, store)

    # Duplicate logical_uri in run-manifest.json
    fix_dup_uri = write_synthetic_prepared_run(
        tmp_path / "dup_uri",
        label="m3",
        mutate_run_manifest=lambda doc: doc["output_refs"]["finals"].__setitem__(
            "logical_uri", doc["output_refs"]["schedule"]["logical_uri"]
        ),
    )
    with pytest.raises(ArchiveValidationError):
        create_prepared_archive(fix_dup_uri.run_dir, store)


def test_unsupported_schema_encoding_and_capabilities_fail_closed(
    tmp_path: Path,
) -> None:
    store = LocalArchiveStore(tmp_path / "store")

    # Unsupported run-manifest schema_version
    fix_schema = write_synthetic_prepared_run(
        tmp_path / "bad_schema",
        label="s1",
        mutate_run_manifest=lambda doc: doc.__setitem__(
            "schema_version", "season_run_v999"
        ),
    )
    with pytest.raises(ArchiveSchemaError, match="unsupported run-manifest"):
        create_prepared_archive(fix_schema.run_dir, store)

    # Unsupported inventory_contract_version
    fix_ok = write_synthetic_prepared_run(tmp_path / "ok", label="s2")
    with pytest.raises(ArchiveInventoryError, match="inventory_contract_version"):
        create_prepared_archive(
            fix_ok.run_dir,
            store,
            inventory_contract_version="prepared_season_inventory_v999",
        )

    # Unsupported compresslevel
    with pytest.raises(UnsupportedCodecError):
        create_prepared_archive(fix_ok.run_dir, store, compresslevel=99)

    # Tamper stored archive-manifest.json with unsupported encoding or forbidden capability
    res = create_prepared_archive(fix_ok.run_dir, store)
    manifest_file = store.root / archive_manifest_rel_path(res.bundle_id)
    orig_manifest_bytes = manifest_file.read_bytes()

    bad_cap_doc = json.loads(orig_manifest_bytes)
    bad_cap_doc["capabilities"].append("DATABASE_RESTORED")
    manifest_file.write_bytes(canonical_json_bytes(bad_cap_doc))
    with pytest.raises(ArchiveSchemaError, match="unsupported capabilities"):
        verify_archive_bundle(store, res.bundle_id)

    bad_enc_doc = json.loads(orig_manifest_bytes)
    bad_enc_doc["artifacts"]["schedule"]["codec"]["encoding"] = "zstd"
    manifest_file.write_bytes(canonical_json_bytes(bad_enc_doc))
    with pytest.raises(UnsupportedCodecError, match="zstd"):
        verify_archive_bundle(store, res.bundle_id)


def test_wrong_row_counts_corrupt_parquet_and_checksum_mismatch_fail_closed(
    tmp_path: Path,
) -> None:
    store = LocalArchiveStore(tmp_path / "store")

    # Wrong Parquet row count in run-manifest.json & verification.json
    def _inflate_schedule_rows(doc: dict[str, Any]) -> None:
        doc["output_refs"]["schedule"]["rows"] = 999

    fix_rows = write_synthetic_prepared_run(
        tmp_path / "bad_rows",
        label="r_rows",
        mutate_run_manifest=_inflate_schedule_rows,
        mutate_verification=_inflate_schedule_rows,
    )
    with pytest.raises(ArchiveInventoryError, match="num_rows"):
        create_prepared_archive(fix_rows.run_dir, store)

    # Corrupt Parquet magic header (with matching sha256 in manifest!)
    fix_magic = write_synthetic_prepared_run(tmp_path / "bad_magic", label="r_magic")
    corrupt_bytes = b"NOPE" + (fix_magic.run_dir / "schedule.parquet").read_bytes()[4:]
    (fix_magic.run_dir / "schedule.parquet").write_bytes(corrupt_bytes)
    with pytest.raises(ArchiveInventoryError, match="Parquet header magic"):
        create_prepared_archive(fix_magic.run_dir, store)

    # Corrupt Parquet footer Thrift metadata (valid PAR1 header + trailer, garbage footer)
    fix_footer = write_synthetic_prepared_run(tmp_path / "bad_footer", label="r_footer")
    fake_parquet = b"PAR1" + (b"\x00" * 32) + struct.pack("<I", 16) + b"PAR1"
    (fix_footer.run_dir / "schedule.parquet").write_bytes(fake_parquet)
    with pytest.raises(ArchiveInventoryError, match="Parquet footer"):
        create_prepared_archive(fix_footer.run_dir, store)

    # Incorrect raw checksum in run-manifest.json
    fix_sha = write_synthetic_prepared_run(tmp_path / "bad_sha", label="r_sha")
    run_doc = json.loads((fix_sha.run_dir / "run-manifest.json").read_bytes())
    run_doc["output_refs"]["finals"]["sha256"] = "f" * 64
    (fix_sha.run_dir / "run-manifest.json").write_bytes(canonical_json_bytes(run_doc))
    with pytest.raises((ArchiveIntegrityError, ArchiveValidationError)):
        create_prepared_archive(fix_sha.run_dir, store)


def test_corrupted_truncated_and_trailing_byte_compressed_streams_fail_closed(
    tmp_path: Path,
) -> None:
    limits = ArchiveResourceLimits()
    codec = build_gzip_codec_metadata(6)
    valid_gz = gzip.compress(b'{"hello":"world"}' * 50, compresslevel=6, mtime=0)

    # Truncated stream
    with pytest.raises(ArchiveCodecError, match="truncated"):
        decompress_stream([valid_gz[:-6]], lambda _: None, codec=codec, limits=limits)

    # Corrupted deflate payload
    tampered = bytearray(valid_gz)
    tampered[len(tampered) // 2] ^= 0xFF
    with pytest.raises(ArchiveCodecError, match="corrupted"):
        decompress_stream([bytes(tampered)], lambda _: None, codec=codec, limits=limits)

    # Trailing garbage bytes after gzip trailer
    with pytest.raises(ArchiveCodecError, match="trailing bytes"):
        decompress_stream(
            [valid_gz + b"TRAILING"], lambda _: None, codec=codec, limits=limits
        )

    # Stored blob corruption inside an existing archive store fails verify_archive_bundle
    fixture = write_synthetic_prepared_run(tmp_path / "prep", label="blob-corrupt")
    store = LocalArchiveStore(tmp_path / "store")
    res = create_prepared_archive(fixture.run_dir, store)
    summary = inspect_archive_bundle(store, res.bundle_id)
    target_rec = summary.manifest.artifacts["schedule"]
    blob_file = store.root / blob_rel_path(target_rec.stored_sha256)
    blob_bytes = bytearray(blob_file.read_bytes())
    # Flip a byte near the end (corrupting gzip CRC/ISIZE or deflate stream)
    blob_bytes[-3] ^= 0xFF
    blob_file.write_bytes(bytes(blob_bytes))

    with pytest.raises((ArchiveCodecError, ArchiveIntegrityError)):
        verify_archive_bundle(store, res.bundle_id)


# ---------------------------------------------------------------------------
# 7. Symlink refusal, path traversal, and poisoned opaque manifest URI safety
# ---------------------------------------------------------------------------


def test_symlink_refusal_on_files_intermediate_dirs_pinned_exceptions_and_extract_target(
    tmp_path: Path,
) -> None:
    store = LocalArchiveStore(tmp_path / "store")
    outside_secret = tmp_path / "secret.json"
    outside_secret.write_text('{"secret": true}')

    # 1. Symlinked artifact inside prepared_dir
    fix_file_sym = write_synthetic_prepared_run(tmp_path / "sym1", label="sym1")
    (fix_file_sym.run_dir / "schedule.parquet").unlink()
    (fix_file_sym.run_dir / "schedule.parquet").symlink_to(outside_secret)
    with pytest.raises(ArchivePathSafetyError, match="symlink refused"):
        create_prepared_archive(fix_file_sym.run_dir, store)

    # 2. Symlinked prepared_dir itself
    fix_real = write_synthetic_prepared_run(tmp_path / "sym2_real", label="sym2")
    sym_prep_dir = tmp_path / "sym2_link"
    sym_prep_dir.symlink_to(fix_real.run_dir)
    with pytest.raises(ArchivePathSafetyError, match="symlink refused"):
        create_prepared_archive(sym_prep_dir, store)

    # 3. Symlinked intermediate directory under pinned_root for score_reconciliation_exceptions
    fix_exc = write_synthetic_prepared_run(
        tmp_path / "sym3",
        label="sym3",
        include_score_exceptions=True,
    )
    bad_pinned_root = tmp_path / "bad_pinned_root"
    (bad_pinned_root / "conf" / "season").mkdir(parents=True)
    assert fix_exc.pinned_root is not None
    (bad_pinned_root / "conf" / "season" / "2026").symlink_to(
        fix_exc.pinned_root / "conf" / "season" / "2026"
    )
    with pytest.raises(ArchivePathSafetyError, match="symlink refused"):
        create_prepared_archive(fix_exc.run_dir, store, pinned_root=bad_pinned_root)

    # 4. Symlinked pinned score_reconciliation_exceptions leaf file
    bad_pinned_leaf = tmp_path / "bad_pinned_leaf"
    leaf_target = bad_pinned_leaf / SCORE_EXCEPTIONS_REL_URI
    leaf_target.parent.mkdir(parents=True)
    assert fix_exc.pinned_exceptions_path is not None
    leaf_target.symlink_to(fix_exc.pinned_exceptions_path)
    with pytest.raises(ArchivePathSafetyError, match="symlink refused"):
        create_prepared_archive(fix_exc.run_dir, store, pinned_root=bad_pinned_leaf)

    # 5. Symlinked extraction target_dir
    valid_res = create_prepared_archive(fix_real.run_dir, store)
    real_extract = tmp_path / "real_extract"
    real_extract.mkdir()
    sym_extract = tmp_path / "sym_extract"
    sym_extract.symlink_to(real_extract)
    with pytest.raises(ArchivePathSafetyError, match="symlink refused"):
        extract_archive_bundle(store, valid_res.bundle_id, sym_extract)


def test_path_traversal_validation_and_poisoned_manifest_uris_never_opened(
    tmp_path: Path,
) -> None:
    for unsafe in (
        "",
        "/etc/passwd",
        "../secret.parquet",
        "a/../../b",
        "a//b",
        "a/./b",
        "dir/",
        "a\\b",
        "C:/Windows/win.ini",
        "bad\x00name",
    ):
        with pytest.raises(ArchivePathSafetyError):
            validate_relative_posix_path(unsafe)

    # Poisoned manifest output_refs[*]["uri"] pointing to a symlink trap & nonexistent path:
    # must NEVER be opened or dereferenced, yet preserved 100% byte-for-byte!
    trap_dir = tmp_path / "poison_trap"
    trap_link = trap_dir / "symlink_root"
    trap_link.parent.mkdir(parents=True)
    trap_link.symlink_to(Path("/nonexistent_forbidden_host_mount_point"))

    poison_prefix = f"{trap_link}/escaped/../../nonexistent_dir"
    fixture = write_synthetic_prepared_run(
        tmp_path / "poison_prep",
        label="poison-uri",
        uri_prefix=poison_prefix,
    )
    store = LocalArchiveStore(tmp_path / "store")
    res = create_prepared_archive(fixture.run_dir, store)
    verify_archive_bundle(store, res.bundle_id)

    extracted = tmp_path / "extracted_poison"
    extract_archive_bundle(store, res.bundle_id, extracted)
    _assert_extracted_matches_fixture_bytes(extracted, fixture)
    restored_doc = json.loads((extracted / "run-manifest.json").read_bytes())
    assert (
        restored_doc["output_refs"]["schedule"]["uri"]
        == f"{poison_prefix}/schedule.parquet"
    )


# ---------------------------------------------------------------------------
# 8. Two-tier TrustedArchiveAnchor authentication
# ---------------------------------------------------------------------------


def test_two_tier_trust_anchor_distinguishes_unanchored_content_and_manifest_representation(
    tmp_path: Path,
) -> None:
    legit_fix = write_synthetic_prepared_run(tmp_path / "legit", label="legit-run")
    attacker_fix = write_synthetic_prepared_run(
        tmp_path / "attacker", label="forged-run"
    )

    store_zl1 = LocalArchiveStore(tmp_path / "store_zl1")
    store_zl9 = LocalArchiveStore(tmp_path / "store_zl9")
    attacker_store = LocalArchiveStore(tmp_path / "attacker_store")

    legit_zl1 = create_prepared_archive(legit_fix.run_dir, store_zl1, compresslevel=1)
    legit_zl9 = create_prepared_archive(legit_fix.run_dir, store_zl9, compresslevel=9)
    forged = create_prepared_archive(attacker_fix.run_dir, attacker_store)

    assert legit_zl1.bundle_id == legit_zl9.bundle_id
    assert legit_zl1.archive_manifest_sha256 != legit_zl9.archive_manifest_sha256

    # 1. Forged self-consistent archive passes unanchored verification ONLY as SELF_CONSISTENT_UNANCHORED
    unanchored = verify_archive_bundle(attacker_store, forged.bundle_id)
    assert unanchored.trust_status == TrustStatus.SELF_CONSISTENT_UNANCHORED
    assert unanchored.content_authenticated is False
    assert unanchored.manifest_representation_authenticated is False

    # 2. Content-level TrustedArchiveAnchor (omitting archive_manifest_sha256)
    content_anchor = TrustedArchiveAnchor(
        run_id=legit_zl1.run_id,
        season=2026,
        run_manifest_sha256=legit_zl1.verification_report.run_manifest_sha256,
        verification_sha256=legit_zl1.verification_report.verification_sha256,
        expected_readback_sha256=legit_zl1.verification_report.projection_checks_sha256,
    )
    # Rejects forged bundle with UntrustedArchiveError
    with pytest.raises(UntrustedArchiveError, match="run_id"):
        verify_archive_bundle(attacker_store, forged.bundle_id, anchor=content_anchor)

    # Authenticates BOTH compresslevel=1 and compresslevel=9 representations at content tier!
    rep_c1 = verify_archive_bundle(
        store_zl1, legit_zl1.bundle_id, anchor=content_anchor
    )
    rep_c9 = verify_archive_bundle(
        store_zl9, legit_zl9.bundle_id, anchor=content_anchor
    )
    assert rep_c1.trust_status == TrustStatus.AUTHENTICATED
    assert rep_c1.content_authenticated is True
    assert rep_c1.manifest_representation_authenticated is False
    assert rep_c9.content_authenticated is True
    assert rep_c9.manifest_representation_authenticated is False

    # 3. Representation-pinned TrustedArchiveAnchor (supplying archive_manifest_sha256)
    pinned_rep_anchor = TrustedArchiveAnchor(
        run_id=legit_zl1.run_id,
        season=2026,
        run_manifest_sha256=legit_zl1.verification_report.run_manifest_sha256,
        verification_sha256=legit_zl1.verification_report.verification_sha256,
        projection_payload_sha256=legit_zl1.verification_report.projection_payload_sha256,
        archive_manifest_sha256=legit_zl1.archive_manifest_sha256,
    )
    rep_exact = verify_archive_bundle(
        store_zl1, legit_zl1.bundle_id, anchor=pinned_rep_anchor
    )
    assert rep_exact.trust_status == TrustStatus.AUTHENTICATED
    assert rep_exact.content_authenticated is True
    assert rep_exact.manifest_representation_authenticated is True

    # Rejects compresslevel=9 store because archive_manifest_sha256 differs!
    with pytest.raises(UntrustedArchiveError, match="archive_manifest_sha256"):
        verify_archive_bundle(store_zl9, legit_zl9.bundle_id, anchor=pinned_rep_anchor)

    # 4. Malformed anchor without serving digest fails closed
    bad_anchor = TrustedArchiveAnchor(
        run_id=legit_zl1.run_id,
        season=2026,
        run_manifest_sha256=legit_zl1.verification_report.run_manifest_sha256,
        verification_sha256=legit_zl1.verification_report.verification_sha256,
    )
    with pytest.raises(UntrustedArchiveError, match="projection_payload_sha256"):
        verify_archive_bundle(store_zl1, legit_zl1.bundle_id, anchor=bad_anchor)


# ---------------------------------------------------------------------------
# 9. Realistic large-release synthetic fixture & resource-limit rollback tests
# ---------------------------------------------------------------------------


def test_realistic_large_release_fixture_archival_verification_and_recovery(
    tmp_path: Path,
) -> None:
    large_fixture = write_synthetic_prepared_run(
        tmp_path / "large_prep",
        label="large-release",
        projection_set="resume_v2",
        include_score_exceptions=True,
        scale_rows=800,
    )
    total_fixture_raw = sum(len(b) for b in large_fixture.original_bytes.values())
    assert total_fixture_raw > 1_000_000  # > 1 MB multi-frame synthetic bundle

    store = LocalArchiveStore(tmp_path / "large_store")
    res = create_prepared_archive(
        large_fixture.run_dir,
        store,
        pinned_root=large_fixture.pinned_root,
    )
    assert res.verification_report.total_raw_size_bytes == total_fixture_raw
    assert store.temp_tracker.active_bytes == 0
    assert store.temp_tracker.peak_bytes > 0

    extracted_dir = tmp_path / "large_extracted"
    extract_archive_bundle(store, res.bundle_id, extracted_dir)
    _assert_extracted_matches_fixture_bytes(extracted_dir, large_fixture)
    assert store.temp_tracker.active_bytes == 0
    _assert_no_temp_files(tmp_path)


def test_parquet_row_group_limit_and_not_found_lookups(tmp_path: Path) -> None:
    import pyarrow.parquet as pq

    fixture = write_synthetic_prepared_run(tmp_path / "prep_rg", label="rg-limit")
    sched_path = fixture.run_dir / "schedule.parquet"
    tbl = pq.read_table(sched_path)
    assert tbl.num_rows >= 4
    pq.write_table(tbl, sched_path, row_group_size=1)

    store = LocalArchiveStore(
        tmp_path / "store_rg",
        limits=ArchiveResourceLimits(max_parquet_row_groups=2),
    )
    with pytest.raises(ArchiveResourceLimitError, match="row groups"):
        create_prepared_archive(fixture.run_dir, store)

    with pytest.raises(ArchiveNotFoundError):
        resolve_run_bundle(store, 2026, fixture.run_id)
    with pytest.raises(ArchiveNotFoundError):
        verify_archive_bundle(store, "bundle-2026-" + "0" * 32)


def test_zip_bomb_and_resource_limits_abort_cleanly_with_zero_partial_artifacts(
    tmp_path: Path,
) -> None:
    # 1. Mid-stream zip-bomb ratio enforcement (> 64 KiB and > 50x expansion)
    bomb_raw = b"\x00" * (256 * 1024)  # 256 KiB of zeros -> ~300 bytes gzip (~850x)
    bomb_gz = gzip.compress(bomb_raw, compresslevel=9, mtime=0)
    codec = build_gzip_codec_metadata(9)
    with pytest.raises(ArchiveResourceLimitError, match="decompression ratio"):
        decompress_stream(
            [bomb_gz],
            lambda _: None,
            codec=codec,
            limits=ArchiveResourceLimits(max_compression_ratio=50.0),
        )

    fixture = write_synthetic_prepared_run(
        tmp_path / "prep", label="limits-run", scale_rows=20
    )

    # 2. Single artifact raw limit, total raw limit, total stored limit, manifest limit,
    #    control JSON limit, projection JSON limit, Parquet footer limit, and temp staging limit
    for idx, tight_limits in enumerate(
        [
            ArchiveResourceLimits(max_single_artifact_raw_bytes=512),
            ArchiveResourceLimits(max_compressed_artifact_bytes=128),
            ArchiveResourceLimits(max_total_bundle_raw_bytes=4096),
            ArchiveResourceLimits(max_total_bundle_stored_bytes=1024),
            ArchiveResourceLimits(max_manifest_bytes=256),
            ArchiveResourceLimits(max_control_json_bytes=128),
            ArchiveResourceLimits(max_projection_json_bytes=256),
            ArchiveResourceLimits(max_parquet_footer_bytes=16),
            ArchiveResourceLimits(max_parquet_row_groups=0)
            if False
            else ArchiveResourceLimits(max_artifact_count=5),
            ArchiveResourceLimits(max_temp_staging_bytes=128),
        ]
    ):
        store_i = LocalArchiveStore(
            tmp_path / f"tight_store_{idx}", limits=tight_limits
        )
        with pytest.raises(ArchiveResourceLimitError):
            create_prepared_archive(fixture.run_dir, store_i)
        # Zero committed bundles or lingering temp files!
        assert store_i.list_registered_bundle_ids(2026, fixture.run_id) == ()
        assert store_i.temp_tracker.active_bytes == 0
        _assert_no_temp_files(store_i.root)

    # 3. Mid-extraction failure rolls back ALL extracted files and removes newly created target_dir!
    good_store = LocalArchiveStore(tmp_path / "good_store")
    res = create_prepared_archive(fixture.run_dir, good_store)
    manifest_doc = inspect_archive_bundle(good_store, res.bundle_id).manifest
    # Pick the largest artifact so earlier smaller artifacts succeed and a later one exceeds temp budget!
    largest_rec = max(manifest_doc.artifacts.values(), key=lambda r: r.raw_size_bytes)
    smallest_rec = min(manifest_doc.artifacts.values(), key=lambda r: r.raw_size_bytes)
    assert largest_rec.raw_size_bytes > smallest_rec.raw_size_bytes + 512

    # Build a reader whose temp_tracker budget fails on largest_rec during extraction
    # after verify_archive_bundle succeeds (test rollback of partial extraction!)
    tight_extract_dir = tmp_path / "rollback_extract_target"

    class _FailMidExtractionStore(ReadOnlyArchiveStore):
        def __init__(self, inner: LocalArchiveStore) -> None:
            super().__init__(inner)
            self._blob_reads = 0

        def stream_blob(self, stored_sha256: str):
            self._blob_reads += 1
            # Verify reads 18 blobs; extraction then reads blobs starting at #19.
            # Corrupt the 24th blob read (mid-extraction after 5 files are already extracted!)
            if self._blob_reads == 24:
                yield b"corrupt-mid-extraction-gzip-stream"
                return
            yield from super().stream_blob(stored_sha256)

    failing_reader = _FailMidExtractionStore(good_store)
    with pytest.raises(ArchiveCodecError):
        extract_archive_bundle(failing_reader, res.bundle_id, tight_extract_dir)

    assert not tight_extract_dir.exists(), (
        "partial extraction directory was not cleaned up on mid-extraction failure"
    )
    assert good_store.temp_tracker.active_bytes == 0
    _assert_no_temp_files(tmp_path)


def test_readonly_store_verifies_on_readonly_root_without_mutating_or_leaking_scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 1.2: open_scratch_file() never writes into <store_root> or leaks /tmp dirs."""
    import os
    import shutil

    fixture = write_synthetic_prepared_run(tmp_path / "prep", label="ro-mount")
    store_root = tmp_path / "ro_store"
    writer = LocalArchiveStore(store_root)
    res = create_prepared_archive(fixture.run_dir, writer)

    # Remove blobs/.staging completely so any attempt to create it under read-only root fails.
    staging_dir = store_root / "blobs" / ".staging"
    if staging_dir.exists():
        shutil.rmtree(staging_dir)

    isolated_tmp = tmp_path / "ephemeral_tmp"
    isolated_tmp.mkdir()
    monkeypatch.setenv("TMPDIR", str(isolated_tmp))

    ro_dirs = [store_root, store_root / "blobs", store_root / "bundles"]
    try:
        for d in ro_dirs:
            os.chmod(d, 0o555)
        ro_reader = ReadOnlyArchiveStore(
            LocalArchiveStore(store_root, create_if_missing=False)
        )
        report = verify_archive_bundle(ro_reader, res.bundle_id)
        assert report.bundle_id == res.bundle_id
        assert not staging_dir.exists()
        assert list(isolated_tmp.iterdir()) == []
        assert ro_reader.temp_tracker.active_bytes == 0
    finally:
        for d in ro_dirs:
            os.chmod(d, 0o755)


def test_preflight_scientific_claim_rejects_conflicts_with_zero_orphan_blobs(
    tmp_path: Path,
) -> None:
    """Task 1.3: Non-racing Class A/B/C conflicts abort before uploading any new blobs."""
    store = LocalArchiveStore(tmp_path / "store")
    base = write_synthetic_prepared_run(
        tmp_path / "prep_base", label="preflight-run", uri_prefix="/host-a"
    )
    create_prepared_archive(base.run_dir, store)

    blobs_before = sorted(
        str(p.relative_to(store.root))
        for p in (store.root / "blobs" / "sha256").rglob("*")
        if p.is_file()
    )

    # Class A (URI variant, default allow_uri_variant=False)
    uri_variant = write_synthetic_prepared_run(
        tmp_path / "prep_uri", label="preflight-run", uri_prefix="/host-b"
    )
    with pytest.raises(RunUriVariantError):
        create_prepared_archive(uri_variant.run_dir, store, allow_uri_variant=False)

    # Class B (correction_report provenance change)
    prov_variant = write_synthetic_prepared_run(
        tmp_path / "prep_prov",
        label="preflight-run",
        uri_prefix="/host-a",
        previous_revision_sha256="b" * 64,
    )
    with pytest.raises(ProvenanceVariantError):
        create_prepared_archive(prov_variant.run_dir, store, allow_uri_variant=True)

    # Class C (scientific divergence)
    sci_variant = write_synthetic_prepared_run(
        tmp_path / "prep_sci",
        label="preflight-run",
        uri_prefix="/host-a",
        mutate_payload=rename_venue,
    )
    with pytest.raises(ScientificPayloadDivergenceError):
        create_prepared_archive(sci_variant.run_dir, store, allow_uri_variant=True)

    blobs_after = sorted(
        str(p.relative_to(store.root))
        for p in (store.root / "blobs" / "sha256").rglob("*")
        if p.is_file()
    )
    assert blobs_after == blobs_before


def test_bind_release_unconditional_readback_catches_noncanonical_and_conflicting_bytes(
    tmp_path: Path,
) -> None:
    """Task 1.3: bind_release_to_bundle always reads back and validates canonical bytes."""
    fixture = write_synthetic_prepared_run(tmp_path / "prep", label="bind-readback")
    store = LocalArchiveStore(tmp_path / "store")
    res = create_prepared_archive(fixture.run_dir, store)

    class _NonCanonicalReadbackStore(LocalArchiveStore):
        def read_release_binding_bytes(
            self, environment: str, release_id: str
        ) -> bytes:
            raw = super().read_release_binding_bytes(environment, release_id)
            # Semantically identical JSON with non-canonical whitespace
            return json.dumps(json.loads(raw), indent=2).encode("utf-8")

    tampered = _NonCanonicalReadbackStore(tmp_path / "store")
    with pytest.raises(ArchiveIntegrityError, match="canonical payload"):
        bind_release_to_bundle(tampered, environment="preview", bundle_id=res.bundle_id)


def test_decompress_stream_closes_generator_on_preloop_and_midstream_abort() -> None:
    """Task 1.4: decompress_stream closes source generator even on early/mid-stream errors."""
    limits = ArchiveResourceLimits(max_single_artifact_raw_bytes=128)
    codec = build_gzip_codec_metadata()

    # 1. Pre-loop abort (unsupported codec) still calls close() on the iterator
    class _ClosableChunks:
        def __init__(self) -> None:
            self.closed = False

        def __iter__(self):
            return self

        def __next__(self) -> bytes:
            raise AssertionError("should not iterate before codec validation")

        def close(self) -> None:
            self.closed = True

    bad_codec = build_gzip_codec_metadata()
    bad_codec = type(bad_codec)(
        encoding="zstd",
        codec_params=bad_codec.codec_params,
        codec_implementation=bad_codec.codec_implementation,
    )
    closable = _ClosableChunks()
    with pytest.raises(UnsupportedCodecError):
        decompress_stream(closable, lambda _c: None, codec=bad_codec, limits=limits)
    assert closable.closed is True

    # 2. Active generator mid-stream abort (oversize decompressed payload) closes immediately
    midstream_closed = False
    payload = gzip.compress(b"A" * 2048, mtime=0)

    def _midstream_gen():
        nonlocal midstream_closed
        try:
            yield payload[:24]
            yield payload[24:]
        finally:
            midstream_closed = True

    with pytest.raises(ArchiveResourceLimitError):
        decompress_stream(_midstream_gen(), lambda _c: None, codec=codec, limits=limits)
    assert midstream_closed is True

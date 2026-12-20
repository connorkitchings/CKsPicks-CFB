"""Real disposable PostgreSQL restoration and serving-state equivalence tests (N1c).

Uses an in-memory FakeR2Bucket/FakeR2Client plus local air-gapped, socket-only
``DisposablePgCluster`` (``listen_addresses=''``, private ``0o700`` Unix socket).
Performs ZERO live Cloudflare R2 calls, ZERO Neon access, and ZERO real 2026 dataset reads.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import botocore.exceptions
import pytest

from cks_picks_cfb.season import release as season_release
from cks_picks_cfb.season.archive import (
    CANONICAL_ARCHIVE_BUCKET,
    MANDATORY_RESTORE_SCENARIO_A_CHECKS,
    MANDATORY_RESTORE_SCENARIO_B_CHECKS,
    N1A_CAPABILITIES,
    N1C_CAPABILITIES,
    RESTORE_REHEARSAL_RECEIPT_SCHEMA_VERSION,
    RESTORE_REPORT_SCHEMA_VERSION,
    ArchiveCodecError,
    ArchiveIntegrityError,
    ArchiveRestoreEquivalenceError,
    ArchiveRestoreSchemaError,
    ArchiveTransportError,
    ArchiveValidationError,
    DisposablePgCluster,
    IncompleteBundleRegistrationError,
    LocalArchiveStore,
    PgBinaryNotFoundError,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    ReadOnlyArchiveStore,
    TrustedArchiveAnchor,
    TrustStatus,
    UntrustedArchiveError,
    bind_release_to_bundle,
    build_local_candidate_anchor,
    create_prepared_archive,
    find_postgres_binaries,
    inspect_archive_bundle,
    resolve_release_binding,
    restore_archive_bundle_to_disposable_pg,
    run_r2_archive_rehearsal,
    run_r2_pg_restore_rehearsal,
    verify_multi_release_lifecycle_in_disposable_pg,
)
from cks_picks_cfb.season.archive.pg_disposable import (
    DISPOSABLE_PIPELINE_ROLES,
    _sanitized_pg_env,
)
from cks_picks_cfb.season.archive.store import (
    archive_manifest_rel_path,
    blob_rel_path,
    bundle_registration_rel_path,
    release_binding_rel_path,
)
from scripts.ops import rehearse_r2_pg_restore as restore_cli
from tests.season_archive_fixtures import write_synthetic_prepared_run
from tests.test_season_archive_r2 import (
    TEST_ACCOUNT_ID,
    TEST_READER_AK,
    TEST_READER_SK,
    TEST_WRITER_AK,
    TEST_WRITER_SK,
    FakeR2Bucket,
    FakeR2Client,
    FakeStreamingBody,
    _fast_retry_policy,
)

try:
    PG_BIN = find_postgres_binaries()
except PgBinaryNotFoundError:
    pytest.skip(
        "PostgreSQL server binaries (initdb, pg_ctl, postgres) not found",
        allow_module_level=True,
    )


def _r2_configs(prefix: str) -> tuple[R2ArchiveConfig, R2ArchiveConfig]:
    retry = _fast_retry_policy(max_attempts=2)
    reader_cfg = R2ArchiveConfig(
        mode="rehearsal",
        bucket=CANONICAL_ARCHIVE_BUCKET,
        account_id=TEST_ACCOUNT_ID,
        access_key_id=TEST_READER_AK,
        secret_access_key=TEST_READER_SK,
        prefix=prefix,
        retry_policy=retry,
    )
    writer_cfg = R2ArchiveConfig(
        mode="rehearsal",
        bucket=CANONICAL_ARCHIVE_BUCKET,
        account_id=TEST_ACCOUNT_ID,
        access_key_id=TEST_WRITER_AK,
        secret_access_key=TEST_WRITER_SK,
        prefix=prefix,
        retry_policy=retry,
    )
    return reader_cfg, writer_cfg


def _publish_fixture_to_fake_r2(
    tmp_path: Path,
    bucket: FakeR2Bucket,
    *,
    prefix: str,
    label: str,
    projection_set: str = "resume_v2",
    pre_0029: bool = False,
    include_score_exceptions: bool = False,
    bind_environments: tuple[str, ...] = (),
):
    reader_cfg, writer_cfg = _r2_configs(prefix)
    fix = write_synthetic_prepared_run(
        tmp_path / f"prep_{label}",
        label=label,
        projection_set=projection_set,
        pre_0029_team_game_stats=pre_0029,
        include_score_exceptions=include_score_exceptions,
    )
    base_anchor = build_local_candidate_anchor(fix.run_dir, pinned_root=fix.pinned_root)
    bindings = {}
    with R2ArchiveStoreWriter(
        writer_cfg, client=FakeR2Client(bucket, read_only=False)
    ) as writer:
        pub = create_prepared_archive(fix.run_dir, writer, pinned_root=fix.pinned_root)
        for env_name in bind_environments:
            bindings[env_name] = bind_release_to_bundle(
                writer,
                environment=env_name,
                bundle_id=pub.bundle_id,
                anchor=base_anchor,
            )
    pinned_anchor = build_local_candidate_anchor(
        fix.run_dir,
        pinned_root=fix.pinned_root,
        archive_manifest_sha256=pub.archive_manifest_sha256,
    )
    return fix, pub, pinned_anchor, bindings, reader_cfg, writer_cfg


@pytest.fixture(scope="module")
def shared_cluster():
    cluster = DisposablePgCluster(pg_bin_dir=PG_BIN)
    cluster.start()
    try:
        yield cluster
    finally:
        assert cluster.stop() is True


# --------------------------------------------------------------------------
# 1. All 8 historical & current projection-set shapes restored from Fake R2
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("label", "projection_set", "pre_0029", "include_exc", "expected_chart_set"),
    [
        ("era-core-v1", "core_v1", False, False, None),
        ("era-charts-v1", "charts_v1", False, False, "charts_v1"),
        ("era-charts-v2-pre0029", "charts_v2", True, False, "charts_v2"),
        ("era-charts-v2-post0029", "charts_v2", False, False, "charts_v2"),
        ("era-charts-v3", "charts_v3", False, False, "charts_v3"),
        ("era-resume-v1-pre0029", "resume_v1", True, False, "charts_v2"),
        ("era-resume-v1-post0029", "resume_v1", False, False, "charts_v2"),
        ("era-resume-v2-18file", "resume_v2", False, False, "charts_v3"),
        ("era-resume-v2-19file", "resume_v2", False, True, "charts_v3"),
    ],
)
def test_restore_all_projection_set_shapes_from_r2_into_disposable_pg(
    tmp_path,
    shared_cluster,
    label,
    projection_set,
    pre_0029,
    include_exc,
    expected_chart_set,
):
    bucket = FakeR2Bucket()
    prefix = f"rehearsal/n1c/{label.replace('_', '-')}"
    fix, pub, anchor, _bindings, reader_cfg, _writer_cfg = _publish_fixture_to_fake_r2(
        tmp_path,
        bucket,
        prefix=prefix,
        label=label,
        projection_set=projection_set,
        pre_0029=pre_0029,
        include_score_exceptions=include_exc,
    )

    with R2ArchiveStoreReader(
        reader_cfg, client=FakeR2Client(bucket, read_only=True)
    ) as reader:
        # Static archive manifest capabilities remain unchanged (N1A_CAPABILITIES only).
        inspected = inspect_archive_bundle(reader, pub.bundle_id)
        assert inspected.capabilities == N1A_CAPABILITIES

        report = restore_archive_bundle_to_disposable_pg(
            reader,
            environment="preview",
            bundle_id=pub.bundle_id,
            anchor=anchor,
            activate=True,
            cluster=shared_cluster,
        )

    assert report.schema_version == RESTORE_REPORT_SCHEMA_VERSION
    assert report.bundle_id == pub.bundle_id
    assert report.run_id == fix.run_id
    assert report.release_id == f"preview-{fix.run_id}"
    assert report.projection_set == projection_set
    assert report.trust_status == TrustStatus.AUTHENTICATED.value
    assert report.content_authenticated is True
    assert report.manifest_representation_authenticated is True
    assert report.resolved_via == "bundle_id"
    assert report.stage_only is False
    assert report.synthetic_disposable_policy_installed is True
    assert report.schema_migrations_count >= 30
    assert report.latest_migration_version >= "0030"
    assert report.triggers_verified_count >= 27
    assert report.cluster_cleaned_up is True
    assert report.capabilities_proven == tuple(c.value for c in N1C_CAPABILITIES)

    eq = report.equivalence
    assert eq.status == "active"
    assert eq.expected_chart_set == expected_chart_set
    assert eq.resolved_chart_set == expected_chart_set
    assert eq.readback_sha256 == anchor.expected_readback_sha256
    assert eq.projection_checks_sha256_match is True
    assert eq.logical_uris_verified is True
    assert eq.unpopulated_schema_tables_zero_verified is True
    assert eq.prediction_runs_verified_count == 3  # weeks 0, 1, 2
    assert eq.web_context_verified is True
    assert eq.role_privilege_checks_passed is True
    assert eq.immutability_trigger_checks_passed is True

    # Ensure receipt JSON is serializable and contains zero secrets or local paths.
    serialized = json.dumps(report.to_dict(), sort_keys=True)
    assert TEST_READER_AK not in serialized
    assert TEST_READER_SK not in serialized
    assert str(tmp_path) not in serialized


# --------------------------------------------------------------------------
# 2. All 3 locators, Preview/Production stage-only & activate, Local store
# --------------------------------------------------------------------------


def test_restore_by_run_id_binding_production_proof_and_local_readonly_store(
    tmp_path, shared_cluster
):
    bucket = FakeR2Bucket()
    prefix = "rehearsal/n1c/locators-and-envs"
    fix, pub, anchor, bindings, reader_cfg, _writer_cfg = _publish_fixture_to_fake_r2(
        tmp_path,
        bucket,
        prefix=prefix,
        label="locators-v2",
        projection_set="resume_v2",
        include_score_exceptions=True,
        bind_environments=("preview", "production"),
    )

    with R2ArchiveStoreReader(
        reader_cfg, client=FakeR2Client(bucket, read_only=True)
    ) as reader:
        # Resolve binding directly
        resolved_binding = resolve_release_binding(
            reader, "preview", bindings["preview"].release_id, anchor=anchor
        )
        assert resolved_binding.bundle_id == pub.bundle_id

        # 1. Restore via (season, run_id) in Preview stage_only mode
        rep_stage = restore_archive_bundle_to_disposable_pg(
            reader,
            environment="preview",
            season=fix.season,
            run_id=fix.run_id,
            anchor=anchor,
            activate=False,
            cluster=shared_cluster,
        )
        assert rep_stage.resolved_via == "run_id"
        assert rep_stage.stage_only is True
        assert rep_stage.synthetic_disposable_policy_installed is False
        assert rep_stage.equivalence.status == "staged"

        # 2. Restore via Production release binding (stage_only)
        rep_prod_stage = restore_archive_bundle_to_disposable_pg(
            reader,
            environment="production",
            release_id=bindings["production"].release_id,
            anchor=anchor,
            activate=False,
            cluster=shared_cluster,
        )
        assert rep_prod_stage.resolved_via == "release_binding"
        assert rep_prod_stage.binding_verified is True
        assert rep_prod_stage.preview_proof_verified is False
        assert rep_prod_stage.equivalence.status == "staged"

        # 3. Restore via Production release binding with real Preview RO proof activation
        rep_prod_act = restore_archive_bundle_to_disposable_pg(
            reader,
            environment="production",
            release_id=bindings["production"].release_id,
            anchor=anchor,
            activate=True,
            cluster=shared_cluster,
        )
        assert rep_prod_act.environment == "production"
        assert rep_prod_act.release_id == f"production-{fix.run_id}"
        assert rep_prod_act.preview_proof_verified is True
        assert rep_prod_act.binding_verified is True
        assert rep_prod_act.equivalence.status == "active"
        assert (
            rep_prod_act.equivalence.readback_sha256 == anchor.expected_readback_sha256
        )

    # 4. Also verify ReadOnlyArchiveStore(LocalArchiveStore) works identically
    local_store = LocalArchiveStore(tmp_path / "local_archive")
    local_pub = create_prepared_archive(
        fix.run_dir, local_store, pinned_root=fix.pinned_root
    )
    ro_local = ReadOnlyArchiveStore(local_store)
    rep_local = restore_archive_bundle_to_disposable_pg(
        ro_local,
        environment="preview",
        bundle_id=local_pub.bundle_id,
        anchor=anchor,
        activate=True,
        cluster=shared_cluster,
    )
    assert rep_local.equivalence.readback_sha256 == anchor.expected_readback_sha256


# --------------------------------------------------------------------------
# 3. Multi-era upgrade + owner rollback round-trip in disposable PostgreSQL
# --------------------------------------------------------------------------


def test_multi_era_upgrade_and_owner_rollback_roundtrip(tmp_path, shared_cluster):
    bucket = FakeR2Bucket()
    prefix = "rehearsal/n1c/multi-era-lifecycle"
    _, pub_core, anc_core, _, reader_cfg, _ = _publish_fixture_to_fake_r2(
        tmp_path, bucket, prefix=prefix, label="seq-core", projection_set="core_v1"
    )
    _, pub_r1, anc_r1, _, _, _ = _publish_fixture_to_fake_r2(
        tmp_path,
        bucket,
        prefix=prefix,
        label="seq-r1-pre0029",
        projection_set="resume_v1",
        pre_0029=True,
    )
    fix_r2, pub_r2, anc_r2, _, _, _ = _publish_fixture_to_fake_r2(
        tmp_path,
        bucket,
        prefix=prefix,
        label="seq-r2",
        projection_set="resume_v2",
        include_score_exceptions=True,
    )

    with R2ArchiveStoreReader(
        reader_cfg, client=FakeR2Client(bucket, read_only=True)
    ) as reader:
        lifecycle = verify_multi_release_lifecycle_in_disposable_pg(
            reader,
            [
                (pub_core.bundle_id, anc_core),
                (pub_r1.bundle_id, anc_r1),
                (pub_r2.bundle_id, anc_r2),
            ],
            environment="preview",
            cluster=shared_cluster,
        )

    assert lifecycle.history_actions == (
        "activate",
        "activate",
        "activate",
        "rollback",
        "rollback",
        "rollback",
    )
    chart_sets = [t["resolved_chart_set"] for t in lifecycle.transitions]
    assert chart_sets == [
        None,
        "charts_v2",
        "charts_v3",
        "charts_v2",
        None,
        "charts_v3",
    ]
    assert lifecycle.final_active_release_id == f"preview-{fix_r2.run_id}"
    assert lifecycle.cluster_cleaned_up is True


# --------------------------------------------------------------------------
# 4. Operational staging strictness regression in real PostgreSQL
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("projection_set", "pre_0029", "expected_error"),
    [
        ("core_v1", False, "core_v1 candidates"),
        ("charts_v1", False, "charts_v1 candidates"),
        ("charts_v2", False, "charts_v2 candidates"),
        ("charts_v3", False, "charts_v3 candidates"),
        ("resume_v1", False, "resume_v1 candidates"),
        ("resume_v2", True, "projection columns differ: team_game_stats"),
    ],
)
def test_real_postgres_operational_staging_remains_strictly_protected(
    tmp_path, shared_cluster, projection_set, pre_0029, expected_error
):
    fix = write_synthetic_prepared_run(
        tmp_path / f"strict_{projection_set}_{int(pre_0029)}",
        label=f"strict-{projection_set}-{int(pre_0029)}",
        projection_set=projection_set,
        pre_0029_team_game_stats=pre_0029,
    )
    manifest_raw = fix.original_bytes["run-manifest.json"]
    manifest_doc = json.loads(manifest_raw)
    dbname = shared_cluster.create_database(prefix="strict_op")
    try:
        with shared_cluster.connect(
            dbname, user=DISPOSABLE_PIPELINE_ROLES["preview"]
        ) as conn:
            with pytest.raises(season_release.SeasonReleaseError, match=expected_error):
                season_release.stage_release(
                    conn,
                    manifest_raw=manifest_raw,
                    run_manifest_uri=manifest_doc["run_manifest_logical_uri"],
                    verification_raw=fix.original_bytes["verification.json"],
                    projection_raw=fix.original_bytes["serving-projections.json"],
                    revision_raw=fix.original_bytes["revision-manifest.json"],
                    environment="preview",
                )
            conn.rollback()
        with shared_cluster.connect(dbname, user="cks_owner", autocommit=True) as conn:
            assert (
                conn.execute("SELECT count(*) FROM season_releases").fetchone()[0] == 0
            )
    finally:
        shared_cluster.drop_database(dbname)


# --------------------------------------------------------------------------
# 5. Ambient env poisoning, security, trust, corruption, schema & teardown
# --------------------------------------------------------------------------


def test_hermetic_cluster_ignores_poisoned_database_and_pg_env_and_cleans_up(
    tmp_path, monkeypatch
):
    bucket = FakeR2Bucket()
    prefix = "rehearsal/n1c/env-poison"
    _, pub, anchor, _, reader_cfg, _ = _publish_fixture_to_fake_r2(
        tmp_path, bucket, prefix=prefix, label="env-poison", projection_set="resume_v2"
    )

    # Poison every PostgreSQL & Neon environment variable before starting standalone cluster
    monkeypatch.setenv("DATABASE_URL", "postgresql://bad:bad@192.0.2.1:5432/prod")
    monkeypatch.setenv(
        "PREVIEW_DATABASE_URL", "postgresql://bad:bad@192.0.2.1:5432/prev"
    )
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://bad:bad@192.0.2.1:5432/test")
    monkeypatch.setenv("PGHOST", "192.0.2.1")
    monkeypatch.setenv("PGPORT", "1")
    monkeypatch.setenv("PGUSER", "poisoned_user")
    monkeypatch.setenv("PGPASSWORD", "poisoned_pw")
    monkeypatch.setenv("PGOPTIONS", "-c nonexistent_guc=on")
    monkeypatch.setenv("PGSERVICE", "nonexistent_service")

    with R2ArchiveStoreReader(
        reader_cfg, client=FakeR2Client(bucket, read_only=True)
    ) as reader:
        report = restore_archive_bundle_to_disposable_pg(
            reader,
            environment="preview",
            bundle_id=pub.bundle_id,
            anchor=anchor,
            activate=True,
            pg_bin_dir=PG_BIN,
        )
    assert report.cluster_cleaned_up is True
    assert report.equivalence.readback_sha256 == anchor.expected_readback_sha256


def test_rejects_writer_handles_unanchored_default_and_mismatched_anchor(
    tmp_path, shared_cluster
):
    bucket = FakeR2Bucket()
    prefix = "rehearsal/n1c/trust-guards"
    fix, pub, anchor, _, reader_cfg, writer_cfg = _publish_fixture_to_fake_r2(
        tmp_path,
        bucket,
        prefix=prefix,
        label="trust-guards",
        projection_set="resume_v2",
    )

    # 1. Writer handles must be refused
    with R2ArchiveStoreWriter(
        writer_cfg, client=FakeR2Client(bucket, read_only=False)
    ) as writer:
        with pytest.raises(ArchiveValidationError, match="strict read-only"):
            restore_archive_bundle_to_disposable_pg(
                writer,
                environment="preview",
                bundle_id=pub.bundle_id,
                anchor=anchor,
                cluster=shared_cluster,
            )

    local_writer = LocalArchiveStore(tmp_path / "local_writer_store")
    create_prepared_archive(fix.run_dir, local_writer)
    with pytest.raises(ArchiveValidationError, match="strict read-only"):
        restore_archive_bundle_to_disposable_pg(
            local_writer,
            environment="preview",
            bundle_id=pub.bundle_id,
            anchor=anchor,
            cluster=shared_cluster,
        )

    with R2ArchiveStoreReader(
        reader_cfg, client=FakeR2Client(bucket, read_only=True)
    ) as reader:
        # 2. Missing anchor refused by default
        with pytest.raises(UntrustedArchiveError, match="TrustedArchiveAnchor"):
            restore_archive_bundle_to_disposable_pg(
                reader,
                environment="preview",
                bundle_id=pub.bundle_id,
                anchor=None,
                allow_unanchored=False,
                cluster=shared_cluster,
            )

        # 3. Explicit allow_unanchored=True succeeds honestly as SELF_CONSISTENT_UNANCHORED
        unanchored_rep = restore_archive_bundle_to_disposable_pg(
            reader,
            environment="preview",
            bundle_id=pub.bundle_id,
            anchor=None,
            allow_unanchored=True,
            cluster=shared_cluster,
        )
        assert (
            unanchored_rep.trust_status == TrustStatus.SELF_CONSISTENT_UNANCHORED.value
        )
        assert unanchored_rep.content_authenticated is False

        # 4. Mismatched anchor digest rejected before DB staging
        bad_anchor = TrustedArchiveAnchor(
            run_id=anchor.run_id,
            season=anchor.season,
            run_manifest_sha256=anchor.run_manifest_sha256,
            verification_sha256=anchor.verification_sha256,
            projection_payload_sha256="0" * 64,
        )
        with pytest.raises(UntrustedArchiveError):
            restore_archive_bundle_to_disposable_pg(
                reader,
                environment="preview",
                bundle_id=pub.bundle_id,
                anchor=bad_anchor,
                cluster=shared_cluster,
            )


def test_detects_corrupt_r2_blob_truncated_stream_tampered_binding_and_uncommitted_bundle(
    tmp_path, shared_cluster
):
    bucket = FakeR2Bucket()
    prefix = "rehearsal/n1c/corruption-checks"
    fix, pub, anchor, bindings, reader_cfg, _ = _publish_fixture_to_fake_r2(
        tmp_path,
        bucket,
        prefix=prefix,
        label="corrupt-target",
        projection_set="resume_v2",
        bind_environments=("preview",),
    )

    # 1. Mid-stream IncompleteReadError on serving_projections blob fails closed
    with R2ArchiveStoreReader(
        reader_cfg, client=FakeR2Client(bucket, read_only=True)
    ) as inspect_r:
        manifest = inspect_archive_bundle(inspect_r, pub.bundle_id).manifest
    proj_key = f"{prefix}/{blob_rel_path(manifest.artifacts['serving_projections'].stored_sha256)}"
    proj_bytes = bucket.objects[proj_key]

    def _truncate_hook(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "GetObject" and kwargs.get("Key") == proj_key:
            return {
                "Body": FakeStreamingBody(
                    proj_bytes,
                    fail_after_bytes=16,
                    fail_exc=botocore.exceptions.IncompleteReadError(
                        actual_bytes=16, expected_bytes=len(proj_bytes)
                    ),
                ),
                "ContentLength": len(proj_bytes),
                "ETag": '"truncated"',
            }
        return None

    with R2ArchiveStoreReader(
        reader_cfg, client=FakeR2Client(bucket, read_only=True, hook=_truncate_hook)
    ) as trunc_reader:
        with pytest.raises(ArchiveTransportError):
            restore_archive_bundle_to_disposable_pg(
                trunc_reader,
                environment="preview",
                bundle_id=pub.bundle_id,
                anchor=anchor,
                cluster=shared_cluster,
            )

    # 2. Tampered ReleaseBindingRecord rejected (scientific-identity.json & bundle-registration.json)
    binding_key = f"{prefix}/{release_binding_rel_path('preview', bindings['preview'].release_id)}"
    orig_binding_bytes = bucket.objects[binding_key]
    tampered_binding = json.loads(orig_binding_bytes)
    tampered_binding["projection_checks_sha256"] = "f" * 64
    bucket.objects[binding_key] = json.dumps(tampered_binding).encode("utf-8")
    try:
        with R2ArchiveStoreReader(
            reader_cfg, client=FakeR2Client(bucket, read_only=True)
        ) as reader:
            with pytest.raises(
                ArchiveIntegrityError, match="disagrees with scientific-identity.json"
            ):
                restore_archive_bundle_to_disposable_pg(
                    reader,
                    environment="preview",
                    release_id=bindings["preview"].release_id,
                    anchor=anchor,
                    cluster=shared_cluster,
                )

        tampered_reg_binding = json.loads(orig_binding_bytes)
        tampered_reg_binding["archive_manifest_sha256"] = "e" * 64
        bucket.objects[binding_key] = json.dumps(tampered_reg_binding).encode("utf-8")
        with R2ArchiveStoreReader(
            reader_cfg, client=FakeR2Client(bucket, read_only=True)
        ) as reader:
            with pytest.raises(
                ArchiveIntegrityError, match="disagrees with bundle registration"
            ):
                restore_archive_bundle_to_disposable_pg(
                    reader,
                    environment="preview",
                    release_id=bindings["preview"].release_id,
                    anchor=anchor,
                    cluster=shared_cluster,
                )
    finally:
        bucket.objects[binding_key] = orig_binding_bytes

    # 3. Corrupt Parquet blob (not even touched by Postgres directly!) caught pre-DB
    ratings_key = (
        f"{prefix}/{blob_rel_path(manifest.artifacts['ratings'].stored_sha256)}"
    )
    orig_ratings_bytes = bucket.objects[ratings_key]
    bucket.objects[ratings_key] = (
        bytes([orig_ratings_bytes[0] ^ 0xFF]) + orig_ratings_bytes[1:]
    )
    try:
        with R2ArchiveStoreReader(
            reader_cfg, client=FakeR2Client(bucket, read_only=True)
        ) as reader:
            with pytest.raises((ArchiveCodecError, ArchiveIntegrityError)):
                restore_archive_bundle_to_disposable_pg(
                    reader,
                    environment="preview",
                    bundle_id=pub.bundle_id,
                    anchor=anchor,
                    cluster=shared_cluster,
                )
    finally:
        bucket.objects[ratings_key] = orig_ratings_bytes

    # 3b. TOCTOU manifest swap between verify and extract fails closed
    manifest_key = f"{prefix}/{archive_manifest_rel_path(pub.bundle_id)}"
    orig_manifest_bytes = bucket.objects[manifest_key]
    manifest_reads = {"count": 0}

    def _toctou_manifest_hook(op: str, kwargs: dict[str, Any]) -> Any:
        if op == "GetObject" and kwargs.get("Key") == manifest_key:
            manifest_reads["count"] += 1
            if manifest_reads["count"] >= 2:
                swapped = orig_manifest_bytes + b" "
                return {
                    "Body": FakeStreamingBody(swapped),
                    "ContentLength": len(swapped),
                    "ETag": '"toctou-swapped"',
                }
        return None

    with R2ArchiveStoreReader(
        reader_cfg,
        client=FakeR2Client(bucket, read_only=True, hook=_toctou_manifest_hook),
    ) as toctou_reader:
        with pytest.raises(ArchiveIntegrityError, match="TOCTOU"):
            restore_archive_bundle_to_disposable_pg(
                toctou_reader,
                environment="preview",
                bundle_id=pub.bundle_id,
                anchor=anchor,
                cluster=shared_cluster,
            )

    # 4. Missing bundle registration (uncommitted bundle) fails closed
    reg_key = f"{prefix}/{bundle_registration_rel_path(fix.season, fix.run_id, pub.bundle_id)}"
    orig_reg_bytes = bucket.objects.pop(reg_key)
    try:
        with R2ArchiveStoreReader(
            reader_cfg, client=FakeR2Client(bucket, read_only=True)
        ) as reader:
            with pytest.raises(IncompleteBundleRegistrationError):
                restore_archive_bundle_to_disposable_pg(
                    reader,
                    environment="preview",
                    bundle_id=pub.bundle_id,
                    anchor=anchor,
                    cluster=shared_cluster,
                )
    finally:
        bucket.objects[reg_key] = orig_reg_bytes


def test_detects_missing_schema_migration_post_stage_db_tampering_and_crash_cleanup(
    tmp_path, shared_cluster
):
    bucket = FakeR2Bucket()
    prefix = "rehearsal/n1c/db-faults"
    _, pub, anchor, _, reader_cfg, _ = _publish_fixture_to_fake_r2(
        tmp_path, bucket, prefix=prefix, label="db-faults", projection_set="resume_v2"
    )

    # 1. Post-stage single-cell corruption in season_release_games detected by verify_release_readback
    def _corrupt_games_row(
        cluster: DisposablePgCluster, dbname: str, rel_id: str
    ) -> None:
        with cluster._connect_raw(dbname, user="postgres", autocommit=True) as su:
            su.execute(
                "ALTER TABLE season_release_games DISABLE TRIGGER immutable_projection"
            )
            su.execute(
                "UPDATE season_release_games SET week = week + 10 "
                "WHERE release_id = %s AND game_id = (SELECT min(game_id) FROM season_release_games WHERE release_id = %s)",
                (rel_id, rel_id),
            )
            su.execute(
                "ALTER TABLE season_release_games ENABLE TRIGGER immutable_projection"
            )

    with R2ArchiveStoreReader(
        reader_cfg, client=FakeR2Client(bucket, read_only=True)
    ) as reader:
        with pytest.raises(ArchiveRestoreEquivalenceError, match="readback differs"):
            restore_archive_bundle_to_disposable_pg(
                reader,
                environment="preview",
                bundle_id=pub.bundle_id,
                anchor=anchor,
                cluster=shared_cluster,
                post_stage_hook=_corrupt_games_row,
            )

    # 2. Post-stage corruption in public.prediction_runs detected by serving equivalence check
    def _corrupt_prediction_run(
        cluster: DisposablePgCluster, dbname: str, _rel_id: str
    ) -> None:
        with cluster._connect_raw(dbname, user="postgres", autocommit=True) as su:
            su.execute(
                "UPDATE prediction_runs SET predicted_games = 0 "
                "WHERE run_id = (SELECT min(run_id) FROM prediction_runs)"
            )

    with R2ArchiveStoreReader(
        reader_cfg, client=FakeR2Client(bucket, read_only=True)
    ) as reader:
        with pytest.raises(
            ArchiveRestoreEquivalenceError, match="prediction_runs row content mismatch"
        ):
            restore_archive_bundle_to_disposable_pg(
                reader,
                environment="preview",
                bundle_id=pub.bundle_id,
                anchor=anchor,
                cluster=shared_cluster,
                post_stage_hook=_corrupt_prediction_run,
            )

    # 3. Missing migration 0030 tables fail closed with ArchiveRestoreSchemaError
    with DisposablePgCluster(pg_bin_dir=PG_BIN) as pre0030_cluster:
        with pre0030_cluster._connect_raw(
            "tpl_disposable_head", user="cks_owner", autocommit=True
        ) as own:
            own.execute(
                "DROP TABLE season_release_team_game_epa, season_release_team_epa_snapshots"
            )
        with R2ArchiveStoreReader(
            reader_cfg, client=FakeR2Client(bucket, read_only=True)
        ) as reader:
            with pytest.raises(
                ArchiveRestoreSchemaError, match="projection schema missing"
            ):
                restore_archive_bundle_to_disposable_pg(
                    reader,
                    environment="preview",
                    bundle_id=pub.bundle_id,
                    anchor=anchor,
                    cluster=pre0030_cluster,
                )

    # 4. Injected mid-restore crash guarantees postmaster stops and dirs are deleted
    captured: dict[str, Any] = {}

    def _crash_hook(cluster: DisposablePgCluster, _dbname: str, _rel_id: str) -> None:
        captured["pid"] = cluster.postmaster_pid
        captured["root"] = cluster.cluster_root
        captured["socket"] = cluster.socket_dir
        raise RuntimeError("injected mid-restore crash")

    with R2ArchiveStoreReader(
        reader_cfg, client=FakeR2Client(bucket, read_only=True)
    ) as reader:
        with pytest.raises(RuntimeError, match="injected mid-restore crash"):
            restore_archive_bundle_to_disposable_pg(
                reader,
                environment="preview",
                bundle_id=pub.bundle_id,
                anchor=anchor,
                pg_bin_dir=PG_BIN,
                post_stage_hook=_crash_hook,
            )

    assert captured["root"] is not None and not captured["root"].exists()
    assert captured["socket"] is not None and not captured["socket"].exists()
    assert captured["pid"] is not None
    with pytest.raises(ProcessLookupError):
        os.kill(captured["pid"], 0)


# --------------------------------------------------------------------------
# 6. Offline end-to-end N1c rehearsal harness & CLI (D4 Scenarios A + B)
# --------------------------------------------------------------------------


def test_offline_rehearsal_harness_scenarios_a_and_b_and_cli(tmp_path, monkeypatch):
    bucket = FakeR2Bucket()
    n1b_prefix = "rehearsal/n1b/20261220-offline-a"
    n1c_prefix = "rehearsal/n1c/20261220-offline-b"
    n1b_reader_cfg, n1b_writer_cfg = _r2_configs(n1b_prefix)
    n1c_reader_cfg, n1c_writer_cfg = _r2_configs(n1c_prefix)

    # Seed N1b prefix via real N1b rehearsal against FakeR2Bucket (offline)
    n1b_report = run_r2_archive_rehearsal(
        reader_config=n1b_reader_cfg,
        writer_config=n1b_writer_cfg,
        work_dir=tmp_path / "n1b_seed",
        reader_client_factory=lambda _c: FakeR2Client(bucket, read_only=True),
        writer_client_factory=lambda _c: FakeR2Client(bucket, read_only=False),
    )
    n1b_receipt_dict = n1b_report.to_dict()
    assert n1b_receipt_dict["overall_passed"] is True

    # Run combined Scenario A (read-only on N1b prefix) + Scenario B (multi-era N1c matrix)
    receipt = run_r2_pg_restore_rehearsal(
        work_dir=tmp_path / "n1c_rehearsal",
        n1b_reader_config=n1b_reader_cfg,
        n1b_receipt=n1b_receipt_dict,
        n1c_reader_config=n1c_reader_cfg,
        n1c_writer_config=n1c_writer_cfg,
        reader_client_factory=lambda _c: FakeR2Client(bucket, read_only=True),
        writer_client_factory=lambda _c: FakeR2Client(bucket, read_only=False),
        pg_bin_dir=PG_BIN,
    )
    assert receipt.schema_version == RESTORE_REHEARSAL_RECEIPT_SCHEMA_VERSION
    assert receipt.overall_passed is True
    assert receipt.mandatory_checks_complete is True
    assert receipt.missing_mandatory_checks == ()
    for name in (
        *MANDATORY_RESTORE_SCENARIO_A_CHECKS,
        *MANDATORY_RESTORE_SCENARIO_B_CHECKS,
    ):
        assert receipt.checks[name]["passed"] is True

    raw_json = json.dumps(receipt.to_dict(), sort_keys=True)
    for forbidden in (
        TEST_READER_AK,
        TEST_READER_SK,
        TEST_WRITER_AK,
        TEST_WRITER_SK,
        str(tmp_path),
    ):
        assert forbidden not in raw_json

    # Exercise CLI guardrails and Scenario A read-only execution via CLI (no writer env needed!)
    assert restore_cli.main([]) == 2
    assert (
        restore_cli.main(
            ["--verify-existing-n1b-prefix", "archives/season-releases/v1"]
        )
        == 2
    )
    assert restore_cli.main(["--confirm-rehearsal", "--rehearsal-id", "../escape"]) == 2
    assert restore_cli.main(["--confirm-rehearsal", "--rehearsal-id", ""]) == 2

    # Namespace enforcement in library entrypoint (Scenario A requires rehearsal/n1b/, B requires rehearsal/n1c/)
    wrong_a_cfg, _ = _r2_configs("rehearsal/n1c/wrong-for-a")
    with pytest.raises(ArchiveValidationError, match="rehearsal/n1b/"):
        run_r2_pg_restore_rehearsal(
            work_dir=tmp_path / "bad_a",
            n1b_reader_config=wrong_a_cfg,
            n1b_receipt=n1b_receipt_dict,
            pg_bin_dir=PG_BIN,
        )
    wrong_b_r, wrong_b_w = _r2_configs("rehearsal/n1b/wrong-for-b")
    with pytest.raises(ArchiveValidationError, match="rehearsal/n1c/"):
        run_r2_pg_restore_rehearsal(
            work_dir=tmp_path / "bad_b",
            n1c_reader_config=wrong_b_r,
            n1c_writer_config=wrong_b_w,
            pg_bin_dir=PG_BIN,
        )

    # Scenario A tampered manifest fails closed with UntrustedArchiveError
    p_bundle_id = n1b_receipt_dict["checks"]["primary_resume_v2_19file"]["bundle_id"]
    p_manifest_key = f"{n1b_prefix}/{archive_manifest_rel_path(p_bundle_id)}"
    orig_p_manifest = bucket.objects[p_manifest_key]
    bucket.objects[p_manifest_key] = orig_p_manifest + b" "
    try:
        with pytest.raises(UntrustedArchiveError, match="N1b receipt pin"):
            run_r2_pg_restore_rehearsal(
                work_dir=tmp_path / "tampered_a",
                n1b_reader_config=n1b_reader_cfg,
                n1b_receipt=n1b_receipt_dict,
                reader_client_factory=lambda _c: FakeR2Client(bucket, read_only=True),
                pg_bin_dir=PG_BIN,
            )
    finally:
        bucket.objects[p_manifest_key] = orig_p_manifest

    n1b_receipt_path = tmp_path / "n1b-receipt.json"
    n1b_receipt_path.write_text(json.dumps(n1b_receipt_dict), encoding="utf-8")
    out_path = tmp_path / "cli-scenario-a-receipt.json"

    monkeypatch.setenv("CFB_R2_ARCHIVE_READ_BUCKET", CANONICAL_ARCHIVE_BUCKET)
    monkeypatch.setenv("CFB_R2_ARCHIVE_READ_ACCOUNT_ID", TEST_ACCOUNT_ID)
    monkeypatch.setenv("CFB_R2_ARCHIVE_READ_ACCESS_KEY", TEST_READER_AK)
    monkeypatch.setenv("CFB_R2_ARCHIVE_READ_SECRET_KEY", TEST_READER_SK)
    monkeypatch.delenv("CFB_R2_ARCHIVE_WRITE_ACCESS_KEY", raising=False)
    monkeypatch.delenv("CFB_R2_ARCHIVE_WRITE_SECRET_KEY", raising=False)
    monkeypatch.setattr(
        "cks_picks_cfb.season.archive.restore.create_hermetic_r2_client",
        lambda _cfg: FakeR2Client(bucket, read_only=True),
    )

    rc = restore_cli.main(
        [
            "--verify-existing-n1b-prefix",
            n1b_prefix,
            "--n1b-receipt",
            str(n1b_receipt_path),
            "--pg-bin-dir",
            str(PG_BIN),
            "--receipt-out",
            str(out_path),
        ]
    )
    assert rc == 0
    cli_receipt = json.loads(out_path.read_text(encoding="utf-8"))
    assert cli_receipt["overall_passed"] is True
    assert cli_receipt["writer_metrics"] is None
    assert set(cli_receipt["checks"]) == set(MANDATORY_RESTORE_SCENARIO_A_CHECKS)

    # Exercise Scenario B via CLI with separate reader/writer credentials
    monkeypatch.setenv("CFB_R2_ARCHIVE_WRITE_BUCKET", CANONICAL_ARCHIVE_BUCKET)
    monkeypatch.setenv("CFB_R2_ARCHIVE_WRITE_ACCOUNT_ID", TEST_ACCOUNT_ID)
    monkeypatch.setenv("CFB_R2_ARCHIVE_WRITE_ACCESS_KEY", TEST_WRITER_AK)
    monkeypatch.setenv("CFB_R2_ARCHIVE_WRITE_SECRET_KEY", TEST_WRITER_SK)
    monkeypatch.setattr(
        "cks_picks_cfb.season.archive.restore.create_hermetic_r2_client",
        lambda cfg: FakeR2Client(
            bucket, read_only=(cfg.access_key_id == TEST_READER_AK)
        ),
    )
    out_b_path = tmp_path / "cli-scenario-b-receipt.json"
    rc_b = restore_cli.main(
        [
            "--confirm-rehearsal",
            "--rehearsal-id",
            "20261220-cli-b",
            "--pg-bin-dir",
            str(PG_BIN),
            "--receipt-out",
            str(out_b_path),
        ]
    )
    assert rc_b == 0
    cli_b_receipt = json.loads(out_b_path.read_text(encoding="utf-8"))
    assert cli_b_receipt["overall_passed"] is True
    assert set(cli_b_receipt["checks"]) == set(MANDATORY_RESTORE_SCENARIO_B_CHECKS)


def test_sanitized_pg_env_strips_ambient_secrets_and_pg_vars(monkeypatch):
    monkeypatch.setenv("CFB_R2_ARCHIVE_WRITE_SECRET_KEY", "super-secret-r2")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "super-secret-aws")
    monkeypatch.setenv("CFBD_API_KEY", "super-secret-cfbd")
    monkeypatch.setenv("DATABASE_URL", "postgresql://bad@host/db")
    monkeypatch.setenv("PGPASSWORD", "super-secret-pg")
    monkeypatch.setenv("LC_ALL", "C")

    env = _sanitized_pg_env()
    assert "CFB_R2_ARCHIVE_WRITE_SECRET_KEY" not in env
    assert "AWS_SECRET_ACCESS_KEY" not in env
    assert "CFBD_API_KEY" not in env
    assert "DATABASE_URL" not in env
    assert "PGPASSWORD" not in env
    assert env.get("LC_ALL") == "C"
    assert "PATH" in env


def test_real_postgres_explicit_charts_v3_refuses_pre_0029_columns(
    tmp_path, shared_cluster
):
    fix = write_synthetic_prepared_run(
        tmp_path / "strict_charts_v3_pre0029",
        label="strict-charts-v3-pre0029",
        projection_set="charts_v3",
        pre_0029_team_game_stats=True,
    )
    manifest_raw = fix.original_bytes["run-manifest.json"]
    manifest_doc = json.loads(manifest_raw)
    dbname = shared_cluster.create_database(prefix="strict_v3")
    try:
        with shared_cluster.connect(
            dbname, user=DISPOSABLE_PIPELINE_ROLES["preview"]
        ) as conn:
            with pytest.raises(
                season_release.SeasonReleaseError,
                match="projection columns differ: team_game_stats",
            ):
                season_release.stage_release(
                    conn,
                    manifest_raw=manifest_raw,
                    run_manifest_uri=manifest_doc["run_manifest_logical_uri"],
                    verification_raw=fix.original_bytes["verification.json"],
                    projection_raw=fix.original_bytes["serving-projections.json"],
                    revision_raw=fix.original_bytes["revision-manifest.json"],
                    environment="preview",
                    projection_set="charts_v3",
                )
            conn.rollback()
    finally:
        shared_cluster.drop_database(dbname)

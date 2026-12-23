"""Behavior tests for the Actions-artifact preservation path (synthetic data only)."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from cks_picks_cfb.season.archive import (
    ArchiveIntegrityError,
    ArchivePathSafetyError,
    ArchiveValidationError,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    validate_reader_writer_pair,
)
from cks_picks_cfb.season.archive.actions_artifacts import (
    COMMIT_MARKER_NAME,
    PROVENANCE_NAME,
    SENTINEL_NAME,
    ActionsArtifactError,
    ActionsArtifactSpec,
    build_actions_artifact_manifest,
    preflight_actions_artifacts,
    preserve_actions_artifacts,
    restore_actions_artifacts,
    verify_actions_artifacts_readback,
)
from cks_picks_cfb.season.archive.r2_store import (
    ACTIONS_ARTIFACTS_ARCHIVE_PREFIX,
    SERVING_EXPORTS_ARCHIVE_PREFIX,
)
from scripts.ops import preserve_actions_artifacts as cli
from tests.test_season_archive_r2 import (
    CANONICAL_ARCHIVE_BUCKET,
    TEST_ACCOUNT_ID,
    TEST_READER_AK,
    TEST_READER_SK,
    TEST_WRITER_AK,
    TEST_WRITER_SK,
    FakeR2Bucket,
    FakeR2Client,
    _fast_retry_policy,
)

REMOTE_PREFIX = ACTIONS_ARTIFACTS_ARCHIVE_PREFIX + "/"
REPO_ROOT = Path(__file__).resolve().parents[1]

ZIPS = {
    111: b"PK-synthetic-zip-one",
    222: b"PK-synthetic-zip-two!!",
    333: b"PK-synthetic-zip-three-bytes",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class World:
    repo_root: Path
    source_dir: Path
    spec: ActionsArtifactSpec

    def path(self, rel: str) -> Path:
        return self.source_dir / rel

    def rewrite_provenance(self, mutate: Callable[[dict[str, Any]], None]) -> None:
        doc = json.loads(self.path(PROVENANCE_NAME).read_text())
        mutate(doc)
        self.path(PROVENANCE_NAME).write_text(json.dumps(doc, indent=1))

    def rewrite_evidence(self, mutate: Callable[[dict[str, Any]], None]) -> None:
        path = self.repo_root / self.spec.evidence
        doc = json.loads(path.read_text())
        mutate(doc)
        path.write_text(json.dumps(doc))


def make_world(tmp_path: Path) -> World:
    repo, source = tmp_path / "repo", tmp_path / "source"
    repo.mkdir()
    source.mkdir()
    evidence_items, prov_items = [], []
    for aid, data in ZIPS.items():
        (source / f"{aid}.zip").write_bytes(data)
        digest = f"sha256:{_sha(data)}"
        evidence_items.append(
            {
                "id": aid,
                "name": f"weekly-season-update-{aid}",
                "run_id": aid * 10,
                "size_in_bytes": len(data),
                "expires_at": "2027-01-13T00:36:00Z",
                "digest": digest,
            }
        )
        prov_items.append(
            {
                "id": aid,
                "name": f"weekly-season-update-{aid}",
                "run_id": aid * 10,
                "head_sha": "a" * 40,
                "expires_at": "2027-01-13T00:36:00Z",
                "digest": digest,
                "sha256": digest,
                "size_in_bytes": len(data),
                "byte_length": len(data),
                "file": f"{aid}.zip",
            }
        )
    (source / PROVENANCE_NAME).write_text(
        json.dumps({"workflow": "weekly-season-update.yml", "artifacts": prov_items})
    )
    evidence_rel = "evidence/actions-artifacts-preservation.json"
    (repo / "evidence").mkdir()
    (repo / evidence_rel).write_text(json.dumps({"artifacts": evidence_items}))
    return World(
        repo, source, ActionsArtifactSpec(source_dir=source, evidence=evidence_rel)
    )


# ---------------------------------------------------------------------------
# Fake R2 wiring
# ---------------------------------------------------------------------------


def _configs(
    mode: str = "actions_artifacts", prefix: str = ACTIONS_ARTIFACTS_ARCHIVE_PREFIX
) -> tuple[R2ArchiveConfig, R2ArchiveConfig]:
    common: dict[str, Any] = {
        "mode": mode,
        "bucket": CANONICAL_ARCHIVE_BUCKET,
        "account_id": TEST_ACCOUNT_ID,
        "prefix": prefix,
        "retry_policy": _fast_retry_policy(),
    }
    reader = R2ArchiveConfig(
        access_key_id=TEST_READER_AK, secret_access_key=TEST_READER_SK, **common
    )
    writer = R2ArchiveConfig(
        access_key_id=TEST_WRITER_AK, secret_access_key=TEST_WRITER_SK, **common
    )
    validate_reader_writer_pair(reader, writer)
    return reader, writer


class Remote:
    """Writer + independent reader over one fake bucket, recording every PutObject."""

    def __init__(self, *, locked: bool = True) -> None:
        self.bucket = FakeR2Bucket(locked_prefixes=(REMOTE_PREFIX,) if locked else ())
        self.put_keys: list[str] = []

        def writer_hook(op: str, kwargs: dict[str, Any]) -> Any:
            if op == "PutObject":
                assert kwargs["IfNoneMatch"] == "*", "every PutObject is create-only"
                self.put_keys.append(kwargs["Key"])
            return None

        reader_cfg, writer_cfg = _configs()
        self.writer = R2ArchiveStoreWriter(
            writer_cfg, client=FakeR2Client(self.bucket, hook=writer_hook)
        )
        self.reader = R2ArchiveStoreReader(
            reader_cfg, client=FakeR2Client(self.bucket, read_only=True)
        )


def _preserve(world: World, remote: Remote) -> Any:
    plan = preflight_actions_artifacts(world.spec, world.repo_root)
    return preserve_actions_artifacts(plan, remote.writer, remote.reader)


def _tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _blob_key(data: bytes, export_id: str) -> str:
    return f"{REMOTE_PREFIX}{export_id}/blobs/sha256/{_sha(data)}"


# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------


def test_preflight_passes_and_counts_zips_plus_provenance(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    plan = preflight_actions_artifacts(world.spec, world.repo_root)
    assert len(plan.files) == len(ZIPS) + 1
    assert len(plan.zip_files) == len(ZIPS)


def test_preflight_rejects_zip_differing_from_api_digest(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    world.path("111.zip").write_bytes(b"X" * len(ZIPS[111]))  # same size, new bytes
    with pytest.raises(ActionsArtifactError, match="API digest"):
        preflight_actions_artifacts(world.spec, world.repo_root)


def test_preflight_rejects_size_differing_from_evidence(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    world.rewrite_evidence(lambda d: d["artifacts"][0].update(size_in_bytes=5))
    world.rewrite_provenance(
        lambda d: d["artifacts"][0].update(size_in_bytes=5, byte_length=5)
    )
    with pytest.raises(ActionsArtifactError, match="size differs"):
        preflight_actions_artifacts(world.spec, world.repo_root)


def test_preflight_rejects_digest_mismatch_between_provenance_and_evidence(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    bad = "sha256:" + "0" * 64
    world.rewrite_evidence(lambda d: d["artifacts"][1].update(digest=bad))
    with pytest.raises(ActionsArtifactError, match="differs from evidence"):
        preflight_actions_artifacts(world.spec, world.repo_root)


def test_preflight_rejects_extra_file(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    world.path("stray.txt").write_bytes(b"x")
    with pytest.raises(ActionsArtifactError, match="extra"):
        preflight_actions_artifacts(world.spec, world.repo_root)


def test_preflight_rejects_nested_extra_file(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    (world.source_dir / "sub").mkdir()
    world.path("sub/444.zip").write_bytes(b"x")
    with pytest.raises(ActionsArtifactError, match="extra"):
        preflight_actions_artifacts(world.spec, world.repo_root)


@pytest.mark.parametrize("victim", ["222.zip", PROVENANCE_NAME])
def test_preflight_rejects_missing_file(tmp_path: Path, victim: str) -> None:
    world = make_world(tmp_path)
    world.path(victim).unlink()
    with pytest.raises(ActionsArtifactError, match="missing"):
        preflight_actions_artifacts(world.spec, world.repo_root)


def test_preflight_rejects_symlinked_zip(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    real = tmp_path / "real.zip"
    real.write_bytes(ZIPS[333])
    world.path("333.zip").unlink()
    world.path("333.zip").symlink_to(real)
    with pytest.raises(Exception):  # noqa: B017 - any fail-closed refusal is correct
        preflight_actions_artifacts(world.spec, world.repo_root)


def test_provenance_with_secret_like_string_fails_preflight(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    token = "ghp_" + "A1b2C3d4E5f6"
    world.rewrite_provenance(lambda d: d.update(note=token))
    with pytest.raises(ActionsArtifactError, match="sensitive") as info:
        preflight_actions_artifacts(world.spec, world.repo_root)
    assert token not in str(info.value)


def test_zip_bytes_are_never_scanned_or_parsed(tmp_path: Path) -> None:
    """A ZIP whose bytes look secret-like still passes: only hash/size are checked."""
    world = make_world(tmp_path)
    secret_like = b"ghp_" + b"A1b2C3d4E5f6 /Users/someone/ password=x"
    world.path("111.zip").write_bytes(secret_like)
    digest = f"sha256:{_sha(secret_like)}"

    def patch(doc: dict[str, Any]) -> None:
        doc["artifacts"][0].update(digest=digest, size_in_bytes=len(secret_like))
        doc["artifacts"][0].update(sha256=digest, byte_length=len(secret_like))

    world.rewrite_evidence(patch)
    world.rewrite_provenance(patch)
    preflight_actions_artifacts(world.spec, world.repo_root)


# ---------------------------------------------------------------------------
# Preserve
# ---------------------------------------------------------------------------


def test_preserve_writes_expected_keys_in_order_with_marker_last(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    receipt = _preserve(world, remote)
    spec = world.spec
    assert receipt.lock_probe == "locked"
    assert receipt.blobs_created == len(ZIPS) + 1
    assert remote.put_keys[0] == REMOTE_PREFIX + spec.key(SENTINEL_NAME)
    assert remote.put_keys[-1] == REMOTE_PREFIX + spec.key(COMMIT_MARKER_NAME)
    assert set(remote.bucket.objects) == {
        REMOTE_PREFIX + k
        for k in preflight_actions_artifacts(spec, world.repo_root).planned_keys()
    }
    assert remote.bucket.objects[_blob_key(ZIPS[111], spec.export_id)] == ZIPS[111]


def test_unlocked_prefix_aborts_after_writing_only_the_sentinel(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote(locked=False)
    with pytest.raises(ArchiveValidationError, match="not bucket-locked"):
        _preserve(world, remote)
    sentinel = REMOTE_PREFIX + world.spec.key(SENTINEL_NAME)
    assert set(remote.bucket.objects) == {sentinel}
    assert set(remote.put_keys) == {sentinel}


def test_preexisting_differing_object_is_refused(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    key = _blob_key(ZIPS[222], world.spec.export_id)
    remote.bucket.objects[key] = b"different bytes"
    with pytest.raises(ArchiveIntegrityError):
        _preserve(world, remote)
    assert remote.bucket.objects[key] == b"different bytes"
    assert not any(k.endswith("manifest.json") for k in remote.bucket.objects)


def test_preexisting_identical_object_counts_as_verified_existing(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    remote.bucket.objects[_blob_key(ZIPS[222], world.spec.export_id)] = ZIPS[222]
    receipt = _preserve(world, remote)
    assert receipt.blobs_verified_existing == 1
    assert receipt.blobs_created == len(ZIPS)


def test_idempotent_rerun_reports_all_verified_existing(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    first = _preserve(world, remote)
    snapshot = dict(remote.bucket.objects)
    second = _preserve(world, remote)
    assert second.blobs_created == 0
    assert second.blobs_verified_existing == len(ZIPS) + 1
    assert (
        second.sentinel
        == second.manifest
        == second.commit_marker
        == ("verified_existing")
    )
    assert second.manifest_sha256 == first.manifest_sha256
    assert remote.bucket.objects == snapshot


def test_preserve_refuses_unexpected_preexisting_objects(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    remote.bucket.objects[REMOTE_PREFIX + f"{world.spec.export_id}/stray.txt"] = b"x"
    with pytest.raises(ArchiveIntegrityError, match="unexpected"):
        _preserve(world, remote)
    assert remote.put_keys == []


def test_preserve_aborts_if_source_changes_after_preflight(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    plan = preflight_actions_artifacts(world.spec, world.repo_root)
    world.path("111.zip").write_bytes(b"Y" * len(ZIPS[111]))
    remote = Remote()
    with pytest.raises(ArchiveIntegrityError, match="changed"):
        preserve_actions_artifacts(plan, remote.writer, remote.reader)
    assert not any(
        k.endswith(("manifest.json", COMMIT_MARKER_NAME)) for k in remote.bucket.objects
    )


def test_manifest_is_canonical_without_timestamps_and_records_provenance(
    tmp_path: Path,
) -> None:
    world = make_world(tmp_path)
    plan = preflight_actions_artifacts(world.spec, world.repo_root)
    manifest = build_actions_artifact_manifest(plan)
    assert manifest == build_actions_artifact_manifest(plan)
    doc = json.loads(manifest)
    assert doc["schema"] == "actions_artifact_manifest_v1"
    prov = doc["digest_provenance"]
    assert prov["evidence"] == world.spec.evidence
    assert prov["evidence_sha256"] == _sha(
        (world.repo_root / world.spec.evidence).read_bytes()
    )
    assert prov["provenance_json_sha256"] == _sha(
        world.path(PROVENANCE_NAME).read_bytes()
    )
    zip_entry = next(e for e in doc["files"] if e["artifact_id"] == 111)
    assert zip_entry["head_sha"] == "a" * 40
    assert zip_entry["api_digest"] == f"sha256:{_sha(ZIPS[111])}"
    assert zip_entry["blob_key"] == f"blobs/sha256/{_sha(ZIPS[111])}"
    assert str(tmp_path) not in manifest.decode()
    assert (
        "created_at" not in manifest.decode() and "listed_at" not in manifest.decode()
    )


# ---------------------------------------------------------------------------
# Readback
# ---------------------------------------------------------------------------


def test_readback_verifies_everything(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    result = verify_actions_artifacts_readback(
        world.spec, remote.reader, repo_root=world.repo_root
    )
    assert result["files_verified"] == len(ZIPS) + 1
    assert result["blobs_verified"] == len(ZIPS) + 1


def test_readback_detects_tampered_blob(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    remote.bucket.objects[_blob_key(ZIPS[333], world.spec.export_id)] = b"tampered"
    with pytest.raises(ArchiveIntegrityError):
        verify_actions_artifacts_readback(
            world.spec, remote.reader, repo_root=world.repo_root
        )


def test_readback_detects_extra_key(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    extra = REMOTE_PREFIX + f"{world.spec.export_id}/blobs/sha256/{'f' * 64}"
    remote.bucket.objects[extra] = b"stray"
    with pytest.raises(ArchiveIntegrityError, match="extra"):
        verify_actions_artifacts_readback(
            world.spec, remote.reader, repo_root=world.repo_root
        )


def test_readback_checks_manifest_against_evidence(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    world.rewrite_evidence(lambda d: d["artifacts"].pop())
    with pytest.raises(ArchiveIntegrityError, match="evidence"):
        verify_actions_artifacts_readback(
            world.spec, remote.reader, repo_root=world.repo_root
        )


def test_readback_of_incomplete_export_without_marker_fails(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    del remote.bucket.objects[REMOTE_PREFIX + world.spec.key(COMMIT_MARKER_NAME)]
    with pytest.raises(ActionsArtifactError, match="incomplete"):
        verify_actions_artifacts_readback(
            world.spec, remote.reader, repo_root=world.repo_root
        )


# ---------------------------------------------------------------------------
# Restore
# ---------------------------------------------------------------------------


def test_restore_reproduces_source_bytes(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    before = _tree(world.source_dir)
    result = restore_actions_artifacts(world.spec, remote.reader, tmp_path / "restored")
    assert result["files_restored"] == len(ZIPS) + 1
    assert _tree(tmp_path / "restored") == before
    assert _tree(world.source_dir) == before


def test_restore_refuses_non_empty_destination(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    dest = tmp_path / "occupied"
    dest.mkdir()
    (dest / "keep.txt").write_bytes(b"keep")
    with pytest.raises(ArchivePathSafetyError):
        restore_actions_artifacts(world.spec, remote.reader, dest)
    assert _tree(dest) == {"keep.txt": b"keep"}


def test_restore_refuses_destination_overlapping_source(tmp_path: Path) -> None:
    world = make_world(tmp_path)
    remote = Remote()
    _preserve(world, remote)
    before = _tree(world.source_dir)
    for dest in (world.source_dir, world.source_dir / "restored", tmp_path):
        with pytest.raises(ArchivePathSafetyError):
            restore_actions_artifacts(world.spec, remote.reader, dest)
    assert _tree(world.source_dir) == before


# ---------------------------------------------------------------------------
# Mode and prefix isolation
# ---------------------------------------------------------------------------


def test_serving_exports_store_cannot_write_actions_prefix() -> None:
    with pytest.raises(ArchiveValidationError):
        _configs("serving_exports", ACTIONS_ARTIFACTS_ARCHIVE_PREFIX)
    reader_cfg, writer_cfg = _configs("serving_exports", SERVING_EXPORTS_ARCHIVE_PREFIX)
    bucket = FakeR2Bucket()
    writer = R2ArchiveStoreWriter(writer_cfg, client=FakeR2Client(bucket))
    # Keys are always rooted at the store's own prefix, never the actions prefix.
    data = b"abc"
    writer.put_raw_object_once("e/blobs/sha256/x", data, _sha(data), "text/plain")
    assert set(bucket.objects) == {SERVING_EXPORTS_ARCHIVE_PREFIX + "/e/blobs/sha256/x"}
    assert not any(k.startswith(REMOTE_PREFIX) for k in bucket.objects)


def test_actions_store_cannot_write_serving_exports_prefix() -> None:
    with pytest.raises(ArchiveValidationError):
        _configs("actions_artifacts", SERVING_EXPORTS_ARCHIVE_PREFIX)
    remote = Remote()
    data = b"abc"
    remote.writer.put_raw_object_once(
        "e/blobs/sha256/x", data, _sha(data), "text/plain"
    )
    assert set(remote.bucket.objects) == {REMOTE_PREFIX + "e/blobs/sha256/x"}
    assert not any(
        k.startswith(SERVING_EXPORTS_ARCHIVE_PREFIX + "/")
        for k in remote.bucket.objects
    )


def test_actions_mode_refuses_release_bundle_operations() -> None:
    remote = Remote()
    with pytest.raises(ArchiveValidationError):
        remote.writer.store_gzip_blob_once([b"x"])
    assert remote.bucket.objects == {}


# ---------------------------------------------------------------------------
# Hard rule: ZIP contents are never opened
# ---------------------------------------------------------------------------


def test_new_sources_never_import_a_zip_reader() -> None:
    for rel in (
        "src/cks_picks_cfb/season/archive/actions_artifacts.py",
        "scripts/ops/preserve_actions_artifacts.py",
    ):
        text = (REPO_ROOT / rel).read_text()
        assert "zip" + "file" not in text.lower(), rel


def test_module_docstring_states_residual_risk_and_fixed_term_lock() -> None:
    from cks_picks_cfb.season.archive import actions_artifacts

    doc = " ".join((actions_artifacts.__doc__ or "").split())
    assert "RESIDUAL RISK" in doc
    assert "FIXED-TERM, never indefinite" in doc


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _cli_args(world: World, *extra: str) -> list[str]:
    return [
        "--repo-root",
        str(world.repo_root),
        "--source-dir",
        str(world.source_dir),
        "--evidence",
        world.spec.evidence,
        *extra,
    ]


def test_cli_dry_run_is_default_and_needs_no_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in list(os.environ):
        if name.startswith("CFB_R2"):
            monkeypatch.delenv(name)
    monkeypatch.setattr(
        cli, "R2ArchiveConfig", None, raising=True
    )  # must not be touched
    world = make_world(tmp_path)
    receipt_path = tmp_path / "out" / "receipt.json"
    assert cli.main(_cli_args(world, "--receipt", str(receipt_path))) == 0
    receipt = json.loads(receipt_path.read_text())
    assert receipt["mode"] == "dry_run"
    assert receipt["file_count"] == len(ZIPS) + 1 and receipt["mismatches"] == 0
    assert receipt["total_bytes"] == sum(map(len, ZIPS.values())) + len(
        world.path(PROVENANCE_NAME).read_bytes()
    )
    assert str(tmp_path) not in receipt_path.read_text()
    capsys.readouterr()


def test_cli_requires_source_dir_and_refuses_conflicting_modes(
    tmp_path: Path,
) -> None:
    with pytest.raises(SystemExit):
        cli.main([])
    world = make_world(tmp_path)
    assert cli.main(_cli_args(world, "--dry-run", "--verify-only")) == 2
    assert (
        cli.main(
            _cli_args(world, "--verify-only", "--restore-rehearsal", str(tmp_path))
        )
        == 2
    )

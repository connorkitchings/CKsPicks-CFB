"""Offline unit tests for N1d Phase 1 historical 2026 release inventory & classification."""

from __future__ import annotations

import csv
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from cks_picks_cfb.season.archive import (
    CANONICAL_ARCHIVE_BUCKET,
    CANONICAL_ARCHIVE_PREFIX,
    HISTORICAL_INVENTORY_SCHEMA_VERSION,
    ArchiveValidationError,
    NeonBranchInventory,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    ReleaseInventoryClass,
    assert_sanitized_inventory_json,
    build_2026_release_inventory,
    collect_local_prepared_inventory,
    collect_prune_export_inventory,
    collect_r2_archive_inventory,
    compute_projection_checks_sha256,
    resolve_pinned_root_for_candidate,
    sha256_hex,
)
from scripts.ops import inventory_2026_releases as inventory_cli
from tests.season_archive_fixtures import write_synthetic_prepared_run
from tests.test_season_archive_r2 import (
    TEST_ACCOUNT_ID,
    TEST_READER_AK,
    TEST_READER_SK,
    TEST_WRITER_AK,
    TEST_WRITER_SK,
    FakeR2Bucket,
    FakeR2Client,
    _fast_retry_policy,
)


def _canonical_r2_configs() -> tuple[R2ArchiveConfig, R2ArchiveConfig]:
    retry = _fast_retry_policy(max_attempts=2)
    reader_cfg = R2ArchiveConfig(
        mode="canonical",
        bucket=CANONICAL_ARCHIVE_BUCKET,
        account_id=TEST_ACCOUNT_ID,
        access_key_id=TEST_READER_AK,
        secret_access_key=TEST_READER_SK,
        prefix=CANONICAL_ARCHIVE_PREFIX,
        retry_policy=retry,
    )
    writer_cfg = R2ArchiveConfig(
        mode="canonical",
        bucket=CANONICAL_ARCHIVE_BUCKET,
        account_id=TEST_ACCOUNT_ID,
        access_key_id=TEST_WRITER_AK,
        secret_access_key=TEST_WRITER_SK,
        prefix=CANONICAL_ARCHIVE_PREFIX,
        retry_policy=retry,
    )
    return reader_cfg, writer_cfg


def _make_neon_release_entry(
    fix: Any,
    *,
    environment: str,
    status: str = "active",
) -> dict[str, Any]:
    ver_doc = json.loads(fix.original_bytes["verification.json"])
    rm_doc = json.loads(fix.original_bytes["run-manifest.json"])
    checks = ver_doc["projection_checks"]
    return {
        "release_id": f"{environment}-{fix.run_id}",
        "run_id": fix.run_id,
        "environment": environment,
        "season": fix.season,
        "active_week": int(rm_doc["active_week"]),
        "status": status,
        "projection_set": fix.projection_set,
        "model_manifest_sha256": str(rm_doc["model_manifest_sha256"]),
        "revision_manifest_sha256": str(rm_doc["revision_manifest_sha256"]),
        "workflow_version": str(rm_doc["workflow_version"]),
        "grading_policy_sha256": str(rm_doc["grading_policy_sha256"]),
        "code_sha": str(rm_doc["code_sha"]),
        "config_sha": str(rm_doc["config_sha"]),
        "run_manifest_uri": str(rm_doc["run_manifest_logical_uri"]),
        "run_manifest_sha256": sha256_hex(fix.original_bytes["run-manifest.json"]),
        "verification_uri": str(rm_doc["verification_logical_uri"]),
        "verification_sha256": sha256_hex(fix.original_bytes["verification.json"]),
        "projection_checks_sha256": compute_projection_checks_sha256(checks),
        "projection_table_counts": {k: v["rows"] for k, v in checks.items()},
        "created_at": "2026-12-13T00:00:00+00:00",
        "activated_at": "2026-12-13T00:00:00+00:00",
        "live_readback_verified": True,
        "live_readback_sha256": compute_projection_checks_sha256(checks),
    }


def _init_git_repo_with_exc_history(
    repo_root: Path,
    *,
    exc_rel_uri: str,
    historical_bytes: bytes,
    overwritten_bytes: bytes,
) -> str:
    subprocess.run(["git", "init", str(repo_root)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo_root), "config", "user.name", "Test"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo_root), "config", "user.email", "test@example.com"],
        check=True,
        capture_output=True,
    )
    exc_path = repo_root / exc_rel_uri
    exc_path.parent.mkdir(parents=True, exist_ok=True)
    exc_path.write_bytes(historical_bytes)
    subprocess.run(
        ["git", "-C", str(repo_root), "add", exc_rel_uri],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo_root), "commit", "-m", "historical exc"],
        check=True,
        capture_output=True,
    )
    hist_sha = subprocess.check_output(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"], text=True
    ).strip()

    # Overwrite in place (mimicking the Week 7/8/9 in-place overwrite documented in status.md)
    exc_path.write_bytes(overwritten_bytes)
    subprocess.run(
        ["git", "-C", str(repo_root), "add", exc_rel_uri],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(repo_root), "commit", "-m", "newer exc overwrite"],
        check=True,
        capture_output=True,
    )
    return hist_sha


def test_git_pinned_exception_resolution_recovers_exact_sha_and_fails_closed(tmp_path):
    repo_root = tmp_path / "repo"
    prep_root = repo_root / "artifacts" / "season" / "2026"
    fix = write_synthetic_prepared_run(
        prep_root / "preview_run",
        label="hist-exc",
        projection_set="resume_v2",
        include_score_exceptions=True,
    )
    rev_doc = json.loads(fix.original_bytes["revision-manifest.json"])
    exc_rel_uri = rev_doc["score_reconciliation_exceptions"]["uri"]
    assert fix.pinned_root is not None
    orig_exc_bytes = (fix.pinned_root / exc_rel_uri).read_bytes()

    _init_git_repo_with_exc_history(
        repo_root,
        exc_rel_uri=exc_rel_uri,
        historical_bytes=orig_exc_bytes,
        overwritten_bytes=b'{"exceptions": [{"game_id": 999999, "reason": "newer"}]}\n',
    )

    with resolve_pinned_root_for_candidate(fix.run_dir, repo_root=repo_root) as (
        pinned_root,
        source,
    ):
        assert pinned_root is not None
        assert source is not None and source.startswith("git_history:")
        assert (pinned_root / exc_rel_uri).read_bytes() == orig_exc_bytes

    # Local inventory succeeds via git history and cleans up its temp dir
    cands = collect_local_prepared_inventory(
        [("repo_artifacts", prep_root)],
        repo_root=repo_root,
        measure_compression=True,
    )
    assert len(cands) == 1
    assert cands[0].valid is True
    assert cands[0].pinned_exception_source is not None
    assert cands[0].pinned_exception_source.startswith("git_history:")
    assert cands[0].measured_gzip_bytes is not None and cands[0].measured_gzip_bytes > 0

    # If git history does NOT contain matching bytes, inventory fails closed (zero fabrication)
    bad_repo = tmp_path / "bad_repo"
    _init_git_repo_with_exc_history(
        bad_repo,
        exc_rel_uri=exc_rel_uri,
        historical_bytes=b'{"exceptions": []}\n',
        overwritten_bytes=b'{"exceptions": [{"game_id": 1}]}\n',
    )
    bad_cands = collect_local_prepared_inventory(
        [("repo_artifacts", prep_root)],
        repo_root=bad_repo,
    )
    assert len(bad_cands) == 1
    assert bad_cands[0].valid is False
    assert bad_cands[0].pinned_exception_source == "missing_exact_sha256"


def test_seven_way_classification_prune_exports_r2_audit_and_sanitization(tmp_path):
    repo_root = tmp_path / "repo"
    art_root = repo_root / "artifacts" / "season" / "2026"
    art_root.mkdir(parents=True)

    # 1. COMPLETE_PREPARED_NEON_RETAINED (live on both Preview & Production)
    fix_live = write_synthetic_prepared_run(
        art_root / "live_v2",
        label="live-v2",
        projection_set="resume_v2",
        include_score_exceptions=False,
    )
    # 2. COMPLETE_PREPARED_PREVIOUSLY_PRUNED (pruned in 2026-11-15 export, local survives)
    fix_pruned = write_synthetic_prepared_run(
        art_root / "pruned_core",
        label="pruned-core",
        projection_set="core_v1",
        include_score_exceptions=False,
    )
    # 3. COMPLETE_PREPARED_UNRELEASED_LOCAL (local only, never in Neon or prune exports)
    fix_unrel = write_synthetic_prepared_run(
        art_root / "unreleased_local",
        label="unrel-local",
        projection_set="charts_v1",
        include_score_exceptions=False,
    )
    # 4. PARTIAL_OR_INVALID_LOCAL_PREPARED (missing verification.json)
    fix_broken = write_synthetic_prepared_run(
        art_root / "broken_local",
        label="broken-local",
        projection_set="resume_v1",
        include_score_exceptions=False,
    )
    (fix_broken.run_dir / "verification.json").unlink()

    # 5. NEON_ONLY_MISSING_PREPARED (live on Production, no local prepared dir)
    fix_neon_only = write_synthetic_prepared_run(
        tmp_path / "ephemeral_gha_run",
        label="gha-neon-only",
        projection_set="resume_v1",
        include_score_exceptions=False,
    )

    # 6. PRUNED_WITH_CSV_ROW_EXPORT (2026-12-13 local CSV export only)
    fix_csv = write_synthetic_prepared_run(
        tmp_path / "ephemeral_csv_only",
        label="pruned-csv",
        projection_set="resume_v1",
        include_score_exceptions=False,
    )
    csv_dir = art_root / "prune-2026-12-13" / "preview"
    csv_dir.mkdir(parents=True)
    csv_rel_entry = _make_neon_release_entry(
        fix_csv, environment="preview", status="superseded"
    )
    csv_ver = json.loads(fix_csv.original_bytes["verification.json"])
    with (csv_dir / "season_releases.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "release_id",
                "environment",
                "season",
                "active_week",
                "status",
                "code_sha",
                "run_manifest_sha256",
                "verification_sha256",
                "projection_checks",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "release_id": csv_rel_entry["release_id"],
                "environment": "preview",
                "season": 2026,
                "active_week": csv_rel_entry["active_week"],
                "status": "superseded",
                "code_sha": csv_rel_entry["code_sha"],
                "run_manifest_sha256": csv_rel_entry["run_manifest_sha256"],
                "verification_sha256": csv_rel_entry["verification_sha256"],
                "projection_checks": json.dumps(csv_ver["projection_checks"]),
            }
        )

    # 7. PRUNED_METADATA_ONLY_IRRECOVERABLE (in 2026-12-07 JSON export only)
    fix_meta = write_synthetic_prepared_run(
        tmp_path / "ephemeral_meta_only",
        label="pruned-meta",
        projection_set="charts_v2",
        include_score_exceptions=False,
    )
    exp_dir_1 = repo_root / "session_logs" / "2026-11-15"
    exp_dir_1.mkdir(parents=True)
    pruned_ver = json.loads(fix_pruned.original_bytes["verification.json"])
    (exp_dir_1 / "04-preview-release-prune-export.json").write_text(
        json.dumps(
            {
                "exported_at": "2026-11-15",
                "environment": "preview",
                "season_releases": [
                    {
                        **_make_neon_release_entry(
                            fix_pruned, environment="preview", status="superseded"
                        ),
                        "projection_checks": pruned_ver["projection_checks"],
                    }
                ],
                "season_release_history": [],
            }
        ),
        encoding="utf-8",
    )
    exp_dir_2 = repo_root / "session_logs" / "2026-12-07"
    exp_dir_2.mkdir(parents=True)
    meta_ver = json.loads(fix_meta.original_bytes["verification.json"])
    (exp_dir_2 / "01-neon-release-prune-export.json").write_text(
        json.dumps(
            {
                "exported_at": "2026-12-07",
                "production": {
                    "environment": "production",
                    "season_releases": [
                        {
                            **_make_neon_release_entry(
                                fix_meta, environment="production", status="superseded"
                            ),
                            "projection_checks": meta_ver["projection_checks"],
                        }
                    ],
                    "season_release_history": [],
                },
                "preview": {
                    "environment": "preview",
                    "season_releases": [],
                    "season_release_history": [],
                },
            }
        ),
        encoding="utf-8",
    )

    neon_inventories = {
        "preview": NeonBranchInventory(
            environment="preview",
            season=2026,
            pg_database_size_bytes=350 * 1024 * 1024,
            season_release_tables_bytes={"season_releases": 100_000},
            releases=(_make_neon_release_entry(fix_live, environment="preview"),),
            history=(),
            policies=(),
            live_readback_verified=True,
        ),
        "production": NeonBranchInventory(
            environment="production",
            season=2026,
            pg_database_size_bytes=330 * 1024 * 1024,
            season_release_tables_bytes={"season_releases": 100_000},
            releases=(
                _make_neon_release_entry(fix_live, environment="production"),
                _make_neon_release_entry(
                    fix_neon_only, environment="production", status="superseded"
                ),
            ),
            history=(),
            policies=(),
            live_readback_verified=True,
        ),
    }

    prune_exports = collect_prune_export_inventory(repo_root)
    local_cands = collect_local_prepared_inventory(
        [("repo_artifacts", art_root)],
        repo_root=repo_root,
        measure_compression=True,
    )

    bucket = FakeR2Bucket()
    reader_cfg, writer_cfg = _canonical_r2_configs()
    with R2ArchiveStoreWriter(
        writer_cfg, client=FakeR2Client(bucket, read_only=False)
    ) as writer:
        with pytest.raises(ArchiveValidationError, match="strict read-only"):
            collect_r2_archive_inventory(writer)

    with R2ArchiveStoreReader(
        reader_cfg, client=FakeR2Client(bucket, read_only=True)
    ) as reader:
        r2_info = collect_r2_archive_inventory(reader)
        assert r2_info["canonical_prefix_empty"] is True

    report = build_2026_release_inventory(
        neon_inventories=neon_inventories,
        prune_exports=prune_exports,
        local_candidates=local_cands,
        r2_archive=r2_info,
    )
    assert report.schema_version == HISTORICAL_INVENTORY_SCHEMA_VERSION
    by_id = {r["run_id"]: r for r in report.runs}

    assert (
        by_id[fix_live.run_id]["classification"]
        == ReleaseInventoryClass.COMPLETE_PREPARED_NEON_RETAINED.value
    )
    assert by_id[fix_live.run_id]["eligible_for_canonical_backfill"] is True
    assert by_id[fix_live.run_id]["neon_prune_blocked"] is False

    assert (
        by_id[fix_pruned.run_id]["classification"]
        == ReleaseInventoryClass.COMPLETE_PREPARED_PREVIOUSLY_PRUNED.value
    )
    assert by_id[fix_pruned.run_id]["eligible_for_canonical_backfill"] is True

    assert (
        by_id[fix_unrel.run_id]["classification"]
        == ReleaseInventoryClass.COMPLETE_PREPARED_UNRELEASED_LOCAL.value
    )
    assert by_id[fix_unrel.run_id]["eligible_for_canonical_backfill"] is False

    assert (
        by_id[fix_broken.run_id]["classification"]
        == ReleaseInventoryClass.PARTIAL_OR_INVALID_LOCAL_PREPARED.value
    )
    assert by_id[fix_broken.run_id]["eligible_for_canonical_backfill"] is False

    assert (
        by_id[fix_neon_only.run_id]["classification"]
        == ReleaseInventoryClass.NEON_ONLY_MISSING_PREPARED.value
    )
    assert by_id[fix_neon_only.run_id]["neon_prune_blocked"] is True
    assert f"production-{fix_neon_only.run_id}" in report.neon_prune_blocked_release_ids

    assert (
        by_id[fix_csv.run_id]["classification"]
        == ReleaseInventoryClass.PRUNED_WITH_CSV_ROW_EXPORT.value
    )
    assert (
        by_id[fix_meta.run_id]["classification"]
        == ReleaseInventoryClass.PRUNED_METADATA_ONLY_IRRECOVERABLE.value
    )

    assert set(report.eligible_backfill_run_ids) == {
        fix_live.run_id,
        fix_pruned.run_id,
    }
    assert report.storage_estimate["eligible_bundles_count"] == 2
    assert report.storage_estimate["eligible_measured_gzip_bytes"] > 0

    serialized = json.dumps(report.to_dict(), indent=2, sort_keys=True)
    assert_sanitized_inventory_json(
        serialized, forbidden_secrets=[TEST_READER_AK, TEST_READER_SK]
    )

    with pytest.raises(ArchiveValidationError, match="forbidden"):
        assert_sanitized_inventory_json('{"path": "/Users/alice/secret"}')
    with pytest.raises(ArchiveValidationError, match="leaked"):
        assert_sanitized_inventory_json(
            '{"key": "my-secret-value"}', forbidden_secrets=["my-secret-value"]
        )


def test_digest_mismatch_between_local_and_neon_classifies_as_invalid(tmp_path):
    repo_root = tmp_path / "repo"
    art_root = repo_root / "artifacts" / "season" / "2026"
    fix = write_synthetic_prepared_run(
        art_root / "run1", label="mm-target", projection_set="resume_v2"
    )
    tampered_neon = _make_neon_release_entry(fix, environment="preview")
    tampered_neon["verification_sha256"] = "0" * 64
    neon = {
        "preview": NeonBranchInventory(
            environment="preview",
            season=2026,
            pg_database_size_bytes=1024,
            season_release_tables_bytes={},
            releases=(tampered_neon,),
            history=(),
            policies=(),
            live_readback_verified=False,
        )
    }
    cands = collect_local_prepared_inventory(
        [("repo_artifacts", art_root)], repo_root=repo_root
    )
    report = build_2026_release_inventory(
        neon_inventories=neon,
        prune_exports={
            "json_sources": [],
            "csv_export": {"present": False, "environments": {}},
            "exported_releases": [],
            "exported_history": [],
        },
        local_candidates=cands,
        r2_archive={"inspected": False},
    )
    assert (
        report.runs[0]["classification"]
        == ReleaseInventoryClass.PARTIAL_OR_INVALID_LOCAL_PREPARED.value
    )
    assert report.runs[0]["eligible_for_canonical_backfill"] is False
    assert report.runs[0]["neon_prune_blocked"] is True


def test_inventory_cli_runs_cleanly_offline(tmp_path):
    repo_root = tmp_path / "repo"
    art_root = repo_root / "artifacts" / "season" / "2026"
    write_synthetic_prepared_run(
        art_root / "local_run", label="cli-local", projection_set="resume_v2"
    )
    out_file = tmp_path / "inventory.json"
    rc = inventory_cli.main(
        [
            "--repo-root",
            str(repo_root),
            "--report-out",
            str(out_file),
            "--measure-compression",
        ]
    )
    assert rc == 0
    doc = json.loads(out_file.read_text(encoding="utf-8"))
    assert doc["schema_version"] == HISTORICAL_INVENTORY_SCHEMA_VERSION
    assert doc["local_prepared_candidates_count"] == 1

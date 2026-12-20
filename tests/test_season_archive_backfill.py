"""Offline disposable-PG + FakeR2 tests for N1d Phase 1B Neon collector and Phase 3 canonical backfill."""

from __future__ import annotations

import json
from typing import Any

import pytest

from cks_picks_cfb.season import release as season_release
from cks_picks_cfb.season.archive import (
    CANONICAL_ARCHIVE_BUCKET,
    CANONICAL_ARCHIVE_PREFIX,
    CANONICAL_BACKFILL_RECEIPT_SCHEMA_VERSION,
    ArchiveIntegrityError,
    ArchiveRestoreEquivalenceError,
    ArchiveValidationError,
    DisposablePgCluster,
    PgBinaryNotFoundError,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    build_2026_release_inventory,
    collect_local_prepared_inventory,
    collect_neon_release_inventory,
    collect_prune_export_inventory,
    collect_r2_archive_inventory,
    find_postgres_binaries,
    load_and_verify_pinned_inventory,
    run_canonical_backfill,
    sha256_hex,
)
from cks_picks_cfb.season.archive.pg_disposable import (
    DISPOSABLE_OWNER_ROLE,
    DISPOSABLE_PIPELINE_ROLES,
)
from cks_picks_cfb.season.archive.restore import _install_disposable_policy
from scripts.ops import backfill_r2_archive as backfill_cli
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

try:
    PG_BIN = find_postgres_binaries()
except PgBinaryNotFoundError:
    pytest.skip(
        "PostgreSQL server binaries (initdb, pg_ctl, postgres) not found",
        allow_module_level=True,
    )


@pytest.fixture(scope="module")
def shared_cluster():
    cluster = DisposablePgCluster(pg_bin_dir=PG_BIN)
    cluster.start()
    try:
        yield cluster
    finally:
        assert cluster.stop() is True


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


def _stage_and_activate_in_db(
    cluster: DisposablePgCluster,
    dbname: str,
    fix: Any,
    *,
    environment: str,
    preview_conn: Any = None,
) -> str:
    rm_doc = json.loads(fix.original_bytes["run-manifest.json"])
    _install_disposable_policy(
        cluster, dbname, environment=environment, manifest_doc=rm_doc
    )
    with cluster.connect(dbname, user=DISPOSABLE_PIPELINE_ROLES[environment]) as conn:
        rel_id = season_release.stage_release(
            conn,
            manifest_raw=fix.original_bytes["run-manifest.json"],
            run_manifest_uri=rm_doc["run_manifest_logical_uri"],
            verification_raw=fix.original_bytes["verification.json"],
            projection_raw=fix.original_bytes["serving-projections.json"],
            revision_raw=fix.original_bytes["revision-manifest.json"],
            environment=environment,
            projection_set=fix.projection_set,
        )
        season_release.activate_release(
            conn,
            environment=environment,
            season=fix.season,
            release_id=rel_id,
            expected_previous_release_id=None,
            preview_conn=preview_conn,
        )
        conn.commit()
    return rel_id


def test_collect_neon_release_inventory_enforces_readonly_and_verifies_readback(
    tmp_path, shared_cluster
):
    fix = write_synthetic_prepared_run(
        tmp_path / "neon_ro_fix", label="neon-ro", projection_set="resume_v2"
    )
    dbname = shared_cluster.create_database(prefix="inv_neon")
    try:
        rel_id = _stage_and_activate_in_db(
            shared_cluster, dbname, fix, environment="preview"
        )
        # Writable connection MUST be refused
        with shared_cluster.connect(
            dbname, user=DISPOSABLE_PIPELINE_ROLES["preview"], read_only=False
        ) as rw_conn:
            with pytest.raises(ArchiveValidationError, match="read-only"):
                collect_neon_release_inventory(
                    rw_conn, environment="preview", verify_live_readback=True
                )

        # Server-enforced read-only pipeline connection succeeds (reads releases, history, policies, readback)
        with shared_cluster.connect(
            dbname, user=DISPOSABLE_PIPELINE_ROLES["preview"], read_only=True
        ) as ro_conn:
            inv = collect_neon_release_inventory(
                ro_conn, environment="preview", verify_live_readback=True
            )
        assert inv.environment == "preview"
        assert inv.pg_database_size_bytes > 0
        assert len(inv.releases) == 1
        assert inv.releases[0]["release_id"] == rel_id
        assert inv.releases[0]["live_readback_verified"] is True
        assert len(inv.history) == 1
        assert len(inv.policies) == 1
    finally:
        shared_cluster.drop_database(dbname)


def test_canonical_backfill_dry_run_execute_idempotent_crash_resume_and_refusals(
    tmp_path, shared_cluster, monkeypatch
):
    repo_root = tmp_path / "repo"
    art_root = repo_root / "artifacts" / "season" / "2026"
    art_root.mkdir(parents=True)

    # Tier 1: live on both Preview & Production (19-file resume_v2)
    fix_tier1 = write_synthetic_prepared_run(
        art_root / "tier1_v2",
        label="bf-tier1-v2",
        projection_set="resume_v2",
        include_score_exceptions=True,
    )
    # Copy pinned exception file into repo working tree so resolve_pinned_root_for_candidate finds it
    rev_t1 = json.loads(fix_tier1.original_bytes["revision-manifest.json"])
    exc_rel = rev_t1["score_reconciliation_exceptions"]["uri"]
    assert fix_tier1.pinned_root is not None
    (repo_root / exc_rel).parent.mkdir(parents=True, exist_ok=True)
    (repo_root / exc_rel).write_bytes((fix_tier1.pinned_root / exc_rel).read_bytes())

    # Tier 2: previously pruned pre-0029 resume_v1 with surviving local prepared bundle
    fix_tier2 = write_synthetic_prepared_run(
        art_root / "tier2_r1_pre0029",
        label="bf-tier2-pre0029",
        projection_set="resume_v1",
        pre_0029_team_game_stats=True,
    )
    # Ineligible: Neon-only (no local prepared dir)
    fix_neon_only = write_synthetic_prepared_run(
        tmp_path / "ephemeral_neon_only",
        label="bf-neon-only",
        projection_set="core_v1",
    )

    prev_db = shared_cluster.create_database(prefix="bf_prev")
    prod_db = shared_cluster.create_database(prefix="bf_prod")
    try:
        _stage_and_activate_in_db(
            shared_cluster, prev_db, fix_tier1, environment="preview"
        )
        with shared_cluster.connect(
            prev_db, user=DISPOSABLE_PIPELINE_ROLES["preview"], read_only=True
        ) as ro_prev:
            _stage_and_activate_in_db(
                shared_cluster,
                prod_db,
                fix_tier1,
                environment="production",
                preview_conn=ro_prev,
            )
        # Also stage neon-only release on preview as superseded (staged-only)
        with shared_cluster.connect(
            prev_db, user=DISPOSABLE_PIPELINE_ROLES["preview"]
        ) as p_conn:
            rm_no = json.loads(fix_neon_only.original_bytes["run-manifest.json"])
            season_release.stage_release(
                p_conn,
                manifest_raw=fix_neon_only.original_bytes["run-manifest.json"],
                run_manifest_uri=rm_no["run_manifest_logical_uri"],
                verification_raw=fix_neon_only.original_bytes["verification.json"],
                projection_raw=fix_neon_only.original_bytes["serving-projections.json"],
                revision_raw=fix_neon_only.original_bytes["revision-manifest.json"],
                environment="preview",
                projection_set=fix_neon_only.projection_set,
            )
            p_conn.commit()

        with shared_cluster.connect(
            prev_db, user=DISPOSABLE_PIPELINE_ROLES["preview"], read_only=True
        ) as ro_prev:
            prev_inv = collect_neon_release_inventory(
                ro_prev, environment="preview", verify_live_readback=True
            )
        with shared_cluster.connect(
            prod_db, user=DISPOSABLE_PIPELINE_ROLES["production"], read_only=True
        ) as ro_prod:
            prod_inv = collect_neon_release_inventory(
                ro_prod, environment="production", verify_live_readback=True
            )

        # Write committed prune export for Tier 2
        exp_dir = repo_root / "session_logs" / "2026-11-15"
        exp_dir.mkdir(parents=True)
        rm_t2 = json.loads(fix_tier2.original_bytes["run-manifest.json"])
        ver_t2 = json.loads(fix_tier2.original_bytes["verification.json"])
        (exp_dir / "04-preview-release-prune-export.json").write_text(
            json.dumps(
                {
                    "exported_at": "2026-11-15",
                    "environment": "preview",
                    "season_releases": [
                        {
                            "release_id": f"preview-{fix_tier2.run_id}",
                            "environment": "preview",
                            "season": 2026,
                            "active_week": rm_t2["active_week"],
                            "status": "superseded",
                            "code_sha": rm_t2["code_sha"],
                            "run_manifest_sha256": sha256_hex(
                                fix_tier2.original_bytes["run-manifest.json"]
                            ),
                            "verification_sha256": sha256_hex(
                                fix_tier2.original_bytes["verification.json"]
                            ),
                            "projection_checks": ver_t2["projection_checks"],
                        }
                    ],
                    "season_release_history": [],
                }
            ),
            encoding="utf-8",
        )

        bucket = FakeR2Bucket()
        reader_cfg, writer_cfg = _canonical_r2_configs()
        with R2ArchiveStoreReader(
            reader_cfg, client=FakeR2Client(bucket, read_only=True)
        ) as reader:
            r2_inv = collect_r2_archive_inventory(reader)

        report = build_2026_release_inventory(
            neon_inventories={"preview": prev_inv, "production": prod_inv},
            prune_exports=collect_prune_export_inventory(repo_root),
            local_candidates=collect_local_prepared_inventory(
                [("repo_artifacts", art_root)], repo_root=repo_root
            ),
            r2_archive=r2_inv,
        )
        inv_path = tmp_path / "n1d-inventory.json"
        inv_bytes = (
            json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n"
        ).encode()
        inv_path.write_bytes(inv_bytes)
        inv_sha = sha256_hex(inv_bytes)

        # Pin mismatch rejected
        with pytest.raises(ArchiveIntegrityError, match="SHA-256 mismatch"):
            load_and_verify_pinned_inventory(inv_path, expected_sha256="0" * 64)
        loaded_inv = load_and_verify_pinned_inventory(inv_path, expected_sha256=inv_sha)
        root_map = {"repo_artifacts": art_root}

        # 1. Non-eligible Neon-only run structurally refused
        with pytest.raises(ArchiveValidationError, match="non-eligible run"):
            run_canonical_backfill(
                inventory_doc=loaded_inv,
                inventory_sha256=inv_sha,
                root_map=root_map,
                repo_root=repo_root,
                reader_config=reader_cfg,
                writer_config=writer_cfg,
                run_ids=[fix_neon_only.run_id],
                reader_client_factory=lambda _c: FakeR2Client(bucket, read_only=True),
                writer_client_factory=lambda _c: FakeR2Client(bucket, read_only=False),
                pg_bin_dir=PG_BIN,
            )

        # 2. Dry-run performs ZERO R2 writes
        dry_receipt = run_canonical_backfill(
            inventory_doc=loaded_inv,
            inventory_sha256=inv_sha,
            root_map=root_map,
            repo_root=repo_root,
            reader_config=reader_cfg,
            dry_run=True,
            reader_client_factory=lambda _c: FakeR2Client(bucket, read_only=True),
        )
        assert dry_receipt.dry_run is True
        assert dry_receipt.overall_passed is True
        assert dry_receipt.writer_metrics is None
        assert len(bucket.objects) == 0
        assert len(dry_receipt.processed_runs) == 2

        # 3. Pilot backfill of Tier 1 only, then full batch resume (proves idempotency & resume!)
        live_neon_map = {
            r["release_id"]: r["live_readback_sha256"]
            for inv_obj in (prev_inv, prod_inv)
            for r in inv_obj.releases
        }
        pilot_receipt = run_canonical_backfill(
            inventory_doc=loaded_inv,
            inventory_sha256=inv_sha,
            root_map=root_map,
            repo_root=repo_root,
            reader_config=reader_cfg,
            writer_config=writer_cfg,
            run_ids=[fix_tier1.run_id],
            live_neon_readback_by_release=live_neon_map,
            reader_client_factory=lambda _c: FakeR2Client(bucket, read_only=True),
            writer_client_factory=lambda _c: FakeR2Client(bucket, read_only=False),
            pg_bin_dir=PG_BIN,
        )
        assert pilot_receipt.schema_version == CANONICAL_BACKFILL_RECEIPT_SCHEMA_VERSION
        assert pilot_receipt.overall_passed is True
        assert pilot_receipt.orphan_report is not None
        assert pilot_receipt.orphan_report["committed_bundles_count"] == 1
        assert pilot_receipt.orphan_report["orphaned_blobs_count"] == 0
        t1_envs = pilot_receipt.processed_runs[0]["environments"]
        assert t1_envs["preview"]["neon_live_readback_matched"] is True
        assert t1_envs["production"]["neon_live_readback_matched"] is True
        assert t1_envs["production"]["preview_proof_verified"] is True

        # Resume full batch: Tier 1 reused idempotently, Tier 2 published & restored (pre-0029!)
        full_receipt = run_canonical_backfill(
            inventory_doc=loaded_inv,
            inventory_sha256=inv_sha,
            root_map=root_map,
            repo_root=repo_root,
            reader_config=reader_cfg,
            writer_config=writer_cfg,
            live_neon_readback_by_release=live_neon_map,
            reader_client_factory=lambda _c: FakeR2Client(bucket, read_only=True),
            writer_client_factory=lambda _c: FakeR2Client(bucket, read_only=False),
            pg_bin_dir=PG_BIN,
        )
        assert full_receipt.overall_passed is True
        by_run = {r["run_id"]: r for r in full_receipt.processed_runs}
        assert by_run[fix_tier1.run_id]["reused_existing_manifest"] is True
        assert by_run[fix_tier2.run_id]["reused_existing_manifest"] is False
        assert (
            by_run[fix_tier2.run_id]["environments"]["preview"][
                "disposable_pg_verified"
            ]
            is True
        )
        assert full_receipt.orphan_report["committed_bundles_count"] == 2
        assert full_receipt.orphan_report["orphaned_blobs_count"] == 0

        # 4. Live Neon readback mismatch fails closed
        bad_live_map = {**live_neon_map, f"preview-{fix_tier1.run_id}": "f" * 64}
        with pytest.raises(ArchiveRestoreEquivalenceError, match="live Neon"):
            run_canonical_backfill(
                inventory_doc=loaded_inv,
                inventory_sha256=inv_sha,
                root_map=root_map,
                repo_root=repo_root,
                reader_config=reader_cfg,
                writer_config=writer_cfg,
                run_ids=[fix_tier1.run_id],
                live_neon_readback_by_release=bad_live_map,
                reader_client_factory=lambda _c: FakeR2Client(bucket, read_only=True),
                writer_client_factory=lambda _c: FakeR2Client(bucket, read_only=False),
                pg_bin_dir=PG_BIN,
            )

        # 5. CLI safety gates & dry-run execution
        assert (
            backfill_cli.main(
                ["--inventory-report", str(inv_path), "--inventory-sha256", inv_sha]
            )
            == 2
        )
        assert (
            backfill_cli.main(
                [
                    "--inventory-report",
                    str(inv_path),
                    "--inventory-sha256",
                    inv_sha,
                    "--dry-run",
                    "--confirm-canonical-backfill",
                ]
            )
            == 2
        )

        monkeypatch.setenv("CFB_R2_ARCHIVE_READ_BUCKET", CANONICAL_ARCHIVE_BUCKET)
        monkeypatch.setenv("CFB_R2_ARCHIVE_READ_ACCOUNT_ID", TEST_ACCOUNT_ID)
        monkeypatch.setenv("CFB_R2_ARCHIVE_READ_ACCESS_KEY", TEST_READER_AK)
        monkeypatch.setenv("CFB_R2_ARCHIVE_READ_SECRET_KEY", TEST_READER_SK)
        monkeypatch.setattr(
            "cks_picks_cfb.season.archive.backfill.create_hermetic_r2_client",
            lambda _cfg: FakeR2Client(bucket, read_only=True),
        )
        cli_out = tmp_path / "cli-dry-run.json"
        rc = backfill_cli.main(
            [
                "--inventory-report",
                str(inv_path),
                "--inventory-sha256",
                inv_sha,
                "--repo-root",
                str(repo_root),
                "--dry-run",
                "--receipt-out",
                str(cli_out),
            ]
        )
        assert rc == 0
        cli_doc = json.loads(cli_out.read_text(encoding="utf-8"))
        assert cli_doc["dry_run"] is True
        assert all(r["already_archived"] is True for r in cli_doc["processed_runs"])
    finally:
        shared_cluster.drop_database(prod_db)
        shared_cluster.drop_database(prev_db)
        # Ensure DISPOSABLE_OWNER_ROLE import stays clean if needed
        assert DISPOSABLE_OWNER_ROLE == "cks_owner"

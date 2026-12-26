"""Neon ``history.*`` projection against a disposable PostgreSQL cluster (no real R2/Neon).

The ledger is a synthetic one written with the Stage 1 writer to the fake R2. Skipped
only when PostgreSQL server binaries are missing.
"""

from __future__ import annotations

import threading

import psycopg
import pytest

from cks_picks_cfb.season.archive import (
    DisposablePgCluster,
    PgBinaryNotFoundError,
    find_postgres_binaries,
)
from cks_picks_cfb.season.history import (
    build_forecast_recorded,
    build_market_snapshot_recorded,
    build_schedule_game,
    build_source_attestation,
)
from cks_picks_cfb.season.history.projection import (
    HistoryProjector,
    ProjectionAheadError,
    ProjectionHeadMismatchError,
    content_hash,
    measure_history_size,
    reconcile,
)
from tests.history_schema_helpers import drop_history
from tests.season_history_fixtures import Remote, attestation, batch, forecast, game

try:
    PG_BIN = find_postgres_binaries()
except PgBinaryNotFoundError:
    pytest.skip("PostgreSQL server binaries not found", allow_module_level=True)

OWNER = "cks_owner"
PIPELINE = "cks_preview_pipeline"
POLICY = "latest_capture_at_or_before_cutoff"


@pytest.fixture(scope="module")
def cluster():
    with DisposablePgCluster(pg_bin_dir=PG_BIN) as running:
        yield running


@pytest.fixture
def db(cluster):
    name = cluster.create_database("hist")
    yield name
    cluster.drop_database(name)


def connect(cluster, db, user=OWNER):
    return cluster.connect(db, user=user)


def quote(n: int, captured: str, spread: str):
    return build_market_snapshot_recorded(
        provider="p",
        quote_id=f"q{n}",
        game_id="1001",
        captured_at=captured,
        lines={"spread": spread, "total": None},
    )


def ledger(remote: Remote, *batches) -> None:
    writer = remote.writer()
    for events in batches:
        writer.commit(events)


def counts(conn):
    return conn.execute(
        "SELECT (SELECT count(*) FROM history.event),"
        " (SELECT count(*) FROM history.manifest_head)"
    ).fetchone()


def test_rebuild_twice_gives_equal_counts_and_hashes(cluster):
    remote = Remote()
    ledger(remote, batch(2), batch(2, start=3))
    results = []
    for _ in range(2):
        name = cluster.create_database("hist")
        try:
            with connect(cluster, name) as conn:
                HistoryProjector(conn).load(remote.reader())
                results.append((counts(conn), content_hash(conn)))
        finally:
            cluster.drop_database(name)
    assert results[0] == results[1]
    assert results[0][0] == (12, 2)


def test_load_is_idempotent_and_incremental(cluster, db):
    remote = Remote()
    ledger(remote, batch(1))
    with connect(cluster, db) as conn:
        first = HistoryProjector(conn).load(remote.reader())
        again = HistoryProjector(conn).load(remote.reader())
        ledger(remote, batch(1, start=2))
        third = HistoryProjector(conn).load(remote.reader())
        assert (first.loaded, again.loaded, third.loaded) == ((1,), (), (2,))
        assert again.head == (1, first.head[1]) and third.head[0] == 2
        assert counts(conn) == (6, 2)


def test_loader_accepts_only_a_ledger_reader(cluster, db):
    with connect(cluster, db) as conn, pytest.raises(TypeError):
        HistoryProjector(conn).load(batch(1))  # type: ignore[arg-type]


def test_update_delete_truncate_refused_for_owner_and_pipeline(cluster, db):
    remote = Remote()
    ledger(remote, batch(1))
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(remote.reader())
    for user in (OWNER, PIPELINE):
        for stmt in (
            "UPDATE history.event SET logical_key = 'x'",
            "DELETE FROM history.event",
            "TRUNCATE history.event",
            "UPDATE history.manifest_head SET event_count = 9",
            "DELETE FROM history.manifest_head",
        ):
            with connect(cluster, db, user) as conn, pytest.raises(psycopg.Error):
                conn.execute(stmt)


def test_pipeline_can_select_and_insert_but_has_no_update_delete_grants(cluster, db):
    remote = Remote()
    ledger(remote, batch(1))
    with connect(cluster, db, PIPELINE) as conn:
        HistoryProjector(conn).load(remote.reader())
        assert counts(conn) == (3, 1)
        privs = {
            p
            for (p,) in conn.execute(
                "SELECT privilege_type FROM information_schema.role_table_grants"
                " WHERE table_schema = 'history' AND table_name = 'event'"
                " AND grantee = 'cks_pipeline'"
            )
        }
    assert privs == {"SELECT", "INSERT"}


def test_web_role_has_no_access(cluster, db):
    with (
        connect(cluster, db, "cks_web_reader") as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute("SELECT 1 FROM history.event")


def test_neon_ahead_of_r2_is_refused(cluster, db):
    full, short = Remote(), Remote()
    ledger(full, batch(1), batch(1, start=2))
    ledger(short, batch(1))
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(full.reader())
        with pytest.raises(ProjectionAheadError):
            HistoryProjector(conn).load(short.reader())
        assert counts(conn) == (6, 2)


def test_neon_on_another_chain_is_refused(cluster, db):
    one, other = Remote(), Remote()
    ledger(one, batch(1))
    ledger(other, batch(1, start=5))
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(one.reader())
        with pytest.raises(ProjectionAheadError):
            HistoryProjector(conn).load(other.reader())


def test_stale_head_inside_transaction_aborts_and_rolls_back(cluster, db, monkeypatch):
    remote = Remote()
    ledger(remote, batch(1), batch(1, start=2))
    first = next(iter(remote.reader().read()))
    load_manifest = HistoryProjector._load_manifest

    def racing(self, entry, previous):
        """Another loader advances Neon between this loader's two manifests."""
        if entry.seq == 2:
            with connect(cluster, db) as other:
                other.execute(
                    "INSERT INTO history.manifest_head VALUES (2, %s, %s, 1)",
                    ("e" * 64, first.manifest_sha256),
                )
                other.execute(
                    "INSERT INTO history.event VALUES (%s, 'schedule_game', 1, 'k',"
                    " '{}', 2, 0, %s)",
                    ("f" * 64, "e" * 64),
                )
        return load_manifest(self, entry, previous)

    monkeypatch.setattr(HistoryProjector, "_load_manifest", racing)
    with connect(cluster, db) as conn:
        with pytest.raises(ProjectionHeadMismatchError):
            HistoryProjector(conn).load(remote.reader())
        assert counts(conn) == (4, 2)  # manifest 1 plus the other loader's row only


def test_concurrent_loaders_load_each_manifest_exactly_once(cluster, db):
    remote = Remote()
    ledger(remote, *[batch(1, start=n) for n in range(1, 7)])
    outcomes, errors = [], []

    def run():
        try:
            with connect(cluster, db, PIPELINE) as conn:
                outcomes.append(HistoryProjector(conn).load(remote.reader()))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors
    loaded = sorted(seq for r in outcomes for seq in r.loaded)
    assert loaded == [1, 2, 3, 4, 5, 6]
    with connect(cluster, db) as conn:
        assert counts(conn) == (18, 6)


@pytest.mark.parametrize("conflicting", [False, True], ids=["same", "conflicting"])
def test_loader_with_stale_snapshot_far_behind(cluster, db, monkeypatch, conflicting):
    # Another loader committed several manifests after this one read the head.
    remote, other = Remote(), Remote()
    ledger(remote, *[batch(1, start=n) for n in range(1, 4)])
    ledger(other, *[batch(1, start=n) for n in range(4, 7)])
    with connect(cluster, db, PIPELINE) as conn:
        HistoryProjector(conn).load((other if conflicting else remote).reader())
    with connect(cluster, db) as conn:
        before = content_hash(conn), counts(conn)
    with connect(cluster, db, PIPELINE) as conn:
        late = HistoryProjector(conn)
        monkeypatch.setattr(late, "_recorded_chain", lambda: {})
        if conflicting:
            with pytest.raises(ProjectionHeadMismatchError):
                late.load(remote.reader())
        else:
            result = late.load(remote.reader())
            assert (result.loaded, result.skipped) == ((), (1, 2, 3))
    with connect(cluster, db) as conn:
        assert (content_hash(conn), counts(conn)) == before


def test_reconcile_reports_drift_and_never_repairs(cluster, db):
    remote = Remote()
    ledger(remote, batch(1), batch(1, start=2))
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(remote.reader())
        clean = reconcile(conn, remote.reader())
        assert clean.in_sync and clean.neon_head == clean.r2_head
        ledger(remote, batch(1, start=3))
        behind = reconcile(conn, remote.reader())
        assert behind.in_sync and behind.pending_seqs == (3,)
        # Drift: sneak a manifest-less tamper past the triggers via a session setting.
        conn.execute("ALTER TABLE history.event DISABLE TRIGGER no_mutation")
        conn.execute(
            "UPDATE history.event SET event_type = 'schedule_game' WHERE ctid = "
            "(SELECT ctid FROM history.event WHERE event_type = 'forecast_recorded' LIMIT 1)"
        )
        conn.commit()
        before = content_hash(conn), counts(conn)
        drifted = reconcile(conn, remote.reader())
        assert not drifted.in_sync and "event counts by type differ" in drifted.drift
        assert (content_hash(conn), counts(conn)) == before


def test_reconcile_detects_payload_tamper_with_unchanged_event_ids(cluster, db):
    remote = Remote()
    ledger(remote, batch(1))
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(remote.reader())
        before = content_hash(conn)
        conn.execute("ALTER TABLE history.event DISABLE TRIGGER no_mutation")
        conn.execute(
            "UPDATE history.event SET payload = payload || '{\"unexpected\":true}'::jsonb"
        )
        conn.commit()
        report = reconcile(conn, remote.reader())
        assert report.neon_hash == report.r2_hash == before
        assert not report.in_sync
        assert "persisted event content or manifest binding differs" in report.drift


def test_catalog_restore_requires_exact_verified_bundle_exceptions(cluster, db):
    from types import SimpleNamespace

    from cks_picks_cfb.season.history.adapters.catalog import disposition_result
    from cks_picks_cfb.season.history.catalog_restore import restore_catalog_snapshots
    from cks_picks_cfb.season.history.errors import LedgerIntegrityError
    from cks_picks_cfb.season.history.events import (
        build_activation_snapshot,
        build_catalog_snapshot,
    )

    remote = Remote()
    ids = {f"run-{i}" for i in range(9)}
    pins = {
        run: {"bundle_id": "bundle-" + run, "archive_manifest_sha256": "a" * 64}
        for run in ids
    }
    bundles = [
        SimpleNamespace(registered=True, run_id=run, **pin) for run, pin in pins.items()
    ]
    disposition, _ = disposition_result([], [], snapshot_label="test", bundled=ids)
    ledger(
        remote,
        [
            build_catalog_snapshot(
                table="season_releases", snapshot_label="test", rows=[]
            ),
            build_catalog_snapshot(
                table="season_release_policies", snapshot_label="test", rows=[]
            ),
            build_activation_snapshot(
                table="ops.activation_history", snapshot_label="test", rows=[]
            ),
            disposition,
        ],
    )

    def restore():
        return restore_catalog_snapshots(
            cluster,
            db,
            remote.reader(),
            snapshot_label="test",
            bundles=bundles,
            approved_bundle_only_pins=pins,
            preserved_run_ids=set(),
            exported_release_ids=set(),
            pruned_release_ids=set(),
        )

    assert restore()["bundle_exceptions"] == 9
    bundles[0].archive_manifest_sha256 = "b" * 64
    with pytest.raises(LedgerIntegrityError, match="approved pins"):
        restore()


def test_measure_history_size_covers_tables_and_indexes(cluster, db):
    remote = Remote()
    ledger(remote, batch(2))
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(remote.reader())
        sizes = measure_history_size(conn)
    assert sizes["event"] > 0 and sizes["manifest_head"] > 0
    assert "idx_history_event_type_key" in sizes


def test_as_of_seq_differs_between_manifests(cluster, db):
    remote = Remote()
    ledger(remote, batch(1), batch(1, start=2))
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(remote.reader())
        n = lambda q: conn.execute(q).fetchone()[0]  # noqa: E731
        assert n("SELECT count(*) FROM history.forecast_as_of(1)") == 1
        assert n("SELECT count(*) FROM history.forecast_as_of(2)") == 2
        assert n("SELECT count(*) FROM history.forecast") == 2
        assert n("SELECT count(*) FROM history.forecast_attestation_as_of(1)") == 1


def test_market_at_policy_cutoff_and_as_of(cluster, db):
    remote = Remote()
    ledger(
        remote,
        [quote(1, "2026-09-01T10:00:00Z", "-3.0")],
        [
            quote(2, "2026-09-02T10:00:00Z", "-3.5"),
            quote(3, "2026-09-09T10:00:00Z", "-9.0"),
        ],
    )
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(remote.reader())

        def at(cutoff, as_of=None, policy=POLICY):
            return conn.execute(
                "SELECT quote_id FROM history.market_at('1001', 'spread', %s, %s, %s)",
                (policy, cutoff, as_of),
            ).fetchall()

        assert at("2026-09-05T00:00:00Z") == [("q2",)]
        assert at("2026-09-05T00:00:00Z", 1) == [("q1",)]
        assert at("2026-08-01T00:00:00Z") == []
        with pytest.raises(psycopg.Error, match="unknown market policy"):
            at("2026-09-05T00:00:00Z", policy="best_line")


def test_forecasts_with_different_keys_do_not_merge_and_reconstructed_hidden(
    cluster, db
):
    published = forecast(1)
    other_run = forecast(1, run_ref="run-b", spread="-4.00")
    reconstructed = build_forecast_recorded(
        season="2025", game_id="77", target="spread", model_id="TW-V2",
        model_version="2.0", run_ref="legacy",
        values={"predicted_spread": "1.0", "evidence_class": "RECONSTRUCTED"},
    )  # fmt: skip
    legacy_attested = build_source_attestation(
        forecast_id=reconstructed.payload["forecast_id"], axis="publication",
        status="RECONSTRUCTED", locator="legacy-neon",
    )  # fmt: skip
    remote = Remote()
    ledger(
        remote,
        [
            game(1),
            published,
            attestation(published),
            other_run,
            reconstructed,
            legacy_attested,
        ],
    )
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(remote.reader())
        rows = {
            r[0]: r[1:]
            for r in conn.execute(
                "SELECT run_ref, displayable, conflicted, publication_statuses,"
                " reproducibility_statuses FROM history.forecast"
            )
        }
        assert set(rows) == {"run-a", "run-b", "legacy"}
        assert rows["run-a"][:2] == (True, False)
        assert rows["run-a"][2] == ["ORIGINAL_PUBLISHED"] and rows["run-a"][3] == []
        assert rows["run-b"][0] is False  # no publication evidence
        assert rows["legacy"][0] is False  # reconstructed
        cov = conn.execute(
            "SELECT season, axis, status, forecasts FROM history.coverage_matrix"
            " WHERE axis <> 'schedule' ORDER BY 1, 2, 3"
        ).fetchall()
        assert ("2026", "publication", "ORIGINAL_PUBLISHED", 1) in cov
        assert ("2026", "publication", "NONE", 1) in cov
        assert ("2026", "reproducibility", "NONE", 2) in cov


def test_conflicting_forecasts_under_one_key_are_not_displayable(cluster, db):
    a, b = forecast(1), forecast(1, spread="-9.00")
    assert a.payload["forecast_key"] == b.payload["forecast_key"]
    remote = Remote()
    ledger(remote, [a, attestation(a), b, attestation(b, "bundle-2")])
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(remote.reader())
        rows = conn.execute(
            "SELECT conflicted, displayable FROM history.forecast"
        ).fetchall()
        assert rows == [(True, False), (True, False)]


def test_outcome_views_are_empty_without_outcome_events_or_columns(cluster, db):
    remote = Remote()
    ledger(remote, batch(1))
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(remote.reader())
        for view in ("result_record", "game_result", "grade_audit", "outcome_conflict"):
            query = f"SELECT count(*) FROM history.{view}"
            assert conn.execute(query).fetchone() == (0,)
        cols = {
            c
            for (c,) in conn.execute(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_schema = 'history' AND table_name IN ('event', 'manifest_head')"
            )
        }
    assert not cols & {"result", "home_points", "away_points", "profit_units"}


def test_schedule_season_type_flows_into_forecast_and_coverage(cluster, db):
    fc = forecast(1)
    sched = build_schedule_game(
        season="2026", game_id="1001", fields={"season_type": "postseason"}
    )
    remote = Remote()
    ledger(remote, [sched, fc, attestation(fc)])
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(remote.reader())
        assert conn.execute("SELECT season_type FROM history.forecast").fetchone() == (
            "postseason",
        )
        assert conn.execute(
            "SELECT games FROM history.coverage_matrix"
            " WHERE axis = 'schedule' AND season_type = 'postseason'"
        ).fetchone() == (1,)


def test_preview_migration_requires_empty_migrator_owned_history(
    cluster, db, monkeypatch
):
    from pathlib import Path

    from cks_picks_cfb.db import production_history
    from cks_picks_cfb.db.migrations import MigrationError, apply_migrations

    # The disposable cluster is socket-only; the target check has its own tests.
    monkeypatch.setattr(production_history, "check_preview_url", lambda url, env: "")
    with connect(cluster, db, user="postgres") as admin:
        admin.execute("CREATE ROLE cks_preview_migrator LOGIN")
        drop_history(admin)
        admin.execute(
            "ALTER TABLE public.schema_migrations OWNER TO cks_preview_migrator"
        )
    with connect(cluster, db, user="cks_preview_migrator") as migrator:
        url = migrator.info.dsn

    def apply():
        return apply_migrations(
            url, Path("contracts/migrations"), preview_history_only=True
        )

    with pytest.raises(MigrationError, match="empty migrator-owned"):
        apply()
    with connect(cluster, db, user="postgres") as admin:
        admin.execute("CREATE SCHEMA history AUTHORIZATION cks_preview_migrator")
        admin.execute("CREATE TABLE history.unexpected (id int)")
    with pytest.raises(MigrationError, match="not empty"):
        apply()
    with connect(cluster, db, user="postgres") as admin:
        admin.execute("DROP TABLE history.unexpected")
    result = apply()
    assert (result.applied, result.held) == (["0031"], ["0032"])
    with connect(cluster, db, user=PIPELINE) as pipeline:
        assert counts(pipeline) == (0, 0)


def test_migrations_rerun_in_order_and_preserve_loaded_rows(cluster, db):
    from pathlib import Path

    from cks_picks_cfb.db import production_history

    remote = Remote()
    ledger(remote, batch(1))
    with connect(cluster, db) as conn:
        HistoryProjector(conn).load(remote.reader())
        for name in ("0031_history_schema", "0032_history_outcomes"):
            conn.execute(Path(f"contracts/migrations/{name}.sql").read_text())
        conn.commit()
        assert counts(conn) == (3, 1)
        assert (
            production_history.history_fingerprint(conn)
            == production_history.FINGERPRINTS["0032"]
        )

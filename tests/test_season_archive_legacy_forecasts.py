"""Behavior tests for outcome-blind legacy-forecast preservation (synthetic data only).

SQL-backed tests run on a disposable PostgreSQL cluster (real migrated schema) and are
skipped only when PostgreSQL server binaries are missing. R2 behavior uses the fake R2.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import psycopg
import pytest

from cks_picks_cfb.season.archive import (
    ArchiveIntegrityError,
    ArchiveValidationError,
    DisposablePgCluster,
    PgBinaryNotFoundError,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    find_postgres_binaries,
    validate_reader_writer_pair,
)
from cks_picks_cfb.season.archive import legacy_forecasts as lf
from cks_picks_cfb.season.archive.r2_store import (
    ACTIONS_ARTIFACTS_ARCHIVE_PREFIX,
    GAME_HISTORY_ARCHIVE_PREFIX,
)
from scripts.ops import legacy_forecast_preservation as cli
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

OWNER = "cks_owner"
REMOTE_PREFIX = GAME_HISTORY_ARCHIVE_PREFIX + "/"
OUTCOME_SENTINEL = 987654
EXPECTATIONS = {
    "TW-V2-2025": lf.NamedGroup(3, {"fbs_fbs": 2, "fbs_fcs": 1}),
    "replay-x": lf.NamedGroup(2),
}
CLASSIFICATION = {"2025/101": "fbs_fbs", "2025/102": "fbs_fbs", "2025/103": "fbs_fcs"}
TRICKY = "Tab\there\nnewline back\\slash \u00e9\u2713"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


# ---------------------------------------------------------------------------
# Pure policy tests (no database)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "home_points", "away_points", "spread_result", "profit_units", "margin",
        "covered", "cover", "won", "ats", "homePoints", "grade", "outcome",
    ],
)  # fmt: skip
def test_outcome_shaped_names_are_flagged(name: str) -> None:
    assert lf.is_outcome_shaped(name)


@pytest.mark.parametrize(
    "name",
    [
        "predicted_spread", "edge_total", "line_coverage_complete", "scored_at",
        "home_completed_games", "high_confidence_eligible", "all_predictions_present",
        "state", "spread_lean",
    ],
)  # fmt: skip
def test_forecast_and_metadata_names_are_not_flagged(name: str) -> None:
    assert not lf.is_outcome_shaped(name)


def test_every_allowlisted_column_and_jsonb_key_is_outcome_free() -> None:
    names = [c for cols in lf.ALLOWED_COLUMNS.values() for c in cols]
    names += [p for paths in lf.JSONB_KEY_PATHS.values() for p in paths]
    assert not [n for n in names if lf.is_outcome_shaped(n)]


def _live(table: str, *extra: str) -> list[dict[str, Any]]:
    cols = [*lf.ALLOWED_COLUMNS[table], *extra]
    return [{"table": table, "column": c} for c in cols]


def _all_live(**extra: tuple[str, ...]) -> list[dict[str, Any]]:
    return [
        row
        for t in lf.TABLES
        for row in _live(t, *lf.EXCLUDED_COLUMNS[t], *extra.get(t, ()))
    ]


def test_classification_accepts_the_allowlist_and_known_excluded_games_columns() -> (
    None
):
    report, stops = lf.classify_columns(_all_live())
    assert stops == []
    statuses = {c["column"]: c["status"] for c in report["games"]}
    assert statuses["home_team_spread_line"] == "excluded"
    assert statuses["game_id"] == "allowed"


def test_unknown_live_column_stops_for_owner_review() -> None:
    _, stops = lf.classify_columns(_all_live(predictions=("notes",)))
    assert stops == [
        {"kind": "column_not_on_allowlist_owner_review", "detail": "predictions.notes"}
    ]


def test_outcome_shaped_live_column_stops_even_if_allowlisted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(
        lf.ALLOWED_COLUMNS,
        "predictions",
        (*lf.ALLOWED_COLUMNS["predictions"], "home_points"),
    )
    _, stops = lf.classify_columns(_all_live())
    assert [s["kind"] for s in stops] == ["outcome_shaped_column"]


def test_missing_allowlisted_live_column_stops() -> None:
    live = [r for r in _all_live() if r["column"] != "predicted_total"]
    _, stops = lf.classify_columns(live)
    assert {s["kind"] for s in stops} == {"allowlisted_column_missing_live"}


class _RecordingConn:
    """A connection double that fails the test if any cursor is opened."""

    def cursor(self) -> Any:
        raise AssertionError("SQL must not be sent")


@pytest.mark.parametrize(
    "table",
    [
        "prediction_grades",
        "game_results",
        "game_outcomes",
        "season_release_history",
        "teams",
    ],
)
def test_choke_point_refuses_forbidden_tables_before_any_sql(table: str) -> None:
    reader = lf.LegacyForecastReader(_RecordingConn())  # type: ignore[arg-type]
    for build in (
        lambda: lf.copy_select_sql(table),
        lambda: reader.row_count(table),
        lambda: reader.copy_table(table),
    ):
        with pytest.raises(lf.ForbiddenReadError):
            build()
    with pytest.raises(lf.ForbiddenReadError):
        reader._execute(f"SELECT * FROM {table}")
    assert reader.statements == []


def test_choke_point_refuses_non_allowlisted_columns() -> None:
    with pytest.raises(lf.ForbiddenReadError):
        lf._cols("games", "home_team_spread_line")
    with pytest.raises(lf.ForbiddenReadError):
        lf._cols("predictions", "home_points")


def test_games_query_is_projection_only() -> None:
    query = lf.copy_select_sql("games")
    assert "home_team_spread_line" not in query and "total_line" not in query
    assert "inserted_at" not in query and "updated_at" not in query
    assert "WHERE game_id IN (SELECT game_id FROM predictions)" in query


GOOD_VALIDATION = {"all_predictions_present": True, "line_coverage_complete": False}
GOOD_REFS = [{"dataset": "d", "uri": "lake/x", "sha256": "ab", "version_id": None}]


def test_jsonb_policy_accepts_known_writer_shapes() -> None:
    lf.validate_jsonb_values("validation", GOOD_VALIDATION)
    lf.validate_jsonb_values("validation", {"synthetic_legacy_run": True})
    lf.validate_jsonb_values("input_dataset_refs", GOOD_REFS)
    lf.validate_jsonb_values("input_dataset_refs", [])


@pytest.mark.parametrize(
    ("column", "doc", "match"),
    [
        ("validation", {"surprise": 1}, "not allowed"),
        ("validation", {"all_predictions_present": {"nested": 1}}, "not allowed"),
        (
            "validation",
            {"all_predictions_present": "ghp_" + "A1b2C3d4E5f6"},
            "sensitive",
        ),
        ("input_dataset_refs", [{"uri": "/Users/someone/data.parquet"}], "sensitive"),
        ("input_dataset_refs", [{"uri": "u", "extra": 1}], "not allowed"),
    ],
)
def test_jsonb_policy_stops_on_unknown_paths_and_sensitive_leaves(
    column: str, doc: Any, match: str
) -> None:
    with pytest.raises(lf.LegacyForecastError, match=match) as info:
        lf.validate_jsonb_values(column, doc)
    assert "ghp_" not in str(info.value) and "someone" not in str(info.value)


def test_jsonb_policy_stops_on_outcome_named_key_even_if_path_allowlisted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(lf.JSONB_KEY_PATHS, "validation", frozenset({"home_points"}))
    with pytest.raises(lf.LegacyForecastError, match="outcome-shaped"):
        lf.validate_jsonb_values("validation", {"home_points": 3})


def test_copy_text_parser_handles_escapes_and_nulls() -> None:
    blob = b"a\\tb\\nc\\\\d\t\\N\t\\x41\\101\\\\N\n"
    assert lf.copy_rows(blob, 3) == [[b"a\tb\nc\\d", None, b"AA\\N"]]
    assert lf.copy_rows(b"", 2) == []
    with pytest.raises(lf.LegacyForecastError):
        lf.copy_rows(b"a\tb", 2)  # no trailing newline
    with pytest.raises(lf.LegacyForecastError):
        lf.copy_rows(b"a\n", 2)  # wrong width


def test_run_group_identity_and_run_id_prefix_are_explicit() -> None:
    assert lf.run_group_key("TW-V2-2025", 2025) == ("TW-V2-2025", 2025)
    assert lf.run_group_key(None, 2026) == ("<null>", 2026)
    assert lf.run_id_prefix("legacy-2025-w12") == "legacy-2025"
    assert lf.run_id_prefix("v4-locked-test-replay-20260909b") == (
        "v4-locked-test-replay-20260909b"
    )


def _counts(**unique: int) -> dict[str, Any]:
    return {
        "unique_games": {
            "by_model": [{"model_id": m, "unique_games": n} for m, n in unique.items()]
        }
    }


def test_named_group_mismatch_raises_and_unnamed_groups_are_not_checked() -> None:
    expectations = {"TW-V2-2025": lf.NamedGroup(746, {"fbs_fbs": 714, "fbs_fcs": 32})}
    ok = lf.check_named_groups(
        _counts(**{"TW-V2-2025": 746, "week0-2026-v4-strict-20260818-r2": 5}),
        expectations,
        {"TW-V2-2025": {"fbs_fbs": 714, "fbs_fcs": 32}},
    )
    assert ok[0]["split"] == "ok"
    unchecked = lf.check_named_groups(
        _counts(**{"TW-V2-2025": 746}), expectations, None
    )
    assert unchecked[0]["split"] == "unchecked"
    with pytest.raises(lf.RunGroupMismatchError, match="TW-V2-2025"):
        lf.check_named_groups(_counts(**{"TW-V2-2025": 745}), expectations)
    with pytest.raises(lf.RunGroupMismatchError, match="split mismatch"):
        lf.check_named_groups(
            _counts(**{"TW-V2-2025": 746}),
            expectations,
            {"TW-V2-2025": {"fbs_fbs": 713, "fbs_fcs": 33}},
        )
    with pytest.raises(lf.RunGroupMismatchError):  # absent named group
        lf.check_named_groups(_counts(), expectations)


def test_default_named_group_expectations() -> None:
    assert lf.NAMED_RUN_GROUPS["TW-V2-2025"].unique_games == 746
    assert lf.NAMED_RUN_GROUPS["TW-V2-2025"].split == {"fbs_fbs": 714, "fbs_fcs": 32}
    assert lf.NAMED_RUN_GROUPS["v4-locked-test-replay-20260909b"].unique_games == 762


def test_reconcile_flags_inconsistent_counts() -> None:
    counts = {
        "physical_rows": {"prediction_runs": 2, "predictions": 9, "games": 4},
        "forecast_runs": [
            {"run_id": "a", "rows": 3, "spread_targets": 4, "total_targets": 0}
        ],
        "unique_games": {"total_distinct": 5},
        "run_groups": [{"model_id": "m", "unique_games": 9, "rows": 3}],
    }
    assert len(lf.reconcile_counts(counts)) == 5


# ---------------------------------------------------------------------------
# Disposable PostgreSQL
# ---------------------------------------------------------------------------

try:
    PG_BIN = find_postgres_binaries()
except PgBinaryNotFoundError:
    PG_BIN = None

needs_pg = pytest.mark.skipif(PG_BIN is None, reason="PostgreSQL binaries not found")

GAME_COLS = (
    "game_id, season, week, start_date, home_team, away_team, home_team_spread_line, "
    "total_line, predicted_spread, predicted_total, predicted_spread_std_dev, "
    "predicted_total_std_dev, spread_lean, total_lean, edge_spread, edge_total, "
    "high_confidence, source_config, system_name, model_id"
)
PRED_COLS = (
    "run_id, game_id, home_team_spread_line, total_line, predicted_spread, "
    "predicted_total, predicted_spread_std_dev, predicted_total_std_dev, spread_lean, "
    "total_lean, edge_spread, edge_total, regime"
)
RUN_COLS = (
    "run_id, season, week, state, expected_games, predicted_games, lined_games, "
    "data_as_of, system_name, model_id, artifact_uri, artifact_sha256, "
    "input_dataset_refs, validation, evidence_class"
)
# run id, season, model, games (game_id, spread_std_dev, total_std_dev)
RUNS = [
    ("legacy-2025-w1", 2025, "TW-V2-2025", [(101, 1.5, 2.5), (102, 1.5, 2.5)]),
    ("legacy-2025-w2", 2025, "TW-V2-2025", [(102, 1.6, 2.6), (103, 1.5, 2.5)]),
    ("replay-x-w1", 2026, "replay-x", [(103, None, 2.5), (104, 1.5, 2.5)]),
    ("other-run", 2026, "other-model", [(105, 1.5, 2.5)]),
]


def seed(conn: psycopg.Connection[Any]) -> None:
    with conn.cursor() as cur:
        for gid in range(101, 107):
            cur.execute(
                f"INSERT INTO games ({GAME_COLS}) VALUES (%s, 2025, 1, "
                "'2025-09-01T16:00:00+00', %s, 'Away', -3.5, 55.5, 4.1, 50.25, 1.5, "
                "2.5, 'home', 'under', 0.6, 5.25, false, NULL, %s, 'TW-V2-2025')",
                (gid, TRICKY if gid == 101 else f"Home {gid}", "Sys\\Name"),
            )
        cur.execute(
            "INSERT INTO game_results (game_id, home_points, away_points) "
            "VALUES (101, %s, %s)",
            (OUTCOME_SENTINEL, OUTCOME_SENTINEL),
        )
        for run_id, season, model, games in RUNS:
            cur.execute(
                f"INSERT INTO prediction_runs ({RUN_COLS}) VALUES (%s, %s, 1, 'published', "
                "10, 2, 2, '2025-09-01T00:00:00+00', 'sys', %s, 'season-run:x', %s, %s::jsonb, "
                "%s::jsonb, 'legacy')",
                (
                    run_id, season, model, "0" * 64, json.dumps(GOOD_REFS),
                    json.dumps(GOOD_VALIDATION),
                ),
            )  # fmt: skip
            for gid, spread_sd, total_sd in games:
                cur.execute(
                    f"INSERT INTO predictions ({PRED_COLS}) VALUES (%s, %s, -3.5, 55.5, "
                    "4.1, 50.25, %s, %s, 'home', 'over', 0.6, 5.25, 'established')",
                    (run_id, gid, spread_sd, total_sd),
                )
    conn.commit()


@pytest.fixture(scope="module")
def cluster():
    if PG_BIN is None:
        pytest.skip("PostgreSQL binaries not found")
    with DisposablePgCluster(pg_bin_dir=PG_BIN) as running:
        yield running


@pytest.fixture
def make_db(cluster):
    opened: list[tuple[str, psycopg.Connection[Any]]] = []

    def factory(*, seeded: bool = True) -> psycopg.Connection[Any]:
        name = cluster.create_database("legacy")
        conn = cluster.connect(name, user=OWNER)
        opened.append((name, conn))
        if seeded:
            seed(conn)
            if conn.info.server_version >= 150000:
                # Publish the seeding statistics before discovery reads them.
                conn.execute("SELECT pg_stat_force_next_flush()")
                conn.commit()
        return conn

    yield factory
    for name, conn in opened:
        conn.close()
        cluster.drop_database(name)


def _export(conn: psycopg.Connection[Any], out: Path, **kw: Any) -> dict[str, Any]:
    kw.setdefault("expectations", EXPECTATIONS)
    return lf.export_forecasts(lf.LegacyForecastReader(conn), out, **kw)


@pytest.fixture
def export_dir(make_db, tmp_path: Path) -> Path:
    out = tmp_path / "export"
    _export(make_db(), out)
    return out


@needs_pg
def test_discovery_reports_four_reconciled_counts_without_stops(make_db) -> None:
    reader = lf.LegacyForecastReader(make_db())
    report = lf.discover(
        reader, expectations=EXPECTATIONS, classification=CLASSIFICATION
    )
    assert report["stops"] == []
    counts = report["counts"]
    assert counts["physical_rows"] == {
        "prediction_runs": 4,
        "predictions": 7,
        "games": 5,
    }
    assert report["live_context"]["games_table_total_rows"] == 6
    groups = {(g["model_id"], g["season"]): g for g in counts["run_groups"]}
    tw = groups[("TW-V2-2025", 2025)]  # game 102 sits in two runs of one group
    assert (tw["unique_games"], tw["runs"], tw["rows"]) == (3, 2, 4)
    replay = groups[("replay-x", 2026)]  # run with a null std dev: one spread target
    assert (replay["unique_games"], replay["spread_targets"], replay["total_targets"]) == (
        2, 1, 2,
    )  # fmt: skip
    assert counts["unique_games"]["total_distinct"] == 5  # game 103 sits in two groups
    assert sum(g["unique_games"] for g in counts["run_groups"]) == 3 + 2 + 1
    assert {p["prefix"] for p in counts["run_id_prefixes"]} == {
        "legacy-2025", "replay-x", "other-run",
    }  # fmt: skip
    assert [r["model_id"] for r in report["named_groups"]] == ["TW-V2-2025", "replay-x"]
    assert report["named_groups"][0]["split"] == "ok"
    assert set(report["relation_sizes_bytes"]) == set(lf.TABLES)
    before, after = (report["neon_write_counters"][k] for k in ("before", "after"))
    assert before["tables"] == after["tables"]
    assert set(before["tables"]) == set(lf.TABLES)


@needs_pg
def test_discovery_never_sends_forbidden_sql_or_returns_values(make_db) -> None:
    reader = lf.LegacyForecastReader(make_db())
    report = lf.discover(reader, expectations=EXPECTATIONS)
    text = json.dumps(report, default=str)
    assert str(OUTCOME_SENTINEL) not in text and "Tab" not in text
    joined = "\n".join(reader.statements)
    for forbidden in (*lf.FORBIDDEN_TABLES, "game_outcomes", "home_points"):
        assert forbidden not in joined
    assert "home_team_spread_line" not in "\n".join(
        s for s in reader.statements if "FROM games" in s
    )


@needs_pg
def test_discovery_stops_on_unknown_and_outcome_shaped_live_columns(make_db) -> None:
    conn = make_db()
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE predictions ADD COLUMN home_points integer")
        cur.execute("ALTER TABLE games ADD COLUMN notes text")
    conn.commit()
    reader = lf.LegacyForecastReader(conn)
    report = lf.discover(reader, expectations=EXPECTATIONS)
    assert {s["detail"] for s in report["stops"]} == {
        "predictions.home_points",
        "games.notes",
    }
    assert report["counts"] is None  # nothing was counted or read
    with pytest.raises(lf.LegacyForecastError, match="owner review"):
        _export(conn, Path("/nonexistent/never-written"))


@needs_pg
def test_discovery_reports_unknown_jsonb_key_paths_and_export_refuses(
    make_db, tmp_path: Path
) -> None:
    conn = make_db()
    with conn.cursor() as cur:
        cur.execute(
            'UPDATE prediction_runs SET validation = \'{"surprise": {"deep": 1}}\''
            " WHERE run_id = 'other-run'"
        )
    conn.commit()
    report = lf.discover(lf.LegacyForecastReader(conn), expectations=EXPECTATIONS)
    assert {s["path"] for s in report["jsonb_key_stops"]} == {
        "surprise",
        "surprise.deep",
    }
    out = tmp_path / "out"
    with pytest.raises(lf.LegacyForecastError, match="jsonb_key_path"):
        _export(conn, out)
    assert not out.exists()


@needs_pg
@pytest.mark.parametrize(
    ("column", "value", "match"),
    [
        (
            "validation",
            '{"all_predictions_present": "ghp_A1b2C3d4E5f6"}',
            "ghp_|sensitive",
        ),
        ("input_dataset_refs", '[{"uri": "/Users/someone/x.parquet"}]', "sensitive"),
    ],
)
def test_export_stops_on_sensitive_nested_jsonb_values(
    make_db, tmp_path: Path, column: str, value: str, match: str
) -> None:
    conn = make_db()
    with conn.cursor() as cur:
        cur.execute(f"UPDATE prediction_runs SET {column} = %s::jsonb", (value,))
    conn.commit()
    out = tmp_path / "out"
    with pytest.raises(lf.LegacyForecastError, match="sensitive") as info:
        _export(conn, out)
    assert "someone" not in str(info.value) and "A1b2C3d4" not in str(info.value)
    assert not out.exists()


@needs_pg
@pytest.mark.parametrize(
    ("value", "rule"),
    [
        ("/Users/someone/data.csv", "absolute_local_path"),
        ("password=hunter22", "password_assignment"),
    ],
)
def test_export_scans_row_values_before_writing(
    make_db, tmp_path: Path, value: str, rule: str
) -> None:
    conn = make_db()
    with conn.cursor() as cur:
        cur.execute("UPDATE games SET home_team = %s WHERE game_id = 102", (value,))
    conn.commit()
    out = tmp_path / "out"
    with pytest.raises(lf.LegacyForecastError, match=rule) as info:
        _export(conn, out)
    assert "someone" not in str(info.value) and "hunter22" not in str(info.value)
    assert "table:games" in str(info.value)
    assert not out.exists()


@needs_pg
def test_named_group_mismatch_stops_export_and_discovery_reports_it(
    make_db, tmp_path: Path
) -> None:
    conn = make_db()
    wrong = {"TW-V2-2025": lf.NamedGroup(99), "replay-x": lf.NamedGroup(2)}
    with pytest.raises(lf.LegacyForecastError, match="named_run_group_mismatch"):
        _export(conn, tmp_path / "out", expectations=wrong)
    report = lf.discover(lf.LegacyForecastReader(conn), expectations=wrong)
    assert [s["kind"] for s in report["stops"]] == ["named_run_group_mismatch"]
    assert any(g["model_id"] == "other-model" for g in report["counts"]["run_groups"])
    split_wrong = dict(CLASSIFICATION, **{"2025/103": "fbs_fbs"})
    report = lf.discover(
        lf.LegacyForecastReader(conn),
        expectations=EXPECTATIONS,
        classification=split_wrong,
    )
    assert "split mismatch" in json.dumps(report["stops"])
    assert [s["kind"] for s in report["stops"]] == ["named_run_group_mismatch"]


@needs_pg
def test_snapshot_is_repeatable_read_read_only(make_db) -> None:
    conn = make_db()
    reader = lf.LegacyForecastReader(conn)
    with reader.snapshot() as snap:
        assert "pg_current_snapshot" in snap
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            conn.execute("DELETE FROM predictions")
    conn.rollback()
    assert conn.execute("SELECT COUNT(*) FROM predictions").fetchone() == (7,)


@needs_pg
def test_export_is_deterministic_and_keeps_snapshot_out_of_deterministic_files(
    make_db, tmp_path: Path
) -> None:
    conn = make_db()
    first, second = tmp_path / "a", tmp_path / "b"
    s1 = _export(conn, first)
    s2 = _export(conn, second)
    trees = [_tree(first), _tree(second)]
    receipts = [json.loads(t.pop(lf.RECEIPT_NAME)) for t in trees]
    assert trees[0] == trees[1] and s1["export_id"] == s2["export_id"]
    assert s1["export_id"].startswith("legacy-neon-forecasts-")
    for receipt in receipts:
        snapshot = receipt["snapshot"]["pg_current_snapshot"]
        assert snapshot and receipt["started_at_utc"]
        assert receipt["neon_write_counters_unchanged"] is True
        for data in trees[0].values():
            assert (
                snapshot.encode() not in data
                and receipt["started_at_utc"].encode() not in data
            )
    assert set(trees[0]) == {
        "manifest.json", "manifest.json.sha256",
        *(f"blobs/sha256/{d}" for d in {e["sha256"] for e in s1["tables"].values()} | {s1["metadata"]["sha256"]}),
    }  # fmt: skip


@needs_pg
def test_export_blobs_are_raw_copy_text_in_fixed_order_and_outcome_blind(
    make_db, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    summary = _export(make_db(), out)
    files = _tree(out)
    games = files[f"blobs/sha256/{summary['tables']['games']['sha256']}"]
    assert b"Tab\\there\\nnewline back\\\\slash" in games  # COPY escaping, unmodified
    assert games.count(b"\n") == summary["tables"]["games"]["row_count"] == 5
    ids = [int(line.split(b"\t")[0]) for line in games.splitlines()]
    assert ids == [101, 102, 103, 104, 105]  # game 106 is not referenced by predictions
    runs = files[f"blobs/sha256/{summary['tables']['prediction_runs']['sha256']}"]
    assert [ln.split(b"\t")[0] for ln in runs.splitlines()] == sorted(
        r[0].encode() for r in RUNS
    )
    metadata = json.loads(files[f"blobs/sha256/{summary['metadata']['sha256']}"])
    assert metadata["policy"]["outcome_blind"] is True
    assert metadata["enum_labels"] == {
        "lean_side": ["home", "away"],
        "total_side": ["over", "under"],
    }
    assert metadata["counts"]["physical_rows"]["predictions"] == 7
    blob_text = b"".join(files.values())
    assert str(OUTCOME_SENTINEL).encode() not in blob_text
    assert (
        b"-3.5\t55.5"
        in files[f"blobs/sha256/{summary['tables']['predictions']['sha256']}"]
    )
    assert b"home_team_spread_line" in blob_text  # recorded in DDL/policy only


@needs_pg
def test_export_refuses_a_non_empty_output_directory(make_db, tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "keep.txt").write_text("keep")
    with pytest.raises(lf.LegacyForecastError, match="must not exist or be empty"):
        _export(make_db(), out)
    assert _tree(out) == {"keep.txt": b"keep"}


@needs_pg
def test_restore_reproduces_blob_digests_and_all_four_counts(
    make_db, export_dir: Path
) -> None:
    target = make_db(seeded=False)
    result = lf.verify_export_restore(export_dir, target)
    assert result["counts_equal"] is True
    assert result["physical_rows"] == {
        "prediction_runs": 4,
        "predictions": 7,
        "games": 5,
    }
    manifest = json.loads((export_dir / "manifest.json").read_text())
    assert result["tables"] == {t: manifest["tables"][t]["sha256"] for t in lf.TABLES}
    schemas = target.execute(
        "SELECT 1 FROM pg_namespace WHERE nspname = %s", (lf.RESTORE_SCHEMA,)
    ).fetchall()
    assert schemas == []  # restore is rolled back


def _restore_inputs(
    export_dir: Path,
) -> tuple[dict[str, Any], dict[str, str], dict[str, bytes]]:
    manifest = json.loads((export_dir / "manifest.json").read_text())
    digests = {t: manifest["tables"][t]["sha256"] for t in lf.TABLES}
    blobs = {
        t: (export_dir / "blobs/sha256" / d).read_bytes() for t, d in digests.items()
    }
    meta = json.loads(
        (export_dir / "blobs/sha256" / manifest["metadata"]["sha256"]).read_bytes()
    )
    return meta, digests, blobs


@needs_pg
def test_restore_fails_when_a_row_is_altered(make_db, export_dir: Path) -> None:
    meta, digests, blobs = _restore_inputs(export_dir)
    assert b"\t4.1\t" in blobs["predictions"]
    blobs["predictions"] = blobs["predictions"].replace(b"\t4.1\t", b"\t4.2\t", 1)
    with pytest.raises(lf.LegacyForecastError, match="differs from blobs"):
        lf.restore_and_verify(make_db(seeded=False), meta, digests, blobs)


@needs_pg
def test_restore_fails_when_recorded_counts_differ_from_recomputed(
    make_db, export_dir: Path
) -> None:
    meta, digests, blobs = _restore_inputs(export_dir)
    meta["counts"]["physical_rows"]["predictions"] += 1
    with pytest.raises(lf.LegacyForecastError, match="counts differ"):
        lf.restore_and_verify(make_db(seeded=False), meta, digests, blobs)


@needs_pg
def test_preflight_rejects_tampered_extra_and_missing_files(
    export_dir: Path, tmp_path: Path
) -> None:
    lf.preflight_legacy_forecasts(export_dir)
    cases = {
        "tampered": lambda d: next((d / "blobs/sha256").iterdir()).write_bytes(b"x"),
        "extra": lambda d: (d / "stray.txt").write_bytes(b"x"),
        "missing": lambda d: (d / "manifest.json.sha256").unlink(),
    }
    for name, mutate in cases.items():
        copy = tmp_path / name
        shutil.copytree(export_dir, copy)
        mutate(copy)
        with pytest.raises(lf.LegacyForecastError):
            lf.preflight_legacy_forecasts(copy)


@needs_pg
def test_preflight_scan_blocks_a_self_consistent_export_containing_a_local_path(
    export_dir: Path, tmp_path: Path
) -> None:
    meta, digests, blobs = _restore_inputs(export_dir)
    assert b"season-run:x" in blobs["prediction_runs"]
    blobs["prediction_runs"] = blobs["prediction_runs"].replace(
        b"season-run:x", b"/Users/bob/runs"
    )
    metadata = (export_dir / "blobs/sha256" / json.loads(
        (export_dir / "manifest.json").read_text())["metadata"]["sha256"]).read_bytes()  # fmt: skip
    counts = {t: b.count(b"\n") for t, b in blobs.items()}
    bad = tmp_path / "bad"
    lf.write_export_dir(lf.assemble_export(blobs, counts, metadata), bad)
    with pytest.raises(lf.LegacyForecastError, match="absolute_local_path") as info:
        lf.preflight_legacy_forecasts(bad)
    assert "bob" not in str(info.value)


# ---------------------------------------------------------------------------
# Fake R2
# ---------------------------------------------------------------------------


def _configs(mode: str = "game_history", prefix: str = GAME_HISTORY_ARCHIVE_PREFIX):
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
    def __init__(self, *, locked: bool = True) -> None:
        self.bucket = FakeR2Bucket(locked_prefixes=(REMOTE_PREFIX,) if locked else ())
        self.put_keys: list[str] = []

        def hook(op: str, kwargs: dict[str, Any]) -> Any:
            if op == "PutObject":
                assert kwargs["IfNoneMatch"] == "*"
                self.put_keys.append(kwargs["Key"])

        reader_cfg, writer_cfg = _configs()
        self.writer = R2ArchiveStoreWriter(
            writer_cfg, client=FakeR2Client(self.bucket, hook=hook)
        )
        self.reader = R2ArchiveStoreReader(
            reader_cfg, client=FakeR2Client(self.bucket, read_only=True)
        )


def _preserve(export_dir: Path, remote: Remote) -> Any:
    plan = lf.preflight_legacy_forecasts(export_dir)
    return lf.preserve_legacy_forecasts(plan, remote.writer, remote.reader)


@needs_pg
def test_preserve_writes_sentinel_first_marker_last_and_exact_keys(
    export_dir: Path,
) -> None:
    remote = Remote()
    receipt = _preserve(export_dir, remote)
    plan = lf.preflight_legacy_forecasts(export_dir)
    assert receipt.lock_probe == "locked"
    assert remote.put_keys[0] == REMOTE_PREFIX + plan.key(lf.SENTINEL_NAME)
    assert remote.put_keys[-2] == REMOTE_PREFIX + plan.key(lf.MANIFEST_NAME)
    assert remote.put_keys[-1] == REMOTE_PREFIX + plan.key(lf.MARKER_NAME)
    assert set(remote.bucket.objects) == {
        REMOTE_PREFIX + k for k in plan.planned_keys()
    }
    assert all(
        k.startswith(REMOTE_PREFIX + "sources/legacy-neon-forecasts/")
        for k in remote.bucket.objects
    )
    result = lf.verify_legacy_forecasts_readback(plan, remote.reader)
    assert result["blobs_verified"] == len(plan.files)


@needs_pg
def test_unlocked_prefix_stops_after_only_the_sentinel(export_dir: Path) -> None:
    remote = Remote(locked=False)
    with pytest.raises(ArchiveValidationError, match="not bucket-locked"):
        _preserve(export_dir, remote)
    plan = lf.preflight_legacy_forecasts(export_dir)
    assert set(remote.bucket.objects) == {REMOTE_PREFIX + plan.key(lf.SENTINEL_NAME)}
    assert set(remote.put_keys) == set(remote.bucket.objects)


@needs_pg
def test_rerun_is_idempotent_and_creates_nothing_new(export_dir: Path) -> None:
    remote = Remote()
    first = _preserve(export_dir, remote)
    snapshot = dict(remote.bucket.objects)
    second = _preserve(export_dir, remote)
    assert (
        second.blobs_created == 0
        and second.blobs_verified_existing == first.blobs_created
    )
    assert (
        second.sentinel
        == second.manifest
        == second.commit_marker
        == "verified_existing"
    )
    assert remote.bucket.objects == snapshot


@needs_pg
def test_foreign_and_invalid_keys_are_refused_before_any_write(
    export_dir: Path,
) -> None:
    for key in (
        "sources/legacy-neon-forecasts/notes.txt",
        f"sources/legacy-neon-forecasts/blobs/sha256/{'f' * 64}",  # content != name
    ):
        remote = Remote()
        remote.bucket.objects[REMOTE_PREFIX + key] = b"stray"
        with pytest.raises(ArchiveIntegrityError, match="unexpected"):
            _preserve(export_dir, remote)
        assert remote.put_keys == []
    remote = Remote()  # a digest-valid blob of another export is tolerated
    data = b"other export blob"
    remote.bucket.objects[
        f"{REMOTE_PREFIX}sources/legacy-neon-forecasts/blobs/sha256/{_sha(data)}"
    ] = data
    _preserve(export_dir, remote)


@needs_pg
def test_write_refuses_a_local_file_altered_after_preflight(export_dir: Path) -> None:
    plan = lf.preflight_legacy_forecasts(export_dir)
    blob = export_dir / "blobs/sha256" / plan.files[0].sha256
    blob.write_bytes(blob.read_bytes() + b"x")
    remote = Remote()
    with pytest.raises(ArchiveIntegrityError, match="changed"):
        lf.preserve_legacy_forecasts(plan, remote.writer, remote.reader)
    assert not any(k.endswith(lf.MANIFEST_NAME) for k in remote.bucket.objects)
    with pytest.raises(lf.LegacyForecastError):  # a fresh preflight refuses as well
        lf.preflight_legacy_forecasts(export_dir)


@needs_pg
def test_verify_detects_tampered_blob_manifest_and_missing_marker(
    export_dir: Path,
) -> None:
    remote = Remote()
    _preserve(export_dir, remote)
    plan = lf.preflight_legacy_forecasts(export_dir)
    blob_key = REMOTE_PREFIX + plan.blob_key(plan.files[0].sha256)
    original = remote.bucket.objects[blob_key]
    remote.bucket.objects[blob_key] = b"tampered"
    with pytest.raises(ArchiveIntegrityError, match="differs"):
        lf.verify_legacy_forecasts_readback(plan, remote.reader)
    remote.bucket.objects[blob_key] = original
    manifest_key = REMOTE_PREFIX + plan.key(lf.MANIFEST_NAME)
    remote.bucket.objects[manifest_key] += b" "
    with pytest.raises(ArchiveIntegrityError, match="commit marker"):
        lf.verify_legacy_forecasts_readback(plan, remote.reader)
    remote.bucket.objects[manifest_key] = original = plan.manifest
    remote.bucket.objects[REMOTE_PREFIX + plan.key("stray.json")] = b"x"
    with pytest.raises(ArchiveIntegrityError, match="extra"):
        lf.verify_legacy_forecasts_readback(plan, remote.reader)
    del remote.bucket.objects[REMOTE_PREFIX + plan.key("stray.json")]
    del remote.bucket.objects[REMOTE_PREFIX + plan.key(lf.MARKER_NAME)]
    with pytest.raises(lf.LegacyForecastError, match="incomplete"):
        lf.verify_legacy_forecasts_readback(plan, remote.reader)


def test_game_history_mode_requires_its_exact_prefix_and_is_single_part() -> None:
    reader, _ = _configs()
    assert reader.prefix == GAME_HISTORY_ARCHIVE_PREFIX == "archives/game-history/v1"
    for bad in (ACTIONS_ARTIFACTS_ARCHIVE_PREFIX, GAME_HISTORY_ARCHIVE_PREFIX + "/x"):
        with pytest.raises(ArchiveValidationError):
            _configs("game_history", bad)
    with pytest.raises(ArchiveValidationError):
        _configs("actions_artifacts", GAME_HISTORY_ARCHIVE_PREFIX)
    with pytest.raises(ArchiveValidationError):
        R2ArchiveConfig(
            mode="game_history",
            bucket=CANONICAL_ARCHIVE_BUCKET,
            account_id=TEST_ACCOUNT_ID,
            prefix=GAME_HISTORY_ARCHIVE_PREFIX,
            access_key_id=TEST_READER_AK,
            secret_access_key=TEST_READER_SK,
            allow_multipart_uploads=True,
        )
    env = {
        "CFB_R2_ARCHIVE_READ_BUCKET": CANONICAL_ARCHIVE_BUCKET,
        "CFB_R2_ARCHIVE_READ_ACCOUNT_ID": TEST_ACCOUNT_ID,
        "CFB_R2_ARCHIVE_READ_ACCESS_KEY": TEST_READER_AK,
        "CFB_R2_ARCHIVE_READ_SECRET_KEY": TEST_READER_SK,
    }
    cfg = R2ArchiveConfig.reader_from_env(mode="game_history", env=env)
    assert cfg.prefix == GAME_HISTORY_ARCHIVE_PREFIX


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def test_cli_requires_exactly_one_mode(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        cli.main([])
    with pytest.raises(SystemExit):
        cli.main(["--discover", "--export", str(tmp_path)])


@needs_pg
def test_cli_offline_modes_never_need_or_accept_database_credentials(
    export_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("PREVIEW_DATABASE_URL", raising=False)
    assert cli.main(["--preflight-write", str(export_dir)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (
        out["mode"] == "preflight_write"
        and len(out["planned_keys"]) == out["blob_count"] + 3
    )
    monkeypatch.setenv("DATABASE_URL", "x")
    assert cli.main(["--preflight-write", str(export_dir)]) == 2


def test_cli_neon_modes_refuse_r2_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CFB_R2_ARCHIVE_WRITE_ACCESS_KEY", "x")
    assert cli.main(["--discover"]) == 2
    assert cli.main(["--export", str(tmp_path / "o")]) == 2


@needs_pg
def test_cli_discover_export_write_and_verify_end_to_end(
    make_db,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    conn = make_db()
    for key in list(__import__("os").environ):
        if key.startswith("CFB_R2_") or key.endswith("DATABASE_URL"):
            monkeypatch.delenv(key)
    monkeypatch.setattr(
        cli,
        "_open_neon",
        __import__("contextlib").contextmanager(
            lambda: (yield lf.LegacyForecastReader(conn))
        ),
    )
    monkeypatch.setattr(
        cli, "discover", lambda r, **kw: lf.discover(r, expectations=EXPECTATIONS, **kw)
    )
    monkeypatch.setattr(
        cli,
        "export_forecasts",
        lambda r, o, **kw: lf.export_forecasts(r, o, expectations=EXPECTATIONS, **kw),
    )
    classification = tmp_path / "class.json"
    classification.write_text(json.dumps(CLASSIFICATION))
    report_path = tmp_path / "report.json"
    assert (
        cli.main(
            [
                "--discover",
                "--classification",
                str(classification),
                "--report-out",
                str(report_path),
            ]
        )
        == 0
    )
    assert json.loads(report_path.read_text())["stops"] == []
    capsys.readouterr()
    out_dir = tmp_path / "export"
    assert cli.main(["--export", str(out_dir)]) == 0
    exported = json.loads(capsys.readouterr().out)
    assert (
        "pg_current_snapshot" not in json.dumps(exported)
        and exported["mode"] == "export"
    )

    remote = Remote()
    reader_cfg, writer_cfg = _configs()

    class Cfg:
        reader_from_env = staticmethod(lambda mode: reader_cfg)
        writer_from_env = staticmethod(lambda mode: writer_cfg)

    monkeypatch.setattr(cli, "R2ArchiveConfig", Cfg)
    monkeypatch.setattr(cli, "R2ArchiveStoreWriter", lambda cfg: remote.writer)
    monkeypatch.setattr(cli, "R2ArchiveStoreReader", lambda cfg: remote.reader)
    assert cli.main(["--write", str(out_dir)]) == 0
    written = json.loads(capsys.readouterr().out)
    assert written["preserve"]["lock_probe"] == "locked"
    assert written["readback"]["blobs_verified"] == written["blob_count"]
    assert cli.main(["--verify", str(out_dir)]) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "verify"
    assert TEST_WRITER_SK not in json.dumps(written)


# ---------------------------------------------------------------------------
# R2 restore, bucket snapshots, snapshot diff, stdlib verifier (no PostgreSQL needed)
# ---------------------------------------------------------------------------

from scripts.ops import verify_legacy_forecast_archive as vf  # noqa: E402


def _copy_line(table: str, **values: Any) -> bytes:
    fields = [values.get(c) for c in lf.ALLOWED_COLUMNS[table]]
    return b"\t".join(b"\\N" if v is None else str(v).encode() for v in fields) + b"\n"


def _synthetic_export(root: Path, tweak: Any = None) -> Path:
    """m1/2025 has point forecasts and std devs; m2/2026 has point forecasts only."""
    runs = [("ra-w1", 2025, "m1"), ("rb-w1", 2026, "m2")]
    preds = [
        ("ra-w1", 1, True),
        ("ra-w1", 2, True),
        ("rb-w1", 2, False),
        ("rb-w1", 3, False),
    ]
    blobs = {
        "prediction_runs": b"".join(
            _copy_line(
                "prediction_runs", run_id=r, season=s, model_id=m, system_name="sys",
                evidence_class="legacy", state="published",
            )
            for r, s, m in runs
        ),
        "games": b"".join(_copy_line("games", game_id=g, season=2025) for g in (1, 2, 3)),
        "predictions": b"".join(
            _copy_line(
                "predictions", run_id=r, game_id=g, predicted_spread=1.5,
                predicted_total=50.5, predicted_spread_std_dev=1.1 if sd else None,
                predicted_total_std_dev=2.2 if sd else None,
            )
            for r, g, sd in preds
        ),
    }  # fmt: skip
    group = {"unique_games": 2, "runs": 1, "rows": 2}
    counts: dict[str, Any] = {
        "physical_rows": {"prediction_runs": 2, "games": 3, "predictions": 4},
        "forecast_runs": [
            {
                "run_id": r, "season": s, "model_id": m, "system_name": "sys",
                "evidence_class": "legacy", "state": "published", "rows": 2,
                "spread_targets": t, "total_targets": t,
            }
            for (r, s, m), t in zip(runs, (2, 0))
        ],
        "run_groups": [
            {"model_id": m, "season": s, **group, "spread_targets": t, "total_targets": t}
            for (_, s, m), t in zip(runs, (2, 0))
        ],
        "unique_games": {
            "total_distinct": 3,
            "by_model": [{"model_id": m, "unique_games": 2} for m in ("m1", "m2")],
            "by_season": [{"season": s, "unique_games": 2} for s in (2025, 2026)],
        },
    }  # fmt: skip
    if tweak:
        tweak(counts)
    metadata = json.dumps(
        {
            "schema": lf.METADATA_SCHEMA,
            "counts": counts,
            "tables": {t: {"columns": list(lf.ALLOWED_COLUMNS[t])} for t in lf.TABLES},
        },
        sort_keys=True,
    ).encode()
    files = lf.assemble_export(blobs, counts["physical_rows"], metadata)
    out = root / "synthetic"
    lf.write_export_dir(files, out)
    return out


@pytest.fixture
def synthetic(tmp_path: Path) -> Path:
    return _synthetic_export(tmp_path)


def _restore(remote: Remote, export_dir: Path, out: Path) -> dict[str, Any]:
    plan = lf.preflight_legacy_forecasts(export_dir)
    return lf.restore_legacy_forecasts_from_r2(plan.export_id, remote.reader, out)


def test_restore_from_r2_is_byte_identical_and_passes_preflight(
    synthetic: Path, tmp_path: Path
) -> None:
    remote = Remote()
    _preserve(synthetic, remote)
    (synthetic / lf.RECEIPT_NAME).write_text("local only")
    out = tmp_path / "restored"
    result = _restore(remote, synthetic, out)
    (synthetic / lf.RECEIPT_NAME).unlink()
    assert _tree(out) == _tree(synthetic)
    assert lf.preflight_legacy_forecasts(out).export_id == result["export_id"]
    assert vf.main([str(out)]) == 0


def test_restore_refuses_non_empty_directory_and_malformed_id(
    synthetic: Path, tmp_path: Path
) -> None:
    remote = Remote()
    _preserve(synthetic, remote)
    out = tmp_path / "busy"
    out.mkdir()
    (out / "keep").write_text("x")
    with pytest.raises(lf.LegacyForecastError, match="must not exist or be empty"):
        _restore(remote, synthetic, out)
    assert _tree(out) == {"keep": b"x"}
    with pytest.raises(lf.LegacyForecastError, match="malformed"):
        lf.restore_legacy_forecasts_from_r2("../x", remote.reader, tmp_path / "o")


def test_restore_detects_tampered_blob_and_writes_nothing(
    synthetic: Path, tmp_path: Path
) -> None:
    remote = Remote()
    _preserve(synthetic, remote)
    plan = lf.preflight_legacy_forecasts(synthetic)
    remote.bucket.objects[REMOTE_PREFIX + plan.blob_key(plan.files[0].sha256)] = b"x"
    out = tmp_path / "restored"
    with pytest.raises(ArchiveIntegrityError, match="differs"):
        _restore(remote, synthetic, out)
    assert not out.exists() or not any(out.iterdir())


def test_restore_detects_missing_marker_and_manifest_mismatch(
    synthetic: Path, tmp_path: Path
) -> None:
    remote = Remote()
    _preserve(synthetic, remote)
    plan = lf.preflight_legacy_forecasts(synthetic)
    manifest_key = REMOTE_PREFIX + plan.key(lf.MANIFEST_NAME)
    remote.bucket.objects[manifest_key] += b" "
    with pytest.raises(ArchiveIntegrityError, match="commit marker"):
        _restore(remote, synthetic, tmp_path / "a")
    remote.bucket.objects[manifest_key] = plan.manifest
    del remote.bucket.objects[REMOTE_PREFIX + plan.key(lf.MARKER_NAME)]
    with pytest.raises(lf.LegacyForecastError, match="incomplete"):
        _restore(remote, synthetic, tmp_path / "b")


def test_bucket_snapshot_is_bucket_wide_sorted_and_counts_prefixes(
    synthetic: Path,
) -> None:
    remote = Remote()
    remote.bucket.objects["archives/season-releases/v1/z"] = b"zz"
    remote.bucket.objects["archives/other/a"] = b"a"
    _preserve(synthetic, remote)
    snap = lf.snapshot_archive_bucket(remote.reader, "S1")
    keys = [o["key"] for o in snap["objects"]]
    assert keys == sorted(remote.bucket.objects) and snap["object_count"] == len(keys)
    assert snap["under_game_history"] == len(keys) - 2
    assert snap["prefix_counts"]["season_releases"] == 1
    assert snap["label"] == "S1" and snap["schema"] == lf.SNAPSHOT_SCHEMA
    assert snap["multipart_uploads_bucket_wide"] is None  # fake client cannot list them


def test_multipart_count_paginates_and_unknown_is_null_not_zero() -> None:
    class Client:
        def __init__(self, fail: bool = False) -> None:
            self.fail = fail

        def list_multipart_uploads(self, **kw: Any) -> dict[str, Any]:
            if self.fail:
                raise RuntimeError("denied")
            if "KeyMarker" not in kw:
                return {"Uploads": [{}, {}], "IsTruncated": True,
                        "NextKeyMarker": "k", "NextUploadIdMarker": "u"}  # fmt: skip
            return {"Uploads": [{}], "IsTruncated": False}

    assert lf._count_incomplete_multipart_uploads(Client(), "b") == 3
    assert lf._count_incomplete_multipart_uploads(Client(fail=True), "b") is None
    assert lf._count_incomplete_multipart_uploads(object(), "b") is None


def test_snapshot_diff_separates_added_from_removed_and_changed(
    synthetic: Path,
) -> None:
    remote = Remote()
    before = lf.snapshot_archive_bucket(remote.reader, "S0")
    _preserve(synthetic, remote)
    after = lf.snapshot_archive_bucket(remote.reader, "S1")
    added = lf.diff_bucket_snapshots(before, after)
    assert added["clean"] and len(added["added"]) == after["object_count"]
    assert added["removed"] == [] and added["changed"] == []
    victim = after["objects"][0]["key"]
    altered = {
        **after,
        "objects": [{**after["objects"][0], "size": 1}, *after["objects"][1:]],
    }
    changed = lf.diff_bucket_snapshots(after, altered)
    assert changed["changed"] == [victim] and not changed["clean"]
    shrunk = {**after, "objects": after["objects"][1:]}
    removed = lf.diff_bucket_snapshots(after, shrunk)
    assert removed["removed"] == [victim] and not removed["clean"]
    assert lf.diff_bucket_snapshots(after, after)["unchanged_count"] == len(
        after["objects"]
    )


def _patch_r2(monkeypatch: pytest.MonkeyPatch, remote: Remote) -> None:
    for key in list(__import__("os").environ):
        if key.startswith("CFB_R2_") or key.endswith("DATABASE_URL"):
            monkeypatch.delenv(key)
    reader_cfg, writer_cfg = _configs()

    class Cfg:
        reader_from_env = staticmethod(lambda mode: reader_cfg)
        writer_from_env = staticmethod(lambda mode: writer_cfg)

    monkeypatch.setattr(cli, "R2ArchiveConfig", Cfg)
    monkeypatch.setattr(cli, "R2ArchiveStoreReader", lambda cfg: remote.reader)


def test_cli_restore_snapshot_and_diff_end_to_end(
    synthetic: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    remote = Remote()
    _patch_r2(monkeypatch, remote)
    s0, s1, diff = (tmp_path / n for n in ("s0.json", "s1.json", "diff.json"))
    assert cli.main(["--bucket-snapshot", str(s0), "--snapshot-label", "S0"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["mode"] == "bucket_snapshot" and "objects" not in printed
    _preserve(synthetic, remote)
    assert cli.main(["--bucket-snapshot", str(s1), "--snapshot-label", "S1"]) == 0
    capsys.readouterr()
    assert cli.main(["--snapshot-diff", str(s0), str(s1), str(diff)]) == 0
    assert len(json.loads(capsys.readouterr().out)["added"]) == len(
        remote.bucket.objects
    )
    assert cli.main(["--snapshot-diff", str(s1), str(s0), str(diff)]) == 1  # removals
    capsys.readouterr()
    export_id = lf.preflight_legacy_forecasts(synthetic).export_id
    out = tmp_path / "restored"
    assert cli.main(["--restore", export_id, str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["mode"] == "restore"
    assert _tree(out) == _tree(synthetic)
    assert TEST_READER_SK not in json.dumps(_tree(out), default=str)


def test_cli_new_r2_modes_refuse_database_urls_and_need_a_label(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = Remote()
    _patch_r2(monkeypatch, remote)
    assert cli.main(["--bucket-snapshot", str(tmp_path / "s.json")]) == 2
    monkeypatch.setenv("DATABASE_URL", "x")
    assert (
        cli.main(
            ["--restore", "legacy-neon-forecasts-" + "0" * 16, str(tmp_path / "o")]
        )
        == 2
    )
    assert (
        cli.main(
            ["--bucket-snapshot", str(tmp_path / "s.json"), "--snapshot-label", "S"]
        )
        == 2
    )


def test_cli_new_modes_are_mutually_exclusive_with_the_others(tmp_path: Path) -> None:
    for argv in (
        ["--restore", "id", str(tmp_path), "--verify", str(tmp_path)],
        ["--bucket-snapshot", "a.json", "--discover"],
        ["--snapshot-diff", "a", "b", "c", "--restore", "id", "d"],
    ):
        with pytest.raises(SystemExit):
            cli.main(argv)
    with pytest.raises(SystemExit):  # --restore needs both arguments
        cli.main(["--restore", "only-one"])


def _report(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    return json.loads(capsys.readouterr().out)


def test_stdlib_verifier_passes_and_separates_point_forecasts_from_std_devs(
    synthetic: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    out = tmp_path / "report.json"
    assert vf.main([str(synthetic), "--report-out", str(out)]) == 0
    report = _report(capsys)
    assert report == json.loads(out.read_text()) and report["ok"] is True
    assert report["physical_rows"] == {
        "prediction_runs": 2,
        "games": 3,
        "predictions": 4,
    }
    presence = {p["model_id"]: p for p in report["presence_by_run_group"]}
    assert presence["m1"]["uncertainty_presence"] == {
        "predicted_spread_std_dev": 2, "predicted_total_std_dev": 2,
    }  # fmt: skip
    assert presence["m2"]["point_forecast_presence"] == {
        "predicted_spread": 2, "predicted_total": 2,
    }  # fmt: skip
    assert presence["m2"]["uncertainty_presence"] == {
        "predicted_spread_std_dev": 0, "predicted_total_std_dev": 0,
    }  # fmt: skip
    assert "Home" not in json.dumps(report)  # counts and digests only


def test_stdlib_verifier_fails_on_a_tampered_blob(
    synthetic: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    digest = json.loads((synthetic / "manifest.json").read_text())["tables"][
        "predictions"
    ]["sha256"]
    blob = synthetic / "blobs/sha256" / digest
    blob.write_bytes(blob.read_bytes().replace(b"1.5", b"1.6", 1))
    assert vf.main([str(synthetic)]) == 1
    assert any("digest differs" in p for p in _report(capsys)["problems"])


def test_stdlib_verifier_fails_on_a_wrong_recorded_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def bump(counts: dict[str, Any]) -> None:
        counts["forecast_runs"][1]["spread_targets"] = 2  # really 0

    export = _synthetic_export(tmp_path, bump)
    lf.preflight_legacy_forecasts(export)  # structurally valid: only the count lies
    assert vf.main([str(export)]) == 1
    assert any("forecast runs" in p for p in _report(capsys)["problems"])


def test_stdlib_verifier_fails_on_a_bad_marker_and_unreadable_dir(
    synthetic: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (synthetic / "manifest.json.sha256").write_bytes(b"0" * 64 + b"  manifest.json\n")
    assert vf.main([str(synthetic)]) == 1
    assert "commit marker" in " ".join(_report(capsys)["problems"])
    assert vf.main([str(tmp_path / "missing")]) == 2


def test_stdlib_verifier_decodes_copy_escapes() -> None:
    assert vf.unescape(rb"a\tb\\c\101\x41\n") == "a\tb\\cAA\n"
    assert vf.parse_copy(b"x\t\\N\n", ["a", "b"]) == [{"a": "x", "b": None}]


def test_verifier_imports_only_the_standard_library() -> None:
    import ast
    import sys

    tree = ast.parse(Path(vf.__file__).read_text())
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            roots.add((node.module or "").split(".")[0])
    assert roots and roots <= set(sys.stdlib_module_names)

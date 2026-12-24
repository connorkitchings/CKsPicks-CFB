"""The authorized outcome read never returns, downloads or parses anything else."""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from cks_picks_cfb.season.archive.coverage_lake import DenySet, load_deny_set
from cks_picks_cfb.season.archive.pg_disposable import (
    DisposablePgCluster,
    PgBinaryNotFoundError,
    find_postgres_binaries,
)
from cks_picks_cfb.season.history.errors import HistoryForbiddenReadError
from cks_picks_cfb.season.history.events import build_schedule_game
from cks_picks_cfb.season.history.outcomes import lake, pins
from cks_picks_cfb.season.history.outcomes.neon import read_neon_outcomes
from cks_picks_cfb.season.history.outcomes.policy import (
    G4A_REFERENCE,
    OutcomeReadPolicy,
)
from cks_picks_cfb.season.history.outcomes.population import (
    CONFIG_PATH,
    Game,
    Population,
    load_population,
    verify_against_ledger,
)

try:
    PG_BIN = find_postgres_binaries()
except PgBinaryNotFoundError:
    PG_BIN = None

needs_pg = pytest.mark.skipif(PG_BIN is None, reason="PostgreSQL binaries not found")

# 701 is a held 2026 game; 801 an excluded CFP game that carries week 1.
POPULATION = Population(
    games=(
        Game(2025, 1, 1, "regular", "fbs_fbs", True),
        Game(2025, 2, 2, "regular", "fbs_fcs", False),
        Game(2026, 101, 1, "regular", "fbs_fbs", True),
    ),
    held=frozenset({(2026, 701)}),
    cfp_excluded=frozenset({(2026, 801)}),
    held_weeks={(2026, 701): 7},
)


def _policy(population: Population = POPULATION) -> OutcomeReadPolicy:
    return OutcomeReadPolicy(G4A_REFERENCE, load_deny_set(), population)


# ------------------------------------------------------------------ population


def test_pinned_population_loads_and_refuses_unlisted_games():
    population = load_population()
    assert (len(population.ids(2025)), len(population.ids(2026))) == (934, 329)
    assert (len(population.held), len(population.cfp_excluded)) == (446, 8)
    for season, game_id in [*population.held, *population.cfp_excluded]:
        assert population.get(season, game_id) is None
    with pytest.raises(HistoryForbiddenReadError, match="game_not_authorized"):
        population.require(*next(iter(population.held)))


@pytest.mark.parametrize("keep_digest", [True, False])
def test_allowlist_holding_a_held_id_is_refused(tmp_path, keep_digest):
    doc = json.loads(CONFIG_PATH.read_bytes())
    target = next(g for g in doc["games"] if g["season"] == 2026)
    target["game_id"] = doc["held"][0]["game_id"]
    path = tmp_path / "tampered.json"
    path.write_text(json.dumps(doc))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    kwargs = {} if keep_digest else {"pinned_sha256": digest}
    reason = "digest_mismatch" if keep_digest else "not_disjoint"
    with pytest.raises(HistoryForbiddenReadError, match=reason):
        load_population(path, **kwargs)


def _schedule(season, game_id, population="fbs_fbs", season_type="regular", week=1):
    return build_schedule_game(
        season=str(season),
        game_id=str(game_id),
        fields={
            "population": population,
            "season_type": season_type,
            "week": str(week),
        },
    ).to_dict()


def test_ledger_identities_must_match_the_pinned_lists():
    events = [
        _schedule(2025, 1),
        _schedule(2026, 101),
        _schedule(2026, 701, week=7),
        _schedule(2026, 801, "cfp_2026", "postseason"),
    ]
    summary = verify_against_ledger(POPULATION, events)
    assert summary["schedule_2026_regular"]["games"] == 2
    with pytest.raises(HistoryForbiddenReadError, match="schedule_2025"):
        verify_against_ledger(POPULATION, [*events, _schedule(2025, 2)])
    with pytest.raises(HistoryForbiddenReadError, match="2026_cfp"):
        verify_against_ledger(POPULATION, events[:-1])
    # A week that differs from the pin, on either side of the authorized/held split.
    for index, wrong in ((1, _schedule(2026, 101, week=2)), (2, _schedule(2026, 701))):
        moved = [*events[:index], wrong, *events[index + 1 :]]
        with pytest.raises(HistoryForbiddenReadError, match="2026_weeks"):
            verify_against_ledger(POPULATION, moved)


# ------------------------------------------------------------------ policy


@pytest.mark.parametrize(
    "reference, held",
    [
        ("G4a:other", DenySet()),
        (None, DenySet()),
        (G4A_REFERENCE, DenySet.unavailable("lake_deny_set_unavailable")),
    ],
)
def test_policy_requires_authorization_and_deny_set(reference, held):
    with pytest.raises(HistoryForbiddenReadError):
        OutcomeReadPolicy(reference, held, POPULATION)


@pytest.mark.parametrize(
    "table, columns",
    [
        ("system_stats", ["season"]),
        ("season_release_history", ["release_id"]),
        ("season_release_system_stats", ["release_id"]),
        ("game_results", ["game_id", "spread_result"]),
        ("season_release_game_results", ["total_result"]),
        ("game_results", []),
        ("game_results", ["*"]),
    ],
)
def test_unapproved_tables_and_columns_are_refused(table, columns):
    with pytest.raises(HistoryForbiddenReadError):
        _policy().assert_table_columns(table, columns)


@pytest.mark.parametrize(
    "key",
    [
        "lake/silver/dataset=game_outcomes/version=later/data.parquet",
        "s3://bucket/bundles/bundle-2026-abc/game_results.parquet",
        "exports/game_results.csv",
        pins.LAKE_2025["key"].replace("data.parquet", "data.csv"),
    ],
)
def test_only_the_pinned_key_is_allowed(key):
    with pytest.raises(HistoryForbiddenReadError):
        _policy().assert_key_allowed(key)
    _policy().assert_key_allowed(f"s3://bucket/{pins.LAKE_2025['key']}")


# ------------------------------------------------------------------ lake


class FakeReader:
    def __init__(self, data: bytes):
        self.data = data
        self.calls: list[tuple[str, str]] = []

    def head(self, uri):
        self.calls.append(("head", uri))
        return SimpleNamespace(last_modified="2026-09-01T00:00:00+00:00")

    def read_bytes(self, uri):
        self.calls.append(("get", uri))
        return self.data


def _parquet() -> bytes:
    sink = pa.BufferOutputStream()
    pq.write_table(
        pa.table(
            {
                "season": [2025, 2025, 2025, 2026],
                "game_id": [2, 1, 999, 1],
                "completed": [False, True, True, True],
                "home_points": [None, 21.0, 50.0, 60.0],
                "away_points": [None, 7.0, 3.0, 4.0],
            }
        ),
        sink,
    )
    return sink.getvalue().to_pybytes()


def _catalog_row(version_id, **overrides):
    return {
        "dataset": "game_outcomes",
        "version_id": version_id,
        "uri": pins.LAKE_2025["key"],
        "content_sha": pins.LAKE_2025["content_sha"],
        "state": "validated",
        "as_of": "2026-09-01T00:00:00.000000Z",
    } | overrides


def test_lake_returns_only_authorized_rows_and_skips_other_versions(monkeypatch):
    data = _parquet()
    monkeypatch.setitem(pins.LAKE_2025, "content_sha", hashlib.sha256(data).hexdigest())
    reader = FakeReader(data)
    rows = [_catalog_row(pins.LAKE_2025["version_id"]), _catalog_row("later")]
    result = lake.read_lake_outcomes(reader, "bucket", _policy(), rows)
    assert (result["status"], result["catalog_row"]) == ("READ", "present")
    assert [
        (r["game_id"], r["completed"], r["home_points"]) for r in result["rows"]
    ] == [("1", "true", "21"), ("2", "false", None)]
    assert [v["version_id"] for v in result["skipped_versions"]] == ["later"]
    assert {uri for _, uri in reader.calls} == {f"s3://bucket/{pins.LAKE_2025['key']}"}


def test_lake_reads_the_pin_without_a_catalog_row(monkeypatch):
    data = _parquet()
    monkeypatch.setitem(pins.LAKE_2025, "content_sha", hashlib.sha256(data).hexdigest())
    result = lake.read_lake_outcomes(
        FakeReader(data), "bucket", _policy(), [_catalog_row("later")]
    )
    assert (result["status"], result["catalog_row"]) == ("READ", "absent")
    assert [(r["game_id"], r["as_of"]) for r in result["rows"]] == [
        ("1", None),
        ("2", None),
    ]


@pytest.mark.parametrize(
    "rows, provenance",
    [
        ([_catalog_row(pins.LAKE_2025["version_id"], state="staged")], None),
        ([_catalog_row(pins.LAKE_2025["version_id"], content_sha="0" * 64)], None),
        ([_catalog_row(pins.LAKE_2025["version_id"])], {}),
        (
            [_catalog_row(pins.LAKE_2025["version_id"])],
            {"pushed_at": "2026-10-13T23:00:00Z"},
        ),
        (
            [_catalog_row(pins.LAKE_2025["version_id"])],
            {"commit_date": "2026-09-01T00:00:00Z"},
        ),
    ],
)
def test_lake_never_touches_the_store_without_pin_and_provenance(rows, provenance):
    reader = FakeReader(_parquet())
    provenance = pins.PROVENANCE if provenance is None else provenance
    result = lake.read_lake_outcomes(reader, "bucket", _policy(), rows, provenance)
    assert (result["status"], result["rows"], reader.calls) == ("NOT_VERIFIED", [], [])


def test_lake_digest_mismatch_is_never_parsed(monkeypatch):
    monkeypatch.setattr(
        lake.pq, "read_table", lambda *a, **k: pytest.fail("parsed unverified bytes")
    )
    rows = [_catalog_row(pins.LAKE_2025["version_id"])]
    result = lake.read_lake_outcomes(FakeReader(b"other"), "bucket", _policy(), rows)
    assert (result["status"], result["reason"]) == ("NOT_VERIFIED", "digest_mismatch")


def test_lake_refuses_a_held_key_before_any_request():
    held = DenySet([pins.LAKE_2025["key"]])
    policy = OutcomeReadPolicy(G4A_REFERENCE, held, POPULATION)
    reader = FakeReader(_parquet())
    rows = [_catalog_row(pins.LAKE_2025["version_id"])]
    with pytest.raises(HistoryForbiddenReadError, match="held_key"):
        lake.read_lake_outcomes(reader, "bucket", policy, rows)
    assert reader.calls == []


def test_lake_nan_points_become_missing():
    assert lake._text(float("nan")) is None


# ------------------------------------------------------------------ neon


class RecordingCursor:
    def __init__(self, row=None):
        self.row, self.queries = row, []

    def execute(self, query, params):
        self.queries.append(query)

    def fetchall(self):
        query = self.queries[-1]
        if self.row and "FROM season_release_game_results t" in query:
            return [self.row]
        return []


def test_every_outcome_query_filters_season_and_game_in_sql():
    cursor = RecordingCursor()
    read_neon_outcomes(cursor, _policy())
    outcome = [
        q
        for q in cursor.queries
        if any(
            f"FROM {t} " in q
            for t in (
                "season_release_game_results",
                "season_release_prediction_grades",
                "game_results",
                "prediction_grades",
            )
        )
    ]
    assert len(outcome) == 8  # four tables, two seasons
    for query in outcome:
        assert "g.season=%s" in query
        assert "g.game_id=ANY(%s)" in query and "t.game_id=ANY(%s)" in query


def test_neon_rejects_a_held_row_the_database_should_not_return():
    row = ["r", "701", "1", "2", "completed", "v", "t", "2026", "7"]
    with pytest.raises(HistoryForbiddenReadError, match="game_not_authorized"):
        read_neon_outcomes(RecordingCursor(row), _policy())


_TABLES = """
season_releases (release_id text, environment text, season int, active_week int,
  status text, created_at timestamptz, activated_at timestamptz)
season_release_games (release_id text, game_id bigint, season int, week int)
season_release_game_results (release_id text, game_id bigint, home_points int,
  away_points int, completion_state text, source_dataset_version_id text,
  scored_at timestamptz, spread_result text)
season_release_prediction_grades (release_id text, run_id text, game_id bigint,
  target text, market_snapshot_id text, market_quote_id text, side text,
  result text, profit_units numeric(10,4), grading_version text,
  graded_at timestamptz)
games (game_id bigint, season int, week int)
game_results (game_id bigint, home_points int, away_points int,
  scored_at timestamptz)
prediction_runs (run_id text, season int, week int)
prediction_grades (run_id text, game_id bigint, target text,
  market_snapshot_id text, market_quote_id text, side text, result text,
  profit_units numeric(10,4), grading_version text, graded_at timestamptz)
ops.activation_history (activation_id bigint, environment text, season int,
  week int, run_id text, action text, activated_at timestamptz)
catalog.dataset_versions (dataset text, version_id text, uri text,
  content_sha text, state text, as_of timestamptz)
"""

_SEED = """
INSERT INTO season_releases (release_id, season) VALUES
  ('r25', 2025), ('r26', 2026), ('wrong', 2026), ('r24', 2024);
-- Cumulative releases also list held (701) and CFP (801, week 1) games; r26 lists
-- the 2025 game id 1; release 'wrong' claims 2026 but its game rows say 2025.
INSERT INTO season_release_games VALUES
  ('r25',1,2025,1), ('r26',101,2026,1), ('r26',701,2026,7), ('r26',801,2026,1),
  ('r26',1,2026,1), ('wrong',2,2025,2);
INSERT INTO season_release_game_results (release_id, game_id, home_points, scored_at)
  SELECT release_id, game_id, 10, '2026-09-01 12:00:00+02'
  FROM season_release_games;
INSERT INTO season_release_prediction_grades
  (release_id, run_id, game_id, profit_units)
  SELECT release_id, 'run', game_id, 0.9091 FROM season_release_games;
INSERT INTO games VALUES (1,2025,1), (2,2025,2), (101,2026,1), (701,2026,7),
  (801,2026,1);
INSERT INTO game_results (game_id, home_points) SELECT game_id, 10 FROM games;
INSERT INTO prediction_runs VALUES ('p25',2025,1), ('p26',2026,1);
INSERT INTO prediction_grades (run_id, game_id) VALUES
  ('p25',1), ('p26',101), ('p26',701), ('p26',801), ('p26',2);
INSERT INTO catalog.dataset_versions (dataset, version_id) VALUES
  ('game_outcomes','v1'), ('other','v2');
"""


@pytest.fixture
def cursor():
    with DisposablePgCluster(pg_bin_dir=PG_BIN) as cluster:
        name = cluster.create_database("outcomes")
        with cluster.connect(name, user="cks_owner") as conn:
            cur = conn.cursor()
            statements = _TABLES.replace("\n  ", " ").strip().splitlines()
            for statement in statements:
                cur.execute(
                    f"DROP TABLE IF EXISTS {statement.split()[0]} CASCADE; "
                    f"CREATE TABLE {statement}"
                )
            cur.execute(_SEED)
            yield cur


@needs_pg
def test_neon_returns_only_authorized_associated_games(cursor):
    result = read_neon_outcomes(cursor, _policy())

    def keys(table):
        return [(r["season"], r["game_id"]) for r in result[table]]

    for table in ("season_release_game_results", "season_release_prediction_grades"):
        assert sorted(keys(table)) == [("2025", "1"), ("2026", "101")]
    assert sorted(keys("game_results")) == [
        ("2025", "1"),
        ("2025", "2"),
        ("2026", "101"),
    ]
    assert sorted(keys("prediction_grades")) == [("2025", "1"), ("2026", "101")]
    assert "diagnostics" not in result
    release_row = result["season_release_game_results"][0]
    assert release_row["scored_at"] == "2026-09-01T10:00:00.000000Z"
    assert "spread_result" not in release_row
    assert [r["version_id"] for r in result["catalog.dataset_versions"]] == ["v1"]
    assert [r["season"] for r in result["season_releases"]] != []
    assert "2024" not in {r["season"] for r in result["season_releases"]}

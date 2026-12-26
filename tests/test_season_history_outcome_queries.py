"""The 0032 outcome query layer on disposable PostgreSQL, synthetic ledgers only.

``Writer-valid`` tests load ledgers the Stage 1 writer accepted. ``Defensive`` tests
insert states the writer cannot produce and require that they read as conflicted.
"""

from __future__ import annotations

import json

import psycopg
import pytest

from cks_picks_cfb.season.archive import (
    DisposablePgCluster,
    PgBinaryNotFoundError,
    find_postgres_binaries,
)
from cks_picks_cfb.season.history.errors import HistoryValidationError
from cks_picks_cfb.season.history.events import (
    build_correction,
    build_grade_recorded,
    build_result_recorded,
    sha256_hex,
)
from cks_picks_cfb.season.history.finalize import COMMITTED, build_final_bytes
from cks_picks_cfb.season.history.ledger import LedgerReader
from cks_picks_cfb.season.history.manifest import (
    build_manifest_bytes,
    final_rel_path,
    manifest_rel_path,
)
from cks_picks_cfb.season.history.outcomes.append import DictStore
from cks_picks_cfb.season.history.projection import HistoryProjector
from cks_picks_cfb.season.history.segments import segment_rel_path, split_segments
from tests.season_history_fixtures import Remote

try:
    PG_BIN = find_postgres_binaries()
except PgBinaryNotFoundError:
    pytest.skip("PostgreSQL server binaries not found", allow_module_level=True)

VIEWS = ("result_record", "game_result", "grade_audit", "outcome_conflict")


@pytest.fixture(scope="module")
def cluster():
    with DisposablePgCluster(pg_bin_dir=PG_BIN) as running:
        yield running


@pytest.fixture
def conn(cluster):
    name = cluster.create_database("query")
    with cluster.connect(name, user="cks_owner", autocommit=True) as connection:
        yield connection
    cluster.drop_database(name)


def result(game="1", family="release", home="10", source="a"):
    return build_result_recorded(
        season="2026",
        game_id=game,
        source_family=family,
        values={"home_points": home, "away_points": "3", "completion_state": "done"},
        evidence=[{"source_family": family, "source": source}],
    )


def grade(
    game="1",
    *,
    target="spread",
    version="v1",
    quote=None,
    value="win",
    release="rel-a",
    run="run-a",
    link="forecast_absent",
    source="a",
):
    family = "release" if release else "legacy"
    evidence = {"source_family": family, "run_id": run, "source": source}
    if release:
        evidence["release_id"] = release
    return build_grade_recorded(
        season="2026",
        game_id=game,
        target=target,
        forecast_id=None,
        forecast_link=link,
        unlinked_run_ref="ref",
        grading_version=version,
        market_snapshot_id=None,
        market_quote_id=quote,
        values={"side": "home", "result": value, "profit_units": "1"},
        evidence=[evidence],
    )


def correct(head, replacement, reason="source_corrected"):
    return build_correction(
        head=head, reason_code=reason, replacement=replacement.payload
    )


def load(conn, *batches):
    """Writer-valid: one manifest per batch, accepted by the writer's replay."""
    remote = Remote()
    writer = remote.writer()
    for events in batches:
        writer.commit(events)
    HistoryProjector(conn).load(remote.reader())


def insert(conn, *events):
    """Defensive: one manifest written straight into the tables, no replay."""
    head = conn.execute(
        "SELECT seq, manifest_sha256 FROM history.manifest_head"
        " ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    seq, previous = (head[0] + 1, head[1]) if head else (1, None)
    digest = sha256_hex(f"manifest-{seq}".encode())
    with conn.transaction():
        conn.execute(
            "INSERT INTO history.manifest_head VALUES (%s, %s, %s, %s)",
            (seq, digest, previous, len(events)),
        )
        for index, event in enumerate(events):
            conn.execute(
                "INSERT INTO history.event VALUES (%s, %s, 1, %s, %s, %s, %s, %s)",
                (
                    event.event_id,
                    event.event_type,
                    event.logical_key,
                    json.dumps(event.to_dict()["payload"]),
                    seq,
                    index,
                    digest,
                ),
            )


def rows(conn, query, *params):
    return conn.execute(query, params or None).fetchall()


def records(conn, columns="conflicted, chain_length, home_points"):
    return rows(
        conn, f"SELECT {columns} FROM history.result_record ORDER BY game_id, 1"
    )


def selection(conn, ids=("rel-a",), versions=("v1",), family="release", picks=None):
    return rows(
        conn,
        "SELECT game_id, target, result, market_quote_id"
        " FROM history.grade_selection('2026', %s, %s, %s, %s::jsonb)",
        list(versions),
        family,
        list(ids),
        None if picks is None else json.dumps(picks),
    )


def pick(game="1", *, quote=None, version="v1", target="spread"):
    return {
        "game_id": game,
        "target": target,
        "unlinked_run_ref": "ref",
        "forecast_id": None,
        "grading_version": version,
        "market_snapshot_id": None,
        "market_quote_id": quote,
    }


# -- writer-valid record semantics ---------------------------------------------


def test_single_record(conn):
    load(conn, [result()])
    assert records(conn) == [(False, 1, "10")]
    assert rows(
        conn, "SELECT families, conflicted, home_points FROM history.game_result"
    ) == [(1, False, "10")]
    assert rows(conn, "SELECT count(*) FROM history.outcome_conflict") == [(0,)]


def test_identical_copies_unite_evidence_then_one_correction_resolves_the_key(conn):
    first, copy = result(source="a"), result(source="b")
    remote = Remote()
    writer = remote.writer()
    writer.commit([first])
    writer.commit([copy])
    HistoryProjector(conn).load(remote.reader())
    assert records(conn, "conflicted, chain_length, jsonb_array_length(evidence)") == [
        (False, 1, 2)
    ]
    writer.commit([correct(first, result(home="11", source="c"))])
    HistoryProjector(conn).load(remote.reader())
    assert records(conn, "conflicted, chain_length, home_points, evidence") == [
        (False, 2, "11", [{"source_family": "release", "source": "c"}])
    ]


def test_correction_chain_and_correction_in_the_originals_manifest(conn):
    first = result()
    second = correct(first, result(home="11", source="b"))
    third = correct(second, result(home="12", source="c"))
    load(conn, [first, second], [third])
    assert records(conn) == [(False, 3, "12")]
    assert rows(conn, "SELECT home_points FROM history.result_record_as_of(1)") == [
        ("11",)
    ]


def test_forecast_link_comes_from_the_chain_head(conn):
    first = grade(link="forecast_ambiguous")
    load(conn, [first], [correct(first, grade(source="b"), "provenance_updated")])
    assert rows(conn, "SELECT forecast_link, corrected FROM history.grade_audit") == [
        ("forecast_absent", True)
    ]


def test_in_family_and_cross_family_conflicts(conn):
    load(
        conn,
        [
            result("1", home="10"),
            result("1", home="11", source="b"),
            result("2"),
            result("2", family="legacy", home="12"),
            result("3"),
            result("3", family="legacy"),
        ],
    )
    assert rows(
        conn,
        "SELECT game_id, families, conflicted, home_points FROM history.game_result"
        " ORDER BY game_id",
    ) == [("1", 1, True, None), ("2", 2, True, None), ("3", 2, False, "10")]
    assert rows(
        conn, "SELECT kind, game_id FROM history.outcome_conflict ORDER BY game_id"
    ) == [("result_recorded", "1"), ("cross_family_result", "2")]
    assert rows(
        conn,
        "SELECT count(*) FROM history.result_record WHERE game_id = '1'"
        " AND home_points IS NULL",
    ) == [(1,)]


def test_grade_conflict_and_result_states_in_the_audit(conn):
    load(
        conn,
        [
            result("1"),
            grade("1"),
            grade("1", value="loss", source="b"),  # grade conflict
            grade("2"),  # no result
            result("3", home="10"),
            result("3", home="11", source="b"),
            grade("3"),  # result conflict keeps the recorded values
        ],
    )
    assert rows(
        conn,
        "SELECT game_id, result_status, result_conflict, grade_conflict, side, result,"
        " profit_units FROM history.grade_audit ORDER BY game_id",
    ) == [
        ("1", "agreed", False, True, None, None, None),
        ("2", "absent", False, False, "home", "win", "1"),
        ("3", "conflicted", True, False, "home", "win", "1"),
    ]
    assert selection(conn) == []
    assert rows(
        conn,
        "SELECT kind, game_id FROM history.outcome_conflict ORDER BY game_id",
    ) == [("grade_recorded", "1"), ("result_recorded", "3")]


def test_every_as_of_prefix_equals_a_projection_of_that_prefix(cluster, conn):
    first, game_two = result("1"), grade("2")
    batches = [
        [first, grade("1"), game_two],
        [result("2"), result("1", family="legacy")],
        [correct(first, result("1", home="11", source="b"))],
        [result("2", home="9", source="c"), grade("2", source="d", value="loss")],
    ]
    load(conn, *batches)
    for seq in range(1, len(batches) + 1):
        name = cluster.create_database("prefix")
        with cluster.connect(name, user="cks_owner", autocommit=True) as other:
            load(other, *batches[:seq])
            for view in VIEWS:
                full = rows(conn, f"SELECT * FROM history.{view}_as_of({seq})")
                prefix = rows(other, f"SELECT * FROM history.{view}")
                assert sorted(map(repr, full)) == sorted(map(repr, prefix)), view
        cluster.drop_database(name)


# -- defensive (unreachable through the writer) --------------------------------


def _defensive_cases():
    first, copy = result(source="a"), result(source="b")
    other = result(home="12", source="z")
    fix = correct(first, result(home="11", source="c"))
    again = correct(first, result(home="13", source="d"))
    return {
        "correction with differing originals": [[first, other], [fix]],
        "repeated target": [[first], [fix, again]],
        "target is an identical copy": [[first, copy], [correct(copy, other)]],
        "target at a later position": [
            [first],
            [correct(fix, result(home="14", source="e")), fix],
        ],
        "no correction targets the first": [[first], [correct(other, other)]],
        "original follows a correction": [[first], [fix], [copy]],
    }


@pytest.mark.parametrize("case", _defensive_cases())
def test_malformed_chains_are_conflicted(conn, case):
    for batch in _defensive_cases()[case]:
        insert(conn, *batch)
    assert records(conn, "conflicted, home_points, corrected") == [(True, None, True)]
    assert rows(conn, "SELECT kind FROM history.outcome_conflict") == [
        ("result_recorded",)
    ]


def test_orphan_correction_is_listed_and_creates_no_record(conn):
    insert(conn, correct(result(), result(home="11")))
    assert records(conn) == []
    assert rows(conn, "SELECT kind, season, game_id FROM history.outcome_conflict") == [
        ("orphan_correction", "2026", "1")
    ]


# -- aggregation ---------------------------------------------------------------


def test_duplicate_release_versions_of_one_game_target(conn):
    load(
        conn,
        [
            result(),
            grade(release="rel-a"),
            grade(release="rel-b", quote="q2", value="loss"),
        ],
    )
    assert selection(conn) == [("1", "spread", "win", None)]
    assert selection(conn, ids=["rel-b"]) == [("1", "spread", "loss", "q2")]
    with pytest.raises(psycopg.Error, match="1 game-targets have more than one"):
        selection(conn, ids=["rel-a", "rel-b"])


def test_multiple_benchmarks_need_picks(conn):
    load(conn, [result(), grade(quote="q1"), grade(quote="q2", value="loss")])
    with pytest.raises(psycopg.Error, match="more than one selected"):
        selection(conn)
    assert selection(conn, picks=[pick(quote="q2")]) == [("1", "spread", "loss", "q2")]
    with pytest.raises(psycopg.Error, match="match no selected grade"):
        selection(conn, picks=[pick(quote="q9")])
    with pytest.raises(psycopg.Error, match="more than one pick"):
        selection(conn, picks=[pick(quote="q1"), pick(quote="q2")])
    for bad in (
        {"game_id": "1", "target": "spread"},
        pick(quote="q1") | {"extra": "x"},
        pick(quote="q1") | {"unlinked_run_ref": None},
        "q1",
    ):
        with pytest.raises(psycopg.Error, match="whole grade key"):
            selection(conn, picks=[bad])
    with pytest.raises(psycopg.Error, match="must be an array"):
        selection(conn, picks=pick(quote="q1"))


def test_overlapping_releases_succeed_with_one_pick_per_overlap(conn):
    load(
        conn,
        [
            *(result(g) for g in "123"),
            grade("1", release="rel-a"),
            grade("2", release="rel-a"),
            grade("2", release="rel-b", quote="q2", value="loss"),
            grade("3", release="rel-b"),
        ],
    )
    both = ["rel-a", "rel-b"]
    with pytest.raises(psycopg.Error, match="1 game-targets"):
        selection(conn, ids=both)
    chosen = selection(conn, ids=both, picks=[pick("2", quote="q2")])
    assert [(r[0], r[2]) for r in chosen] == [("1", "win"), ("2", "loss"), ("3", "win")]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"ids": ["rel-a", "rel-none"]}, "1 selector ids match no grade"),
        ({"versions": ["v1", "v9"]}, "1 grading versions match no grade"),
        ({"ids": []}, "are required"),
        ({"versions": []}, "are required"),
        ({"ids": [None]}, "are required"),
        ({"family": "lake"}, "release or legacy"),
        ({"family": None}, "are required"),
    ],
)
def test_selection_refuses_unmatched_or_empty_arguments(conn, change, message):
    load(conn, [result(), grade()])
    with pytest.raises(psycopg.Error, match=message):
        selection(conn, **change)


def test_legacy_family_selects_by_run_id(conn):
    load(conn, [result(), grade(release=None, run="run-7")])
    assert selection(conn, ids=["run-7"], family="legacy") == [
        ("1", "spread", "win", None)
    ]
    with pytest.raises(psycopg.Error, match="match no grade"):
        selection(conn, ids=["run-7"], family="release")


def test_a_selector_named_only_by_a_corrected_original_still_selects(conn):
    first = grade(release="rel-a")
    load(
        conn, [result(), first], [correct(first, grade(release="rel-b", value="loss"))]
    )
    assert selection(conn, ids=["rel-a"]) == [("1", "spread", "loss", None)]


def test_multiple_grading_versions_of_one_forecast(conn):
    load(conn, [result(), grade(version="v1"), grade(version="v2", value="loss")])
    with pytest.raises(psycopg.Error, match="more than one selected"):
        selection(conn, versions=["v1", "v2"])
    assert selection(conn, versions=["v2"]) == [("1", "spread", "loss", None)]


def test_an_ineligible_duplicate_still_raises(conn):
    load(
        conn,
        [
            result(),
            grade(quote="q1"),
            grade(quote="q2"),
            grade(quote="q2", value="loss", source="b"),  # q2 is conflicted
        ],
    )
    with pytest.raises(psycopg.Error, match="more than one selected"):
        selection(conn)
    assert selection(conn, picks=[pick(quote="q2")]) == []


def test_a_corrected_result_excludes_every_grade_of_the_game(conn):
    first, spread = result(), grade()
    load(
        conn,
        [first, spread, grade(target="total"), result("2"), grade("2")],
        [correct(first, result(home="11", source="b"))],
    )
    assert [r[0] for r in selection(conn)] == ["2"]
    assert (
        rows(
            conn,
            "SELECT result_status, result_corrected, result FROM history.grade_audit"
            " WHERE game_id = '1' ORDER BY target",
        )
        == [("agreed", True, "win")] * 2
    )
    # A later provenance-only grade correction does not restore eligibility.
    insert(conn, correct(spread, grade(source="c"), "provenance_updated"))
    assert [r[0] for r in selection(conn)] == ["2"]


# -- projection guard and privileges -------------------------------------------


def _unchecked_ledger(*batches) -> LedgerReader:
    """A digest-valid chain built without the writer, so replay never ran."""
    objects, head = {}, None
    for seq, events in enumerate(batches, 1):
        segments = split_segments(events, 4_000_000)
        manifest = build_manifest_bytes(seq, head, segments)
        head = sha256_hex(manifest)
        objects |= {segment_rel_path(s.digest): s.data for s in segments}
        objects[manifest_rel_path(seq)] = manifest
        objects[final_rel_path(seq)] = build_final_bytes(
            seq, COMMITTED, manifest_sha256=head
        )
    return LedgerReader(DictStore(objects))


def test_projector_refuses_a_replay_invalid_ledger_before_any_insert(conn):
    first = result()
    reader = _unchecked_ledger(
        [result("2")],
        [first, correct(first, result(home="11"))],
        [result(source="late")],  # no further record after a correction
    )
    with pytest.raises(HistoryValidationError, match="was corrected"):
        HistoryProjector(conn).load(reader)
    assert rows(conn, "SELECT count(*) FROM history.manifest_head") == [(0,)]


def test_web_roles_have_nothing_and_pipeline_reads(cluster, conn):
    load(conn, [result(), grade()])
    name = conn.info.dbname
    call = (
        "SELECT count(*) FROM history.grade_selection('2026', ARRAY['v1'], 'release',"
        " ARRAY['rel-a'])"
    )
    queries = [f"SELECT count(*) FROM history.{view}" for view in VIEWS] + [call]
    with cluster.connect(name, user="cks_preview_pipeline", autocommit=True) as ok:
        assert [rows(ok, q)[0][0] for q in queries] == [1, 1, 1, 0, 1]
    with cluster.connect(name, user="cks_web_reader", autocommit=True) as web:
        for query in queries:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                web.execute(query)

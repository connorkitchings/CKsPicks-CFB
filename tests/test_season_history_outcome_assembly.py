"""Synthetic-only tests of outcome event assembly and the offline append plan."""

import json
import random

import pytest

from cks_picks_cfb.season.history.errors import (
    HistoryForbiddenReadError,
    LedgerBudgetError,
    LedgerIntegrityError,
)
from cks_picks_cfb.season.history.events import (
    CORRECTION,
    GRADE_RECORDED,
    RESULT_RECORDED,
    build_forecast_recorded,
    build_schedule_game,
    build_source_attestation,
    sha256_hex,
)
from cks_picks_cfb.season.history.finalize import COMMITTED, build_final_bytes
from cks_picks_cfb.season.history.manifest import (
    build_manifest_bytes,
    final_rel_path,
    manifest_rel_path,
)
from cks_picks_cfb.season.history.outcomes.assemble import assemble
from cks_picks_cfb.season.history.outcomes.plan import plan_append
from cks_picks_cfb.season.history.outcomes.population import Game, Population
from cks_picks_cfb.season.history.replay import LedgerState
from cks_picks_cfb.season.history.segments import segment_rel_path, split_segments

POPULATION = Population(
    games=tuple(
        Game(2026, i, 1, "regular", "fbs_fbs", i == 1) for i in (1, 2, 3, 4, 5)
    ),
    held=frozenset({(2026, 90)}),
    cfp_excluded=frozenset({(2026, 99)}),
)


def _forecast(run, target="spread", mean="1.5", game="1"):
    return build_forecast_recorded(
        season="2026",
        game_id=game,
        target=target,
        model_id="m",
        model_version=None,
        run_ref=run,
        values={"mean": mean},
    )


def _ledger():
    one = _forecast("run1")
    events = [
        build_schedule_game(season="2026", game_id="90", fields={"week": "7"}),
        one,
        _forecast("twice"),
        _forecast("twice", mean="2.5"),
        build_source_attestation(
            forecast_id=one.payload["forecast_id"],
            axis="publication",
            status="ORIGINAL_PUBLISHED",
            locator="x",
        ),
    ]
    return events


def _release(release_id, week="1", status="active"):
    return {
        "release_id": release_id,
        "environment": "production",
        "season": "2026",
        "active_week": week,
        "status": status,
        "created_at": f"2026-09-0{week}T00:00:00.000000Z",
        "activated_at": f"2026-09-0{week}T01:00:00.000000Z",
    }


def _result(release_id, home="7301", away="7302", game="1"):
    return {
        "release_id": release_id,
        "game_id": game,
        "home_points": home,
        "away_points": away,
        "completion_state": "completed",
        "source_dataset_version_id": "v",
        "scored_at": "t",
        "season": "2026",
        "week": "1",
    }


def _grade(run="run1", target="spread", version="g1", quote="q", profit="0.7391"):
    return {
        "release_id": "r1",
        "run_id": run,
        "game_id": "1",
        "target": target,
        "market_snapshot_id": "s",
        "market_quote_id": quote,
        "side": "zz_side",
        "result": "zz_grade",
        "profit_units": profit,
        "grading_version": version,
        "graded_at": "t",
        "season": "2026",
        "week": "1",
    }


def _neon(**tables):
    return {
        "season_releases": [_release("r1"), _release("r2", "2"), _release("r3", "3")],
        "season_release_game_results": [],
        "season_release_prediction_grades": [],
        "game_results": [],
        "prediction_grades": [],
        **tables,
    }


LAKE = {
    "status": "NOT_VERIFIED",
    "reason": "pinned_object_absent",
    "rows": [],
    "skipped_versions": [],
}


def _run(neon, lake=LAKE):
    ledger = _ledger()
    out = assemble(POPULATION, neon, lake, [e.to_dict() for e in ledger])
    state = LedgerState()
    state.apply_all(ledger)
    state.apply_all(out.events)
    return out, state


def _types(out):
    return [e.event_type for e in out.events]


def _slice(out):
    return out.coverage["slices"]["2026/fbs_fbs/regular"]


def test_identical_release_copies_are_one_event():
    out, _ = _run(_neon(season_release_game_results=[_result("r1"), _result("r2")]))
    assert _types(out) == [RESULT_RECORDED]
    assert len(out.events[0].payload["evidence"]) == 2
    assert _slice(out)["result_status"] == {
        "present": 1,
        "conflicted": 0,
        "not_completed": 0,
        "not_verified": 4,
    }


def test_ordered_published_releases_form_a_chain_including_a_b_a():
    rows = [_result("r1"), _result("r2", home="7303"), _result("r3")]
    out, state = _run(_neon(season_release_game_results=rows))
    assert _types(out) == [RESULT_RECORDED, CORRECTION, CORRECTION]
    homes = [out.events[0].payload["values"]["home_points"]] + [
        e.payload["replacement"]["values"]["home_points"] for e in out.events[1:]
    ]
    assert homes == ["7301", "7303", "7301"]
    assert not state.conflicted_outcome_keys()
    assert out.coverage["totals"]["correction_chains"] == 1
    assert out.coverage["totals"]["correction_links"] == 2
    assert _slice(out)["result_status"]["present"] == 1


@pytest.mark.parametrize(
    "second",
    [_release("r2", "1"), _release("r2", "2", status="staged")],
    ids=["order_tie", "unverified"],
)
def test_unorderable_differences_are_a_conflict(second):
    neon = _neon(season_release_game_results=[_result("r1"), _result("r2", "7303")])
    neon["season_releases"] = [_release("r1"), second]
    out, state = _run(neon)
    assert _types(out) == [RESULT_RECORDED, RESULT_RECORDED]
    assert state.conflicted_outcome_keys()
    assert out.coverage["totals"]["result_key_conflicts"] == 1
    assert _slice(out)["result_status"]["conflicted"] == 1


def test_cross_family_disagreement_is_counted_not_merged():
    legacy = _result("r1", home="7399")
    out, state = _run(
        _neon(season_release_game_results=[_result("r1")], game_results=[legacy])
    )
    assert _types(out) == [RESULT_RECORDED, RESULT_RECORDED]
    assert not state.conflicted_outcome_keys()
    assert out.coverage["totals"]["cross_family_result_conflicts"] == 1
    assert _slice(out)["result_status"]["conflicted"] == 1


def test_grade_keys_do_not_collapse_and_forecast_links():
    grades = [
        _grade(),
        _grade(target="total"),
        _grade(version="g1:cfbd_retrospective"),
        _grade(quote="other_benchmark"),
        _grade(run="twice"),
        _grade(run="nobody"),
    ]
    out, _ = _run(_neon(season_release_prediction_grades=grades))
    assert _types(out) == [GRADE_RECORDED] * 6
    assert out.coverage["totals"]["grades_unlinked_by_cause"] == {
        "forecast_absent": 2,  # "total" has no forecast for run1
        "forecast_ambiguous": 1,
    }
    assert _slice(out)["grade_status"]["spread"]["published"] == 1
    assert _slice(out)["forecast_status"] == {
        "original_published": 1,
        "reconstructed": 0,
        "publication_not_verified": 0,
        "forecast_absent": 4,
    }
    # "total" grades and the ambiguous/unknown runs are unlinked; three link to run1.
    assert _slice(out)["grades_by_forecast"]["spread"] == {
        "original_published": 3,
        "reconstructed": 0,
        "publication_not_verified": 0,
        "unlinked": 2,
    }
    assert _slice(out)["grades_by_forecast"]["total"]["unlinked"] == 1


@pytest.mark.parametrize(
    ("status", "details", "bucket"),
    [
        ("NOT_VERIFIED", {}, "publication_not_verified"),
        ("RECONSTRUCTED", {}, "reconstructed"),
        (
            "ORIGINAL_PUBLISHED",
            {"source_evidence_class": "reconstructed"},
            "reconstructed",
        ),
    ],
)
def test_only_verified_publication_counts_as_original(status, details, bucket):
    forecast = _forecast("run1")
    attestation = build_source_attestation(
        forecast_id=forecast.payload["forecast_id"],
        axis="publication",
        status=status,
        locator="x",
        details=details,
    )
    out = assemble(
        POPULATION,
        _neon(season_release_prediction_grades=[_grade()]),
        LAKE,
        [forecast.to_dict(), attestation.to_dict()],
    )
    assert _slice(out)["forecast_status"][bucket] == 1
    assert _slice(out)["forecast_status"]["original_published"] == 0
    assert _slice(out)["grades_by_forecast"]["spread"][bucket] == 1


def test_identical_legacy_and_release_grade_dedupe_and_differing_conflict():
    same = _run(
        _neon(season_release_prediction_grades=[_grade()], prediction_grades=[_grade()])
    )[0]
    assert _types(same) == [GRADE_RECORDED]
    differ, state = _run(
        _neon(
            season_release_prediction_grades=[_grade()],
            prediction_grades=[_grade(profit="-1")],
        )
    )
    assert _types(differ) == [GRADE_RECORDED] * 2
    assert state.conflicted_outcome_keys()
    assert _slice(differ)["grade_status"]["spread"]["conflicted"] == 1


def test_row_outside_the_population_is_refused():
    with pytest.raises(HistoryForbiddenReadError):
        _run(_neon(season_release_game_results=[_result("r1", game="90")]))


def test_incomplete_and_unfound_results():
    lake = LAKE | {
        "status": "READ",
        "reason": None,
        "rows": [
            {
                "season": "2026",
                "game_id": "2",
                "completed": "false",
                "home_points": None,
                "away_points": None,
                "version_id": "v",
                "content_sha": "c",
                "as_of": None,
            }
        ],
    }
    out, _ = _run(_neon(), lake)
    assert out.events == []
    assert _slice(out)["result_status"] == {
        "present": 0,
        "conflicted": 0,
        "not_completed": 1,
        "not_verified": 4,
    }
    assert out.coverage["held"] == {"total": 1, "by_season_week": {"2026/7": 1}}
    assert out.coverage["cfp_excluded"] == 1
    backlog = out.coverage["schedule_only_backlog"]["2026/fbs_fbs/regular"]
    assert backlog == {"games": 4, "result_present": 0}


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (_release("r1"), _release("r2", "2", status="rolled_back")),
        (_release("r1", status="rolled_back"), _release("r2", "2")),
        # Week order says r1 then r2; creation order says the reverse.
        (
            _release("r1") | {"created_at": "2026-09-05T00:00:00.000000Z"},
            _release("r2", "2"),
        ),
    ],
    ids=["later_rolled_back", "earlier_rolled_back", "inverted_creation"],
)
@pytest.mark.parametrize("kind", ["result", "grade"])
def test_rolled_back_or_inverted_releases_conflict(first, second, kind):
    if kind == "result":
        rows = [_result("r1"), _result("r2", "7303")]
        neon = _neon(season_release_game_results=rows)
    else:
        rows = [_grade(), _grade(profit="-1") | {"release_id": "r2"}]
        neon = _neon(season_release_prediction_grades=rows)
    neon["season_releases"] = [first, second]
    out, state = _run(neon)
    assert CORRECTION not in _types(out)
    assert state.conflicted_outcome_keys()


def test_silent_sources_are_not_verified_never_not_completed():
    lake_row = {
        "season": "2026",
        "game_id": "2",
        "completed": None,
        "home_points": None,
        "away_points": None,
        "version_id": "v",
        "content_sha": "c",
        "as_of": None,
    }
    neon = _neon(
        game_results=[_result("r1", home=None, game="1")],
        season_release_game_results=[
            _result("r1", away=None, game="3"),
            _result("r1", game="4") | {"completion_state": None},
            _result("r1", game="5") | {"completion_state": "in_progress"},
        ],
    )
    out, _ = _run(neon, LAKE | {"status": "READ", "rows": [lake_row]})
    assert out.events == []
    assert _slice(out)["result_status"] == {
        "present": 0,
        "conflicted": 0,
        "not_completed": 1,
        "not_verified": 4,
    }
    assert out.coverage["totals"]["result_rows_unverified_by_cause"] == {
        "completion_unknown": 2,
        "points_missing": 2,
    }


def test_legacy_completion_is_labelled_inferred_and_counted():
    lake_row = {
        "season": "2026",
        "game_id": "3",
        "completed": "true",
        "home_points": "7301",
        "away_points": "7302",
        "version_id": "v",
        "content_sha": "c",
        "as_of": None,
    }
    neon = _neon(
        season_release_game_results=[_result("r1"), _result("r1", game="4")],
        game_results=[_result("r1"), _result("r1", game="2")],
    )
    out, _ = _run(neon, LAKE | {"status": "READ", "rows": [lake_row]})
    bases = {
        (e.payload["game_id"], item["source_family"], item["completion_basis"])
        for e in out.events
        for item in e.payload["evidence"]
    }
    assert bases == {
        ("1", "legacy", "inferred_from_points"),
        ("1", "release", "source_stated"),
        ("2", "legacy", "inferred_from_points"),
        ("3", "lake", "source_stated"),
        ("4", "release", "source_stated"),
    }
    # Game 1 also has a stated source, so only game 2 rests on inference.
    assert out.coverage["totals"]["games_with_only_inferred_completion"] == 1


def test_unpublished_grade_is_only_not_verified_publication():
    out, _ = _run(_neon(prediction_grades=[_grade()]))
    assert _slice(out)["grade_status"]["spread"] == {
        "published": 0,
        "publication_not_verified": 1,
        "conflicted": 0,
        "not_verified": 4,
    }


@pytest.mark.parametrize("label", ["historical_replay", "Replayed"])
def test_replay_evidence_counts_as_reconstructed(label):
    forecast = _forecast("run1")
    attestation = build_source_attestation(
        forecast_id=forecast.payload["forecast_id"],
        axis="publication",
        status="ORIGINAL_PUBLISHED",
        locator="x",
        details={"source_evidence_class": label},
    )
    ledger = [forecast.to_dict(), attestation.to_dict()]
    out = assemble(POPULATION, _neon(), LAKE, ledger)
    assert _slice(out)["forecast_status"]["reconstructed"] == 1


def test_output_is_deterministic_and_coverage_holds_no_outcome_values():
    neon = _neon(
        season_release_game_results=[
            _result("r1"),
            _result("r2", "7303"),
            _result("r1", game="2"),
        ],
        game_results=[_result("r1", home="7399")],
        season_release_prediction_grades=[_grade(), _grade(version="g2")],
    )
    first = _run(neon)[0]
    shuffled = {
        k: random.sample(v, len(v)) if isinstance(v, list) else v
        for k, v in neon.items()
    }
    second = _run(shuffled)[0]
    assert [e.to_canonical_bytes() for e in first.events] == [
        e.to_canonical_bytes() for e in second.events
    ]
    assert json.dumps(first.coverage) == json.dumps(second.coverage)
    text = json.dumps(first.coverage)
    for secret in ("7301", "7302", "7303", "7399", "0.7391", "zz_side", "zz_grade"):
        assert secret not in text


def _write_ledger(root, events):
    segments = split_segments(events)
    manifest = build_manifest_bytes(1, None, segments)
    head = sha256_hex(manifest)
    objects = {segment_rel_path(s.digest): s.data for s in segments} | {
        manifest_rel_path(1): manifest,
        final_rel_path(1): build_final_bytes(1, COMMITTED, manifest_sha256=head),
    }
    for key, data in objects.items():
        (root / key).parent.mkdir(parents=True, exist_ok=True)
        (root / key).write_bytes(data)
    return head, sum(map(len, objects.values()))


@pytest.mark.parametrize("wrong", [{"expected_head": "0" * 64}, {"expected_seq": 2}])
def test_plan_append_refuses_an_unexpected_head(tmp_path, wrong):
    head, _ = _write_ledger(tmp_path / "ledger", _ledger())
    args = {"expected_head": head, "expected_seq": 1} | wrong
    with pytest.raises(LedgerIntegrityError, match="expected head"):
        plan_append(tmp_path / "ledger", [], tmp_path / "staged", **args)
    assert not (tmp_path / "staged").exists()


def test_plan_append_stages_verified_copy_and_refuses_over_budget(tmp_path):
    head, size = _write_ledger(tmp_path / "ledger_copy", _ledger())
    rows = [_result("r1"), _result("r2", "7303")]
    events = _run(
        _neon(
            season_release_game_results=rows,
            season_release_prediction_grades=[_grade()],
        )
    )[0].events
    args = {"expected_head": head, "expected_seq": 1}

    with pytest.raises(LedgerBudgetError):
        plan_append(
            tmp_path / "ledger_copy", events, tmp_path / "no", budget=size, **args
        )
    assert not (tmp_path / "no").exists()

    plan = plan_append(tmp_path / "ledger_copy", events, tmp_path / "staged", **args)
    assert plan["new_head_seq"] == 4
    assert plan["total_bytes"] == size + plan["new_bytes"]
    assert plan["events_by_type"] == {
        CORRECTION: 1,
        GRADE_RECORDED: 1,
        RESULT_RECORDED: 1,
    }
    for item in plan["objects"]:
        data = (tmp_path / "staged" / item["key"]).read_bytes()
        assert (len(data), sha256_hex(data)) == (item["bytes"], item["sha256"])

    again = plan_append(
        tmp_path / "staged",
        events,
        tmp_path / "again",
        expected_head=plan["new_head"],
        expected_seq=4,
    )
    assert again["objects"] == [] and again["new_head"] == plan["new_head"]


def test_lake_rows_without_a_catalog_as_of_never_order_a_correction():
    rows = [
        {
            "season": "2026",
            "game_id": "2",
            "completed": "true",
            "home_points": home,
            "away_points": "3",
            "version_id": "v",
            "content_sha": "c",
            "as_of": None,
        }
        for home in ("10", "11")
    ]
    out, state = _run(_neon(), LAKE | {"status": "READ", "rows": rows})
    assert CORRECTION not in _types(out)
    assert state.conflicted_outcome_keys()
    assert [e.payload["evidence"][0]["as_of"] for e in out.events] == [None, None]

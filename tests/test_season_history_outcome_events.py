"""Result and grade events: outcome-key scoping, identity, conflicts and corrections."""

from __future__ import annotations

import pytest

from cks_picks_cfb.season.history.adapters import merge_streams
from cks_picks_cfb.season.history.errors import HistoryValidationError
from cks_picks_cfb.season.history.events import (
    HistoryEvent,
    build_correction,
    build_forecast_recorded,
    build_grade_recorded,
    build_result_recorded,
    build_schedule_game,
    digest_of,
)
from cks_picks_cfb.season.history.replay import LedgerState


def result(home: str = "21", source: str = "doc-1", **overrides) -> HistoryEvent:
    fields = {
        "season": "2025",
        "game_id": "1",
        "source_family": "release",
        "values": {
            "home_points": home,
            "away_points": "14",
            "completion_state": "final",
        },
        "evidence": [{"locator": source, "digest": None}],
    }
    return build_result_recorded(**{**fields, **overrides})


def forecast() -> HistoryEvent:
    return build_forecast_recorded(
        season="2025",
        game_id="1",
        target="spread",
        model_id="m",
        model_version=None,
        run_ref="run-1",
        values={"spread": "-3.5"},
    )


def grade(**overrides) -> HistoryEvent:
    fields = {
        "season": "2025",
        "game_id": "1",
        "target": "spread",
        "forecast_id": None,
        "forecast_link": "forecast_absent",
        "unlinked_run_ref": "run-1",
        "grading_version": "g1",
        "market_snapshot_id": None,
        "market_quote_id": "q1",
        "values": {"side": "home", "result": "win", "profit_units": "0.91"},
        "evidence": [{"locator": "doc-1"}],
    }
    return build_grade_recorded(**{**fields, **overrides})


def correct(head: HistoryEvent, replacement: HistoryEvent) -> HistoryEvent:
    return build_correction(
        head=head, reason_code="source_corrected", replacement=replacement.payload
    )


@pytest.mark.parametrize("event", [result(), grade()])
def test_outcome_events_and_their_corrections_round_trip(event: HistoryEvent) -> None:
    for item in (event, correct(event, event)):
        assert HistoryEvent.from_dict(item.to_dict()) == item


def test_outcome_key_is_refused_in_evidence_and_other_types() -> None:
    with pytest.raises(HistoryValidationError, match="outcome-bearing"):
        result(evidence=[{"result": "win"}])
    with pytest.raises(HistoryValidationError, match="outcome-bearing"):
        build_schedule_game(season="2025", game_id="1", fields={"home_points": "3"})
    base = build_schedule_game(season="2025", game_id="1", fields={"home": "A"})
    with pytest.raises(HistoryValidationError, match="outcome-bearing"):
        build_correction(
            head=base,
            reason_code="source_corrected",
            replacement={**base.payload, "fields": {"home_points": "3"}},
        )


def test_outcome_key_is_refused_outside_values_of_an_outcome_payload() -> None:
    event = result()
    with pytest.raises(HistoryValidationError, match="outcome-bearing"):
        HistoryEvent(
            event.event_type, event.logical_key, {**event.payload, "result": "x"}
        )


@pytest.mark.parametrize(
    "overrides",
    [
        {"values": {"side": "home", "result": "win"}},
        {"values": {"side": "home", "result": "win", "profit_units": None}},
        {"values": {"side": "home", "result": "win", "profit_units": 0.91}},
        {"evidence": []},
        {"target": "moneyline"},
        {"forecast_link": "linked"},
        {"forecast_id": "a" * 64},
        {"unlinked_run_ref": None},
    ],
)
def test_invalid_grade_is_refused(overrides: dict) -> None:
    with pytest.raises(HistoryValidationError):
        grade(**overrides)


def test_evidence_is_canonical_and_unordered_stored_evidence_is_refused() -> None:
    a, b = {"locator": "a"}, {"locator": "b"}
    event = result(evidence=[b, a, b])
    assert event == result(evidence=[a, b])
    payload = {**event.payload, "evidence": [b, a]}
    with pytest.raises(HistoryValidationError, match="sorted"):
        HistoryEvent(event.event_type, event.logical_key, payload)


def test_logical_keys_separate_seasons_targets_versions_and_benchmarks() -> None:
    assert result().logical_key != result(season="2024").logical_key
    grades = [
        grade(),
        grade(season="2024"),
        grade(target="total"),
        grade(grading_version="g2"),
        grade(market_quote_id="q2"),
        grade(market_quote_id=None, market_snapshot_id="q1"),
        grade(unlinked_run_ref="run-2"),
    ]
    assert len({g.logical_key for g in grades}) == len(grades)


def test_divergent_content_conflicts_but_extra_evidence_does_not() -> None:
    same = LedgerState()
    same.apply_all([result(), result(source="doc-2")])
    assert same.conflicted_outcome_keys() == ()

    a, b = result(), result(home="24")
    state = LedgerState()
    state.apply_all([a, b])
    slot = f"result_recorded/{a.logical_key}"
    assert state.conflicted_outcome_keys() == (slot,)
    assert state.summary()["outcome_conflicts"] == {
        slot: sorted([digest_of(a.payload["values"]), digest_of(b.payload["values"])])
    }
    assert slot not in state.summary()["heads"]
    with pytest.raises(HistoryValidationError, match="conflicted"):
        state.apply(correct(a, result(home="28")))


def test_correction_chain_supersedes_the_head_only_and_closes_the_key() -> None:
    base = result()
    duplicate = result(source="doc-2")
    first = correct(base, result(home="24"))
    second = correct(first, result(home="28"))
    state = LedgerState()
    state.apply_all([base, duplicate])
    with pytest.raises(HistoryValidationError, match="chain head"):
        state.apply(correct(duplicate, result(home="31")))
    state.apply_all([first, second])

    assert state.summary()["heads"] == {
        f"result_recorded/{base.logical_key}": second.event_id
    }
    with pytest.raises(HistoryValidationError, match="chain head"):
        state.apply(correct(base, result(home="35")))
    with pytest.raises(HistoryValidationError, match="correction"):
        state.apply(result(home="28", source="doc-3"))


def test_linked_grade_requires_a_recorded_forecast() -> None:
    fc = forecast()
    linked = grade(
        forecast_id=fc.payload["forecast_id"],
        forecast_link="linked",
        unlinked_run_ref=None,
    )
    with pytest.raises(HistoryValidationError, match="unrecorded forecast"):
        LedgerState().apply(linked)
    with pytest.raises(HistoryValidationError, match="absent from the merge"):
        merge_streams([linked])

    merged = merge_streams([linked, grade()], [fc, result(), result(home="24")])
    state = LedgerState()
    state.apply_all(merged)
    assert state.event_count == 5

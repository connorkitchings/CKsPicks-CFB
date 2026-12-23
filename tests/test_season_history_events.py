"""Behavior tests for event identity, validation and replay (correction chains, conflicts)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from cks_picks_cfb.season.history import (
    CORRECTION_REASONS,
    HistoryEvent,
    HistoryValidationError,
    LedgerIntegrityError,
    LedgerState,
    build_activation_snapshot,
    build_catalog_snapshot,
    build_conflict,
    build_correction,
    build_market_lineage,
    build_market_snapshot_recorded,
    build_reconstruction_certification,
    build_source_attestation,
)
from tests.season_history_fixtures import attestation, forecast, game


def _quote(**overrides: Any) -> HistoryEvent:
    args: dict[str, Any] = {
        "provider": "bookA",
        "quote_id": "q-1",
        "game_id": "1001",
        "captured_at": "2026-09-05T12:00:00Z",
        "fetched_at": "2026-09-05T12:00:05Z",
        "line_tag": "close",
        "lines": {"spread": "-3.5", "total": "55.0"},
    }
    return build_market_snapshot_recorded(**{**args, **overrides})


# ------------------------------------------------------------------ identities


def test_forecast_identity_follows_key_and_source_text_content() -> None:
    a = forecast(1, spread="-3.50")
    same = forecast(1, spread="-3.50")
    other_text = forecast(1, spread="-3.5")
    other_run = forecast(1, run_ref="run-b")

    assert a.event_id == same.event_id
    assert a.payload["forecast_key"] == other_text.payload["forecast_key"]
    assert a.payload["content_digest"] != other_text.payload["content_digest"]
    assert a.payload["forecast_id"] != other_text.payload["forecast_id"]
    assert a.payload["forecast_key"] != other_run.payload["forecast_key"]


def test_release_locator_is_not_part_of_forecast_identity() -> None:
    fc = forecast(1)
    first = attestation(fc, "bundle-1")
    second = attestation(fc, "bundle-2")

    assert first.event_id != second.event_id
    assert first.logical_key != second.logical_key
    assert first.payload["forecast_id"] == second.payload["forecast_id"]


def test_missing_values_stay_null_and_floats_are_refused() -> None:
    assert forecast(1, spread=None).payload["values"]["predicted_spread"] is None
    with pytest.raises(HistoryValidationError):
        build_market_snapshot_recorded(
            provider="p",
            quote_id="q",
            game_id="1",
            captured_at="t",
            lines={"spread": -3.5},  # type: ignore[dict-item]
        )
    with pytest.raises(HistoryValidationError):
        HistoryEvent(
            "schedule_game",
            "2026/1",
            {"season": "2026", "game_id": "1", "fields": {"x": 1.5}},
        )


def test_event_ids_are_content_hashes_with_no_wall_clock() -> None:
    event = game(1)
    doc = event.to_dict()

    assert set(doc) == {
        "event_id",
        "event_type",
        "event_version",
        "logical_key",
        "payload",
        "schema_version",
    }
    assert (
        HistoryEvent.from_dict(json.loads(event.to_canonical_bytes())).event_id
        == event.event_id
    )
    with pytest.raises(HistoryValidationError):
        HistoryEvent(
            "schedule_game",
            "2026/1",
            {"season": "2026", "game_id": "1", "fields": {"exported_at": "2026-12-23"}},
        )


def test_tampered_event_id_is_rejected_on_load() -> None:
    doc = game(1).to_dict()
    doc["event_id"] = "0" * 64
    with pytest.raises(LedgerIntegrityError):
        HistoryEvent.from_dict(doc)
    doc = game(1).to_dict()
    doc["payload"]["fields"]["home_team"] = "Forged"
    with pytest.raises(LedgerIntegrityError):
        HistoryEvent.from_dict(doc)


def test_payload_is_copied_so_caller_mutation_cannot_change_identity() -> None:
    values = {"predicted_spread": "-3.5"}
    event = build_market_snapshot_recorded(
        provider="p", quote_id="q", game_id="1", captured_at="t", lines=values
    )
    before = event.event_id
    values["predicted_spread"] = "9"
    assert event.payload["lines"] == {"predicted_spread": "-3.5"}
    assert HistoryEvent.from_dict(event.to_dict()).event_id == before


@pytest.mark.parametrize(
    "bad_key",
    [
        "home_points",
        "away_points",
        "spread_result",
        "total_result",
        "result",
        "profit_units",
    ],
)
def test_outcome_bearing_keys_cannot_enter_an_event(bad_key: str) -> None:
    with pytest.raises(HistoryValidationError):
        HistoryEvent(
            "schedule_game",
            "2026/1",
            {"season": "2026", "game_id": "1", "fields": {bad_key: "7"}},
        )


@pytest.mark.parametrize(
    "text",
    [
        "/" + "Users" + "/someone/file",
        "AKIAABCDEFGHIJKLMNOP",
        "postgresql://u:pw@host/db",
        "api_key=abc",
    ],
)
def test_credential_shaped_and_local_path_text_is_refused(text: str) -> None:
    with pytest.raises(HistoryValidationError):
        build_source_attestation(
            forecast_id="a" * 64,
            axis="publication",
            status="NOT_VERIFIED",
            locator=text,
        )


def test_malformed_events_are_refused() -> None:
    with pytest.raises(HistoryValidationError):
        HistoryEvent("unknown_type", "k", {})
    with pytest.raises(HistoryValidationError):
        HistoryEvent("schedule_game", "wrong/key", game(1).payload)
    with pytest.raises(HistoryValidationError):
        HistoryEvent("schedule_game", "2026/1", {"season": "2026"})
    forged = dict(forecast(1).payload, content_digest="b" * 64)
    with pytest.raises(HistoryValidationError):
        HistoryEvent("forecast_recorded", forged["forecast_key"], forged)


def test_snapshot_rows_are_sorted_canonically_and_counted() -> None:
    rows = [{"release_id": "b"}, {"release_id": "a"}]
    one = build_catalog_snapshot(
        table="season_releases", snapshot_label="2026-12-23", rows=rows
    )
    two = build_catalog_snapshot(
        table="season_releases", snapshot_label="2026-12-23", rows=rows[::-1]
    )
    act = build_activation_snapshot(
        table="ops.activation_history", snapshot_label="x", rows=[]
    )

    assert one.event_id == two.event_id and one.payload["row_count"] == 2
    assert act.logical_key == "ops.activation_history@x"


def test_lineage_and_certification_builders_validate() -> None:
    fc = forecast(1)
    quote = _quote()
    lineage = build_market_lineage(
        forecast_id=fc.payload["forecast_id"],
        snapshot_event_id=quote.event_id,
        policy="close-v1",
        source_dataset_digest="c" * 64,
    )
    cert = build_reconstruction_certification(
        forecast_id=fc.payload["forecast_id"],
        method_contract="contract-1",
        input_digests=["d" * 64, "d" * 64],
        certifier="certifier-1",
        verdict="CERTIFIED",
    )
    assert lineage.payload["axis"] == "market_lineage"
    assert cert.payload["input_digests"] == ["d" * 64]


# ------------------------------------------------------------------ replay


def test_conflicting_forecasts_are_all_kept_and_none_is_current() -> None:
    a, b = forecast(1, spread="-3.5"), forecast(1, spread="-4.0")
    clean = forecast(2)
    state = LedgerState()
    state.apply_all([a, b, clean])

    summary = state.summary()
    assert summary["conflicts"] == {
        a.payload["forecast_key"]: sorted(
            [a.payload["forecast_id"], b.payload["forecast_id"]]
        )
    }
    assert list(summary["current_forecasts"]) == [clean.payload["forecast_key"]]
    state.apply(
        build_conflict(
            forecast_key=a.payload["forecast_key"],
            forecast_ids=[a.payload["forecast_id"], b.payload["forecast_id"]],
        )
    )


def test_conflict_event_must_name_diverging_forecasts() -> None:
    a = forecast(1)
    state = LedgerState()
    state.apply(a)
    with pytest.raises(HistoryValidationError):
        state.apply(
            build_conflict(
                forecast_key=a.payload["forecast_key"],
                forecast_ids=[a.payload["forecast_id"], "e" * 64],
            )
        )


def test_attestation_requires_a_recorded_forecast_and_is_single_valued() -> None:
    fc = forecast(1)
    state = LedgerState()
    with pytest.raises(HistoryValidationError):
        state.apply(attestation(fc))
    state.apply(fc)
    state.apply(attestation(fc))
    changed = build_source_attestation(
        forecast_id=fc.payload["forecast_id"],
        axis="publication",
        status="NOT_VERIFIED",
        locator="bundle-1",
    )
    with pytest.raises(HistoryValidationError, match="correction"):
        state.apply(changed)  # statuses are never silently replaced
    with pytest.raises(HistoryValidationError, match="duplicate"):
        state.apply(attestation(fc))


def _chain() -> tuple[HistoryEvent, HistoryEvent, HistoryEvent]:
    base = game(1)
    first = build_correction(
        head=base,
        reason_code="source_corrected",
        replacement=game(1, home="Second U").payload,
    )
    second = build_correction(
        head=first,
        reason_code="identity_fixed",
        replacement=game(1, home="Third U").payload,
    )
    return base, first, second


def test_linear_correction_chain_moves_the_head() -> None:
    base, first, second = _chain()
    state = LedgerState()
    state.apply_all([base, first, second])

    assert state.summary()["heads"] == {
        f"schedule_game/{base.logical_key}": second.event_id
    }


def test_second_correction_must_target_the_head_double_supersession_refused() -> None:
    base, first, _ = _chain()
    rival = build_correction(
        head=base,
        reason_code="source_corrected",
        replacement=game(1, home="Rival U").payload,
    )
    state = LedgerState()
    state.apply_all([base, first])
    with pytest.raises(HistoryValidationError, match="chain head"):
        state.apply(rival)


def test_forward_reference_and_unknown_target_are_refused_as_cycles() -> None:
    base, first, second = _chain()
    state = LedgerState()
    state.apply(base)
    with pytest.raises(HistoryValidationError, match="unknown or at a later position"):
        state.apply(second)  # targets a correction that comes later
    with pytest.raises(HistoryValidationError):
        LedgerState().apply(first)  # target never recorded


def test_corrections_cannot_change_logical_key_type_or_forecast_values() -> None:
    base = game(1)
    with pytest.raises(HistoryValidationError):
        build_correction(
            head=base, reason_code="source_corrected", replacement=game(2).payload
        )
    with pytest.raises(HistoryValidationError):
        build_correction(
            head=base, reason_code="not_a_reason", replacement=game(1).payload
        )
    with pytest.raises(HistoryValidationError, match="not correctable"):
        build_correction(
            head=forecast(1),
            reason_code="source_corrected",
            replacement=forecast(1).payload,
        )
    assert "source_corrected" in CORRECTION_REASONS


def test_replay_result_is_independent_of_batching() -> None:
    base, first, second = _chain()
    fc = forecast(1)
    events = [base, fc, attestation(fc), first, forecast(1, spread="-9"), second]

    whole = LedgerState()
    whole.apply_all(events)
    chunked = LedgerState()
    for chunk in (events[:1], events[1:4], events[4:5], events[5:]):
        chunked.apply_all(chunk)

    assert whole.summary() == chunked.summary()

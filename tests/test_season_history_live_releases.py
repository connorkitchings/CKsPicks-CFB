"""Production release forecasts and verified-provenance publication attestations."""

from __future__ import annotations

from pathlib import Path

from cks_picks_cfb.season.history import LedgerState
from cks_picks_cfb.season.history.adapters import forecast_index, merge_streams
from cks_picks_cfb.season.history.adapters.bundles import IdentityBundleSet
from cks_picks_cfb.season.history.adapters.releases import (
    ReleaseInfo,
    live_release_events,
    release_events,
)
from tests.test_season_history_adapters import (
    CSV_WITH_OUTCOME,
    MODEL_SHA,
    POLICY,
    FakeCursor,
    _bundle,
    _export_dir,
)


def _release(
    release_id: str, *, environment: str = "production", status: str = "active"
) -> dict[str, str | None]:
    return {
        "release_id": release_id,
        "environment": environment,
        "season": "2026",
        "model_manifest_sha256": MODEL_SHA,
        "status": status,
        "activated_at": None if status == "staged" else "2026-09-01T00:00:00.000000Z",
    }


def _prediction(
    release_id: str, run: str = "run-1", game: str = "100", spread: str = "-3.5"
) -> dict[str, str | None]:
    return {
        "release_id": release_id,
        "run_id": run,
        "game_id": game,
        "market_snapshot_id": "snap-1",
        "predicted_spread": spread,
        "predicted_total": "51.0",
        "predicted_spread_std_dev": "10.0",
        "predicted_total_std_dev": None,
    }


def _cursor(releases, predictions, activation=()) -> FakeCursor:
    return FakeCursor(
        {
            "season_releases": list(releases),
            "season_release_predictions": list(predictions),
            "ops.activation_history": list(activation),
        }
    )


def _publication(result):
    return [
        e for e in result.events
        if e.event_type == "source_attestation" and e.payload["axis"] == "publication"
    ]  # fmt: skip


def test_only_an_activated_production_release_is_original_published() -> None:
    cursor = _cursor(
        [
            _release("production-a"),
            _release("production-b", status="staged"),
            _release("preview-c", environment="preview"),
        ],
        [
            _prediction("production-a", game="1"),
            _prediction("production-b", game="2"),
            _prediction("preview-c", game="3"),
            _prediction("production-gone", game="4"),
        ],
    )

    result = live_release_events(cursor, POLICY)

    by_release = {
        e.payload["locator"].rpartition("#")[2]: e.payload for e in _publication(result)
    }
    assert by_release["production-a"]["status"] == "ORIGINAL_PUBLISHED"
    assert by_release["production-b"]["status"] == "NOT_VERIFIED"
    assert by_release["production-b"]["details"]["provenance_gap"] == (
        "release_never_activated"
    )
    assert by_release["preview-c"]["details"]["provenance_gap"] == (
        "environment_not_production"
    )
    assert "production-gone" not in by_release  # no identity, counted instead
    assert result.receipts["publication_by_cause"] == {
        "environment_not_production": 2,
        "release_never_activated": 2,
        "release_row_missing": 2,
        "verified": 2,
    }
    forecasts = [e for e in result.events if e.event_type == "forecast_recorded"]
    assert len(forecasts) == 6  # 3 releases x spread and total
    LedgerState().apply_all(merge_streams(result.events))


def test_activation_history_only_corroborates() -> None:
    result = live_release_events(
        _cursor(
            [_release("production-a")],
            [_prediction("production-a")],
            [{"environment": "production", "run_id": "run-1", "action": "publish"}],
        ),
        POLICY,
    )
    bare = live_release_events(
        _cursor([_release("production-a")], [_prediction("production-a")]), POLICY
    )

    assert {
        p.payload["details"]["activation_history"] for p in _publication(result)
    } == {"publish"}
    assert {p.payload["details"]["activation_history"] for p in _publication(bare)} == {
        "absent"
    }
    assert {p.payload["status"] for p in _publication(bare)} == {"ORIGINAL_PUBLISHED"}


def test_no_outcome_table_is_ever_queried() -> None:
    cursor = _cursor([_release("production-a")], [_prediction("production-a")])

    live_release_events(cursor, POLICY)

    text = " ".join(cursor.queries)
    assert "grade" not in text and "result" not in text and "outcome" not in text
    assert "season_release_history" not in text


def test_run_in_bundle_export_and_neon_is_one_forecast_with_several_attestations(
    tmp_path: Path,
) -> None:
    bundle_result = release_events(
        IdentityBundleSet((_bundle("b1"),), 0),
        POLICY,
        serving_export_dir=_export_dir(tmp_path, CSV_WITH_OUTCOME),
        release_info={"production-rel": ReleaseInfo("2026", MODEL_SHA)},
    )
    index = forecast_index(bundle_result.events)
    neon = _cursor(
        [_release("production-rel")],
        [
            _prediction("production-rel", "season-2026-run", "100", "-3.5"),
            _prediction("production-rel", "season-2026-other", "200", "-1.0"),
        ],
    )

    live = live_release_events(neon, POLICY, forecast_ids=index)
    merged = merge_streams(bundle_result.events, live.events)

    assert not [e for e in live.events if e.event_type == "forecast_recorded"]
    assert [e.event_type for e in merged].count("forecast_recorded") == 4
    assert [e.event_type for e in merged].count("conflict") == 0
    per_forecast = {}
    for e in merged:
        if e.event_type == "source_attestation":
            per_forecast.setdefault(e.payload["forecast_id"], set()).add(
                e.payload["locator"].split(":")[0]
            )
    assert per_forecast
    assert all("neon" in locators for locators in per_forecast.values())
    assert any(
        {"archive", "serving-export", "neon"} == locators
        for locators in per_forecast.values()
    )
    LedgerState().apply_all(merged)


def test_same_run_with_different_values_in_two_releases_is_a_reported_conflict() -> (
    None
):
    cursor = _cursor(
        [_release("production-a"), _release("production-b")],
        [
            _prediction("production-a", spread="-3.5"),
            _prediction("production-b", spread="-4.5"),
        ],
    )

    merged = merge_streams(live_release_events(cursor, POLICY).events)

    assert [e.event_type for e in merged].count("conflict") == 1
    assert [e.event_type for e in merged].count("forecast_recorded") == 3

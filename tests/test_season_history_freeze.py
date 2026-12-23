"""Freeze-record attestation behavior (synthetic Neon rows, no receipts fetched)."""

from __future__ import annotations

from typing import Any

from cks_picks_cfb.season.archive.coverage import OUTCOME_BEARING_COLUMNS
from cks_picks_cfb.season.history import (
    DEFAULT_TABLE_COLUMNS,
    LedgerState,
    build_forecast_recorded,
)
from cks_picks_cfb.season.history.adapters import forecast_index, merge_streams
from cks_picks_cfb.season.history.adapters.freeze import freeze_events
from tests.test_season_history_adapters import POLICY, FakeCursor

GOOD_DIGEST = "ab" * 32


def _row(run: str = "run-5", **over: str | None) -> dict[str, str | None]:
    return {
        "run_id": run,
        "week": "5",
        "freeze_receipt_uri": f"artifacts/prospective/v5/season=2026/week=5/{run}/freeze-x.json",
        "freeze_receipt_sha256": GOOD_DIGEST,
        "frozen_at": "2026-10-01T10:00:00.000000Z",
        "first_kickoff_utc": "2026-10-02T18:00:00.000000Z",
        "decision_ref": "decision-1",
        **over,
    }


def _forecasts(run: str = "run-5", games: tuple[str, ...] = ("1", "2")) -> list[Any]:
    return [
        build_forecast_recorded(
            season="2026",
            game_id=g,
            target=t,
            model_id="m",
            model_version=None,
            run_ref=run,
            values={"mean": "1.0"},
        )
        for g in games
        for t in ("spread", "total")
    ]


def _run(rows: list[dict[str, str | None]], forecasts: list[Any]):
    cursor = FakeCursor({"prospective_week_records": rows})
    return cursor, freeze_events(cursor, POLICY, forecast_ids=forecast_index(forecasts))


def test_registered_run_attests_every_forecast_without_verifying_the_receipt() -> None:
    forecasts = _forecasts()

    _, result = _run([_row()], forecasts)

    assert len(result.events) == 4
    for e in result.events:
        p = e.payload
        assert (p["axis"], p["status"]) == ("reproducibility", "NOT_VERIFIED")
        assert p["digest"] == GOOD_DIGEST
        assert p["details"]["receipt_fetched"] == "false"
        assert p["details"]["digest_checked"] == "false"
        assert p["details"]["blockers"] is None
    assert result.receipts["attestations_by_status"] == {"NOT_VERIFIED": 4}
    assert all(v == 0 for v in result.receipts["rows_by_blocker"].values())
    LedgerState().apply_all(merge_streams(forecasts, result.events))


def test_blockers_appear_only_where_the_row_shows_them() -> None:
    rows = [
        _row("run-ok"),
        _row("run-digest", freeze_receipt_sha256="not-hex"),
        _row("run-late", frozen_at="2026-10-02T18:00:00.000000Z"),
        _row(
            "run-legacy",
            freeze_receipt_uri="artifacts/x/legacy-attestation-v1-abc.json",
        ),
        _row("run-uri", freeze_receipt_uri=""),
    ]
    forecasts = [
        f for r in ("run-ok", "run-digest", "run-late", "run-legacy", "run-uri")
        for f in _forecasts(r, ("1",))
    ]  # fmt: skip

    _, result = _run(rows, forecasts)

    blockers = {
        e.payload["locator"].rpartition("run=")[2]: e.payload["details"]["blockers"]
        for e in result.events
    }
    assert blockers == {
        "run-ok": None,
        "run-digest": "receipt_digest_missing_or_malformed",
        "run-late": "freeze_not_before_kickoff",
        "run-legacy": "legacy_attestation_not_receipt",
        "run-uri": "receipt_uri_missing_or_malformed",
    }
    assert {e.payload["status"] for e in result.events} == {"NOT_VERIFIED"}
    malformed = next(e for e in result.events if "run-digest" in e.payload["locator"])
    assert malformed.payload["digest"] is None
    assert result.receipts["rows_without_blocker"] == 1


def test_run_without_forecasts_is_counted_not_attested() -> None:
    _, result = _run([_row("run-gone")], _forecasts("run-other"))

    assert result.events == ()
    assert result.receipts["run_not_mapped_to_forecasts"] == ["run-gone"]
    assert result.receipts["rows_by_blocker"]["run_not_mapped_to_forecasts"] == 1


def test_freeze_reads_only_the_freeze_table_never_the_evidence_class() -> None:
    cursor, _ = _run([_row()], _forecasts())

    assert len(cursor.queries) == 1
    assert "FROM prospective_week_records" in cursor.queries[0]
    assert "evidence_class" not in cursor.queries[0]


def test_freeze_allowlist_has_exactly_the_authorized_columns() -> None:
    columns = DEFAULT_TABLE_COLUMNS["prospective_week_records"]

    assert columns == {
        "run_id", "week", "freeze_receipt_uri", "freeze_receipt_sha256",
        "frozen_at", "first_kickoff_utc", "decision_ref",
    }  # fmt: skip
    for table, cols in DEFAULT_TABLE_COLUMNS.items():
        assert not {c.lower() for c in cols} & OUTCOME_BEARING_COLUMNS, table

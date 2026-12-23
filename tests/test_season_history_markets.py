"""Exact-identity market lineage: every unresolved link is counted by cause."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from cks_picks_cfb.season.history import HistoryValidationError, build_forecast_recorded
from cks_picks_cfb.season.history.adapters import forecast_index, merge_streams
from cks_picks_cfb.season.history.adapters import releases as releases_mod
from cks_picks_cfb.season.history.adapters.markets import (
    UNRESOLVED_CAUSES,
    market_events,
)
from tests.test_season_history_adapters import (
    POLICY,
    FakeCursor,
    _legacy_export,
    _market_tables,
    _quote,
)


def _fc(run: str, game: str, target: str, mean: str = "1.0"):
    return build_forecast_recorded(
        season="2026",
        game_id=game,
        target=target,
        model_id="m",
        model_version=None,
        run_ref=run,
        values={"mean": mean},
    )


def _selection(run: str, game: str, quote: str, target: str = "spread"):
    return {
        "release_id": "rel-a",
        "run_id": run,
        "game_id": game,
        "target": target,
        "snapshot_id": "s1",
        "quote_id": quote,
        "policy_version": "p1",
    }


def _csv(header: str, *rows: str) -> str:
    return header + "\n" + "".join(r + "\n" for r in rows)


EXPORT_FILES = {
    "season_release_market_quotes": _csv(
        "release_id,quote_id,game_id,provider,captured_at,spread,total,source_capture_id,"
        "home_spread_price,away_spread_price,over_price,under_price,quote_updated_at,"
        "source_event_id,extra_outcome_like",
        "rel-pruned,qx,100,bookA,2026-09-04 12:00:00+00,-3.0,,cap-1,-110,-110,,,"
        "2026-09-04 12:00:05+00,,0",
        "rel-a,q1,100,bookA,2026-09-04 12:00:00+00,-3.0,,cap-1,-110,-110,,,"
        "2026-09-04 12:00:05+00,,0",
    ),
    "season_release_market_snapshots": _csv(
        "release_id,snapshot_id,game_id,captured_at,spread,total,spread_rule,total_rule,"
        "spread_provider_count,total_provider_count,source_quote_ids,policy_version,created_at",
        'rel-pruned,sx,100,2026-09-04 12:00:00+00,-3.0,,median,,1,0,"[""qx""]",p1,2026-11-01 00:00:00+00',
    ),
    "season_release_market_snapshot_quotes": _csv(
        "release_id,snapshot_id,quote_id,target", "rel-pruned,sx,qx,spread"
    ),
    "season_release_prediction_market_selections": _csv(
        "release_id,run_id,game_id,target,snapshot_id,quote_id,side,point,price,edge,"
        "policy_version,created_at",
        "rel-pruned,run-pruned,100,spread,sx,qx,home,-3.0,-110,1.0,p1,2026-11-01 00:00:00+00",
    ),
    "season_release_predictions": _csv(
        "release_id,run_id,game_id,market_snapshot_id,predicted_spread",
        "rel-pruned,run-pruned,100,sx,-3.5",
        "rel-pruned,run-absent,101,sx-absent,-3.5",
        "rel-a,run-x,100,s1,-3.5",
    ),
}


def _market_export(tmp_path: Path) -> Path:
    root = tmp_path / "serving"
    (root / "production").mkdir(parents=True)
    files = []
    for name, text in EXPORT_FILES.items():
        data = text.encode()
        (root / "production" / f"{name}.csv").write_bytes(data)
        files.append(
            {
                "relative_path": f"production/{name}.csv",
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "schema": "serving_row_export_manifest_v1",
                "export_id": "export-x",
                "files": files,
            }
        )
    )
    return root


def test_unresolved_links_are_counted_by_cause_and_none_is_dropped() -> None:
    tables = _market_tables()
    tables["season_release_prediction_market_selections"] = [
        _selection("run-x", "100", "q1"),  # resolves
        _selection("run-unknown", "100", "q1"),  # forecast_not_in_ledger
        _selection("run-x", "100", "q-missing", "total"),  # market_row_missing
        _selection("run-dup", "100", "q1"),  # ambiguous_forecast_identity
    ]
    tables["season_release_predictions"] = []
    forecasts = [_fc("run-x", "100", t) for t in ("spread", "total")]
    forecasts += [_fc("run-dup", "100", "spread", m) for m in ("1.0", "2.0")]

    result = market_events(
        FakeCursor(tables), POLICY, forecast_ids=forecast_index(forecasts)
    )

    causes = result.receipts["lineage_unresolved_by_cause"]
    assert set(causes) == UNRESOLVED_CAUSES
    assert causes == {
        "forecast_not_in_ledger": 1,
        "market_row_missing": 1,
        "release_pruned_without_export": 0,
        "ambiguous_forecast_identity": 1,
    }
    assert result.receipts["lineage_links_total"] == 4
    assert result.receipts["lineage_attestations"] == 1


def test_pruned_release_resolves_through_export_and_absent_snapshot_stays_counted(
    tmp_path: Path,
) -> None:
    forecasts = [_fc("run-pruned", "100", "spread"), _fc("run-absent", "101", "spread")]
    forecasts += [_fc("run-pruned", "100", "total"), _fc("run-absent", "101", "total")]

    result = market_events(
        FakeCursor(_market_tables()),
        POLICY,
        forecast_ids=forecast_index(forecasts),
        export_dir=_market_export(tmp_path),
    )

    causes = result.receipts["lineage_unresolved_by_cause"]
    assert causes["release_pruned_without_export"] == 2  # run-absent, both targets
    lineage = [e for e in result.events if e.event_type == "source_attestation"]
    exported = [e for e in lineage if "export" in e.payload["details"]["sources"]]
    assert len(exported) == 3  # selection spread, snapshot spread and total
    assert {e.payload["details"]["releases"] for e in exported} == {"rel-pruned"}
    quote_ids = {
        e.payload["quote_id"]
        for e in result.events
        if e.event_type == "market_snapshot_recorded"
    }
    assert {"qx", "sx"} <= quote_ids
    assert result.receipts["export"]["releases_from_export"] == 1
    merge_streams(result.events, forecasts)


def test_equal_quote_in_neon_and_export_is_one_event(tmp_path: Path) -> None:
    export = _market_export(tmp_path)
    tables = _market_tables()
    tables["season_release_market_quotes"] = [_quote("rel-b", "qx", "-3.0")]

    result = market_events(FakeCursor(tables), POLICY, export_dir=export)

    assert (
        sum(
            1
            for e in result.events
            if e.event_type == "market_snapshot_recorded"
            and e.payload["quote_id"] == "qx"
        )
        == 1
    )


def test_ambiguous_forecast_identity_is_never_resolved_arbitrarily() -> None:
    forecasts = [_fc("run-x", "100", "spread", m) for m in ("1.0", "2.0")]

    result = market_events(
        FakeCursor(_market_tables()),
        POLICY,
        forecast_ids=forecast_index(forecasts),
    )

    assert (
        result.receipts["lineage_unresolved_by_cause"]["ambiguous_forecast_identity"]
        == 2
    )  # selection spread and snapshot spread
    assert not [e for e in result.events if e.event_type == "source_attestation"]


def test_lineage_lists_every_source_release_on_one_attestation() -> None:
    tables = _market_tables()
    for name in (
        "season_release_market_quotes",
        "season_release_prediction_market_selections",
    ):
        tables[name] = [
            {**r, "release_id": rel} for r in tables[name] for rel in ("rel-a", "rel-b")
        ]
    tables["season_release_predictions"] = []

    result = market_events(
        FakeCursor(tables),
        POLICY,
        forecast_ids=forecast_index([_fc("run-x", "100", "spread")]),
    )

    lineage = [e for e in result.events if e.event_type == "source_attestation"]
    assert len(lineage) == 1
    assert lineage[0].payload["details"]["releases"] == "rel-a,rel-b"
    merge_streams(result.events, [_fc("run-x", "100", "spread")])


def test_export_outcome_and_preview_files_are_never_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    export = _market_export(tmp_path)
    for name in ("season_release_prediction_grades", "season_release_history"):
        (export / "production" / f"{name}.csv").mkdir()  # a read would raise
    (export / "preview").mkdir()
    (export / "preview" / "season_release_market_quotes.csv").mkdir()
    opened: list[str] = []
    real = releases_mod.read_local_file

    def spy(path):
        opened.append(Path(path).parent.name + "/" + Path(path).name)
        return real(path)

    monkeypatch.setattr(releases_mod, "read_local_file", spy)

    market_events(FakeCursor(_market_tables()), POLICY, export_dir=export)

    assert {o for o in opened if o.startswith("production/")} == {
        f"production/{n}.csv" for n in EXPORT_FILES
    }
    assert not [o for o in opened if "preview" in o or "grade" in o or "history" in o]


def test_export_file_with_wrong_digest_is_refused(tmp_path: Path) -> None:
    export = _market_export(tmp_path)
    (export / "production" / "season_release_market_quotes.csv").write_text("tampered")

    with pytest.raises(HistoryValidationError):
        market_events(FakeCursor(_market_tables()), POLICY, export_dir=export)


def test_legacy_dir_is_read_for_snapshot_links_only(tmp_path: Path) -> None:
    legacy = _legacy_export(tmp_path)

    result = market_events(FakeCursor(_market_tables()), POLICY, legacy_dir=legacy)

    assert result.receipts["legacy_dir_links"] == 3
    assert "legacy.predictions" in result.receipts["dataset_digests"]
    json.dumps(dict(result.receipts))

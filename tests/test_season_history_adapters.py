"""Behavior tests for the outcome-blind Stage 3 adapters (synthetic fixtures only)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from cks_picks_cfb.season.archive.coverage_lake import DenySet
from cks_picks_cfb.season.archive.legacy_forecasts import (
    ALLOWED_COLUMNS,
    METADATA_SCHEMA,
    TABLES,
    assemble_export,
    write_export_dir,
)
from cks_picks_cfb.season.history import (
    HistoryForbiddenReadError,
    HistoryReadPolicy,
    HistoryValidationError,
    LedgerState,
    build_forecast_recorded,
    build_source_attestation,
    forbidden_text_reasons,
)
from cks_picks_cfb.season.history.adapters import (
    EventStreamFile,
    forecast_index,
    merge_streams,
)
from cks_picks_cfb.season.history.adapters.bundles import (
    BundleRef,
    IdentityBundle,
    IdentityBundleSet,
)
from cks_picks_cfb.season.history.adapters.catalog import catalog_events
from cks_picks_cfb.season.history.adapters.legacy import legacy_events
from cks_picks_cfb.season.history.adapters.markets import market_events
from cks_picks_cfb.season.history.adapters.reads import project_csv, read_table
from cks_picks_cfb.season.history.adapters.releases import (
    ReleaseInfo,
    release_events,
)
from cks_picks_cfb.season.history.adapters.schedule import schedule_events

POLICY = HistoryReadPolicy(held=DenySet(["lake/predictions/week09/served.parquet"]))
MODEL_SHA = "ab" * 32


# ------------------------------------------------------------------ legacy fixtures


def _copy_blob(table: str, rows: list[dict[str, str | None]]) -> bytes:
    cols = ALLOWED_COLUMNS[table]
    return b"".join(
        (
            "\t".join(r.get(c) if r.get(c) is not None else "\\N" for c in cols) + "\n"
        ).encode()
        for r in rows
    )


def _legacy_export(
    tmp_path: Path, *, season: str = "2025", evidence_class: str = "legacy"
) -> Path:
    runs = [
        {"run_id": "run-1", "season": season, "week": "1", "state": "scored",
         "model_id": "model-a", "system_name": "S", "evidence_class": evidence_class,
         "frozen_at": "2025-08-30 10:00:00+00"},
        {"run_id": "run-2", "season": season, "week": "1", "state": "scored",
         "model_id": "model-b", "system_name": "S", "evidence_class": "legacy"},
    ]  # fmt: skip
    games = [{"game_id": "10", "season": season}, {"game_id": "11", "season": season}]

    def pred(run: str, game: str, sd: str | None) -> dict[str, str | None]:
        return {
            "run_id": run, "game_id": game, "predicted_spread": "-3.5000",
            "predicted_total": "50.25", "predicted_spread_std_dev": sd,
            "predicted_total_std_dev": sd, "spread_lean": "home", "total_lean": "over",
            "high_confidence": "f", "high_confidence_eligible": "f",
            "home_completed_games": "0", "away_completed_games": "0",
            "regime": "preseason",
        }  # fmt: skip

    preds = [
        pred("run-1", "10", None),
        pred("run-1", "11", "12.5"),
        pred("run-2", "10", None),
    ]
    blobs = {
        "prediction_runs": _copy_blob("prediction_runs", runs),
        "games": _copy_blob("games", games),
        "predictions": _copy_blob("predictions", preds),
    }
    counts = {"prediction_runs": 2, "games": 2, "predictions": 3}
    metadata = json.dumps(
        {
            "schema": METADATA_SCHEMA,
            "counts": {"physical_rows": counts},
            "tables": {t: {"columns": list(ALLOWED_COLUMNS[t])} for t in TABLES},
        },
        sort_keys=True,
    ).encode()
    out = tmp_path / "export"
    write_export_dir(assemble_export(blobs, counts, metadata), out)
    return out


def test_legacy_maps_one_forecast_per_row_and_target_without_dedupe(
    tmp_path: Path,
) -> None:
    result = legacy_events(_legacy_export(tmp_path), POLICY)

    forecasts = [e for e in result.events if e.event_type == "forecast_recorded"]
    assert (
        len(forecasts) == 6
    )  # 3 prediction rows x 2 targets, run-1 and run-2 both kept
    assert {e.payload["run_ref"] for e in forecasts} == {"run-1", "run-2"}
    assert {e.payload["target"] for e in forecasts} == {"spread", "total"}
    assert result.receipts["counts_reconcile"] is True
    assert result.receipts["observed_counts"]["unique_prediction_games"] == 2


def test_legacy_missing_std_dev_stays_null_and_forecast_is_kept(tmp_path: Path) -> None:
    result = legacy_events(_legacy_export(tmp_path), POLICY)

    nulls = [
        e for e in result.events
        if e.event_type == "forecast_recorded" and e.payload["values"]["std_dev"] is None
    ]  # fmt: skip
    assert len(nulls) == 4
    assert all(e.payload["values"]["mean"] for e in nulls)
    assert result.receipts["forecast_event_counts"]["spread_without_std_dev"] == 2


def test_legacy_forecasts_are_reconstructed_not_displayable_with_frozen_cutoff(
    tmp_path: Path,
) -> None:
    result = legacy_events(_legacy_export(tmp_path), POLICY)

    attestations = [e for e in result.events if e.event_type == "source_attestation"]
    assert len(attestations) == 6
    assert {(a.payload["axis"], a.payload["status"]) for a in attestations} == {
        ("publication", "RECONSTRUCTED")
    }
    assert {a.payload["details"]["displayable"] for a in attestations} == {"false"}
    frozen = {
        e.payload["values"]["frozen_at"]
        for e in result.events
        if e.event_type == "forecast_recorded" and e.payload["run_ref"] == "run-1"
    }
    assert frozen == {"2025-08-30 10:00:00+00"}


def test_legacy_live_evidence_class_never_yields_reproducibility_attestation(
    tmp_path: Path,
) -> None:
    live = legacy_events(
        _legacy_export(tmp_path / "a", season="2026", evidence_class="live"), POLICY
    )

    axes = {
        e.payload["axis"] for e in live.events if e.event_type == "source_attestation"
    }
    statuses = {
        e.payload["status"] for e in live.events if e.event_type == "source_attestation"
    }
    assert axes == {"publication"}
    assert statuses == {"RECONSTRUCTED"}


def test_legacy_events_replay_cleanly_and_are_deterministic(tmp_path: Path) -> None:
    export = _legacy_export(tmp_path)
    first = legacy_events(export, POLICY).events
    second = legacy_events(export, POLICY).events

    assert first == second
    LedgerState().apply_all(merge_streams(first))


def test_legacy_blob_key_in_held_set_is_refused(tmp_path: Path) -> None:
    export = _legacy_export(tmp_path)
    manifest = json.loads((export / "manifest.json").read_bytes())
    held = DenySet(
        [
            f"sources/legacy-neon-forecasts/blobs/sha256/{manifest['tables']['games']['sha256']}"
        ]
    )

    with pytest.raises(HistoryForbiddenReadError):
        legacy_events(export, HistoryReadPolicy(held=held))


# ------------------------------------------------------------------ bundle fixtures


def _bundle(
    bundle_id: str, run_id: str = "season-2026-run", mean: str = "-3.5"
) -> IdentityBundle:
    ref = BundleRef(
        bundle_id, run_id, 2026, MODEL_SHA, "cd" * 32, {"as_of": "2026-09-01"}
    )
    predictions = pd.DataFrame(
        {
            "season": [2026, 2026],
            "game_id": [100, 100],
            "target": ["margin", "total"],
            "mean": [float(mean), 51.0],
            "variance": [100.0, 120.5],
            "week": [1, 1],
        }
    )
    schedule = pd.DataFrame(
        {
            "season": [2026],
            "week": [1],
            "game_id": [100],
            "home_team": ["A"],
            "away_team": ["B"],
            "kickoff_utc": ["2026-09-05T16:00:00Z"],
            "population": ["fbs_fbs"],
            "season_type": ["regular"],
        }
    )
    return IdentityBundle(ref, schedule, predictions)


def test_same_run_in_two_bundles_is_one_forecast_and_two_attestations() -> None:
    result = release_events(
        IdentityBundleSet((_bundle("b1"), _bundle("b2")), 0), POLICY
    )

    forecasts = [e for e in result.events if e.event_type == "forecast_recorded"]
    attestations = [e for e in result.events if e.event_type == "source_attestation"]
    assert len(forecasts) == 2  # spread and total, not 4
    assert len(attestations) == 4
    assert {a.payload["locator"] for a in attestations} == {
        "archive:b1/predictions",
        "archive:b2/predictions",
    }
    assert result.receipts["stats"]["forecasts_in_several_bundles"] == 2


def test_axes_stay_separate_and_never_merge() -> None:
    result = release_events(
        IdentityBundleSet((_bundle("b1"),), 0),
        POLICY,
        original_reproducibility={
            ("season-2026-run", "100"): ("freeze:receipt-1", None)
        },
    )

    pairs = {
        (e.payload["axis"], e.payload["status"])
        for e in result.events
        if e.event_type == "source_attestation"
    }
    assert pairs == {
        ("reproducibility", "VERIFIED_EQUIVALENT_COPY"),
        ("reproducibility", "ORIGINAL_PUBLISHED"),
    }


def test_divergent_content_under_one_key_is_kept_and_flagged_as_conflict() -> None:
    result = release_events(
        IdentityBundleSet((_bundle("b1"), _bundle("b2", mean="-4.5")), 0), POLICY
    )

    merged = merge_streams(result.events)

    assert [e.event_type for e in merged].count("conflict") == 1
    LedgerState().apply_all(merged)


ACTIVATED_RELEASES = (
    "release_id,environment,status,activated_at\n"
    "production-rel,production,superseded,2026-09-01T00:00:00Z\n"
)


def _export_dir(
    tmp_path: Path,
    csv_text: str,
    *,
    pin: str | None = None,
    releases_csv: str | None = ACTIVATED_RELEASES,
) -> Path:
    root = tmp_path / "serving"
    (root / "production").mkdir(parents=True)
    data = csv_text.encode()
    (root / "production" / "season_release_predictions.csv").write_bytes(data)
    files = [
        {
            "relative_path": "production/season_release_predictions.csv",
            "sha256": pin or hashlib.sha256(data).hexdigest(),
        }
    ]
    if releases_csv is not None:
        rel_data = releases_csv.encode()
        (root / "production" / "season_releases.csv").write_bytes(rel_data)
        files.append(
            {
                "relative_path": "production/season_releases.csv",
                "sha256": hashlib.sha256(rel_data).hexdigest(),
            }
        )
    manifest = {
        "schema": "serving_row_export_manifest_v1",
        "export_id": "export-x",
        "export_date": "2026-12-13",
        "files": files,
    }
    (root / "manifest.json").write_text(json.dumps(manifest))
    return root


CSV_WITH_OUTCOME = (
    "release_id,run_id,game_id,predicted_spread,predicted_total,predicted_spread_std_dev,"
    "predicted_total_std_dev,market_snapshot_id,result,home_points\n"
    "production-rel,season-2026-run,100,-3.5,51.0,10.0,11.0,snap-1,WINSENTINEL,777\n"
    "production-rel,season-2026-other,200,-1.0,40.0,,,,WINSENTINEL,888\n"
)


def test_csv_export_publication_attests_bundle_forecast_and_adds_csv_only_forecast(
    tmp_path: Path,
) -> None:
    result = release_events(
        IdentityBundleSet((_bundle("b1"),), 0),
        POLICY,
        serving_export_dir=_export_dir(tmp_path, CSV_WITH_OUTCOME),
        release_info={"production-rel": ReleaseInfo("2026", MODEL_SHA)},
    )

    forecasts = [e for e in result.events if e.event_type == "forecast_recorded"]
    publication = [
        e for e in result.events
        if e.event_type == "source_attestation" and e.payload["axis"] == "publication"
    ]  # fmt: skip
    assert len(forecasts) == 4  # bundle spread+total, csv-only spread+total
    assert len(publication) == 4
    assert {p.payload["status"] for p in publication} == {"ORIGINAL_PUBLISHED"}
    assert (
        "WINSENTINEL"
        not in b"".join(e.to_canonical_bytes() for e in result.events).decode()
    )
    assert "777" not in json.dumps(dict(result.receipts))


def test_csv_publication_without_release_state_is_not_verified(
    tmp_path: Path,
) -> None:
    result = release_events(
        IdentityBundleSet((), 0),
        POLICY,
        serving_export_dir=_export_dir(tmp_path, CSV_WITH_OUTCOME, releases_csv=None),
        release_info={"production-rel": ReleaseInfo("2026", MODEL_SHA)},
    )

    publication = [
        e for e in result.events
        if e.event_type == "source_attestation" and e.payload["axis"] == "publication"
    ]  # fmt: skip
    assert {p.payload["status"] for p in publication} == {"NOT_VERIFIED"}
    assert {p.payload["details"]["provenance_gap"] for p in publication} == {
        "release_row_missing"
    }


def test_outcome_column_in_csv_is_refused_and_projection_never_holds_it() -> None:
    data = CSV_WITH_OUTCOME.encode()

    with pytest.raises(HistoryForbiddenReadError):
        list(
            project_csv(
                POLICY, "season_release_predictions", data, ["run_id", "result"]
            )
        )
    rows = list(
        project_csv(POLICY, "season_release_predictions", data, ["run_id", "game_id"])
    )

    assert rows == [
        {"game_id": "100", "run_id": "season-2026-run"},
        {"game_id": "200", "run_id": "season-2026-other"},
    ]
    assert all("WINSENTINEL" not in "".join(r.values()) for r in rows)


def test_csv_digest_mismatch_with_manifest_is_refused(tmp_path: Path) -> None:
    with pytest.raises(HistoryValidationError):
        release_events(
            IdentityBundleSet((), 0),
            POLICY,
            serving_export_dir=_export_dir(tmp_path, CSV_WITH_OUTCOME, pin="0" * 64),
            release_info={},
        )


def test_release_events_are_deterministic_and_carry_no_wall_clock() -> None:
    bundles = IdentityBundleSet((_bundle("b2"), _bundle("b1")), 0)

    first = release_events(bundles, POLICY)
    second = release_events(bundles, POLICY)

    assert [e.event_id for e in first.events] == [e.event_id for e in second.events]
    text = "".join(e.to_canonical_bytes().decode() for e in first.events)
    assert "2026-09-01" not in text  # the bundle as_of lives in receipts only
    assert first.receipts["bundle_as_of"] == {"b1": "2026-09-01", "b2": "2026-09-01"}
    assert not forbidden_text_reasons(text)


# ------------------------------------------------------------------ Neon fakes


class FakeCursor:
    """Answers ``SELECT col::text AS col ... FROM table`` from prepared dict rows."""

    def __init__(self, tables: dict[str, list[dict[str, str | None]]]) -> None:
        self.tables, self.queries, self._rows = tables, [], []

    def execute(self, query: str) -> None:
        self.queries.append(query)
        cols = re.findall(r" AS (\w+)", query)
        table = query.rsplit(" FROM ", 1)[1].strip()
        self._rows = [tuple(r.get(c) for c in cols) for r in self.tables.get(table, [])]

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows


def _quote(
    release: str | None, quote_id: str, spread: str, **extra: str | None
) -> dict[str, str | None]:
    row: dict[str, str | None] = {
        "quote_id": quote_id, "game_id": "100", "provider": "bookA",
        "captured_at": "2026-09-04T12:00:00.000000Z", "spread": spread, "total": None,
        "source_capture_id": "cap-1", "home_spread_price": "-110", "away_spread_price": "-110",
        "over_price": None, "under_price": None,
        "quote_updated_at": "2026-09-04T12:00:05.000000Z", "source_event_id": None,
    }  # fmt: skip
    if release:
        row["release_id"] = release
    return {**row, **extra}


def _market_tables() -> dict[str, list[dict[str, str | None]]]:
    return {
        "season_release_market_quotes": [_quote("rel-a", "q1", "-3.0")],
        "season_release_market_snapshots": [
            {
                "release_id": "rel-a",
                "snapshot_id": "s1",
                "game_id": "100",
                "captured_at": "2026-09-04T12:00:00.000000Z",
                "spread": "-3.0",
                "total": None,
                "spread_rule": "median",
                "total_rule": None,
                "spread_provider_count": "1",
                "total_provider_count": "0",
                "source_quote_ids": '["q1"]',
                "policy_version": "p1",
            }
        ],  # fmt: skip
        "season_release_market_snapshot_quotes": [
            {
                "release_id": "rel-a",
                "snapshot_id": "s1",
                "quote_id": "q1",
                "target": "spread",
            }
        ],
        "season_release_prediction_market_selections": [
            {
                "release_id": "rel-a",
                "run_id": "run-x",
                "game_id": "100",
                "target": "spread",
                "snapshot_id": "s1",
                "quote_id": "q1",
                "policy_version": "p1",
            }
        ],  # fmt: skip
        "season_release_predictions": [
            {
                "release_id": "rel-a",
                "run_id": "run-x",
                "game_id": "100",
                "market_snapshot_id": "s1",
            }
        ],
        "market_quotes": [_quote(None, "lq1", "7.50")],
    }


def _forecast_ids() -> dict[tuple[str, str, str], tuple[str, ...]]:
    events = [
        build_forecast_recorded(
            season="2026",
            game_id="100",
            target=t,
            model_id="m",
            model_version=None,
            run_ref="run-x",
            values={"mean": "1.0"},
        )  # fmt: skip
        for t in ("spread", "total")
    ]
    return forecast_index(events)


def test_market_snapshot_keeps_source_precision_and_spread_total_keys() -> None:
    cursor = FakeCursor(_market_tables())

    result = market_events(cursor, POLICY)

    quotes = {
        e.payload["quote_id"]: e for e in result.events
        if e.event_type == "market_snapshot_recorded"
    }  # fmt: skip
    assert quotes["q1"].payload["lines"]["spread"] == "-3.0"
    assert quotes["lq1"].payload["lines"]["spread"] == "7.50"
    assert quotes["q1"].payload["fetched_at"] == "2026-09-04T12:00:05.000000Z"
    assert quotes["s1"].payload["provider"] == "snapshot"
    assert quotes["s1"].payload["lines"]["quote_links_spread"] == "q1"
    assert all("::text" in q or "to_char(" in q for q in cursor.queries)


def test_market_lineage_links_known_forecasts_to_exact_quote_events() -> None:
    result = market_events(
        FakeCursor(_market_tables()), POLICY, forecast_ids=_forecast_ids()
    )

    lineage = [e for e in result.events if e.event_type == "source_attestation"]
    quote_event = next(
        e for e in result.events
        if e.event_type == "market_snapshot_recorded" and e.payload["quote_id"] == "q1"
    )  # fmt: skip
    assert {e.payload["axis"] for e in lineage} == {"market_lineage"}
    by_locator = {e.payload["locator"] for e in lineage}
    assert quote_event.event_id in by_locator
    assert {e.payload["details"]["policy"] for e in lineage} == {"p1"}
    assert all(e.payload["digest"] for e in lineage)
    assert result.receipts["lineage_attestations"] == 3  # selection + snapshot x2
    assert sum(result.receipts["lineage_unresolved_by_cause"].values()) == 0


def test_market_quote_with_divergent_content_across_releases_is_scoped_not_lost() -> (
    None
):
    tables = _market_tables()
    tables["season_release_market_quotes"] = [
        _quote("rel-a", "q1", "-3.0"),
        _quote("rel-b", "q1", "-3.5"),
    ]

    result = market_events(FakeCursor(tables), POLICY)

    ids = {
        e.payload["quote_id"] for e in result.events
        if e.event_type == "market_snapshot_recorded" and e.payload["provider"] == "bookA" and e.payload["quote_id"] != "lq1"
    }  # fmt: skip
    assert {"rel-a/q1", "rel-b/q1"} <= ids
    assert result.receipts["scoped_quote_ids"] == 2


def test_market_equal_quote_in_two_releases_is_one_event() -> None:
    tables = _market_tables()
    tables["season_release_market_quotes"] = [
        _quote("rel-a", "q1", "-3.0"),
        _quote("rel-b", "q1", "-3.0"),
    ]

    result = market_events(FakeCursor(tables), POLICY)

    assert sum(
        1 for e in result.events
        if e.event_type == "market_snapshot_recorded" and e.payload["quote_id"] == "q1"
    ) == 1  # fmt: skip


@pytest.mark.parametrize(
    "table",
    [
        "prediction_grades",
        "season_release_prediction_grades",
        "game_results",
        "season_release_game_results",
        "game_outcomes",
        "season_release_history",
        "public.prediction_grades",
        "not_allowlisted",
    ],
)
def test_forbidden_tables_are_refused_before_any_sql(table: str) -> None:
    cursor = FakeCursor({})

    with pytest.raises(HistoryForbiddenReadError):
        read_table(cursor, POLICY, table, ["run_id"])

    assert cursor.queries == []


def test_outcome_and_wildcard_columns_are_refused_before_any_sql() -> None:
    cursor = FakeCursor({})
    for columns in (["result"], ["*"], [], ["run_id", "home_points"]):
        with pytest.raises(HistoryForbiddenReadError):
            read_table(cursor, POLICY, "season_release_predictions", columns)
    assert cursor.queries == []


# ------------------------------------------------------------------ catalog


def _catalog_tables() -> dict[str, list[dict[str, str | None]]]:
    return {
        "season_releases": [
            {
                "release_id": "production-season-2026-a",
                "season": "2026",
                "environment": "production",
                "status": "active",
                "model_manifest_sha256": MODEL_SHA,
            },
            {
                "release_id": "production-season-2026-b",
                "season": "2026",
                "environment": "production",
                "status": "superseded",
                "model_manifest_sha256": MODEL_SHA,
            },
        ],  # fmt: skip
        "season_release_policies": [
            {
                "environment": "production",
                "season": "2026",
                "enabled": "true",
                "decision_ref": "d1",
            }
        ],
        "ops.activation_history": [
            {
                "activation_id": "1",
                "environment": "production",
                "season": "2026",
                "week": "1",
                "run_id": "season-2026-a",
                "action": "publish",
            },
            {
                "activation_id": "2",
                "environment": "production",
                "season": "2025",
                "week": "1",
                "run_id": "legacy-run",
                "action": "publish",
            },
            {
                "activation_id": "3",
                "environment": "production",
                "season": "2025",
                "week": "2",
                "run_id": "gone-run",
                "action": "publish",
            },
        ],  # fmt: skip
    }


def test_catalog_snapshots_are_verbatim_and_dated_with_dispositions() -> None:
    cursor = FakeCursor(_catalog_tables())

    result = catalog_events(
        cursor, POLICY, snapshot_label="2026-12-23",
        bundled=["season-2026-a"], preserved_run_ids=["legacy-run"],
    )  # fmt: skip

    by_table = {e.payload["table"]: e for e in result.events}
    assert by_table["season_releases"].payload["row_count"] == 2
    assert by_table["season_releases"].payload["snapshot_label"] == "2026-12-23"
    assert by_table["ops.activation_history"].event_type == "activation_snapshot"
    dispositions = {
        r["identity"]: (r["disposition"], r["reason"])
        for r in by_table["evidence_disposition"].payload["rows"]
    }
    assert dispositions == {
        "production-season-2026-a": ("bundled", None),
        # a catalog row with no activation pointer, bundle or export proves nothing
        "production-season-2026-b": ("not_verified", "publication_evidence_absent"),
        "legacy-run": ("metadata_only", "pointer_run_preserved_in_legacy_archive"),
        # no positive evidence that the artifact is gone: never irrecoverable
        "gone-run": ("not_verified", "pointer_without_catalog_bundle_or_run"),
    }
    assert not any("season_release_history" in q for q in cursor.queries)
    assert not any("projection_checks" in q or "metadata" in q for q in cursor.queries)


# ------------------------------------------------------------------ schedule


def test_schedule_has_no_unresolved_override_and_labels_population_status() -> None:
    b = _bundle("b1")
    extra = pd.DataFrame(
        {
            "season": [2026], "week": [1], "game_id": [101], "home_team": ["C"],
            "away_team": ["D"], "kickoff_utc": ["2026-09-06T16:00:00Z"],
            "population": ["fbs_fcs"], "season_type": ["postseason"],
        }
    )  # fmt: skip
    b = IdentityBundle(
        b.manifest, pd.concat([b.schedule, extra], ignore_index=True), b.predictions
    )
    cfp = json.dumps(
        {"season": 2026, "games": [{"gameId": 100, "homeTeam": "A", "awayTeam": "B"},
                                   {"gameId": 900, "homeTeam": "E", "awayTeam": "F"}]}
    ).encode()  # fmt: skip

    result = schedule_events(
        IdentityBundleSet((b,), 0),
        (cfp, hashlib.sha256(cfp).hexdigest()),
        population={(2026, 100): {"population": "fbs_fbs", "season_type": "regular"}},
    )

    games = {e.payload["game_id"]: e.payload["fields"] for e in result.events}
    assert games["100"]["population"] == "fbs_fbs"
    assert games["100"]["population_status"] == "registered"
    # not in the registered population: derived from the bundle, never "unresolved"
    assert games["101"]["population"] == "fbs_fcs"
    assert games["101"]["population_status"] == "classification_derived_unverified"
    assert games["101"]["season_type"] == "postseason"
    assert games["900"]["population"] == "cfp_2026"
    assert games["900"]["population_status"] == "cfp_2026_pins_not_verified"
    assert "unresolved" not in {g["population"] for g in games.values()}
    assert {g["universe_incomplete"] for g in games.values()} == {"true"}
    assert result.receipts["cfp_games_overlapping_existing"] == 1
    assert result.receipts["games"] == 3
    assert result.receipts["unit"].startswith("games")


# ------------------------------------------------------------------ streams and merge


def _f(run: str = "r", mean: str = "1.0") -> Any:
    return build_forecast_recorded(
        season="2026", game_id="1", target="spread", model_id="m", model_version=None,
        run_ref=run, values={"mean": mean},
    )  # fmt: skip


def test_event_stream_file_is_byte_identical_regardless_of_input_order(
    tmp_path: Path,
) -> None:
    a, b = _f("r1"), _f("r2")
    att = build_source_attestation(
        forecast_id=a.payload["forecast_id"],
        axis="publication",
        status="X",
        locator="l",
    )
    first, second = (
        EventStreamFile(tmp_path / "a.jsonl"),
        EventStreamFile(tmp_path / "b.jsonl"),
    )

    first.write([att, b, a, a])
    second.write([a, att, b])

    assert first.path.read_bytes() == second.path.read_bytes()
    assert [e.event_id for e in first.read()] == [e.event_id for e in second.read()]


def test_event_stream_read_detects_tamper(tmp_path: Path) -> None:
    stream = EventStreamFile(tmp_path / "s.jsonl")
    stream.write([_f()])
    stream.path.write_bytes(stream.path.read_bytes().replace(b"1.0", b"9.9"))

    with pytest.raises(Exception, match="event_id|logical|identity"):
        stream.read()


def test_merge_orders_forecasts_before_attestations_and_dedupes() -> None:
    a = _f()
    att = build_source_attestation(
        forecast_id=a.payload["forecast_id"],
        axis="publication",
        status="X",
        locator="l",
    )

    merged = merge_streams([att, a], [a])

    assert [e.event_type for e in merged] == ["forecast_recorded", "source_attestation"]
    LedgerState().apply_all(merged)


def test_merge_errors_on_single_valued_logical_key_with_different_event_ids() -> None:
    a = _f()
    one = build_source_attestation(
        forecast_id=a.payload["forecast_id"],
        axis="publication",
        status="X",
        locator="l",
    )
    other = build_source_attestation(
        forecast_id=a.payload["forecast_id"],
        axis="publication",
        status="Y",
        locator="l",
    )

    with pytest.raises(HistoryValidationError, match="divergent"):
        merge_streams([a, one], [other])


def test_merge_errors_on_attestation_without_forecast() -> None:
    orphan = build_source_attestation(
        forecast_id="0" * 64, axis="publication", status="X", locator="l"
    )

    with pytest.raises(HistoryValidationError, match="absent"):
        merge_streams([orphan])


def test_merge_keeps_divergent_forecasts_and_adds_one_conflict() -> None:
    merged = merge_streams([_f(mean="1.0")], [_f(mean="2.0")])

    assert [e.event_type for e in merged] == ["forecast_recorded"] * 2 + ["conflict"]
    assert merge_streams(merged) == merged  # idempotent


def test_runner_refuses_to_start_scoped_but_with_dotenv_enabled() -> None:
    import os
    import subprocess
    import sys

    script = (
        Path(__file__).resolve().parents[1] / "scripts" / "ops" / "history_dry_run.py"
    )
    env = {"PATH": os.environ["PATH"], "CKS_CREDENTIAL_SCOPE": "history-read"}

    proc = subprocess.run(
        [sys.executable, str(script), "--stage", "neon", "--out-dir", "x"],
        env=env, capture_output=True, text=True,
    )  # fmt: skip

    assert proc.returncode == 2
    assert "PYTHON_DOTENV_DISABLED" in proc.stderr

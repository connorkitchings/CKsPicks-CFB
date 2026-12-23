"""Season type, classification-derived population and CFP identity projection (Step 1.4)."""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pandas as pd
import pytest

from cks_picks_cfb.season.archive import coverage as cov
from cks_picks_cfb.season.archive import coverage_sources as src
from tests.coverage_fixtures import schedule_row

LEAK_VALUES = (31, 21, 43.75, "win", 2.121997306755827, 52.41582415064426, -1.5)


def bundle_set(frame: pd.DataFrame) -> SimpleNamespace:
    bundle = SimpleNamespace(manifest=SimpleNamespace(bundle_id="b1"), schedule=frame)
    return SimpleNamespace(bundles=(bundle,))


def classified_frame() -> pd.DataFrame:
    def row(game_id: int, home: str | None, away: str | None, **extra):
        return (
            schedule_row((2026, game_id), 3, f"H{game_id}", f"A{game_id}")
            | {
                "home_classification": home,
                "away_classification": away,
                "season_type": "Regular",
            }
            | extra
        )

    return pd.DataFrame(
        [
            row(1, "fbs", "fbs"),
            row(2, "fbs", "fcs"),
            row(3, "fcs", "fcs"),
            row(4, "fbs", None),
        ]
    ).drop(columns=["population"])


def cfp_payload(**game_extra) -> tuple[bytes, str]:
    games = [
        {
            "gameId": 401,
            "homeTeam": "BYU",
            "awayTeam": "Indiana",
            "startDate": "2026-12-19T01:00:00+00:00",
            "neutralSite": False,
            "round": 1,
            "homePoints": 31,
            "awayPoints": 21,
            "spreadResult": "win",
            "totalLine": 43.75,
            "homeTeamSpreadLine": -1.5,
            "predictedSpread": 2.121997306755827,
            "predictedTotal": 52.41582415064426,
        }
        | game_extra,
        {"gameId": None, "homeTeam": "TBD", "awayTeam": "TBD"},
    ]
    doc = {
        "season": 2026,
        "games": games,
        "provenance": {"revisionSha256": "a" * 64, "modelSha256": "b" * 64},
    }
    payload = json.dumps(doc).encode()
    return payload, hashlib.sha256(payload).hexdigest()


def test_season_type_is_emitted_and_defaults_to_none() -> None:
    typed = cov.ScheduleVersion(
        "v", [schedule_row((2026, 1), 1, "A", "B", season_type="Postseason")]
    )
    plain = cov.ScheduleVersion("v", [schedule_row((2025, 2), 1, "C", "D")])
    games = cov.build_game_universe([typed, plain]).games
    assert games[(2026, 1)].season_type == "postseason"
    assert games[(2025, 2)].season_type is None


def test_classification_derives_population_and_counts_exclusions() -> None:
    versions, diag = src.bundle_schedule_versions_with_diagnostics(
        bundle_set(classified_frame())
    )
    pops = {r["game_id"]: r["population"] for r in versions[0].rows}
    assert pops == {1: "fbs_fbs", 2: "fbs_fcs", 4: "unresolved"}
    assert diag == {
        "excluded_non_fbs_games": {"schedule@b1": 1},
        "excluded_non_fbs_total": 1,
    }
    assert src.bundle_schedule_versions(bundle_set(classified_frame()))[0].rows == (
        versions[0].rows
    )


def test_classification_wins_over_the_population_map() -> None:
    versions = src.bundle_schedule_versions(
        bundle_set(classified_frame()), {(2026, 1): "fbs_fcs"}
    )
    assert {r["game_id"]: r["population"] for r in versions[0].rows}[1] == "fbs_fbs"


def test_all_non_fbs_bundle_yields_empty_version_with_count() -> None:
    frame = classified_frame().iloc[[2]]
    versions, diag = src.bundle_schedule_versions_with_diagnostics(bundle_set(frame))
    assert len(versions[0].rows) == 0
    assert diag["excluded_non_fbs_total"] == 1


def test_without_classifications_population_falls_back_to_unresolved() -> None:
    frame = classified_frame().drop(
        columns=["home_classification", "away_classification"]
    )
    versions, diag = src.bundle_schedule_versions_with_diagnostics(bundle_set(frame))
    assert {r["population"] for r in versions[0].rows} == {"unresolved"}
    assert diag["excluded_non_fbs_total"] == 0
    mapped = src.bundle_schedule_versions(bundle_set(frame), {(2026, 1): "fbs_fbs"})
    assert mapped[0].rows[0]["population"] == "fbs_fbs"


def test_forecast_season_stays_universe_incomplete_with_classifications() -> None:
    versions = src.bundle_schedule_versions(bundle_set(classified_frame()))
    assert versions[0].rows  # classifications present
    flagged = src.forecast_universe_incomplete({2025: "other"})
    assert flagged[2026] == src.FORECAST_UNIVERSE_INCOMPLETE_REASON
    assert "not independently established" in flagged[2026]
    assert flagged[2025] == "other"
    keep = src.forecast_universe_incomplete({2026: "kept"})
    assert keep[2026] == "kept"
    universe = cov.build_game_universe(versions)
    doc = cov.build_inventory_document(
        cov.attach_evidence(universe, [], []),
        {},
        universe_incomplete_reasons=flagged,
    )
    assert [n["season"] for n in doc["universe_status"]["not_verified_seasons"]] == [
        2025,
        2026,
    ]
    assert 2026 not in doc["universe_status"]["verified_seasons"]


def test_cfp_projection_is_allowlisted_and_outcome_blind() -> None:
    payload, digest = cfp_payload()
    version = src.cfp_schedule_version(payload, digest)
    assert len(version.rows) == 1  # entry without an integer gameId is skipped
    universe = cov.build_game_universe([version])
    identity = universe.games[(2026, 401)]
    assert (identity.population, identity.season_type, identity.week) == (
        "cfp_2026",
        "postseason",
        1,
    )
    assert identity.home_team and identity.away_team
    rendered = json.dumps(
        [dict(r) for r in version.rows] + [identity.__dict__], default=str
    )
    for leaked in LEAK_VALUES:
        assert json.dumps(leaked) not in rendered
    for key in ("Points", "Result", "Line", "predicted"):
        assert key not in rendered


def test_cfp_sha_mismatch_and_bad_digest_are_refused() -> None:
    payload, _ = cfp_payload()
    with pytest.raises(src.CoverageSourceError, match="digest_mismatch"):
        src.cfp_schedule_version(payload, "0" * 64)
    with pytest.raises(src.CoverageSourceError, match="expected_digest_invalid"):
        src.cfp_schedule_version(payload, "xyz")


def test_cfp_provenance_is_recorded_as_metadata_only() -> None:
    payload, digest = cfp_payload()
    assert src.cfp_provenance(payload, digest) == {
        "modelSha256": "b" * 64,
        "revisionSha256": "a" * 64,
    }


def test_cfp_overlap_preserves_the_existing_identity() -> None:
    payload, digest = cfp_payload()
    base = cov.build_game_universe(
        [
            cov.ScheduleVersion(
                "bundle",
                [
                    schedule_row((2026, 401), 15, "Bravo", "Alpha", "fbs_fbs"),
                    schedule_row((2026, 7), 2, "C", "D", "fbs_fbs"),
                ],
            )
        ]
    )
    overlay = cov.build_game_universe([src.cfp_schedule_version(payload, digest)])
    merged, overlap = cov.merge_overlay_universe(base, overlay)
    assert overlap == ((2026, 401),)
    assert merged.games[(2026, 401)] == base.games[(2026, 401)]
    assert merged.games[(2026, 401)].population == "fbs_fbs"
    assert set(merged.games) == {(2026, 401), (2026, 7)}
    # a CFP-only game is added
    fresh, none = cov.merge_overlay_universe(cov.build_game_universe([]), overlay)
    assert none == () and fresh.games[(2026, 401)].population == "cfp_2026"


def test_all_scope_reconciles_over_cfp_and_season_types_split() -> None:
    payload, digest = cfp_payload()
    base = cov.build_game_universe(
        [
            cov.ScheduleVersion(
                "v",
                [
                    schedule_row((2026, 1), 3, "A", "B", season_type="regular"),
                    schedule_row(
                        (2026, 2), 3, "C", "D", "fbs_fcs", season_type="regular"
                    ),
                    schedule_row((2026, 3), 3, "E", "F", "unresolved"),
                ],
            )
        ]
    )
    merged, _ = cov.merge_overlay_universe(
        base, cov.build_game_universe([src.cfp_schedule_version(payload, digest)])
    )
    doc = cov.build_inventory_document(cov.attach_evidence(merged, [], []), {})
    totals = doc["universe_totals"]
    assert totals == {
        "all": 4,
        "cfp_2026": 1,
        "fbs_fbs": 1,
        "fbs_fcs": 1,
        "unresolved": 1,
    }
    assert sum(v for k, v in totals.items() if k != "all") == totals["all"]
    assert doc["season_type_counts"]["all"]["2026"] == {
        "none": 1,
        "postseason": 1,
        "regular": 2,
    }
    assert doc["season_type_counts"]["cfp_2026"]["2026"] == {"postseason": 1}

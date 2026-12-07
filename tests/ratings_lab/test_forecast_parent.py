from __future__ import annotations

import copy

import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab.artifacts import canonical_json, sha256
from cks_picks_cfb.ratings_lab.forecast_parent import (
    ForecastParentError,
    build_manifest,
    scoring_rows,
    validate,
    validate_manifest,
    verify_completed_counts,
)

CODE = "a" * 64
INPUTS = {"games": "b" * 64, "ratings": "c" * 64}
PROV = {
    "orientation": "home_minus_away_points",
    "fit_through_season": 2021,
    "parent_sha256": "d" * 64,
}


def _row(game_id, week, home, away, hc, ac, pop, hn, an, kick, **over):
    kick = pd.Timestamp(kick, tz="UTC")
    row = {
        "season": 2022,
        "week": week,
        "game_id": game_id,
        "fold": 2022,
        "fit_through_season": 2021,
        "is_warmup": False,
        "warmup_reason": None,
        "cutoff_utc": kick - pd.Timedelta(hours=30),
        "kickoff_utc": kick,
        "inputs_available_at": kick - pd.Timedelta(hours=40),
        "home_team_id": home,
        "away_team_id": away,
        "home_classification": hc,
        "away_classification": ac,
        "population": pop,
        "home_completed_games": hn,
        "away_completed_games": an,
        "mu_margin": 7.0,
        "mu_total": 55.0,
        "margin_outcome_variance": 200.0,
        "total_outcome_variance": 300.0,
        "mean_components": {"rating": 5.5, "hfa": 2.0, "adj": -0.5},
        "fcs_mean_term": None,
        "fcs_mean_term_applied": 0,
        "fcs_suppressed_reason": None,
        "code_sha256": CODE,
        "input_sha256": sha256(canonical_json(INPUTS)),
    }
    row.update(over)
    return row


def _rows():
    return [
        _row(1, 1, 1, 2, "fbs", "fbs", "fbs_fbs", 0, 0, "2022-09-01T23:00:00"),
        _row(
            2,
            2,
            1,
            9,
            "fbs",
            "fcs",
            "fbs_fcs",
            1,
            0,
            "2022-09-08T23:00:00",
            fcs_mean_term=10.0,
            fcs_mean_term_applied=1,
        ),
        _row(3, 3, 2, 1, "fbs", "fbs", "fbs_fbs", 1, 2, "2022-09-15T23:00:00"),
    ]


def _schedule():
    return pd.DataFrame(
        {
            "season": [2022] * 3,
            "week": [1, 2, 3],
            "game_id": [1, 2, 3],
            "home_id": [1, 1, 2],
            "away_id": [2, 9, 1],
            "completed": [True] * 3,
            "start_date": [
                "2022-09-01T23:00:00Z",
                "2022-09-08T23:00:00Z",
                "2022-09-15T23:00:00Z",
            ],
        }
    )


def _manifest(rows, **over):
    m = build_manifest(
        rows,
        producer="test",
        model_id="v5",
        code_sha256=CODE,
        input_sha256=INPUTS,
        fcs_mean_term_provenance=PROV,
        mean_components_additive=True,
    )
    m.update(over)
    return m


def _expect(rows, fragment, manifest=None):
    found = validate(rows, manifest or _manifest(rows)).violations
    assert any(fragment in v for v in found), found


def test_valid_fixture_passes_as_records_and_dataframe():
    rows = _rows()
    validate(rows, _manifest(rows)).raise_if_invalid()
    frame = pd.DataFrame(rows)
    assert validate(frame, _manifest(frame)).ok
    assert _manifest(rows)["rows_sha256"] == _manifest(frame)["rows_sha256"]


def test_raise_if_invalid_lists_violations():
    rows = _rows()
    rows[0]["mu_margin"] = float("nan")
    with pytest.raises(ForecastParentError, match="mu_margin"):
        validate(rows, _manifest(rows)).raise_if_invalid()


def test_duplicate_keys_rejected():
    rows = _rows() + [copy.deepcopy(_rows()[0])]
    _expect(rows, "duplicate key")


def test_late_inputs_and_late_cutoff_rejected():
    rows = _rows()
    rows[0]["inputs_available_at"] = rows[0]["cutoff_utc"] + pd.Timedelta(minutes=1)
    _expect(rows, "late row")
    rows = _rows()
    rows[1]["cutoff_utc"] = rows[1]["kickoff_utc"]
    _expect(rows, "cutoff_utc must be before kickoff_utc")


def test_naive_and_non_utc_timestamps_rejected():
    rows = _rows()
    manifest = _manifest(rows)
    rows[0]["cutoff_utc"] = rows[0]["cutoff_utc"].tz_localize(None)
    _expect(rows, "cutoff_utc must be a timezone-aware UTC", manifest)
    rows = _rows()
    rows[0]["kickoff_utc"] = rows[0]["kickoff_utc"].tz_convert("US/Eastern")
    _expect(rows, "kickoff_utc must be a timezone-aware UTC")


def test_fit_through_season_not_before_season_rejected():
    rows = _rows()
    rows[0]["fit_through_season"] = 2022
    _expect(rows, "fit_through_season must be < season")


@pytest.mark.parametrize("season", [2020, 2026])
def test_forbidden_seasons_rejected(season):
    rows = _rows()
    rows[0]["season"] = season
    _expect(rows, "forbidden")


def test_unknown_classification_rejected():
    rows = _rows()
    rows[0]["home_classification"] = "ii"
    _expect(rows, "classification")


def test_population_disagreement_rejected():
    rows = _rows()
    rows[0]["population"] = "fbs_fcs"
    _expect(rows, "disagrees with classes")


def test_warmup_requires_reason_and_is_excluded_from_scoring():
    rows = _rows()
    rows[0]["is_warmup"] = True
    _expect(rows, "warmup_reason")
    rows[0]["warmup_reason"] = "no earlier fold"
    assert validate(rows, _manifest(rows)).ok
    assert [r["game_id"] for r in scoring_rows(rows)] == [2, 3]
    assert list(scoring_rows(pd.DataFrame(rows))["game_id"]) == [2, 3]


def test_team_reversal_caught_by_schedule_check_even_with_consistent_sign_flip():
    assert verify_completed_counts(_rows(), _schedule()).ok
    rows = _rows()
    r = rows[2]
    r["home_team_id"], r["away_team_id"] = r["away_team_id"], r["home_team_id"]
    r["home_completed_games"], r["away_completed_games"] = 2, 1
    r["mu_margin"] = -7.0
    r["mean_components"] = {"rating": -5.5, "hfa": -2.0, "adj": 0.5}
    assert validate(rows, _manifest(rows)).ok  # internally consistent
    report = verify_completed_counts(rows, _schedule())
    assert any("team reversal" in v for v in report.violations)


def test_missing_fcs_term_without_reason_rejected_and_with_reason_accepted():
    rows = _rows()
    rows[1].update(fcs_mean_term=None, fcs_mean_term_applied=0)
    _expect(rows, "fcs_suppressed_reason")
    rows[1]["fcs_suppressed_reason"] = "no earlier FCS residuals"
    assert validate(rows, _manifest(rows)).ok
    rows[1].update(fcs_mean_term_applied=1, fcs_suppressed_reason=None)
    _expect(rows, "fcs_mean_term must be finite")
    rows[1].update(fcs_mean_term=3.0, fcs_mean_term_applied=2)
    _expect(rows, "applied exactly once")


def test_non_additive_components_rejected_only_when_declared():
    rows = _rows()
    rows[0]["mean_components"] = {"rating": 5.0, "hfa": 1.0}
    _expect(rows, "mean_components sum")
    manifest = _manifest(rows, mean_components_additive=False)
    assert validate(rows, manifest).ok


def test_capped_completed_count_mismatch_against_schedule():
    rows = _rows()
    rows[2]["away_completed_games"] = 1  # true uncapped count is 2
    report = verify_completed_counts(rows, _schedule())
    assert any("away_completed_games" in v for v in report.violations)


def test_fcs_side_counts_reported_unverified_not_failed():
    rows = _rows()
    rows[1]["away_completed_games"] = 99
    report = verify_completed_counts(rows, _schedule())
    assert report.ok
    assert any("away count (FCS side)" in u for u in report.unverified)


def test_hash_disagreements_rejected():
    rows = _rows()
    manifest = _manifest(rows)
    rows[0]["code_sha256"] = "e" * 64
    _expect(rows, "code_sha256", manifest)
    rows = _rows()
    rows[0]["input_sha256"] = "e" * 64
    _expect(rows, "input_sha256", manifest)
    rows = _rows()
    _expect(rows, "rows_sha256", _manifest(rows, rows_sha256="f" * 64))
    rows[0]["mu_total"] = 56.0  # content changed after the manifest was built
    _expect(rows, "rows_sha256", _manifest(_rows()))


def test_manifest_counts_and_structure():
    rows = _rows()
    _expect(rows, "row_count", _manifest(rows, row_count=2))
    _expect(rows, "season_counts", _manifest(rows, season_counts={"2022": 1}))
    good = _manifest(rows)
    assert validate_manifest(good) == []
    for key, bad in [
        ("schema_version", "v0"),
        ("fcs_mean_term_provenance", {**PROV, "orientation": "away_minus_home"}),
        ("fcs_mean_term_provenance", {**PROV, "parent_sha256": "x"}),
        ("input_sha256", {}),
        ("mean_components_additive", "yes"),
        ("code_sha256", "short"),
    ]:
        assert validate_manifest({**good, key: bad}), key
    assert validate_manifest({k: v for k, v in good.items() if k != "producer"})


def test_rows_hash_order_independent_and_nan_as_null():
    rows = _rows()
    rows[0]["fcs_mean_term"] = float("nan")
    forward = _manifest(rows)["rows_sha256"]
    assert forward == _manifest(list(reversed(rows)))["rows_sha256"]
    rows[0]["fcs_mean_term"] = None
    assert forward == _manifest(rows)["rows_sha256"]

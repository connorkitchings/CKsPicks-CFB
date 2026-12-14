from __future__ import annotations

import copy

import pandas as pd
import pytest

from cks_picks_cfb.charts import adjusted_epa as module
from cks_picks_cfb.charts.adjusted_epa import (
    ADJUSTMENT_METHOD,
    adjusted_epa_metric,
)

PLAY = "cfbfastr_epa_per_play"
POSS = "cfbfastr_epa_per_possession"
KEYS = {
    "season",
    "as_of_week",
    "team",
    "role",
    "metric",
    "numerator",
    "denominator",
    "games",
    "raw",
    "venue_correction",
    "neutral",
    "opponent_adjustment",
    "adjusted",
    "adjusted_rank",
    "cohort_size",
    "venue_coefficient",
    "venue_identified",
    "adjustment_method",
}
# (week, game_id, home, away, site, home offense, away offense) in numerator per denominator 10
GAMES = [
    (1, 1, "A", "B", "home", 12.0, 2.0),
    (1, 2, "C", "D", "home", 6.0, -3.0),
    (2, 3, "A", "C", "home", 9.0, 1.0),
    (2, 4, "B", "D", "home", 4.0, -2.0),
    (3, 5, "D", "A", "home", 3.0, 8.0),
    (3, 6, "C", "B", "home", 5.0, 0.0),
]


def _rows(metric=PLAY, games=GAMES, site=None, scale=1.0):
    rows = []
    for week, game, home, away, game_site, hn, an in games:
        for team, opp, num, s in ((home, away, hn, game_site), (away, home, an, None)):
            s = (site or s) or {"home": "away"}[game_site]
            shown = {"home": "home", "away": "away", "neutral": "neutral"}[s]
            allowed = an if team == home else hn
            for role, value in (("offense", num), ("defense", allowed)):
                rows.append(
                    {
                        "season": 2026,
                        "game_id": game,
                        "week": week,
                        "team": team,
                        "opponent": opp,
                        "role": role,
                        "site": shown,
                        "metric": metric,
                        "numerator": value * scale,
                        "denominator": 10.0,
                    }
                )
    return rows


def _run(rows, metric=PLAY, active_week=4):
    return adjusted_epa_metric(
        rows, metric=metric, season=2026, active_week=active_week
    )


def _by(output, week, role="offense"):
    return {
        r["team"]: r for r in output if r["as_of_week"] == week and r["role"] == role
    }


def test_output_keys_and_ordering():
    output = _run(_rows())
    assert all(set(r) == KEYS for r in output)
    assert all(r["adjustment_method"] == ADJUSTMENT_METHOD for r in output)
    order = [(r["as_of_week"], r["role"], r["team"]) for r in output]
    assert order == sorted(order)
    assert {r["as_of_week"] for r in output} == {3, 4}


@pytest.mark.parametrize("metric", [PLAY, POSS])
def test_one_adjustment_call_per_nonempty_window(monkeypatch, metric):
    calls = []
    real = module.adjust_possession_history

    def spy(history):
        calls.append(set(history["measurement_id"]))
        return real(history)

    monkeypatch.setattr(module, "adjust_possession_history", spy)
    _run(_rows(metric), metric=metric, active_week=6)
    # windows: as_of 3 (weeks 1-2), 4, 5, 6 (weeks 1-3); none empty here
    assert calls == [{metric}] * 4
    calls.clear()
    late = [g for g in GAMES if g[0] == 3]
    _run(_rows(metric, late), metric=metric, active_week=3)  # week < 3 is empty
    assert calls == []


@pytest.mark.parametrize("metric", [PLAY, POSS])
def test_identified_venue_moves_neutral_for_both_metrics(metric):
    rows = _by(_run(_rows(metric), metric=metric), 4)
    assert all(r["venue_identified"] for r in rows.values())
    assert rows["A"]["venue_coefficient"] > 0
    assert rows["A"]["venue_correction"] > 0 > rows["B"]["venue_correction"]
    assert rows["A"]["neutral"] == pytest.approx(
        rows["A"]["raw"] - rows["A"]["venue_correction"]
    )


def test_defense_venue_mirrors_the_opposing_offense():
    output = _run(_rows())
    offense, defense = _by(output, 4), _by(output, 4, "defense")
    for team in offense:
        assert offense[team]["venue_correction"] == pytest.approx(
            -defense[team]["venue_correction"]
        )


def test_ranks_and_cohort():
    output = _run(_rows())
    for role, ascending in (("offense", False), ("defense", True)):
        rows = _by(output, 4, role)
        assert {r["cohort_size"] for r in rows.values()} == {4}
        ordered = sorted(
            rows.values(), key=lambda r: r["adjusted"], reverse=not ascending
        )
        assert [r["adjusted_rank"] for r in ordered] == [1, 2, 3, 4]


def test_cohort_counts_only_positive_exposure_teams():
    rows = _rows()
    for r in rows:
        if r["team"] == "D":
            r["denominator"] = 0.0  # D has no exposure in either role
    offense = _by(_run(rows), 4)
    assert "D" not in offense
    assert {r["cohort_size"] for r in offense.values()} == {3}


def test_decomposition_and_raw_pool():
    rows = _rows()
    output = _run(rows, active_week=4)
    frame = pd.DataFrame(rows)
    for r in output:
        assert (
            abs(
                r["raw"]
                - r["venue_correction"]
                - r["opponent_adjustment"]
                - r["adjusted"]
            )
            < 1e-9
        )
        window = frame[
            (frame.week < r["as_of_week"])
            & (frame.team == r["team"])
            & (frame.role == r["role"])
        ]
        assert r["numerator"] == window.numerator.sum()
        assert r["denominator"] == window.denominator.sum()
        assert abs(r["raw"] - window.numerator.sum() / window.denominator.sum()) < 1e-12


def test_future_games_do_not_change_earlier_snapshots():
    base = _run(_rows(), active_week=4)
    future = [(5, 9, "A", "D", "home", 99.0, -99.0)]
    extended = _run(_rows(games=GAMES + future), active_week=4)
    assert extended == base


def test_unidentified_venue_gives_zero_correction_but_still_adjusts():
    output = _run(_rows(site="neutral"))
    for r in output:
        assert r["venue_correction"] == 0
        assert r["venue_identified"] is False
        assert r["venue_coefficient"] == 0
    assert any(abs(r["opponent_adjustment"]) > 1e-3 for r in output)


def test_unsupported_metric_raises():
    with pytest.raises(ValueError, match="unsupported"):
        _run(_rows("ppp"), metric="ppp")


def test_boundary_violations_raise():
    with pytest.raises(ValueError, match="season"):
        adjusted_epa_metric(_rows(), metric=PLAY, season=2025, active_week=3)
    mixed = _rows()
    mixed[0]["metric"] = POSS
    with pytest.raises(ValueError, match="metric"):
        _run(mixed)
    duplicate = _rows()
    duplicate.append(dict(duplicate[0]))
    with pytest.raises(ValueError, match="duplicate"):
        _run(duplicate)
    with pytest.raises(ValueError, match="missing columns"):
        _run([{k: v for k, v in _rows()[0].items() if k != "site"}])


def test_inputs_are_not_mutated():
    rows = _rows()
    snapshot = copy.deepcopy(rows)
    _run(rows)
    assert rows == snapshot
    frame = pd.DataFrame(rows)
    before = frame.copy()
    _run(frame)
    pd.testing.assert_frame_equal(frame, before)

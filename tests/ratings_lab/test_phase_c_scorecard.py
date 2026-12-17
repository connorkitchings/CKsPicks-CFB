"""Synthetic Phase C scorecard. No lab storage needed."""

import json

import numpy as np
import pandas as pd
import pytest

from scripts.research import phase_c_scorecard as score


def _inputs():
    games, states = [], []
    for w in range(1, 21):
        o = 2 + w / 4
        d = 3 - w / 12
        h = 1 if w % 2 == 0 else 0
        for arm in ("a", "r0"):
            for i, direction in ((1, 1), (2, -1)):
                states.append(
                    dict(
                        season=2022,
                        week=w,
                        arm=arm,
                        team_id=i,
                        team=str(i),
                        mu=24,
                        h=1,
                        O=o * direction,
                        D=d * direction,
                        R=(o + d) * direction,
                        completed_games=w - 1,
                        coverage=1,
                        prior_weight=1 / w,
                        sd_O=1,
                        sd_D=1,
                        sd_R=3 / w,
                    )
                )
        home = 24 + o + d + h
        away = 24 - o - d - h
        games.append(
            dict(
                season=2022,
                week=w,
                game_id=w,
                population="fbs_fbs",
                home_id=1,
                away_id=2,
                home_team="1",
                away_team="2",
                neutral=not h,
                home_points=home + (1 if w == 2 else -1 if w == 3 else 0),
                away_points=away,
                a_home=home,
                a_away=away,
                ridge_home=home,
                ridge_away=away,
                ridge_margin=home - away,
                v5_margin=home - away - 0.1,
                p3_margin=12,
                elo_margin=12,
                v5_home=home - 0.1,
                v5_away=away,
                p_a_home=22,
                p_a_away=26,
                control_home=22,
                control_away=26,
                margin_halfwidth_r0=0.5,
                margin_halfwidth_a=0.5,
            )
        )
    return pd.DataFrame(games), pd.DataFrame(states)


def test_full_scorecard_matches_venue_and_both_components():
    games, states = _inputs()
    result, rows = score.evaluate(games, states)
    json.dumps(result, allow_nan=False)
    assert len(rows) == 40
    assert result["selected"] == "r0"
    assert result["disposition"] == "validated"
    assert (rows.loc[rows.neutral, "venue"] == 0).all()
    assert (rows.loc[~rows.neutral, "venue"] == 2).all()
    assert np.allclose(rows.margin, rows.ridge_margin)
    assert (rows.loc[rows.week.eq(1), "prior_gain"] == 0).all()
    assert (rows.loc[rows.week.eq(1), "previous_gain"] == 0).all()
    for own in result["arms"].values():
        assert own["overall"]["coverage_90"] == 0.9
        assert own["overall"]["offense_gain"] > 0
        assert own["overall"]["defense_gain"] > 0
        assert own["early"]["games"] == 4
        assert sum(x["games"] for x in own["by_gap"].values()) == 20
        assert own["overall"]["slope"] == pytest.approx(1, abs=0.02)


def test_guards():
    games, states = _inputs()
    with pytest.raises(ValueError, match="nonfinite"):
        score.evaluate(games, states.iloc[1:])
    with pytest.raises(ValueError, match="parity"):
        score.evaluate(games.assign(a_home=1), states)
    with pytest.raises(ValueError, match="seasons"):
        score.evaluate(games.assign(season=2026), states)
    with pytest.raises(ValueError, match="Postseason"):
        score.evaluate(games.assign(season_type="postseason"), states)
    with pytest.raises(ValueError, match="duplicate"):
        score.evaluate(pd.concat([games, games]), states)
    with pytest.raises(ValueError, match="nonfinite"):
        score.evaluate(games.assign(p3_margin=np.nan), states)


@pytest.mark.parametrize(
    ("passing", "blocked", "expected"),
    [
        ([], False, None),
        (["r0"], False, "r0"),
        (["a"], False, "a"),
        (["r0", "a"], False, "a"),
        (["r0", "a"], True, None),
    ],
)
def test_selection(passing, blocked, expected):
    cell = dict(gain=0.15, block_ci95=[0.01, 0.22], holm_p=0.049)
    assert score._choose(passing, cell, blocked) == expected
    for change in (dict(gain=0.149), dict(block_ci95=[0, 0.2]), dict(holm_p=0.05)):
        assert score._choose(["r0", "a"], cell | change, False) == "r0"


def test_gate_boundaries():
    stats = dict(
        slope=0.85,
        intercept=1,
        bias=-1,
        offense_gain=0.01,
        defense_gain=0.1,
        coverage_90=0.87,
    )
    v5 = {"block_ci95": [-0.249, 0.4]}
    placebo = {"block_ci95": [0.01, 0.4]}
    assert all(score._gates(stats, v5, placebo).values())
    for key, val in dict(
        slope=1.16,
        intercept=-1.01,
        bias=1.1,
        offense_gain=0,
        defense_gain=0,
        coverage_90=0.931,
    ).items():
        assert not all(score._gates(stats | {key: val}, v5, placebo).values())
    assert not all(score._gates(stats, {"block_ci95": [-0.25, 0.4]}, placebo).values())
    assert not all(score._gates(stats, v5, {"block_ci95": [0, 0.4]}).values())


def test_fcs_rows_are_separate():
    games, states = _inputs()
    extra = games.iloc[:1].assign(game_id=100, population="fbs_fcs", away_id=999)
    result, evidence = score.evaluate(pd.concat([games, extra]), states)
    assert result["fbs_fcs"]["games"] == 1
    assert result["fbs_fcs"]["mae"]["r0"]["team"] == 0
    assert result["games"] == 20
    assert not evidence.game_id.eq(100).any()

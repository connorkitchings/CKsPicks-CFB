import json

import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import game_facts as gf


def _game(game_id, home_ls, away_ls, *, season=2022, season_type="regular", **kw):
    home = kw.pop("home_points", None)
    away = kw.pop("away_points", None)
    if home is None and isinstance(home_ls, list):
        home = sum(home_ls)
    if away is None and isinstance(away_ls, list):
        away = sum(away_ls)
    return {
        "season": season,
        "week": 3,
        "game_id": game_id,
        "season_type": season_type,
        "completed": True,
        "home_id": 10 + game_id,
        "away_id": 20 + game_id,
        "home_team": f"H{game_id}",
        "away_team": f"A{game_id}",
        "home_points": home,
        "away_points": away,
        "home_line_scores": json.dumps(home_ls)
        if isinstance(home_ls, list)
        else home_ls,
        "away_line_scores": json.dumps(away_ls)
        if isinstance(away_ls, list)
        else away_ls,
        # Columns that must never reach the output.
        "home_postgame_win_probability": 0.9,
        "home_pregame_elo": 1500,
        "excitement_index": 7.0,
    }


def _outcomes(games):
    return pd.DataFrame(
        [
            {
                "season": g["season"],
                "game_id": g["game_id"],
                "home_points": g["home_points"],
                "away_points": g["away_points"],
            }
            for g in games
        ]
    )


def _plays(spec):
    rows = [
        {"game_id": gid, "period": p, "ppa": 0.1}
        for gid, periods in spec.items()
        for p in periods
    ]
    return pd.DataFrame(rows, columns=["game_id", "period", "ppa"])


def _build(games, plays=None, outcomes=None):
    return gf.build_game_facts(
        pd.DataFrame(games),
        _outcomes(games) if outcomes is None else outcomes,
        _plays({}) if plays is None else plays,
    ).set_index("game_id")


def test_regulation_game_is_verified_with_regulation_margin():
    facts = _build([_game(1, [7, 7, 7, 7], [3, 3, 3, 7])], _plays({1: [1, 2, 3, 4]}))
    row = facts.loc[1]
    assert row.status == "verified" and not row.overtime
    assert row.ot_periods == 0 and row.regulation_margin == 12 == row.final_margin
    assert row.evidence == "line_scores+plays" and row.plays_max_period == 4


def test_single_overtime_uses_tied_regulation_margin():
    facts = _build(
        [_game(1, [7, 7, 7, 7, 6], [7, 7, 7, 7, 3])], _plays({1: [1, 2, 3, 4, 5]})
    )
    row = facts.loc[1]
    assert row.status == "verified" and row.overtime and row.ot_periods == 1
    assert row.regulation_margin == 0 and row.final_margin == 3


def test_multiple_overtimes():
    facts = _build(
        [_game(1, [0, 7, 0, 7, 7, 3, 0], [7, 0, 7, 0, 7, 3, 3])],
        _plays({1: [1, 2, 3, 4, 5, 6, 7]}),
    )
    row = facts.loc[1]
    assert row.status == "verified" and row.ot_periods == 3
    assert row.regulation_margin == 0 and row.final_margin == -3


def test_line_score_sum_mismatch_is_quarantined():
    games = [_game(1, [7, 7, 7, 7], [3, 3, 3, 7], home_points=30)]
    # Both point sources agree on 30, but the line scores sum to 28.
    assert _build(games).loc[1].quarantine_reason == "line_score_sum_mismatch"
    # The two point sources disagree with each other.
    outcomes = _outcomes(games).assign(home_points=28)
    row = _build(games, outcomes=outcomes).loc[1]
    assert row.quarantine_reason == "points_source_disagreement"


def test_nan_and_unparseable_line_scores_are_quarantined():
    games = [
        _game(1, "[7, null, 7, 7]", [3, 3, 3, 3], home_points=21, away_points=12),
        _game(2, "not json", [3, 3, 3, 3], home_points=21, away_points=12),
        _game(3, [7, 7, 7], [3, 3, 3], home_points=21, away_points=9),
    ]
    facts = _build(games)
    assert facts.loc[1].quarantine_reason == "line_scores_unparseable"
    assert facts.loc[2].quarantine_reason == "line_scores_unparseable"
    assert facts.loc[3].quarantine_reason == "line_score_period_count_invalid"


def test_overtime_without_tied_regulation_is_quarantined():
    facts = _build([_game(1, [7, 7, 7, 7, 0], [7, 7, 3, 7, 3])])
    assert facts.loc[1].quarantine_reason == "overtime_without_tied_regulation"


def test_four_period_tie_is_quarantined():
    facts = _build([_game(1, [7, 7, 7, 7], [7, 7, 7, 7])])
    assert facts.loc[1].quarantine_reason == "regulation_game_tied_final"


def test_plays_disagreeing_with_line_scores_are_quarantined():
    games = [
        _game(1, [7, 7, 7, 7], [3, 3, 3, 7]),
        _game(2, [7, 7, 7, 7, 6], [7, 7, 7, 7, 3]),
    ]
    facts = _build(games, _plays({1: [1, 2, 3, 4, 5], 2: [1, 2, 3, 4]}))
    assert facts.loc[1].quarantine_reason == "plays_exceed_line_scores"
    assert facts.loc[2].quarantine_reason == "plays_missing_overtime"


def test_missing_plays_are_line_scores_only_and_still_verified():
    facts = _build([_game(1, [7, 7, 7, 7], [3, 3, 3, 7])])
    assert facts.loc[1].evidence == "line_scores_only"
    assert facts.loc[1].status == "verified"
    assert pd.isna(facts.loc[1].plays_max_period)


def test_missing_certified_final_is_quarantined():
    games = [_game(1, [7, 7, 7, 7], [3, 3, 3, 7])]
    empty = _outcomes(games).iloc[0:0]
    row = _build(games, outcomes=empty).loc[1]
    assert row.quarantine_reason == "missing_certified_final"


@pytest.mark.parametrize(
    ("season", "season_type"),
    [(2020, "regular"), (2026, "regular"), (2022, "postseason")],
)
def test_forbidden_season_and_postseason_are_refused(season, season_type):
    games = [
        _game(1, [7, 7, 7, 7], [3, 3, 3, 7], season=season, season_type=season_type)
    ]
    with pytest.raises(ValueError):
        gf.build_game_facts(pd.DataFrame(games), _outcomes(games), _plays({}))


def test_duplicate_game_keys_are_refused():
    games = [_game(1, [7, 7, 7, 7], [3, 3, 3, 7])] * 2
    with pytest.raises(ValueError, match="duplicate"):
        gf.build_game_facts(pd.DataFrame(games), _outcomes(games[:1]), _plays({}))


def test_output_never_carries_win_probability_elo_or_excitement():
    facts = _build([_game(1, [7, 7, 7, 7], [3, 3, 3, 7])]).reset_index()
    joined = " ".join(facts.columns).casefold()
    assert not any(t in joined for t in ("win_prob", "elo", "excitement"))
    assert set(facts.columns) == set(gf.FACT_COLUMNS)


def test_summary_counts_by_season_and_reason():
    games = [
        _game(1, [7, 7, 7, 7, 6], [7, 7, 7, 7, 3]),
        _game(2, [7, 7, 7, 7], [7, 7, 7, 7]),
        _game(3, [7, 7, 7, 7], [3, 3, 3, 7], season=2023),
    ]
    facts = _build(games).reset_index()
    summary = gf.summarize_facts(facts)
    assert summary["2022"]["games"] == 2 and summary["2022"]["overtime"] == 1
    assert summary["2022"]["quarantine_reasons"] == {"regulation_game_tied_final": 1}
    assert summary["2023"]["verified"] == 1
    assert gf.quarantine_games(facts) == [
        {"season": 2022, "game_id": 2, "reason": "regulation_game_tied_final"}
    ]

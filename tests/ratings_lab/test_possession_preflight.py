"""Fixtures for the V6 F3 possession preflight (coverage and overtime receipt)."""

import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import possession_preflight as preflight


def _game(season: int, week: int, game_id: int, home: str, away: str, day: str):
    return {
        "season": season,
        "week": week,
        "game_id": game_id,
        "kickoff_utc": pd.Timestamp(day, tz="UTC"),
        "home_team": home,
        "away_team": away,
        "home_fbs": True,
        "away_fbs": True,
        "population": "fbs_fbs",
    }


def _games(season: int = 2021) -> pd.DataFrame:
    return pd.DataFrame(
        [
            _game(season, 1, 1, "A", "B", "2021-09-04 17:00"),
            _game(season, 2, 2, "B", "A", "2021-09-11 17:00"),
            _game(season, 3, 3, "A", "B", "2021-09-18 17:00"),
        ]
    )


def _values(games: pd.DataFrame, poisoned: int | None = None) -> pd.DataFrame:
    rows = []
    for game in games.itertuples(index=False):
        for team, opponent, site in (
            (game.home_team, game.away_team, "home"),
            (game.away_team, game.home_team, "away"),
        ):
            for unit in preflight.UNITS:
                row = {
                    "season": game.season,
                    "week": game.week,
                    "game_id": game.game_id,
                    "population": game.population,
                    "team": team,
                    "opponent": opponent,
                    "site": site,
                    "unit": unit,
                    "kickoff_utc": game.kickoff_utc,
                    "finishing_poison": game.game_id == poisoned,
                }
                for measure in preflight.MEASURES:
                    row[f"{measure}_num"] = 4.0 + game.game_id + (team == "A")
                    row[f"{measure}_den"] = 10.0
                    row[f"{measure}_why"] = None
                rows.append(row)
    return pd.DataFrame(rows)


def _rows(games, values) -> pd.DataFrame:
    weekly = preflight.weekly_values(values, games)
    return preflight.usability(preflight.forecast_rows(games), weekly)


def test_empty_history_is_missing_with_its_cause():
    games = _games()
    rows = _rows(games, _values(games))
    week_one = rows.loc[rows.week.eq(1)]
    assert week_one.prior_games.eq(0).all()
    assert not week_one.use_opportunity_creation.any()
    assert week_one.cause_opportunity_creation.eq(preflight.NO_GAME).all()


def test_game_available_after_cutoff_is_excluded():
    games = _games()
    # Week 1 kicks off three hours before week 2's first game: not yet available.
    games.loc[0, "kickoff_utc"] = pd.Timestamp("2021-09-11 14:00", tz="UTC")
    rows = _rows(games, _values(games))
    assert rows.loc[rows.week.eq(2)].prior_games.eq(0).all()
    assert rows.loc[rows.week.eq(3)].prior_games.eq(2).all()


def test_later_game_values_leave_earlier_cutoffs_unchanged():
    games = _games()
    values = _values(games)
    before = preflight.weekly_values(values, games)
    changed = values.copy()
    changed.loc[changed.game_id.eq(3), "opportunity_creation_num"] = 99.0
    after = preflight.weekly_values(changed, games)
    pd.testing.assert_frame_equal(before, after)


def test_both_finishing_rules_differ_on_a_poisoned_window():
    games = _games()
    rows = _rows(games, _values(games, poisoned=1))
    later = rows.loc[rows.week.eq(3)]
    assert later.use_finishing_game_drop.all()
    assert not later.use_finishing_cumulative.any()
    assert later.cause_finishing_cumulative.eq("cumulative_rule").all()


def test_support_needs_pooled_and_band_floors():
    games = _games()
    table = preflight.coverage(_rows(games, _values(games)))
    cell = preflight.support(table)["opportunity_creation:offense"]
    # 4 of 6 rows usable: below the 70% pooled floor, so no band is supported.
    assert cell["pooled_share"] == pytest.approx(4 / 6)
    assert not any(cell["supported_bands"].values())
    assert preflight.support(table)["finishing_game_drop:defense"]["status"] == (
        "coverage_only"
    )


@pytest.mark.parametrize("season", [2020, 2026])
def test_season_guard_refuses(season):
    games = _games(season)
    with pytest.raises(ValueError, match="refused"):
        preflight.forecast_rows(games)
    with pytest.raises(ValueError, match="refused"):
        preflight.weekly_values(_values(games), games)


def _fact(home, away, home_points, away_points):
    return {
        "season": 2022,
        "week": 2,
        "game_id": 9,
        "home_team": "A",
        "away_team": "B",
        "quarantine_reason": "plays_missing_overtime",
        "home_line_scores": home,
        "away_line_scores": away,
        "home_points": home_points,
        "away_points": away_points,
    }


def test_overtime_occurred_from_line_scores():
    assert preflight.overtime_occurred(
        _fact([7, 0, 0, 0, 3], [0, 7, 0, 0, 0], 10, 7)
    ) == ("yes")
    assert preflight.overtime_occurred(_fact([7, 0, 0, 0], [0, 0, 0, 0], 7, 0)) == "no"
    # Extra period without a tied regulation score cannot be decided.
    assert (
        preflight.overtime_occurred(_fact([7, 0, 0, 0, 0], [0, 0, 0, 0, 0], 7, 0))
        == "undetermined"
    )


def test_regulation_recoverable():
    recoverable = preflight.regulation_recoverable
    assert recoverable(_fact([7, 0, 0, 0, 3], [0, 7, 0, 0, 0], 10, 7)) == "yes"
    assert recoverable(_fact([7, 0, 0, 0], [0, 0, 0, 0], 8, 0)) == "no"
    assert recoverable(_fact([7, 0], [0, 0], 7, 0)) == "no"
    assert recoverable(_fact([7, 0, 0, 0, 0], [0, 0, 0, 0, 0], 7, 0)) == "undetermined"


def _plays(periods, play_type="Rush"):
    return pd.DataFrame(
        {"period": periods, "play_type": [play_type] * len(periods), "game_id": 9}
    )


def test_overtime_plays_availability_ignores_administrative_rows():
    def available(*frames):
        names = ("silver_plays", "silver_byplay", "bronze_plays")
        return preflight.overtime_plays_available(
            {n: preflight.play_summary([f]) for n, f in zip(names, frames)}
        )

    regulation = _plays([1, 4])
    admin = pd.concat([regulation, _plays([5], "End Period")])
    assert available(regulation, regulation, _plays([4, 5])) == "yes"
    assert available(regulation, admin, regulation) == "no"
    # A source without the game at all cannot establish absence.
    assert available(regulation, regulation, _plays([])) == "undetermined"


def test_record_keeps_final_score_label_when_overtime_plays_are_missing():
    record = preflight.overtime_record(
        _fact([7, 0, 0, 0, 3], [0, 7, 0, 0, 0], 10, 7),
        {
            "silver_plays": [_plays([1, 4])],
            "silver_byplay": [_plays([1, 4])],
            "bronze_plays": [_plays([1, 4])],
        },
    )
    assert record["overtime_plays_available"] == "no"
    assert record["usable_for"] == {
        "final_score_labels": True,
        "regulation_targets": True,
        "overtime_conditioned_fits": True,
        "play_level_overtime_features": False,
    }


def test_provider_record_captures_are_unwrapped():
    record = {
        "gameId": 9,
        "period": 5,
        "playType": "Rush",
        "offenseScore": 7,
        "defenseScore": 3,
    }
    frame = preflight.normalize_plays(pd.DataFrame({"provider_record": [repr(record)]}))
    assert preflight.play_summary([frame])["overtime_plays"] == 1


def test_values_parity_detects_a_changed_cause():
    values = _values(_games())
    preflight.check_values_parity(values, values.copy())
    changed = values.copy()
    changed.loc[0, "finishing_why"] = "zero_denominator"
    with pytest.raises(AssertionError):
        preflight.check_values_parity(changed, values)


def test_denominators_count_only_fbs_offenses():
    games = _games()
    # FBS team at home in game 2, away in game 3; game 1 stays FBS-vs-FBS.
    for index, fcs_side in ((1, "away"), (2, "home")):
        games.loc[index, f"{fcs_side}_fbs"] = False
        games.loc[index, "population"] = "fbs_fcs"
    values = _values(games)
    values.loc[values.team.eq("B"), "opportunity_creation_den"] = 30.0
    values["starting_field_position_den"] = 10.0
    out = preflight.denominators(values, games)
    assert out["2021:fbs_fbs"]["team_games"] == 2
    fcs = out["2021:fbs_fcs"]
    # Game 2: B is home and FBS. Game 3: B is away and FBS. A is FCS in both.
    assert fcs["team_games"] == 2
    assert fcs["mean_known_drives"] == 30.0


def test_capture_without_a_game_id_is_refused():
    ids = preflight.capture_game_ids
    assert ids({"request": {"parameters": {"expected_game_ids": [9]}}}) == {9}
    assert ids({"request": {"source_partitions": {"game_id": "9"}}}) == {9}
    for request in (
        {"source_partitions": {"year": "2025", "week": "16"}},
        {"parameters": {"expected_game_ids": []}},
        {},
    ):
        with pytest.raises(ValueError, match="without a game ID"):
            ids({"request": request, "uri": "u", "capture_id": "c"})


def test_rows_that_cannot_be_tied_to_a_game_are_refused():
    select = preflight.select_game_rows
    bare = pd.DataFrame({"period": [5]})
    assert select(bare, [9], identity=9).game_id.tolist() == [9]
    with pytest.raises(ValueError, match="no game ID"):
        select(bare, [9, 10])
    with pytest.raises(ValueError, match="missing or unreadable"):
        select(pd.DataFrame({"game_id": [9, None]}), [9])
    with pytest.raises(ValueError, match="holds other games"):
        select(pd.DataFrame({"game_id": [8]}), [9], identity=9)


@pytest.mark.parametrize(
    "play_type",
    [
        "End Period",
        "End of Half",
        "End of Game",
        "End of Regulation",
        "Timeout",
        "Uncategorized",
        "placeholder",
    ],
)
def test_administrative_overtime_rows_are_not_plays(play_type):
    summary = preflight.play_summary([_plays([5], play_type)])
    assert summary["rows_after_period_4"] == 1
    assert summary["overtime_plays"] == 0


def test_overtime_penalty_is_still_evidence():
    assert preflight.play_summary([_plays([5], "Penalty")])["overtime_plays"] == 1


def test_mirror_reuses_a_verified_copy_and_refuses_a_corrupt_one(tmp_path):
    payload = b"plays"
    calls = []

    def fetch():
        calls.append(1)
        return payload

    args = (tmp_path, "mirror/a.parquet", sha256(payload), fetch)
    preflight.mirror_object(*args)
    preflight.mirror_object(*args)
    assert len(calls) == 1
    (tmp_path / "mirror/a.parquet").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum mismatch"):
        preflight.mirror_object(*args)
    assert len(calls) == 1
    assert (tmp_path / "mirror/a.parquet").read_bytes() == b"corrupt"
    with pytest.raises(ValueError, match="SHA mismatch"):
        preflight.mirror_object(tmp_path, "mirror/b.parquet", sha256(b"x"), fetch)
    assert not (tmp_path / "mirror/b.parquet").exists()

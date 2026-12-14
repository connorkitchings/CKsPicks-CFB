import hashlib
import io
import json
import os
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.charts.adjusted_epa import adjust_team_game_values
from cks_picks_cfb.data.lake import DatasetRef
from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.contracts import Game
from cks_picks_cfb.ratings_lab.measurements import MeasurementRecipe, build_individual
from scripts.research import build_classification_crosswalk
from scripts.research import repeatable_signals as runner

PROTOCOL_ID = "offseason_2027_v1"
CONFERENCES = ("East", "West", runner.INDEPENDENT)


# ------------------------------------------------------------------ synthetic data
def round_robin(teams: list[str]) -> list[list[tuple[str, str]]]:
    """Circle-method rounds; home side alternates by round."""
    order, rounds = list(teams), []
    for number in range(len(teams) - 1):
        pairs = [(order[i], order[-1 - i]) for i in range(len(teams) // 2)]
        rounds.append([(b, a) if number % 2 else (a, b) for a, b in pairs])
        order = [order[0], order[-1], *order[1:-1]]
    return rounds


def make_games(season: int, teams: list[str]) -> pd.DataFrame:
    rows = []
    for week, pairs in enumerate(round_robin(teams), start=1):
        start = pd.Timestamp(f"{season}-09-05 16:00", tz="UTC") + pd.Timedelta(
            weeks=week - 1
        )
        for slot, (home, away) in enumerate(pairs):
            game_id = season * 1000 + week * 20 + slot
            rows.append(
                {
                    "season": season,
                    "week": week,
                    "game_id": game_id,
                    "kickoff_utc": start + pd.Timedelta(hours=slot),
                    "home_team": home,
                    "away_team": away,
                    "population": "fbs_fbs",
                    "neutral": game_id % 7 == 0,
                    "home_conference": CONFERENCES[teams.index(home) % 3],
                    "away_conference": CONFERENCES[teams.index(away) % 3],
                    "outcome_valid": True,
                    "home_points": 0.0,
                    "away_points": 0.0,
                }
            )
    return pd.DataFrame(rows)


PLAY_DEFAULTS = {
    "quarter": 1,
    "st": 0,
    "penalty": 0,
    "twopoint": 0,
    "garbage": 0,
    "dropback": 0,
    "interception_turnover": 0,
    "fumble_turnover": 0,
    "ppa": 0.0,
}


def drive_plays(kind: str, rng) -> list[dict]:
    """Scoring drives create an opportunity inside the 40; stalls punt."""
    if kind == "score":
        return [
            dict(play_type="Rush", down=1, yards_to_first=10, yards_to_goal=75,
                 yards_gained=40, ppa=float(rng.normal(0.8, 0.3)), points=0),
            dict(play_type="Pass Reception", down=1, yards_to_first=10,
                 yards_to_goal=35, yards_gained=5, dropback=1,
                 ppa=float(rng.normal(0.2, 0.3)), points=0),
            dict(play_type="Rushing Touchdown", down=2, yards_to_first=5,
                 yards_to_goal=30, yards_gained=30, ppa=2.0, points=6),
            dict(play_type="Extra Point Good", down=0, yards_to_first=0,
                 yards_to_goal=3, yards_gained=0, st=1, points=1),
        ]  # fmt: skip
    first = int(rng.integers(0, 6))
    return [
        dict(play_type="Rush", down=1, yards_to_first=10, yards_to_goal=75,
             yards_gained=first, ppa=float(rng.normal(-0.1, 0.3)), points=0),
        dict(play_type="Pass Incompletion", down=2, yards_to_first=10 - first,
             yards_to_goal=75 - first, yards_gained=0, dropback=1, ppa=-0.5, points=0),
        dict(play_type="Punt", down=4, yards_to_first=10 - first,
             yards_to_goal=75 - first, yards_gained=0, st=1, points=0),
    ]  # fmt: skip


def make_plays(games: pd.DataFrame, seed: int = 5) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Byplay-shaped plays with post-play scores; finals filled from the scores."""
    rng = np.random.default_rng(seed)
    rows, games = [], games.copy()
    for index, game in games.iterrows():
        score = {game.home_team: 0, game.away_team: 0}
        drive = 0
        for leg in range(3):
            for offense, defense in (
                (game.home_team, game.away_team),
                (game.away_team, game.home_team),
            ):
                drive += 1
                kind = "score" if rng.random() < 0.45 else "stall"
                for number, play in enumerate(drive_plays(kind, rng), start=1):
                    score[offense] += play.pop("points")
                    rows.append(
                        {
                            **PLAY_DEFAULTS,
                            **play,
                            "season": game.season,
                            "week": game.week,
                            "game_id": game.game_id,
                            "drive_number": drive,
                            "play_number": number,
                            "quarter": leg + 1,
                            "offense": offense,
                            "defense": defense,
                            "offense_score": score[offense],
                            "defense_score": score[defense],
                        }
                    )
        games.loc[index, ["home_points", "away_points"]] = (
            score[game.home_team],
            score[game.away_team],
        )
    return games, pd.DataFrame(rows)


def pipeline(games: pd.DataFrame, plays: pd.DataFrame):
    team_games, _ = runner.season_team_games(games, plays)
    values = runner.unit_values(team_games, games)
    return values, runner.attach_targets(runner.input_rows(values, games), values)


@pytest.fixture(scope="module")
def season():
    games, plays = make_plays(make_games(2019, list("ABCDEF")))
    values, rows = pipeline(games, plays)
    return SimpleNamespace(games=games, plays=plays, values=values, rows=rows)


def league(seasons=runner.SEASONS, teams: int = 12, seed: int = 11):
    """Values-level league with signal in some measures; no plays needed."""
    rng = np.random.default_rng(seed)
    names = [f"T{i:02d}" for i in range(teams)]
    games = pd.concat([make_games(s, names) for s in seasons], ignore_index=True)
    sides = runner._sides(games)
    strength = {(s, t): rng.normal() for s in seasons for t in names}
    rows = []
    for side in sides.itertuples(index=False):
        own = strength[side.season, side.team] - strength[side.season, side.opponent]
        row = {"season": side.season, "game_id": side.game_id, "team": side.team}
        for measure in runner.MEASURES:
            den = float(rng.integers(8, 16))
            signal = 0.3 * own if measure in ("ppp", "ypp", "success_rate") else 0.0
            row[f"{measure}_num"] = den * (2.0 + signal + rng.normal(0, 0.4))
            row[f"{measure}_den"] = den
            row[f"{measure}_why"] = None
        row["finishing_poison"] = False
        if side.game_id % 9 == 0:
            row["finishing_why"], row["finishing_poison"] = runner.UNRESOLVED, True
        rows.append(row)
    games = games.assign(home_points=21.0, away_points=17.0)
    return games, runner.unit_values(pd.DataFrame(rows), games)


def _input_columns(rows: pd.DataFrame) -> list[str]:
    return [c for c in rows if c not in ("target", "target_games")]


# ------------------------------------------------------------------ season guards
def _parquet(path, seasons):
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"season": seasons, "x": range(len(seasons))}).to_parquet(
        path, index=False
    )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_screen_reader_drops_rows_after_2021_and_refuses_2020(tmp_path):
    _parquet(tmp_path / "later.parquet", [2019, 2021, 2022, 2025])
    _parquet(tmp_path / "covid.parquet", [2019, 2020])

    frame = runner.read_screen_rows(tmp_path / "later.parquet")

    assert sorted(frame.season) == [2019, 2021]
    with pytest.raises(ValueError, match="outside 2015-2019 and 2021"):
        runner.read_screen_rows(tmp_path / "covid.parquet")


@pytest.mark.parametrize("seasons", [(2020,), (2021, 2022), (2026,)])
def test_mirror_silver_refuses_unscreened_seasons_before_any_read(
    monkeypatch, tmp_path, seasons
):
    monkeypatch.setattr(
        build_classification_crosswalk,
        "_lake_source",
        lambda: pytest.fail("lake opened"),
    )
    monkeypatch.setattr(runner, "silver_refs", lambda root: pytest.fail("pins read"))

    with pytest.raises(ValueError, match="outside 2015-2019 and 2021"):
        runner.mirror_silver(tmp_path, seasons)


def test_mirror_silver_without_preview_credentials_exits_before_reading(
    monkeypatch, tmp_path, capsys
):
    import dotenv

    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)
    for name in list(os.environ):
        if name.startswith("CFB_R2_PREVIEW_"):
            monkeypatch.delenv(name)
    monkeypatch.setattr(runner, "silver_refs", lambda root: pytest.fail("pins read"))

    with pytest.raises(SystemExit, match="CFB_R2_PREVIEW_"):
        runner.mirror_silver(tmp_path, (2015,))

    assert not (tmp_path / runner.SILVER_MIRROR).exists()


@pytest.fixture
def local_lab(monkeypatch, tmp_path):
    for name in list(os.environ):
        if name.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(tmp_path))
    return runner.benchmarks.open_research_storage()


def _partition(season: int, game_ids=(1, 2)) -> bytes:
    buffer = io.BytesIO()
    pd.DataFrame({"season": season, "game_id": list(game_ids)}).to_parquet(buffer)
    return buffer.getvalue()


def _ref(dataset: str, payload: bytes) -> DatasetRef:
    digest = hashlib.sha256(payload).hexdigest()
    return DatasetRef(dataset, "v1", runner.DATASETS[dataset], digest, f"lake/{digest}")


def test_mirror_silver_copies_verified_partitions_create_once(
    monkeypatch, tmp_path, local_lab
):
    payloads = {"byplay": _partition(2015), "drives": _partition(2015, (3,))}
    refs = {2015: {name: _ref(name, data) for name, data in payloads.items()}}
    blobs = {ref.uri: payloads[name] for name, ref in refs[2015].items()}
    reads = []
    lake = SimpleNamespace(read_bytes=lambda uri: reads.append(uri) or blobs[uri])
    monkeypatch.setattr(build_classification_crosswalk, "_lake_source", lambda: lake)
    monkeypatch.setattr(runner, "silver_refs", lambda root: refs)

    first = runner.mirror_silver(tmp_path, (2015,))
    second = runner.mirror_silver(tmp_path, (2015,))

    assert len(reads) == 2 and first["stage_key"] == second["stage_key"]
    for name, ref in refs[2015].items():
        copied = tmp_path / runner._mirror_pin(ref)["path"]
        assert copied.read_bytes() == payloads[name]
        assert first["mirror"]["2015"][name]["content_sha"] == ref.content_sha


@pytest.mark.parametrize("fault", ["sha", "season"])
def test_mirror_silver_wrong_content_or_season_writes_nothing(
    monkeypatch, tmp_path, local_lab, fault
):
    payload = _partition(2016 if fault == "season" else 2015)
    ref = _ref("byplay", payload)
    served = payload if fault == "season" else _partition(2017)
    lake = SimpleNamespace(read_bytes=lambda uri: served)
    monkeypatch.setattr(build_classification_crosswalk, "_lake_source", lambda: lake)
    monkeypatch.setattr(runner, "silver_refs", lambda root: {2015: {"byplay": ref}})

    with pytest.raises(ValueError, match="SHA mismatch|Partition seasons"):
        runner.mirror_silver(tmp_path, (2015,))

    assert not (tmp_path / runner._mirror_pin(ref)["path"]).exists()


def test_drive_audit_mirror_checks_source_sha_and_reads_screen_seasons(
    monkeypatch, tmp_path
):
    source = tmp_path / "repo" / runner.AUDIT_FALLBACK
    digest = _parquet(source / "drive_audit.parquet", [2015, 2021, 2022, 2024])
    (source / "inputs.json").write_text("{}")
    pins = {
        "drive_audit.parquet": digest,
        "inputs.json": hashlib.sha256(b"{}").hexdigest(),
    }
    monkeypatch.setattr(runner, "AUDIT_PINS", pins)
    monkeypatch.setattr(
        runner.benchmarks, "_git", lambda *a: f"{tmp_path}/repo/.git\n".encode()
    )

    copied = runner.mirror_audit(tmp_path / "lab", runner.resolve_audit_source(None))

    assert sorted(runner.read_screen_rows(copied["drive_audit.parquet"]).season) == [
        2015,
        2021,
    ]
    (source / "inputs.json").write_text("tampered")
    with pytest.raises(ValueError, match="Audit source SHA mismatch"):
        runner.mirror_audit(tmp_path / "other", source)
    assert not (tmp_path / "other" / runner.AUDIT_MIRROR).exists()


def test_drive_audit_with_a_2020_row_is_refused(tmp_path):
    _parquet(tmp_path / "audit.parquet", [2019, 2020, 2023])

    with pytest.raises(ValueError, match="\\[2020\\]"):
        runner.read_screen_rows(tmp_path / "audit.parquet")


def test_ledger_parity_requires_equal_season_counts():
    drives = pd.DataFrame(
        {
            "season": [2015, 2015, 2016],
            "eligible_drives": 1,
            "opportunity_known_drives": 1,
            "opportunities": [1, 0, 1],
            "opportunities_with_known_points": [1, 0, 0],
            "starts": 1,
            "points": [7.0, 0.0, np.nan],
        }
    )

    assert runner.ledger_parity(drives, drives.copy())["2015"]["scoring_drives"] == 1
    with pytest.raises(ValueError, match="parity failed"):
        runner.ledger_parity(drives, drives.assign(points=[3.0, 0.0, np.nan]))


def test_hand_checked_adjustment_recovers_venue_and_neutral_values():
    assert runner.hand_checked_adjustment()["venue_coefficient"] == pytest.approx(
        0.5, abs=1e-12
    )


# ------------------------------------------------------------------ measurements
def _rules_case():
    games = pd.DataFrame(
        {
            "season": 2019,
            "game_id": [1, 2],
            "home_team": ["H", "H2"],
            "away_team": ["V", "V2"],
        }
    )
    plays = pd.DataFrame(
        [
            dict(play_type="Rush", down=1, yards_to_first=10, yards_to_goal=75,
                 yards_gained=4, ppa=0.1),
            dict(play_type="Sack", down=2, yards_to_first=6, yards_to_goal=71,
                 yards_gained=-7, ppa=-1.0, dropback=1),
            dict(play_type="Pass Reception", down=3, yards_to_first=13,
                 yards_to_goal=78, yards_gained=13, ppa=1.0, dropback=1),
            dict(play_type="Interception", down=1, yards_to_first=10,
                 yards_to_goal=40, yards_gained=0, ppa=-2.0, dropback=1,
                 interception_turnover=1),
            dict(play_type="Rush", down=1, yards_to_first=10, yards_to_goal=20,
                 yards_gained=2, ppa=-1.5, fumble_turnover=1),
            dict(play_type="Rush", down=1, yards_to_first=5, yards_to_goal=5,
                 yards_gained=3, ppa=0.4),
            dict(play_type="Punt", down=4, yards_to_first=9, yards_to_goal=60,
                 yards_gained=40, st=1),
            dict(play_type="Rush", down=1, yards_to_first=10, yards_to_goal=50,
                 yards_gained=30, penalty=1),
        ]
    ).assign(game_id=1, offense="H", defense="V")  # fmt: skip
    other = pd.DataFrame(
        [
            dict(game_id=1, offense="V", defense="H", play_type="Rush", down=1,
                 yards_to_first=10, yards_to_goal=75, yards_gained=3, ppa=np.nan),
            dict(game_id=1, offense="V", defense="H", play_type="Rush", down=2,
                 yards_to_first=7, yards_to_goal=72, yards_gained=1, ppa=0.2),
            dict(game_id=2, offense="H2", defense="V2", play_type="Rush", down=1,
                 yards_to_first=10, yards_to_goal=30, yards_gained=1, ppa=0.0),
        ]
    )  # fmt: skip
    plays = pd.concat([plays, other], ignore_index=True)
    for column, default in PLAY_DEFAULTS.items():
        if column != "ppa":
            plays[column] = (
                plays[column].fillna(default) if column in plays else default
            )
    plays["season"] = 2019
    events = pd.DataFrame(
        {
            "season": 2019,
            "game_id": [1, 1],
            "team": ["H", "V"],
            "score_increment": [7, 0],
            "scoring_category": ["eligible_regulation_offense", "unresolved"],
        }
    )
    drives = pd.DataFrame(
        {
            "season": 2019,
            "game_id": [1, 1, 1, 2],
            "offense": ["H", "H", "V", "H2"],
            "eligible_drives": 1,
            "opportunity_known_drives": [1, 1, 1, 1],
            "opportunities": [1, 0, 1, 1],
            "opportunities_with_known_points": [1, 0, 0, 0],
            "opportunity_points": [7.0, 0.0, np.nan, np.nan],
            "starts": [1, 1, 1, 0],
            "start_yards": [75.0, 60.0, 75.0, np.nan],
        }
    )
    return games, plays, events, drives


def test_team_game_numerators_denominators_and_missing_causes():
    values = runner.team_game_values(*_rules_case()).set_index(["game_id", "team"])
    home, visitor = values.loc[(1, "H")], values.loc[(1, "V")]
    unplayed, failed = values.loc[(2, "V2")], values.loc[(2, "H2")]

    # Punt and penalty rows are not scrimmage plays; sacks count as pass plays.
    assert (home.ypp_num, home.ypp_den) == (15.0, 6.0)
    assert home.epa_per_play_num == pytest.approx(-3.0)
    # Success: 13 of 13 needed on 3rd down; 3 of 2.5 (half of 5) on 1st-and-goal.
    assert (home.success_rate_num, home.success_rate_den) == (2.0, 6.0)
    assert (
        home.interceptions_per_dropback_num,
        home.interceptions_per_dropback_den,
    ) == (
        1.0,
        3.0,
    )
    assert (home.fumbles_lost_per_play_num, home.fumbles_lost_per_play_den) == (
        1.0,
        6.0,
    )
    assert (home.ppp_num, home.ppp_den) == (7.0, 2.0) and pd.isna(home.ppp_why)
    assert (home.opportunity_creation_num, home.opportunity_creation_den) == (1.0, 2.0)
    assert (home.finishing_num, home.finishing_den) == (7.0, 1.0)
    assert pd.isna(home.finishing_why)
    assert home.starting_field_position_num / home.starting_field_position_den == 67.5
    assert visitor.epa_per_play_why == runner.PPA
    assert visitor.interceptions_per_dropback_why == runner.ZERO
    assert visitor.ppp_why == runner.UNRESOLVED
    assert visitor.finishing_why == runner.UNRESOLVED and visitor.finishing_poison
    assert failed.finishing_why == runner.RECONCILE and pd.isna(failed.ppp_why)
    assert failed.starting_field_position_why == runner.ZERO
    assert unplayed.ypp_why == runner.ZERO and unplayed.ppp_why == runner.ZERO


def test_success_thresholds_match_ratings_lab_measurements():
    # (down, distance, yards_to_goal, yards_gained, hand-computed success)
    # Threshold: 1st 50%, 2nd 70%, 3rd/4th 100% of needed yards; needed is
    # yards_to_goal when distance <= 0 or distance >= yards_to_goal, else distance.
    cases = [
        (1, 10, 75, 5, True),  # threshold 5.0, at threshold
        (1, 10, 75, 4, False),  # just below
        (2, 10, 75, 7, True),  # threshold 7.0, at threshold
        (2, 10, 75, 6, False),  # just below
        (3, 2, 67, 2, True),  # threshold 2, at threshold
        (3, 2, 67, 1, False),  # just below
        (4, 1, 64, 1, True),  # threshold 1, at threshold
        (4, 1, 64, 0, False),  # no gain
        (1, 4, 4, 2, True),  # goal-to-go: needed 4, threshold 2.0, at threshold
        (1, 0, 4, 1, False),  # distance 0: needed is yards_to_goal 4, threshold 2.0
        (2, 3, 3, 2, False),  # goal-to-go: needed 3, threshold 2.1
        (2, 3, 3, 3, True),  # goal-to-go: needed 3, threshold 2.1
        (1, 15, 9, 5, True),  # distance past goal: needed 9, threshold 4.5
    ]
    expected_successes, expected_plays = 7, 13
    plays = pd.DataFrame(
        [
            dict(
                season=2024,
                game_id=999,
                quarter=1,
                down=down,
                distance=distance,
                yards_to_first=distance,
                yards_to_goal=to_goal,
                yards_gained=gained,
                offense="Georgia",
                defense="Clemson",
                rush_attempt=1,
                dropback=0,
                play_type="Rush",
                st=0,
                penalty=0,
                twopoint=0,
                garbage=0,
                ppa=0.0,
                interception_turnover=0,
                fumble_turnover=0,
            )
            for down, distance, to_goal, gained, _ in cases
        ]
    )
    games = pd.DataFrame(
        [dict(season=2024, game_id=999, home_team="Georgia", away_team="Clemson")]
    )
    events = pd.DataFrame(
        [
            dict(
                season=2024,
                game_id=999,
                team="Georgia",
                score_increment=0,
                scoring_category="none",
            )
        ]
    )
    drives = pd.DataFrame(
        [
            dict(
                season=2024,
                game_id=999,
                offense="Georgia",
                eligible_drives=0,
                opportunity_known_drives=0,
                opportunities=0,
                opportunities_with_known_points=0,
                opportunity_points=0.0,
                starts=0,
                start_yards=0.0,
            )
        ]
    )
    row = (
        runner.team_game_values(games, plays, events, drives)
        .set_index(["game_id", "team"])
        .loc[(999, "Georgia")]
    )
    runner_num, runner_den = row.success_rate_num, row.success_rate_den

    class StubCorpus:
        def games(self):
            return [
                Game(
                    season=2024,
                    week=1,
                    game_id=999,
                    kickoff_utc="2024-09-01T19:00:00+00:00",
                    home_team="Georgia",
                    away_team="Clemson",
                    forecast_eligible=True,
                )
            ]

        def read_byplay(self, season=None):
            return plays.copy()

    obs = build_individual(
        StubCorpus(),
        MeasurementRecipe(recipe_id="v6_4factor_game_v1", measurement_id="4factor"),
    )
    (lab,) = [
        o
        for o in obs
        if o.measurement_id == "rush_success_rate"
        and o.team == "Georgia"
        and o.role == "offense"
    ]
    lab_num, lab_den = lab.value * lab.exposure, lab.exposure

    assert sum(case[-1] for case in cases) == expected_successes
    assert len(cases) == expected_plays
    assert (runner_num, runner_den) == (expected_successes, expected_plays)
    assert lab_num == pytest.approx(expected_successes)
    assert lab_den == expected_plays
    assert (runner_num, runner_den) == pytest.approx((lab_num, lab_den))


def test_epa_drops_the_whole_game_when_any_scrimmage_ppa_is_missing(season):
    plays = season.plays.copy()
    first = plays.index[plays.play_type.eq("Rush")][0]
    plays.loc[first, "ppa"] = np.inf
    values, _ = runner.season_team_games(season.games, plays)
    key = plays.loc[first, ["game_id", "offense"]]

    hit = values.game_id.eq(key.game_id) & values.team.eq(key.offense)
    assert values.loc[hit, "epa_per_play_why"].tolist() == [runner.PPA]
    assert values.loc[~hit, "epa_per_play_why"].isna().all()
    assert values.loc[hit, "ypp_why"].isna().all()


def test_finishing_drops_only_the_affected_game_unlike_the_cumulative_rule():
    games, values = league(seasons=(2019,))
    rows = runner.input_rows(values, games)
    poisoned = values.loc[values.finishing_why.eq(runner.UNRESOLVED)]
    team, unit = poisoned[["team", "unit"]].iloc[0]
    hit = rows.loc[rows.team.eq(team) & rows.unit.eq(unit)]
    week = poisoned.loc[poisoned.team.eq(team) & poisoned.unit.eq(unit), "week"].min()
    after = hit.loc[hit.week.gt(week)]

    assert not after.empty
    assert after.finishing.notna().all()
    assert not after.finishing_cumulative.any()
    assert rows.finishing_cumulative.any()


# ------------------------------------------------------------------ point in time
def test_changing_a_target_game_play_leaves_every_input_bit_identical(season):
    target_week = season.rows.week.min()
    game = season.games.loc[season.games.week.eq(target_week + 1), "game_id"].iloc[0]
    plays = season.plays.copy()
    hit = plays.game_id.eq(game) & plays.play_type.eq("Rush")
    plays.loc[hit, "yards_gained"] += 7
    plays.loc[hit, "ppa"] += 0.5

    values, rows = pipeline(season.games, plays)

    assert not values.ypp_num.equals(season.values.ypp_num)
    pd.testing.assert_frame_equal(
        rows[_input_columns(rows)],
        season.rows[_input_columns(season.rows)],
        check_exact=True,
    )


def test_changing_an_input_game_play_leaves_that_rows_target_unchanged(season):
    plays = season.plays
    punt = plays.loc[plays.week.eq(1) & plays.play_type.eq("Punt")].iloc[0]
    drive = plays.game_id.eq(punt.game_id) & plays.drive_number.eq(punt.drive_number)

    _, rows = pipeline(season.games, plays.loc[~drive])

    involved = season.rows.team.isin([punt.offense, punt.defense])
    assert not rows.loc[involved, "ppp"].equals(season.rows.loc[involved, "ppp"])
    pd.testing.assert_series_equal(
        rows.loc[involved, "target"],
        season.rows.loc[involved, "target"],
        check_exact=True,
    )


def test_focal_team_games_never_move_its_target_opponent_levels():
    games, values = league(seasons=(2019,))
    team = "T03"
    offense = values.team.eq(team) & values.unit.eq("offense")
    mirror = values.opponent.eq(team) & values.unit.eq("defense")
    changed = values.copy()
    changed.loc[offense | mirror, "ppp_num"] *= 1.5

    keys = ["team", "unit", "game_id"]
    before = runner.target_games(values).set_index(keys).sort_index()
    after = runner.target_games(changed).set_index(keys).sort_index()

    own = values.loc[offense].set_index("game_id")
    shift = own.ppp_num * 0.5 / own.ppp_den
    delta = after.loc[(team, "offense")].value - before.loc[(team, "offense")].value
    pd.testing.assert_series_equal(
        delta.sort_index(), shift.sort_index(), check_names=False, atol=1e-12
    )


def test_focal_exclusion_matches_a_fit_without_the_focal_team():
    games, values = league(seasons=(2019,))
    team = "T05"
    fbs = values.loc[values.ppp_why.isna()].sort_values(
        ["kickoff_utc", "game_id", "team", "unit"]
    )
    own = fbs.loc[fbs.team.eq(team) & fbs.unit.eq("offense")].iloc[0]
    others = fbs.loc[~fbs.game_id.isin(fbs.loc[fbs.team.eq(team), "game_id"])]
    fit = adjust_team_game_values(
        runner._observations(others, "ppp"), measurement="ppp"
    )
    center = runner._centers(fit.values)["defense"]
    sign = {"home": 1.0, "away": -1.0, "neutral": 0.0}[own.site]
    expected = (
        own.ppp_num / own.ppp_den
        - sign * fit.fit.coefficient
        - (fit.values[(own.opponent, "defense")].adjusted - center)
    )

    targets = runner.target_games(values)
    actual = targets.loc[
        targets.team.eq(team)
        & targets.unit.eq("offense")
        & targets.game_id.eq(own.game_id),
        "value",
    ]
    assert actual.item() == pytest.approx(expected, abs=1e-12)


def _checkpoint_games() -> pd.DataFrame:
    games = make_games(2019, list("ABCDEFGH"))
    games["population"] = "fbs_fbs"
    # A's week-2 game kicks off three hours before the week-3 cutoff.
    week3 = games.loc[games.week.eq(3), "kickoff_utc"].min()
    late = games.week.eq(2) & (games.home_team.eq("A") | games.away_team.eq("A"))
    games.loc[late, "kickoff_utc"] = week3 - pd.Timedelta(hours=3)
    fcs = games.iloc[[0]].assign(
        game_id=1, week=1, home_team="A", away_team="FCS U", population="fbs_fcs"
    )
    return pd.concat([games, fcs], ignore_index=True)


def test_checkpoint_is_first_cutoff_with_k_available_games_and_three_later():
    rows, windows = runner.checkpoint_rows(_checkpoint_games())
    by_team = rows.set_index(["team", "checkpoint"])

    assert by_team.loc[("B", 2), "week"] == 3
    assert by_team.loc[("A", 2), "week"] == 4  # late game unavailable at week 3
    assert (rows.later_games >= 3).all()
    assert by_team.loc[("A", 4), "week"] == 5
    assert not rows.checkpoint.eq(6).any()  # week-7 cutoff leaves one later game
    assert 1 not in windows[2019, 4]  # FBS-vs-FCS games never enter a window


# ------------------------------------------------------------------ comparison
def _ols_rows(seed: int = 4) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = pd.DataFrame(
        {
            "season": np.repeat(runner.SEASONS, 40),
            "checkpoint": rng.choice(runner.CHECKPOINTS, 240),
            "x": rng.normal(5, 2, 240),
        }
    )
    rows["target"] = 0.5 * rows.x + rows.checkpoint / 10 + rng.normal(0, 0.3, 240)
    return rows


def test_held_out_fit_uses_strictly_earlier_seasons_only():
    rows = _ols_rows()
    base = runner.held_out_predictions(rows, ["x"])
    changed = rows.assign(target=rows.target.where(rows.season.lt(2018), 99.0))

    after = runner.held_out_predictions(changed, ["x"])

    assert base[rows.season.eq(2015)].isna().all()
    early = rows.season.le(2018)
    pd.testing.assert_series_equal(after[early], base[early], check_exact=True)
    assert not np.allclose(after[rows.season.gt(2018)], base[rows.season.gt(2018)])


def test_held_out_standardization_uses_training_moments_only():
    rows = _ols_rows()
    base = runner.held_out_predictions(rows, ["x"])
    outlier = rows.index[rows.season.eq(2021)][0]
    changed = rows.copy()
    changed.loc[outlier, "x"] = 1e6

    after = runner.held_out_predictions(changed, ["x"])

    others = rows.season.eq(2021) & (rows.index != outlier)
    pd.testing.assert_series_equal(after[others], base[others], check_exact=True)
    train = rows.loc[rows.season.lt(2021)]
    z = (train.x - train.x.mean()) / train.x.std(ddof=0)
    design = np.column_stack(
        [train.checkpoint.to_numpy()[:, None] == np.array(runner.CHECKPOINTS), z]
    ).astype(float)
    beta = np.linalg.lstsq(design, train.target, rcond=None)[0]
    test = rows.loc[others]
    expected = (
        np.column_stack(
            [
                test.checkpoint.to_numpy()[:, None] == np.array(runner.CHECKPOINTS),
                (test.x - train.x.mean()) / train.x.std(ddof=0),
            ]
        ).astype(float)
        @ beta
    )
    np.testing.assert_allclose(base[others], expected, rtol=1e-10)


def test_partial_r2_is_one_minus_sse_ratio():
    assert runner.partial_r2(8.0, 10.0) == pytest.approx(0.2)
    assert runner.partial_r2(12.0, 10.0) == pytest.approx(-0.2)


def test_spearman_brown_split_half():
    assert runner.spearman_brown(0.5) == pytest.approx(2 / 3)
    rows = pd.DataFrame(
        {
            "season": 2019,
            "team": [f"T{i}" for i in range(20)],
            "unit": "offense",
            "checkpoint": 8,
            "m_half_a": np.arange(20.0),
            "m_half_b": np.arange(20.0) * 2 + 1,
        }
    )

    result = runner.split_half(rows, "m", 8, {})

    assert result["reliability"] == pytest.approx(1.0)
    assert result["ci95"] == pytest.approx([1.0, 1.0])


def test_bootstrap_arms_share_one_index_matrix_per_unit_and_key_set():
    clusters = np.array([f"2019:T{i % 7}" for i in range(30)])
    squares = np.random.default_rng(1).random(30)
    indices: dict = {}

    same = runner.cluster_bootstrap(squares, squares, clusters, "offense", indices)
    runner.cluster_bootstrap(squares, squares * 0.9, clusters, "offense", indices)

    assert same["ci95"] == [0.0, 0.0] and same["p_one_sided"] == 1.0
    assert len(indices) == 1
    runner.cluster_bootstrap(squares, squares, clusters, "defense", indices)
    assert len(indices) == 2


def test_holm_adjusts_in_rank_order_and_stays_monotone():
    adjusted = runner.holm({"a": 0.01, "b": 0.04, "c": 0.03, "d": 0.5})

    assert adjusted == pytest.approx({"a": 0.04, "c": 0.09, "b": 0.09, "d": 0.5})


def _stats(lower, upper, **overrides):
    stats = {
        "primary": {"ci95": [lower, upper]},
        "sensitivity": {"ci95": [0.001, upper]},
        "holm_p": 0.001,
        "positive_nomination_seasons": 3,
    }
    return {**stats, **overrides}


def test_close_takes_precedence_over_nominate():
    decision = runner.decide(_stats(0.002, 0.008), True, 0.4, control_ok=True)

    assert decision["decision"] == "close"
    assert all(decision["conditions"].values())


def test_decisions_nominate_defer_and_coverage_limits():
    nominate = runner.decide(_stats(0.02, 0.05), True, 0.4, control_ok=True)
    limited = runner.decide(_stats(0.002, 0.008), False, 0.4, control_ok=True)
    spanning = runner.decide(_stats(-0.01, 0.03), True, 0.4, control_ok=True)
    failed_control = runner.decide(_stats(0.02, 0.05), True, 0.4, control_ok=False)

    assert nominate["decision"] == "nominate" and nominate["failed"] == []
    assert limited["decision"] == "defer" and limited["failed"] == ["coverage"]
    assert spanning["decision"] == "defer"
    assert "primary_lower_above_zero" in spanning["failed"]
    assert failed_control["failed"] == ["negative_control"]


def test_coverage_counts_causes_and_requires_each_checkpoint():
    rows = pd.DataFrame(
        {
            "season": 2019,
            "checkpoint": [2] * 10 + [8] * 10,
            "ppp": 1.0,
            "m": [1.0] * 10 + [1.0] * 4 + [np.nan] * 6,
            "m_why": [None] * 14 + [runner.ZERO] * 6,
            "target": [1.0] * 9 + [np.nan] + [1.0] * 10,
        }
    )

    result = runner.coverage(rows, "m")

    assert result["pooled"] == pytest.approx(13 / 20)
    assert result["missing_causes"] == {runner.ZERO: 6, runner.LATER: 1}
    assert not result["met"]


def test_permutation_stays_within_season_checkpoint_unit_and_is_seeded():
    rows = pd.DataFrame(
        {
            "season": np.repeat([2018, 2019], 12),
            "checkpoint": np.tile(np.repeat([2, 4], 6), 2),
            "unit": "defense",
            "team": [f"T{i % 6}" for i in range(24)],
            "m": np.arange(24.0),
        }
    ).sample(frac=1, random_state=3)

    first = runner.permute_within(rows, "m")
    second = runner.permute_within(rows, "m")

    pd.testing.assert_series_equal(first, second)
    for _, group in rows.groupby(["season", "checkpoint", "unit"]):
        assert sorted(first[group.index]) == sorted(group.m)
    group = rows.loc[rows.season.eq(2019) & rows.checkpoint.eq(4)].sort_values("team")
    order = np.random.default_rng([runner.CONTROL_SEED, 2019, 4, 1]).permutation(6)
    assert first[group.index].tolist() == group.m.to_numpy()[order].tolist()


# ------------------------------------------------------------------ score
@pytest.fixture
def lab(monkeypatch, tmp_path, local_lab):
    """Tmp storage with a preflight stage built from a synthetic league and CONFIG."""
    commit = runner.subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ledger.REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    def fake_git(*args):
        if args[0] == "status":
            return b""
        if args[0] == "rev-parse":
            return commit.encode()
        if args[0] == "show":
            return (ledger.REPO_ROOT / args[1].split(":", 1)[1]).read_bytes()
        raise AssertionError(args)

    monkeypatch.setattr(runner.benchmarks, "_git", fake_git)
    games, values = league()
    prefix = f"{runner.RUNS}/preflight-test"
    children = [
        local_lab.write(key=f"{prefix}/{name}", data=runner.benchmarks._parquet(frame))
        for name, frame in ((runner.GAMES_FILE, games), (runner.VALUES_FILE, values))
    ]
    stage = local_lab.publish_stage(
        stage="preflight",
        identity="preflight-test",
        children=children,
        metadata={"module_sha256": runner._module_sha256(), "input_sha256": {}},
    )
    config = tmp_path / "repeatable_signals.json"
    config.write_text(
        json.dumps(
            {
                "preflight_stage": {"key": stage.key, "sha256": stage.sha256},
                "modules": runner._module_sha256(),
            }
        )
    )
    monkeypatch.setattr(runner, "CONFIG", config)
    return SimpleNamespace(root=tmp_path, storage=local_lab)


def _family(storage) -> list[str]:
    return [
        entry["run_id"]
        for entry in ledger.read_all(storage, PROTOCOL_ID)
        if entry["family"] == runner.FAMILY
    ]


def test_score_registers_look_before_statistics_then_refuses_a_rerun(monkeypatch, lab):
    real_screen = runner.screen
    seen = []

    def spy(rows):
        seen.append(_family(lab.storage))
        return real_screen(rows)

    monkeypatch.setattr(runner, "screen", spy)

    result = runner.score()

    assert seen == [[result["run_id"]]]
    entry = ledger.read_all(lab.storage, PROTOCOL_ID)[0]
    assert (entry["arm"], entry["metadata"]["control_arm"]) == (
        runner.ARM,
        runner.CONTROL_ARM,
    )
    assert len(result["decisions"]) == 14
    metrics = json.loads(
        (lab.root / "output" / result["outputs"][2]["key"]).read_bytes()
    )
    assert set(metrics["controls_clearing"]) >= {"coverage", "holm_p_below_alpha"}
    assert metrics["pairs"]["starting_field_position:offense"]["screened"] is False
    assert "coverage_cumulative_rule" in metrics["pairs"]["finishing:defense"]
    with pytest.raises(ValueError, match="already registered"):
        runner.score()
    assert _family(lab.storage) == [result["run_id"]]


def test_score_missing_config_refuses_before_ledger(monkeypatch, lab):
    monkeypatch.setattr(runner, "CONFIG", lab.root / "absent.json")

    with pytest.raises(RuntimeError, match="Missing"):
        runner.score()

    assert ledger.read_all(lab.storage, PROTOCOL_ID) == []


def test_score_dirty_tree_refuses_before_storage(monkeypatch):
    monkeypatch.setattr(runner.benchmarks, "_git", lambda *a: b" M scripts/x.py\n")
    monkeypatch.setattr(
        runner.benchmarks, "_local_storage", lambda: pytest.fail("storage opened")
    )

    with pytest.raises(RuntimeError, match="not clean"):
        runner.score()


def test_score_module_hash_mismatch_refuses_before_ledger(lab):
    config = json.loads(runner.CONFIG.read_text())
    config["modules"][runner.MODULES[0]] = "0" * 64
    runner.CONFIG.write_text(json.dumps(config))

    with pytest.raises(ValueError, match="Module SHA mismatch"):
        runner.score()

    assert ledger.read_all(lab.storage, PROTOCOL_ID) == []


def test_power_proxy_reports_partial_r2_se_and_mde():
    games, values = league()
    rows = runner.attach_targets(
        runner.input_rows(values, games, (runner.INCUMBENT,)), values
    )

    proxy = runner.power_proxy(rows)

    for unit in runner.UNITS:
        assert proxy[unit]["n"] > 0
        assert proxy[unit]["mde_partial_r2"] == pytest.approx(
            runner.mde(proxy[unit]["team_season_se"], proxy[unit]["n"])
        )

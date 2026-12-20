import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import e2_layer
from scripts.research import f3_possession as f3
from scripts.research import phase_d_selection as d
from scripts.research import phase_f_inputs as inp
from scripts.research import simple_benchmark_models as models
from scripts.research import success_rate_ridge as ridge

TEAMS = list(range(1, 9))


def _schedule(weeks=(1, 2, 3, 4)) -> pd.DataFrame:
    rows, gid = [], 0
    for week in weeks:
        start = pd.Timestamp("2026-09-01 16:00", tz="UTC") + pd.Timedelta(weeks=week)
        order = TEAMS[week % 8 :] + TEAMS[: week % 8]
        for slot, (h, a) in enumerate(zip(order[:4], order[4:])):
            gid += 1
            rows.append(
                {
                    "season": 2026,
                    "week": week,
                    "game_id": gid,
                    "kickoff_utc": start + pd.Timedelta(hours=slot),
                    "home_id": h,
                    "away_id": a,
                    "home_team": f"T{h}",
                    "away_team": f"T{a}",
                    "neutral_site": False,
                    "home_fbs": True,
                    "away_fbs": True,
                }
            )
    return pd.DataFrame(rows)


def _finals(schedule, upto, bump=None) -> pd.DataFrame:
    s = schedule[schedule.week < upto]
    rng = np.random.default_rng(3)
    out = s[["season", "game_id"]].assign(
        home_points=rng.integers(10, 45, len(s)).astype(float),
        away_points=rng.integers(10, 45, len(s)).astype(float),
    )
    return out


# ------------------------------------------------------------------ the one path
def test_admission_lifts_only_the_ridge_season_check_and_restores():
    frame = pd.DataFrame({"season": [2026]})
    with pytest.raises(ValueError, match="outside"):
        ridge.require_seasons(frame)
    with inp.holdout_season_admitted():
        ridge.require_seasons(frame)
    with pytest.raises(ValueError, match="outside"):
        ridge.require_seasons(frame)


def test_admission_restores_after_an_exception_and_rejects_other_seasons():
    with pytest.raises(RuntimeError), inp.holdout_season_admitted():
        raise RuntimeError("boom")
    assert 2026 not in ridge.SEASONS
    with pytest.raises(inp.HoldoutInputError), inp.holdout_season_admitted(2027):
        pass


def test_other_refusals_stay_in_force_inside_the_admission():
    games = models._synthetic_games()
    late = games.assign(season=2026)
    with inp.holdout_season_admitted():
        assert 2026 in d.REFUSED_SEASONS
        with pytest.raises(ValueError, match="2020 and 2026"):
            d.fit_folds if False else d.fit_fold(pd.DataFrame(), 2026, (2025,))
        with pytest.raises(ValueError, match="2015-2019 or 2021-2025"):
            models.validate_games(late)


# ------------------------------------------------------------------ R0
def test_r0_week_reproduces_the_registered_chain_and_ignores_later_scores():
    games = models._synthetic_games()
    forecasts, _ = models.ridge_forecasts(games)
    state = inp.ridge_state(games[games.season < 2021])
    season = games[games.season == 2021].copy()
    mine = inp.r0_week(state, season, 4, 2021)
    ref = forecasts[(forecasts.season == 2021) & (forecasts.week == 4)]
    pair = mine.merge(ref, on=["season", "week", "game_id"])
    assert len(pair) == len(ref) > 0
    assert np.allclose(pair.r0_home, pair.home, atol=1e-12)
    assert np.allclose(pair.r0_away, pair.away, atol=1e-12)
    later = season.copy()
    later.loc[later.week >= 4, ["home_points", "away_points"]] = np.nan
    blind = inp.r0_week(state, later, 4, 2021)
    assert np.array_equal(blind.r0_home, mine.r0_home)


# ------------------------------------------------------------------ g and V5
def test_completed_games_counts_only_earlier_kickoffs():
    s = _schedule()
    g = inp.completed_games(s).set_index("game_id").g
    first = s[s.week == 1].game_id
    assert (g[first] == 0).all()
    assert (g[s[s.week == 3].game_id] == 2).all()
    changed = s.copy()
    changed.loc[changed.week == 4, "home_id"] = 99
    assert (
        inp.completed_games(changed)
        .set_index("game_id")
        .g[s[s.week <= 3].game_id]
        .equals(g[s[s.week <= 3].game_id])
    )


def test_v5_points_split_margin_and_total_and_use_stored_sigma():
    p = pd.DataFrame(
        {
            "week": [7, 7, 8, 8],
            "game_id": [1, 1, 2, 2],
            "target": ["margin", "total", "margin", "total"],
            "mean": [6.0, 50.0, 1.0, 40.0],
            "variance": [324.0, 400.0, 324.0, 400.0],
        }
    )
    out = inp.v5_points(p, 7)
    assert len(out) == 1
    row = out.iloc[0]
    assert (row.v5_home, row.v5_away, row.v5_sigma) == (28.0, 22.0, 18.0)


# ------------------------------------------------------------------ guards
def test_finals_of_the_week_or_later_fail_closed():
    s = _schedule()
    inp.assert_pregame_finals(_finals(s, 3), s, 3)
    with pytest.raises(inp.HoldoutInputError):
        inp.assert_pregame_finals(_finals(s, 4), s, 3)


def test_pin_reader_refuses_a_pin_outside_the_week_manifest():
    class Base:
        def read_bytes(self, uri):
            return b"x"

    reader = inp.PinReader(Base(), {"a"})
    assert reader.read_bytes("a") == b"x"
    with pytest.raises(inp.HoldoutInputError):
        reader.read_bytes("b")


def test_week_manifest_is_the_last_with_that_newest_cutoff():
    export = {
        "manifests": [
            {"manifest": "w8_v1", "pre_week_cutoffs": {"7": "x", "8": "y"}},
            {"manifest": "w8_v3", "pre_week_cutoffs": {"7": "x", "8": "y"}},
            {"manifest": "w9_v1", "pre_week_cutoffs": {"8": "x", "9": "y"}},
        ]
    }
    assert inp.week_manifest_name(export, 8) == "w8_v3"
    with pytest.raises(inp.HoldoutInputError):
        inp.week_manifest_name(export, 10)


# ------------------------------------------------------------------ placebo
def _weekly(week: int) -> pd.DataFrame:
    rng = np.random.default_rng(week)
    rows = []
    for unit in ("offense", "defense"):
        for t in range(12):
            for m in f3.MEASURES:
                pass
            rows.append(
                {
                    "season": 2026,
                    "week": week,
                    "team": f"T{t}",
                    "unit": unit,
                    "N": 3,
                    **{f"{m}_x": rng.normal() for m in f3.MEASURES},
                    **{f"{m}_w": 0.5 if t % 5 else 0.0 for m in f3.MEASURES},
                    **{f"{m}_n": 4 for m in f3.MEASURES},
                }
            )
    return pd.DataFrame(rows)


def test_placebo_is_independent_of_other_weeks_and_reproducible():
    both = pd.concat([_weekly(7), _weekly(8)], ignore_index=True)
    with inp.holdout_season_admitted():
        alone = f3.placebo_weekly(_weekly(8), "a")
        together = f3.placebo_weekly(both, "a")
        again = f3.placebo_weekly(_weekly(8), "a")
    pd.testing.assert_frame_equal(alone, again)
    pd.testing.assert_frame_equal(
        alone.reset_index(drop=True),
        together[together.week == 8].reset_index(drop=True),
    )
    real = _weekly(8)
    assert not np.allclose(alone.ppp_x, real.ppp_x)
    assert np.allclose(sorted(alone.ppp_x), sorted(real.ppp_x))


# ------------------------------------------------------------------ whole week
def _sources(monkeypatch, week, schedule, finals):
    monkeypatch.setattr(inp, "POPULATION", {w: 4 for w in range(1, 9)})

    def fake_terms(plays, games, w):
        # a term that depends on earlier finals only
        done = games[games.week < w]
        score = done.groupby("home_team").home_points.sum()
        teams = sorted({*games.home_team, *games.away_team})
        rows = []
        for unit in ("offense", "defense"):
            for t in teams:
                rows.append(
                    {
                        "season": 2026,
                        "week": w,
                        "team": t,
                        "unit": unit,
                        "N": 1,
                        **{f"{m}_x": float(score.get(t, 0.0)) for m in f3.MEASURES},
                        **{f"{m}_w": 0.5 for m in f3.MEASURES},
                        **{f"{m}_n": 3 for m in f3.MEASURES},
                    }
                )
        weekly = pd.DataFrame(rows)
        placebo = weekly.assign(ppp_x=weekly.ppp_x.iloc[::-1].to_numpy())
        return weekly, placebo

    monkeypatch.setattr(inp, "week_terms", fake_terms)
    predictions = pd.concat(
        pd.DataFrame(
            {
                "week": week,
                "game_id": schedule[schedule.week == week].game_id,
                "target": t,
                "mean": m,
                "variance": 324.0,
            }
        )
        for t, m in (("margin", 3.0), ("total", 50.0))
    )
    games = schedule[schedule.week <= week]
    history = models._synthetic_games()
    state = inp.ridge_state(history)

    def e2_inputs(rows):
        out = rows[["season", "game_id", "team"]].copy()
        for i, name in enumerate(e2_layer.INPUTS):
            out[name] = float(i)
        return out

    return inp.WeekSources(
        week=week,
        schedule=schedule[schedule.week <= week + 1].assign(
            home_team=lambda f: f.home_team, away_team=lambda f: f.away_team
        ),
        finals=finals,
        plays=pd.DataFrame(),
        predictions=predictions,
        ridge=state,
        e2_inputs=e2_inputs,
    ), games


def _remap_ids(schedule):
    # synthetic ridge history uses ids 1-8; 2026 uses the same ids
    return schedule


def test_week_rows_ignore_later_weeks_and_never_carry_outcomes(monkeypatch, tmp_path):
    schedule = _remap_ids(_schedule())
    finals = _finals(schedule, 3)
    src, _ = _sources(monkeypatch, 3, schedule, finals)
    inputs, placebo, receipt = inp.build_week(src)
    assert receipt["games"] == 4 and len(inputs) == 8 and len(placebo) == 8
    assert not set(inp.OUTCOME_COLUMN_NAMES) & set(inputs.columns)
    # change every later-week schedule fact and a later-week result: Week 3 is unchanged
    later = schedule.copy()
    later.loc[later.week == 4, "kickoff_utc"] += pd.Timedelta(days=1)
    src2, _ = _sources(monkeypatch, 3, later, finals)
    again, placebo2, _ = inp.build_week(src2)
    pd.testing.assert_frame_equal(inputs, again)
    pd.testing.assert_frame_equal(placebo, placebo2)
    # a result of the evaluated week is refused
    with pytest.raises(inp.HoldoutInputError):
        bad, _ = _sources(monkeypatch, 3, schedule, _finals(schedule, 4))
        inp.build_week(bad)


def test_population_mismatch_stops(monkeypatch):
    schedule = _schedule()
    src, _ = _sources(monkeypatch, 3, schedule, _finals(schedule, 3))
    monkeypatch.setattr(inp, "POPULATION", {3: 5})
    with pytest.raises(inp.HoldoutInputError, match="expected 5"):
        inp.build_week(src)


def test_outputs_sum_to_population_and_hash_identically(monkeypatch, tmp_path):
    assert sum(inp.POPULATION.values()) == 446
    schedule = _schedule()
    built = {}
    for w in (3, 4):
        src, _ = _sources(monkeypatch, w, schedule, _finals(schedule, w))
        built[w] = inp.build_week(src)
    first = inp.write_outputs(tmp_path / "a", built)
    second = inp.write_outputs(tmp_path / "b", built)
    assert first["total_games"] == 8
    assert first["files"] == second["files"]
    assert first["manifest_sha256"] == second["manifest_sha256"]
    with pytest.raises(FileExistsError):
        inp.write_outputs(tmp_path / "a", built)


def test_pin_reader_serves_a_repository_pin_from_its_own_revision():
    class Base:
        def read_bytes(self, uri):
            raise AssertionError("the lake must not serve a repository pin")

    seen = []
    reader = inp.PinReader(
        Base(),
        {"conf/x.json"},
        {"conf/x.json": "abc"},
        git_blob=lambda path, digest: seen.append((path, digest)) or b"old",
    )
    assert reader.read_bytes("conf/x.json") == b"old"
    assert seen == [("conf/x.json", "abc")]


def test_late_scheduled_game_is_excluded_not_invented(monkeypatch):
    schedule = _schedule()
    src, _ = _sources(monkeypatch, 3, schedule, _finals(schedule, 3))
    monkeypatch.setattr(inp, "POPULATION", {3: 5})
    monkeypatch.setattr(inp, "LATE_SCHEDULED", {3: (999,)})
    _, _, receipt = inp.build_week(src)
    assert receipt["games"] == 4 and receipt["excluded_not_in_pregame_schedule"] == [
        999
    ]
    monkeypatch.setattr(inp, "LATE_SCHEDULED", {3: (int(schedule.game_id.iloc[8]),)})
    with pytest.raises(inp.HoldoutInputError, match="late-scheduled"):
        inp.build_week(src)

import json
import os

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import f3_possession as runner
from scripts.research import repeatable_signals as signals
from scripts.research import simple_benchmark_models as models

PROTOCOL_ID = "offseason_2027_v1"
SEASONS = (2018, 2019, 2021, 2022, 2023, 2024, 2025)
TEAMS = tuple("ABCDEFGH")
FCS_TEAM = "Z"
IDS = {name: i + 1 for i, name in enumerate((*TEAMS, FCS_TEAM))}
WEEKS = 12


# ------------------------------------------------------------------ synthetic data
def _pairs(week: int) -> list[tuple[str, str]]:
    """Round robin of the eight FBS teams; week 6 gives A and its opponent a bye."""
    ring = list(TEAMS[1:])
    shift = (week - 1) % len(ring)
    ring = ring[shift:] + ring[:shift]
    order = [TEAMS[0], *ring]
    pairs = [(order[i], order[-1 - i]) for i in range(4)]
    if week % 2 == 0:
        pairs = [(b, a) for a, b in pairs]
    return pairs[1:] if week == 6 else pairs


def make_games(seasons=SEASONS, seed: int = 5) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for season in seasons:
        for week in range(1, WEEKS + 1):
            start = pd.Timestamp(f"{season}-09-01 16:00", tz="UTC") + pd.Timedelta(
                weeks=week - 1
            )
            pairs = _pairs(week) + ([("B", FCS_TEAM)] if week == 6 else [])
            for slot, (home, away) in enumerate(pairs):
                fcs = away == FCS_TEAM
                rows.append(
                    {
                        "season": season,
                        "week": week,
                        "game_id": season * 1000 + week * 10 + slot,
                        "kickoff_utc": start + pd.Timedelta(hours=slot),
                        "home_team": home,
                        "away_team": away,
                        "home_id": IDS[home],
                        "away_id": IDS[away],
                        "home_fbs": True,
                        "away_fbs": not fcs,
                        "population": "fbs_fcs" if fcs else "fbs_fbs",
                        "neutral": slot == 3,
                        "home_conference": None,
                        "away_conference": None,
                        "home_points": float(rng.integers(3, 50)),
                        "away_points": float(rng.integers(3, 50)),
                        "season_type": "regular",
                    }
                )
    return pd.DataFrame(rows)


def make_values(games: pd.DataFrame, seed: int = 9) -> pd.DataFrame:
    """Team-game measurements; team H never has finishing."""
    rng = np.random.default_rng(seed)
    rows = []
    for game in games.itertuples(index=False):
        for team in (game.home_team, game.away_team):
            row = {"season": game.season, "game_id": game.game_id, "team": team}
            for measure in runner.MEASURES:
                missing = measure == "finishing" and team == "H"
                row[f"{measure}_num"] = 0.0 if missing else float(rng.uniform(1, 9))
                row[f"{measure}_den"] = 0.0 if missing else 10.0
                row[f"{measure}_why"] = signals.ZERO if missing else None
            row["finishing_poison"] = False
            rows.append(row)
    return signals.unit_values(pd.DataFrame(rows), games)


def make_predictions(games: pd.DataFrame) -> pd.DataFrame:
    ridge, _ = models.ridge_forecasts(games[models.INPUT_COLUMNS])
    out = games.merge(ridge, on=runner.ridge.KEYS, validate="one_to_one")
    return out.assign(
        ridge_home=out.home,
        ridge_away=out.away,
        v5_home=out.home + 1.0,
        v5_away=out.away - 1.0,
        p3_margin=3.0,
    )


def make_increment4(predictions: pd.DataFrame) -> pd.DataFrame:
    rows = runner.ridge.team_rows(predictions)
    return rows.loc[
        rows.season.isin(runner.SCORED), ["season", "game_id", "role"]
    ].assign(r1=24.0)


@pytest.fixture(scope="module")
def games():
    return make_games()


@pytest.fixture(scope="module")
def data(games):
    predictions = make_predictions(games)
    return runner.build_inputs(
        games, make_values(games), predictions, make_increment4(predictions)
    )


@pytest.fixture(scope="module")
def scored(data):
    rows, folds = runner.forecast(data)
    ratings = runner.components(
        data.coefficients, data.weekly, {arm: folds[arm] for arm in runner.ARMS}
    )
    return rows, folds, ratings


def at(weekly: pd.DataFrame, team: str, week: int, unit: str = "offense"):
    (row,) = weekly.query(
        "season == 2022 and week == @week and team == @team and unit == @unit"
    ).to_dict("records")
    return row


# ------------------------------------------------------------------ inputs
def test_weight_is_zero_below_two_usable_games(data):
    assert data.weekly.query("season == 2022 and week == 1").empty
    one, two = at(data.weekly, "A", 2), at(data.weekly, "A", 3)

    assert (one["ppp_n"], one["ppp_w"]) == (1, 0.0)
    assert (two["ppp_n"], two["ppp_w"]) == (2, pytest.approx(1 / 3))
    assert at(data.weekly, "A", 5)["ppp_w"] == pytest.approx(0.5)


def test_value_is_centered_on_the_equal_weight_fbs_mean(data):
    centered = data.weekly.groupby(["season", "week", "unit"]).ppp_x.mean()
    assert centered.abs().max() < 1e-12


def test_missing_finishing_leaves_the_other_terms(data):
    row = at(data.weekly, "H", 8)

    assert row["finishing_n"] == 0 < row["N"]
    assert row["finishing_w"] == 0.0 and np.isnan(row["finishing_x"])
    assert row["ppp_w"] > 0 and row["opportunity_creation_w"] > 0


def test_defense_terms_come_from_the_opponent_in_both_orientations(data):
    rows = runner.term_rows(data.base, data.weekly)
    week8 = rows.query("season == 2022 and week == 8 and population == 'fbs_fbs'")
    assert set(week8.role) == {"home", "away"}
    for row in week8.itertuples(index=False):
        own = at(data.weekly, row.team, 8, "offense")
        other = at(data.weekly, row.opponent, 8, "defense")
        assert row.x_ppp_offense == own["ppp_x"]
        assert row.x_ppp_defense == other["ppp_x"]
        assert (row.N_offense, row.N_defense) == (own["N"], other["N"])


def test_fcs_offense_takes_the_fbs_defense_term_and_gives_none(data):
    rows = runner.term_rows(data.base, data.weekly).query(
        "season == 2022 and week == 6"
    )
    fcs = rows.loc[rows.team.eq(FCS_TEAM)].iloc[0]
    facing = rows.loc[rows.opponent.eq(FCS_TEAM)].iloc[0]

    assert fcs.w_ppp_offense == 0 and fcs.w_ppp_defense > 0
    assert facing.w_ppp_offense > 0 and facing.w_ppp_defense == 0


def test_later_games_leave_earlier_inputs_unchanged(games, data):
    later = make_values(games)
    changed = later.season.eq(2022) & later.game_id.ge(2022 * 1000 + 80)
    later.loc[changed, "ppp_num"] += 5.0
    weekly = runner.weekly_terms(later, games)
    early = "season < 2022 or (season == 2022 and week <= 8)"

    pd.testing.assert_frame_equal(data.weekly.query(early), weekly.query(early))
    assert not data.weekly.query("season == 2022 and week == 10").ppp_x.equals(
        weekly.query("season == 2022 and week == 10").ppp_x
    )


@pytest.mark.parametrize("season", [2020, 2026])
def test_excluded_seasons_are_refused(games, season):
    bad = games.head(4).assign(season=season)
    for call in (
        lambda: runner.schedule_rows(bad),
        lambda: runner.weekly_terms(make_values(games.head(4)), bad),
    ):
        with pytest.raises(ValueError, match="refused"):
            call()


# ------------------------------------------------------------------ fit
def test_fit_uses_earlier_seasons_only(data):
    rows = runner.term_rows(data.base, data.weekly)
    _, folds = runner.fit_arm(rows, runner.TERMS["a"])
    later = rows.copy()
    later.loc[later.season.ge(2023), "actual"] += 30.0
    _, changed = runner.fit_arm(later, runner.TERMS["a"])

    assert changed[:2] == folds[:2]  # 2022 and 2023 folds train before 2023
    assert changed[2:] != folds[2:]


def test_forecast_equals_r0_only_when_every_term_is_zero(scored):
    rows, _, _ = scored
    rows = rows.loc[rows.season.isin(runner.SCORED)]
    none = rows.w_ppp_offense.eq(0) & rows.w_ppp_defense.eq(0)

    assert (rows.loc[none, "a"] == rows.loc[none, "r0"]).all() and none.any()
    assert (rows.loc[~none, "a"] != rows.loc[~none, "r0"]).any()


def test_rank_deficient_design_stops(data):
    rows = runner.term_rows(data.base, data.weekly)
    with pytest.raises(ValueError, match="Rank-deficient"):
        runner.fit_arm(rows, runner.TERMS["a"][:1] * 2)


def test_zero_training_sd_stops(data):
    rows = runner.term_rows(data.base, data.weekly).assign(x_ppp_offense=0.0)
    with pytest.raises(ValueError, match="No positive training SD"):
        runner.fit_arm(rows, runner.TERMS["a"])


# ------------------------------------------------------------------ placebos
@pytest.mark.parametrize("arm", runner.ARMS)
def test_placebo_preserves_exposure_missingness_and_pairs(data, arm):
    placebo = runner.placebo_weekly(data.weekly, arm)
    receipt = runner.check_placebo(data.weekly, placebo, arm)

    assert receipt["recipients_changed"] > 0
    pd.testing.assert_frame_equal(placebo, runner.placebo_weekly(data.weekly, arm))


def test_placebo_donors_include_teams_without_a_game_that_week(data, games):
    week6 = games.query("season == 2022 and week == 6")
    idle = set(TEAMS) - set(week6.home_team) - set(week6.away_team)
    assert idle
    placebo = runner.placebo_weekly(data.weekly, "a")
    key = "season == 2022 and week == 6 and unit == 'offense'"
    before = data.weekly.query(key).set_index("team").ppp_x
    after = placebo.query(key).set_index("team").ppp_x
    playing = [t for t in after.index if t not in idle]

    assert sorted(before) == sorted(after)
    assert set(after[playing]) & set(before[list(idle)])


def test_check_placebo_refuses_a_value_outside_its_group(data):
    placebo = runner.placebo_weekly(data.weekly, "a")
    active = placebo.index[placebo.ppp_w.gt(0)][0]
    placebo.loc[active, "ppp_x"] = 99.0
    with pytest.raises(ValueError, match="donor values"):
        runner.check_placebo(data.weekly, placebo, "a")


# ------------------------------------------------------------------ ridge capture
def test_capture_restores_the_fit_after_an_exception():
    original = models._ridge_fit
    with pytest.raises(KeyboardInterrupt):
        with runner.capture_ridge():
            assert models._ridge_fit is not original
            raise KeyboardInterrupt
    assert models._ridge_fit is original


def test_capture_counts_weekly_fits_and_rebuilds_r0(data, games):
    cutoffs = len(games[["season", "week"]].drop_duplicates())

    assert data.capture["weekly_fits"] == len(data.coefficients) == cutoffs
    assert data.capture["season_end_fits"] == len(SEASONS)
    assert data.capture["captured_calls"] == cutoffs + len(SEASONS)
    assert (
        runner.theta_parity(data.base, data.coefficients)["max_absolute_difference"]
        <= runner.TOL
    )
    with pytest.raises(ValueError, match="differs from R0"):
        runner.theta_parity(data.base.assign(r0=data.base.r0 + 1e-6), data.coefficients)


def test_team_identity_mapping_is_checked(games):
    teams = runner.team_identities(games.query("season == 2022"))
    index = {"FCS": 0, **{IDS[t]: i + 1 for i, t in enumerate(TEAMS)}}
    positions = runner.entity_positions(index, teams)

    assert positions[FCS_TEAM] == 0 and positions["A"] == index[IDS["A"]]
    with pytest.raises(ValueError, match="differ from the FBS teams"):
        runner.entity_positions({k: v for k, v in index.items() if k != 1}, teams)
    with pytest.raises(ValueError, match="not unique"):
        runner.entity_positions(index | {1: 2}, teams)
    renamed = games.query("season == 2022").copy()
    renamed.loc[renamed.index[0], "away_id"] = 99
    with pytest.raises(ValueError, match="Conflicting name"):
        runner.team_identities(renamed)


# ------------------------------------------------------------------ components
def test_components_satisfy_the_rating_identities(scored):
    rows, _, ratings = scored
    receipt = runner.check_components(ratings, rows)

    assert set(receipt) == {"r0", *runner.ARMS}
    final = ratings.query("arm == 'c' and season == 2025 and week == 12")
    assert final[["O", "D"]].mean().abs().max() < 1e-12
    # D is points prevented: allowing more points lowers it.
    assert final.D.corr(final.b) == pytest.approx(-1.0)


def test_neutral_and_home_margins_follow_the_rating_gap(scored):
    rows, _, ratings = scored
    part = ratings.query("arm == 'a'").set_index(["season", "week", "team"])
    games = rows.query("season == 2022 and week == 8 and population == 'fbs_fbs'")
    seen = set()
    for game_id, pair in games.groupby("game_id"):
        home = pair.loc[pair.role.eq("home")].iloc[0]
        away = pair.loc[pair.role.eq("away")].iloc[0]
        first, second = (part.loc[(2022, 8, t)] for t in (home.team, away.team))
        venue = 2 * first.h * home.sign
        assert home.a - away.a == pytest.approx(first.R - second.R + venue)
        seen.add(home.sign)
    assert seen == {0.0, 1.0}


def test_component_check_refuses_a_shifted_rating(scored):
    rows, _, ratings = scored
    bad = ratings.assign(O=ratings.O + 1e-6)
    with pytest.raises(ValueError, match="Rating identity failed"):
        runner.check_components(bad, rows)


# ------------------------------------------------------------------ gains and decisions
def _toy_games(errors: dict[str, float]) -> pd.DataFrame:
    """Forty games in forty blocks; each arm misses both scores by its error."""
    games = pd.DataFrame(
        {
            "season": np.repeat(2022, 40),
            "week": np.arange(40),
            "home_team": [f"H{i}" for i in range(40)],
            "away_team": [f"A{i}" for i in range(40)],
            "actual_home": 30.0,
            "actual_away": 20.0,
        }
    )
    for arm, error in errors.items():
        games[f"{arm}_home"] = 30.0 + error
        games[f"{arm}_away"] = 20.0 + error
    return games


@pytest.mark.parametrize(
    "comparator,candidate",
    [("r0", "a"), ("a", "b"), ("b", "c"), ("r0", "c"), ("p_a", "a")],
)
def test_gain_is_comparator_mae_minus_candidate_mae(comparator, candidate):
    games = _toy_games({comparator: 5.0, candidate: 3.0})
    blocks, index = runner.shared_index(games)

    better = runner.compare(games, comparator, candidate, blocks, index)
    worse = runner.compare(games, candidate, comparator, blocks, index)
    sliced = runner.slice_gain(
        games, games.week.lt(5).to_numpy(), comparator, candidate, blocks, index
    )

    assert better["gain"] == sliced["gain"] == pytest.approx(2.0)
    assert better["lower"] == pytest.approx(2.0) and better["p"] == 1 / 2001
    assert worse["gain"] == pytest.approx(-2.0) and worse["p"] == 1.0


def test_an_invalid_team_variance_keeps_the_deciding_statistics(monkeypatch):
    def fail(*args):
        raise ValueError("dyadic_team_se: invalid variance -1")

    monkeypatch.setattr(runner, "paired_summary", fail)
    games = _toy_games({"r0": 5.0, "a": 3.0})
    blocks, index = runner.shared_index(games)
    result = runner.compare(games, "r0", "a", blocks, index)

    assert result["gain"] == result["lower"] == pytest.approx(2.0)
    assert result["dyadic_team_ci95"] is None


def test_a_replicate_at_zero_counts_against_the_arm():
    replicates = np.array([0.0, 1.0, 2.0, 3.0])
    assert runner.p_value(replicates) == pytest.approx(2 / 5)


@pytest.mark.parametrize(
    "gain,lower,upper,p,head,worst,expected",
    [
        (0.01, 0.0, 0.04, 0.01, 1.0, 0.0, "close"),
        (0.06, 0.01, 0.10, 0.01, 0.01, 0.10, "retain"),
        (0.04, 0.01, 0.10, 0.01, 0.01, 0.0, "inconclusive"),  # below delta
        (0.06, 0.0, 0.10, 0.01, 0.01, 0.0, "inconclusive"),  # lower bound
        (0.06, 0.01, 0.10, 0.05, 0.01, 0.0, "inconclusive"),  # Holm p
        (0.06, 0.01, 0.10, 0.01, 0.0, 0.0, "inconclusive"),  # placebo head to head
        (0.06, 0.01, 0.10, 0.01, 0.01, 0.11, "inconclusive"),  # season limit
    ],
)
def test_step_decision_branches(gain, lower, upper, p, head, worst, expected):
    assert runner.step_result(gain, lower, upper, p, head, worst, 0.05) == expected


def test_placebo_pause_rule():
    assert runner.pauses(0.02, 0.04, 0.001, 0.02)
    assert not runner.pauses(0.019, 0.04, 0.001, 0.02)
    assert not runner.pauses(0.03, 0.05, 0.001, 0.02)
    assert not runner.pauses(0.03, 0.04, 0.0, 0.02)


@pytest.mark.parametrize(
    "decisions,cumulative,pairs,expected",
    [
        # C survives over an inconclusive B once it beats the eligible A.
        (("retain", "inconclusive", "retain"), (0.1, 0.11, 0.2), 0.01, ("c", "ac")),
        # C does not beat the eligible A.
        (("retain", "inconclusive", "retain"), (0.1, 0.11, 0.2), -0.01, ("a", "a")),
        # A retained step still needs the cumulative gain.
        (("retain", "close", "close"), (0.04, 0.0, 0.0), 0.01, (None, "")),
        (("close", "close", "close"), (0.1, 0.1, 0.1), 0.01, (None, "")),
        # A paused family has no survivor.
        (("paused", "paused", "paused"), (0.2, 0.2, 0.2), 0.01, (None, "")),
    ],
)
def test_survivor_branches(decisions, cumulative, pairs, expected):
    winner, eligible = runner.survivor(
        dict(zip(runner.ARMS, decisions)),
        {arm: (g, g) for arm, g in zip(runner.ARMS, cumulative)},
        {("b", "a"): pairs, ("c", "a"): pairs, ("c", "b"): pairs},
    )
    assert (winner, "".join(eligible)) == expected


def test_evaluation_orients_every_comparison(scored):
    rows, _, _ = scored
    games = runner.game_table(rows)
    result = runner.evaluate(games)
    mae = {
        arm: runner.ridge._losses(games, arm)["team"].mean()
        for arm in ("r0", "a", "b", "c", "p_a", "p_b", "p_c")
    }
    for arm, previous in runner.PRECEDING.items():
        assert result["steps"][arm]["gain"] == pytest.approx(mae[previous] - mae[arm])
        assert result["placebo_steps"][arm]["gain"] == pytest.approx(
            mae[previous] - mae[f"p_{arm}"]
        )
        assert result["over_placebo"][arm]["gain"] == pytest.approx(
            mae[f"p_{arm}"] - mae[arm]
        )
        assert result["cumulative_over_r0"][arm]["gain"] == pytest.approx(
            mae["r0"] - mae[arm]
        )
    assert result["higher_over_lower"]["c_over_a"]["gain"] == pytest.approx(
        mae["a"] - mae["c"]
    )


def test_a_passing_placebo_pauses_the_family(scored):
    rows, _, _ = scored
    games = runner.game_table(rows)
    for side in ("home", "away"):
        games[f"p_a_{side}"] = games[f"actual_{side}"]
    result = runner.evaluate(games)

    assert result["family_paused"] and result["pausing_placebos"] == ["p_a"]
    assert set(result["decisions"].values()) == {"paused"}
    assert result["survivor"] is None
    assert set(result["step_results_before_pause"]) == set(runner.ARMS)


def test_v5_gates_match_the_selection_round_function():
    games = _toy_games({"v5": 5.0, "a": 3.0}).assign(population="fbs_fbs")
    games["week"] = games.week % 12 + 1
    blocks, index = runner.shared_index(games)
    ours = runner.v5_gates(games, "a", blocks, index)
    theirs = runner.selection.gates(games, "a", blocks, index)

    assert ours["passed"] is True
    assert {k: v["passed"] for k, v in ours.items() if k != "passed"} == {
        k: v["passed"] for k, v in theirs.items() if k != "passed"
    }
    assert ours["E1"]["block_ci95"] == theirs["E1"]["block_ci95"]
    assert ours["E2"]["worse_by"] == theirs["E2"]["worse_by"]


# ------------------------------------------------------------------ activation
def test_activation_gate_passes_and_fails(games, data):
    rows = runner.term_rows(runner.schedule_rows(games), data.weekly)
    passing = runner.activation(rows)
    thin = rows.assign(w_finishing_offense=0.0)
    failing = runner.activation(thin)

    assert passing["gate_passed"]
    assert set(passing["gate"]) == {
        "ppp:offense",
        "ppp:defense",
        "opportunity_creation:offense",
        "opportunity_creation:defense",
        "finishing:offense",
    }
    assert not failing["gate_passed"]
    assert not failing["gate"]["finishing:offense"]["passed"]
    assert failing["gate"]["ppp:offense"]["passed"]
    pooled = passing["terms"]["fbs_fbs"]["ppp:offense"]["pooled"]
    assert pooled["available"] > pooled["active"]  # one game is available, not active


# ------------------------------------------------------------------ one look
def _head() -> str:
    return runner.benchmarks._git("rev-parse", "HEAD").decode().strip()


@pytest.fixture
def lab(monkeypatch, tmp_path, data):
    """Preflight, declaration and the real ledger over a local lab, synthetic data."""
    for name in list(os.environ):
        if name.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(name)
    commit = _head()
    real_git = runner.benchmarks._git
    read_protocol = ledger.git_protocol_reader

    def git(*args):
        if args[0] == "show":  # the runner under test may be uncommitted
            return (ledger.REPO_ROOT / args[1].split(":", 1)[1]).read_bytes()
        return real_git(*args)

    reference = signals.input_rows(data.values, data.games, runner.MEASURES).query(
        "season <= 2021"
    )
    monkeypatch.setattr(runner.benchmarks, "_git", git)
    monkeypatch.setattr(ledger, "git_protocol_reader", lambda _: read_protocol(commit))
    monkeypatch.setattr(runner.benchmarks, "_require_clean", lambda: commit)
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(tmp_path))
    (tmp_path / "input.bin").write_bytes(b"pinned")
    for name, value in {
        "CONFIG": tmp_path / "config.json",
        "EXPECTED_LOOK": 1,
        "assemble": lambda root, storage: data,
        "input_pins": lambda root: {"input.bin": sha256(b"pinned")},
        "values_parity": lambda storage, values: {},
        "increment3_rows": lambda storage: reference,
        "availability_parity": lambda storage, inputs: {},
        "power": lambda root: {"mde_unadjusted": 0.057},
    }.items():
        monkeypatch.setattr(runner, name, value)
    monkeypatch.setattr(runner.ridge, "replay_r0", lambda root, neutral: {})
    storage = runner.benchmarks._local_storage()
    return type("Lab", (), {"root": tmp_path, "storage": storage, "commit": commit})()


def _looks(lab):
    return ledger.read_all(lab.storage, PROTOCOL_ID)


def test_preflight_declare_score_and_report_register_one_look(lab):
    stage = runner.preflight(lab.root)
    assert stage["gate_passed"] and runner.preflight(lab.root) == stage
    runner.declare(stage["stage_key"])
    assert _looks(lab) == []  # neither step registers anything
    with pytest.raises(ValueError, match="no registered look"):
        runner.run(lab.root, report=True)

    first = runner.run(lab.root, report=False)
    with pytest.raises(ValueError, match="second scoring look is refused"):
        runner.run(lab.root, report=False)

    assert runner.run(lab.root, report=True) == first
    assert [(e["family"], e["look_count"]) for e in _looks(lab)] == [(runner.FAMILY, 1)]
    saved = lab.storage.output.read(
        f"{runner.RUNS}/f3-possession-{lab.commit[:12]}/metrics.json"
    )
    assert json.loads(saved)["evaluation"]["decisions"] == first["decisions"]


def test_unexpected_ledger_position_registers_nothing(lab, monkeypatch):
    runner.declare(runner.preflight(lab.root)["stage_key"])
    monkeypatch.setattr(runner, "EXPECTED_LOOK", 8)
    with pytest.raises(ValueError, match="Expected ledger look 8"):
        runner.run(lab.root, report=False)
    assert _looks(lab) == []


def test_failed_gate_cannot_be_declared(lab, monkeypatch):
    real = runner.activation
    monkeypatch.setattr(
        runner, "activation", lambda rows: real(rows) | {"gate_passed": False}
    )
    stage = runner.preflight(lab.root)
    with pytest.raises(ValueError, match="coverage gate failed"):
        runner.declare(stage["stage_key"])
    assert not runner.CONFIG.exists() and _looks(lab) == []


def test_a_changed_input_stops_the_look(lab):
    runner.declare(runner.preflight(lab.root)["stage_key"])
    (lab.root / "input.bin").write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum mismatch"):
        runner.run(lab.root, report=False)
    assert _looks(lab) == []

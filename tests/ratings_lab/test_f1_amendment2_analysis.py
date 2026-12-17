"""F1 Amendment 2 analysis: behavior on small synthetic fixtures."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import joint_solver as js
from cks_picks_cfb.ratings_lab.artifacts import LocalLabStore, ResearchStorage
from cks_picks_cfb.ratings_lab.scoring import DEFAULT_SEED, block_index_matrix
from scripts.research import f1_amendment2_analysis as analysis
from scripts.research import f1_rating_solver as runner

FBS = [f"F{i}" for i in range(12)]
FCS = ["X0", "X1", "X2"]
TEAMS = FBS + FCS


SCHEDULED_FCS = FCS[:2]  # the last team never plays


def _inputs():
    """The fields Parts A and C read, for a tiny league over every season."""
    rng = np.random.default_rng(4)
    tiers, z_term, priors, observations, frame = {}, {}, [], [], []
    for season in js.SEASONS:
        for i, team in enumerate(TEAMS):
            tiers[season, team] = (
                js.FCS_TIER if team in FCS else ("P4" if i < 6 else "G5")
            )
            for role in js.ROLES:
                z_term[season, team, role] = rng.normal()
                priors.append((season, team, role, rng.normal(), 0.5))
        for week in (1, 2):
            order = rng.permutation(TEAMS[:-1])
            for g, (home, away) in enumerate(zip(order[::2], order[1::2])):
                game_id = season * 1000 + week * 100 + g
                fcs = float(home in FCS or away in FCS)
                frame.append((season, week, game_id, home, away, fcs))
                for team, opponent in ((home, away), (away, home)):
                    observations.append((season, week, game_id, team, opponent))
    frame = pd.DataFrame(
        frame,
        columns=["season", "week", "game_id", "home_team", "away_team", "FCS"],
    )
    return SimpleNamespace(
        games=frame,
        frame=frame,
        observations=pd.DataFrame(
            observations, columns=["season", "week", "game_id", "team", "opponent"]
        ),
        priors=pd.DataFrame(
            priors,
            columns=["season", "team", "unit_role", "prior_mean", "prior_variance"],
        ),
        tiers=tiers,
        z_term=z_term,
    )


def _proxy_games(seed=1):
    rng = np.random.default_rng(seed)
    games = pd.DataFrame(
        [
            {"season": s, "week": w, "game_id": s * 1000 + w * 20 + g}
            for s in runner.SCORED
            for w in range(1, 9)
            for g in range(4)
        ]
    )
    return games.assign(
        margin=rng.normal(0, 4, len(games)),
        team=rng.normal(0, 2, len(games)),
        total=rng.normal(0, 3, len(games)),
    )


@pytest.fixture(scope="module")
def proxy():
    return analysis.build_proxy(_proxy_games())


def test_tier_sensitivity_without_2015_falls_back_through_2018():
    inp = _inputs()

    variants = analysis.tier_sensitivity(inp)["variants"]

    def fallback(variant):
        return [
            int(season)
            for season, cell in variants[variant].items()
            if cell["offense"]["individual_teams_use_v5_priors"]
        ]

    assert fallback("all_seasons") == [2016, 2017]
    assert fallback("without_2015") == [2016, 2017, 2018]
    assert variants["without_2015"]["2018"]["offense"]["season_pairs"] == 1
    assert variants["without_2015"]["2018"]["defense"]["fcs_composite"] == {
        "mean": pytest.approx(
            inp.priors.query(
                "season == 2018 and unit_role == 'defense' and team in @SCHEDULED_FCS"
            ).prior_mean.mean()
        ),
        "variance": js.FCS_DEFAULT_VARIANCE,
    }


def _evidence(**changes):
    values = dict(
        overall=js.Comparison(0.3, 0.1, 0.5, 0.01),
        early=js.Comparison(0.1, -0.1, 0.3, 0.2),
        control_lower=0.05,
        team_score_lower=-0.2,
        total_lower=-0.3,
        team_score_gain=0.0,
        total_gain=0.0,
        season_gains={2022: 0.2},
    )
    return js.StepEvidence(**values | changes)


@pytest.mark.parametrize(
    "changes, paused, expected",
    [
        ({"team_score_lower": 0.0, "total_lower": 0.0}, False, "retain"),
        ({"team_score_lower": -0.05, "total_lower": 0.0}, False, "inconclusive"),
        ({"team_score_lower": 0.0, "total_lower": -0.10}, False, "inconclusive"),
        ({"team_score_lower": 0.0, "total_lower": 0.0}, True, "paused"),
    ],
)
def test_policy_a_still_judges_the_secondary_lower_bounds(changes, paused, expected):
    # Point estimates are beyond both limits: policy A never reads them.
    evidence = _evidence(team_score_gain=-9.0, total_gain=-9.0, **changes)

    result = analysis.policy_outcome("A", "A", evidence, -9.0, -9.0, paused=paused)

    assert result == expected


@pytest.mark.parametrize(
    "team, total, expected",
    [
        (-0.05, -0.10, "retain"),
        (-0.0501, -0.10, "inconclusive"),
        (-0.05, -0.1001, "inconclusive"),
    ],
)
def test_policy_b_tests_the_two_secondary_points_inclusively(team, total, expected):
    result = analysis.policy_outcome("B", "A", _evidence(), team, total, paused=False)

    assert result == expected


@pytest.mark.parametrize(
    "changes",
    [
        {"control_lower": -0.01},
        {"season_gains": {2022: -0.3}},
        {"overall": js.Comparison(0.05, -0.02, 0.1, 0.5)},
    ],
)
def test_policy_b_leaves_every_other_requirement(changes):
    evidence = _evidence(**changes)

    result = analysis.policy_outcome("B", "A", evidence, 1.0, 1.0, paused=False)

    assert result == analysis.policy_outcome("A", "A", evidence, 1.0, 1.0, paused=False)
    assert result != "retain"


def test_policy_b_keeps_the_specialist_team_score_bound():
    evidence = _evidence(
        overall=js.Comparison(0.05, -0.02, 0.3, 0.5),
        early=js.Comparison(0.4, 0.1, 0.7, 0.01),
    )

    result = analysis.policy_outcome("B", "A", evidence, 1.0, 1.0, paused=False)

    assert result == "inconclusive"  # team-score lower bound -0.2 blocks specialist


@pytest.mark.parametrize("bracket", analysis.BRACKETS)
def test_comparison_identities_hold_in_every_dataset(proxy, bracket):
    cell = analysis.Cell(bracket, 1.0, 1.5, "chain", "beyond")
    picks, signs = analysis.draw(proxy, 5)

    for d in range(5):
        rows, position, *_ = analysis.dataset(proxy, picks[d])
        losses = analysis.model_losses(
            analysis.increments(proxy, cell, rows, position, signs[d])
        )

        def gain(model, base):
            return np.stack(
                [losses[base][m] - losses[model][m] for m in analysis.METRICS]
            )

        np.testing.assert_allclose(
            gain("a", "v5"), gain("a", "p_a") + gain("p_a", "v5"), atol=1e-12
        )
        np.testing.assert_allclose(
            gain("b", "v5"), gain("b", "a") + gain("a", "v5"), atol=1e-12
        )


def test_draws_resample_within_season_and_ignore_the_dataset_count(proxy):
    picks, signs = analysis.draw(proxy, 6)

    assert (proxy.season[picks] == proxy.season).all()
    assert set(np.unique(signs)) == {-1.0, 1.0}
    np.testing.assert_array_equal(picks[:3], analysis.draw(proxy, 3)[0])


def test_variability_scaling_preserves_correlations(proxy):
    picks, signs = analysis.draw(proxy, 1)
    rows, position, *_ = analysis.dataset(proxy, picks[0])

    def noise(v):
        cell = analysis.Cell("default", v, 1.0, "chain", "unchanged")
        gain = analysis.increments(proxy, cell, rows, position, signs[0])
        return (gain - analysis.true_gains(cell)[:, :, None]).reshape(18, -1)

    np.testing.assert_allclose(noise(0.25), 0.25 * noise(1.0), atol=1e-12)
    np.testing.assert_allclose(np.corrcoef(noise(0.25)), np.corrcoef(noise(1.0)))


def test_layers_agree_without_noise(proxy):
    picks, signs = analysis.draw(proxy, 3)
    means = analysis.noise_means(proxy, picks, signs)["pooled"]
    index = block_index_matrix(np.arange(len(proxy.season)), 2000, DEFAULT_SEED)
    for secondary in ("unchanged", "beyond"):
        cell = analysis.Cell("default", 0.0, 1.5, "chain", secondary)
        approximate = analysis.approximate_evidence(proxy, cell, means)

        for d in range(3):
            exact = analysis.exact_flags(proxy, [cell], picks[d], signs[d], index)

            harms = analysis.harm_classes(cell.structure, cell.secondary)
            np.testing.assert_array_equal(
                exact[0], analysis.flags(approximate(d), harms)
            )


def test_approximate_point_estimates_equal_the_dataset_gains(proxy):
    picks, signs = analysis.draw(proxy, 2)
    cell = analysis.Cell("common_sign", 0.5, 1.0, "chain", "at_limits")
    means = analysis.noise_means(proxy, picks, signs)["pooled"]
    approximate = analysis.approximate_evidence(proxy, cell, means)(1)
    rows, position, early, season = analysis.dataset(proxy, picks[1])
    gain = analysis.increments(proxy, cell, rows, position, signs[1])

    step = approximate["steps"]["B"]

    assert step["overall"]["gain"] == pytest.approx(gain[1, 0].mean())
    assert step["early"]["gain"] == pytest.approx(gain[1, 0][early].mean())
    assert step["team"]["gain"] == pytest.approx(gain[1, 1].mean())
    assert step["season_gains"][2024] == pytest.approx(
        gain[1, 0][season == 2024].mean()
    )
    assert approximate["controls"]["P-B"]["gain"] == pytest.approx(gain[4, 0].mean())


MODELS = ("v5", "v5_rs", "a", "b", "c", "p_a", "p_b", "p_c")


def _scored_games(factors, seed=5):
    rng = np.random.default_rng(seed)
    games = _proxy_games()[["season", "week", "game_id"]]
    size = len(games)
    games = games.assign(
        home_team=[f"H{i % 9}" for i in range(size)],
        away_team=[f"A{i % 7}" for i in range(size)],
        population="fbs_fbs",
        actual_home=rng.normal(28, 8, size),
        actual_away=rng.normal(24, 8, size),
    )
    margin = games.actual_home - games.actual_away
    total = games.actual_home + games.actual_away
    error = rng.normal(0, 14, size)
    for model in MODELS:
        predicted = margin + error * factors.get(model, 1.0)
        predicted = predicted + rng.normal(0, 0.3, size)
        games[f"{model}_home"] = (total + predicted) / 2
        games[f"{model}_away"] = (total - predicted) / 2
    return games


@pytest.mark.parametrize(
    "factors",
    [
        {"a": 0.9, "b": 0.8, "c": 0.7, "p_b": 0.9, "p_c": 0.8},
        {"a": 0.9, "p_a": 0.85},
        {"b": 0.9, "c": 0.9, "p_c": 0.9},
        {},
    ],
)
def test_exact_replay_matches_runner_evaluate(factors):
    games = _scored_games(factors)
    blocks, index = runner.shared_index(games)
    losses = {
        model: {m: runner.losses(games, model, m) for m in analysis.METRICS}
        for model in MODELS
    }

    result = analysis.decide(
        analysis.exact_evidence(
            losses,
            blocks,
            index,
            games.week.le(runner.EARLY_WEEK).to_numpy(),
            games.season.to_numpy(),
        )
    )

    expected = runner.evaluate(games)
    assert list(result["paused"]) == expected["paused_controls"]
    assert result["B+"]["outcomes"] == expected["outcomes"]
    assert list(result["B+"]["eligible"]) == expected["eligible"]
    assert result["B+"]["survivor"] == expected["survivor"]
    for step in js.STEPS:
        own = result["steps"][step]
        assert own.overall.p_holm == expected["steps"][step]["overall"]["p_holm"]
        assert own.season_gains == {
            int(s): v for s, v in expected["steps"][step]["season_gains"].items()
        }


def _bplus_and_runner(games):
    blocks, index = runner.shared_index(games)
    losses = {
        model: {m: runner.losses(games, model, m) for m in analysis.METRICS}
        for model in MODELS
    }
    replayed = analysis.decide(
        analysis.exact_evidence(
            losses,
            blocks,
            index,
            games.week.le(runner.EARLY_WEEK).to_numpy(),
            games.season.to_numpy(),
        )
    )["B+"]
    result = runner.evaluate(games)
    assert replayed["outcomes"] == result["outcomes"]
    assert list(replayed["eligible"]) == result["eligible"]
    assert replayed["survivor"] == result["survivor"]
    return result


# Gains against V5 just inside, just outside and well away from each limit. The two
# layers differ only within 1e-12 of a limit (the analysis tolerates it).
TEAM_GAINS = (0.0, -0.025, -0.05 + 1e-9, -0.05 - 1e-9, -0.10 + 1e-9, -0.2)
TOTAL_GAINS = (0.0, -0.05, -0.10 + 1e-9, -0.10 - 1e-9, -0.20 + 1e-9, -0.4)


def test_runner_and_bplus_replay_agree_across_the_secondary_limits(monkeypatch):
    real = runner.losses
    seen = {"outcomes": set(), "eligible": set()}
    for trial in range(40):
        rng = np.random.default_rng(trial)
        factors = {m: rng.choice((0.85, 0.9, 0.95, 1.0)) for m in MODELS[2:]}
        if trial % 2:  # a clean chain, so eligibility turns on the secondaries
            factors = {"a": 0.9, "b": 0.8, "c": 0.7}
        inside = trial % 4 == 1  # the first three values are within the limits
        fixed = {
            (m, metric): rng.choice(values[:3] if inside else values)
            for m in ("a", "b", "c")
            for metric, values in (("team", TEAM_GAINS), ("total", TOTAL_GAINS))
        }

        def losses(games, model, target="margin", fixed=fixed):
            if target == "margin":
                return real(games, model, target)
            return np.full(len(games), -fixed.get((model, target), 0.0))

        monkeypatch.setattr(runner, "losses", losses)
        result = _bplus_and_runner(_scored_games(factors, seed=trial))
        seen["outcomes"] |= set(result["outcomes"].values())
        seen["eligible"].add(tuple(result["eligible"]))

    assert {"retain", "inconclusive"} <= seen["outcomes"]
    assert {(), ("A", "B", "C")} <= seen["eligible"]


@pytest.mark.parametrize("seed", range(8))
def test_runner_and_bplus_replay_agree_on_shifted_game_tables(seed):
    rng = np.random.default_rng(seed)
    factors = {m: rng.choice((0.85, 0.9, 1.0)) for m in MODELS[2:]}
    games = _scored_games(factors, seed=seed)
    for model in MODELS[1:]:
        shift = rng.choice((0.0, 0.03, 0.06, 0.3))
        games[f"{model}_home"] += shift
        games[f"{model}_away"] += shift

    _bplus_and_runner(games)


def test_policies_a_and_b_ignore_cumulative_secondaries():
    evidence = _passing_evidence([(-9.0, -9.0)] * 3)
    for step in evidence["steps"].values():
        step["team"] = step["total"] = {
            "gain": 0.0,
            "lower": 0.0,
            "upper": 0.1,
            "p": 0.5,
        }

    result = analysis.decide(evidence)

    assert result["A"]["eligible"] == result["B"]["eligible"] == ("A", "B", "C")
    assert result["B+"]["eligible"] == ()


def test_control_assignments_count_changed_units():
    inp = _inputs()

    result = analysis.control_assignments(inp)

    shuffled, _ = js.permute_opponents(inp.observations, inp.tiers)
    original = inp.observations.sort_values(
        ["season", "week", "game_id", "team"], ignore_index=True
    )
    assert result["P-A"]["changed"] == int(
        (shuffled.opponent != original.opponent).sum()
    )
    assert 0 < result["P-A"]["changed"] <= result["P-A"]["eligible"]
    tiered = result["P-B"]["current_tier_priors"]
    assert tiered["eligible"] == len(FBS) * len(js.SEASONS)
    assert 0 < tiered["changed"] <= tiered["eligible"]
    weeks = inp.frame.groupby(["season", "week"]).FCS
    constant = int(weeks.transform("nunique").eq(1).sum())
    assert result["P-C"]["games_in_constant_indicator_weeks"] == constant
    assert result["P-C"]["changed"] % 2 == 0  # swaps of a binary indicator
    assert result["P-C"]["changed"] <= result["P-C"]["eligible"] - constant


def test_harm_classes_show_a_cumulative_breach_from_within_limit_steps():
    classes = analysis.harm_classes("chain", "at_limits")

    assert classes["A"]["cumulative"] == "at_limit"
    assert classes["B"]["incremental"] == "at_limit"
    assert classes["B"]["every_step_within_limits_but_sum_beyond"]


def _passing_evidence(cumulative):
    """Every arm passes Policy B; ``cumulative`` is (team, total) by arm vs V5."""
    good = {"gain": 0.3, "lower": 0.1, "upper": 0.5, "p": 0.001}
    steps = {
        step: {
            "overall": good,
            "early": good,
            "over_control_lower": 0.1,
            "team": {**good, "gain": 0.0},
            "total": {**good, "gain": 0.0},
            "season_gains": {2022: 0.3},
            "over_v5": (0.5, 0.2, 0.1),
            "over_v5_secondary": {
                # lower bounds far beyond the limits: reported, never decisive
                "team": {"gain": team, "lower": -9.0},
                "total": {"gain": total, "lower": -9.0},
            },
        }
        for step, (team, total) in zip(js.STEPS, cumulative)
    }
    null = {"gain": 0.0, "lower": -0.1, "upper": 0.1, "p": 0.5}
    return {
        "steps": steps,
        "controls": dict.fromkeys(js.CONTROL_OF_STEP.values(), null),
        "c_over_b_lower": 0.1,
    }


@pytest.mark.parametrize(
    "team, total, eligible",
    [
        (-0.05, -0.10, ("A", "B", "C")),
        (-0.0501, -0.10, ("A",)),
        (-0.05, -0.1001, ("A",)),
    ],
)
def test_bplus_keeps_b_outcomes_and_gates_eligibility_inclusively(
    team, total, eligible
):
    result = analysis.decide(_passing_evidence([(0, 0), (team, total), (0, 0)]))

    assert result["B+"]["outcomes"] == result["B"]["outcomes"]
    assert set(result["B"]["outcomes"].values()) == {"retain"}
    assert result["B"]["eligible"] == ("A", "B", "C")
    # B ineligible on its cumulative change blocks C as well
    assert result["B+"]["eligible"] == eligible
    assert result["B+"]["survivor"] == eligible[-1]


def test_bplus_cannot_differ_from_b_for_arm_a(proxy):
    picks, signs = analysis.draw(proxy, 100)
    means = analysis.noise_means(proxy, picks, signs)["pooled"]
    cell = analysis.Cell("default", 0.25, 2.0, "chain", "at_limits")
    evidence = analysis.approximate_evidence(proxy, cell, means)
    retained = 0

    for d in range(100):
        result = analysis.decide(evidence(d))
        retained += result["B"]["outcomes"]["A"] == "retain"

        assert ("A" in result["B+"]["eligible"]) == ("A" in result["B"]["eligible"])
    assert retained


def test_survivor_harm_is_counted_once_in_exclusive_classes():
    # Every step is at the limits, so the sums of B and C against V5 are beyond.
    harms = analysis.harm_classes("chain", "at_limits")
    evidence = _passing_evidence([(-0.05, -0.10), (-0.10, -0.20), (-0.15, -0.30)])

    row = dict(zip(analysis.FLAGS, analysis.flags(evidence, harms)))

    def set_flags(policy):
        return {
            name.removeprefix(f"{policy}.harm.")
            for name, value in row.items()
            if value and name.startswith(f"{policy}.harm.")
        }

    assert set_flags("B") == {"incremental.at_limit", "cumulative.beyond"}
    assert set_flags("B+") == {"incremental.at_limit", "cumulative.at_limit", "clean"}
    assert row["B.survivor.C"] and row["B+.survivor.A"]
    assert row["B+.fail.B.cumulative_team"] and not row["B+.fail.A.cumulative_total"]


def test_paired_counts_separate_b_plus_from_b():
    evidence = _passing_evidence([(0, 0), (-0.2, 0), (0, 0)])
    row = analysis.flags(evidence, analysis.harm_classes("chain", "unchanged"))

    result = analysis.report(analysis.tally(row[None]), 1)

    assert result["bplus_minus_b"]["survivor.C"]["difference"] == -1.0
    assert result["bplus_minus_b"]["survivor.A"]["difference"] == 1.0
    assert result["bplus_minus_b"]["retain.B"]["difference"] == 0.0
    assert result["b_minus_a"]["survivor.C"]["difference"] == 0.0
    assert not any(name.startswith("harm.") for name in result["b_minus_a"])


def test_p_c_diagnostic_expected_changes_follow_the_weekly_mix():
    frame = pd.DataFrame(
        {
            "season": 2022,
            "week": [1] * 4 + [2] * 3 + [3] * 2,
            "game_id": range(9),
            # week 1 mixed (1 of 4), week 2 all positive, week 3 none
            "FCS": [1.0, 0, 0, 0, 1, 1, 1, 0, 0],
        }
    )

    result = analysis.p_c_diagnostic(SimpleNamespace(frame=frame))

    assert result["expected_changed_games_uniform_shuffle"] == pytest.approx(1.5)
    assert result["original_positives"] == 4
    assert result["positives_in_all_positive_weeks"] == 3
    assert result["mixed_weeks"] == 1
    assert result["observed_changed_games"] == 2 * result["positives_moved"]
    assert result["mixed_weeks_changed"] == result["positives_moved"]
    assert result["share_of_positives_moved"] == result["positives_moved"] / 4


def test_fcs_composite_exposure_and_reading_on_a_small_league():
    inp = _inputs()
    kickoff = pd.to_datetime(
        [f"{s}-09-{7 * w:02d}T18:00Z" for s, w in zip(inp.games.season, inp.games.week)]
    )
    inp.games = inp.frame = inp.games.assign(kickoff_utc=kickoff)
    inp.observations = inp.observations.merge(
        inp.games[["game_id", "kickoff_utc"]], on="game_id"
    ).assign(venue=0.0, y=2.0, n=10.0)
    inp.scales = dict.fromkeys(js.SEASONS, js.Scales(2.0, 1.0, 2.0, 1.0))

    result = analysis.fcs_composite(inp)

    cell = result["variants"]["without_2015"]["2018"]["off"]
    assert cell["unclipped_variance"] is None  # only 2016 and 2017 remain
    assert cell["seasons_behind_variance"] == 2
    assert cell["variance"] == js.FCS_DEFAULT_VARIANCE
    assert cell["prior_exposure"]["8"] == 32.0
    # The last cutoff (week 2) sees week 1 only.
    last = cell["cutoffs"][-1]
    week_one = inp.observations.query("season == 2018 and week == 1 and team in @FCS")
    assert last["possessions"] == 10.0 * len(week_one) > 0
    assert last["weighted_possessions"]["0.95"] == pytest.approx(
        0.95 * last["possessions"]
    )
    proxy = 32.0 / (32.0 + last["possessions"])
    assert last["prior_weight_proxy"]["1.00"]["8"] == pytest.approx(proxy)
    assert cell["reading"]["1.00"]["8"] == analysis.reading(proxy)
    assert result["variants"]["all_seasons"]["2019"]["off"]["unclipped_variance"] >= 0


@pytest.mark.parametrize(
    "value, expected",
    [(0.9, "effectively_fixed"), (0.5, "prior_dominated"), (0.49, "neither")],
)
def test_prior_weight_readings(value, expected):
    assert analysis.reading(value) == expected


def test_recorder_rechecks_the_live_operands_of_a_warning_site():
    recorder = analysis.Recorder()

    with recorder.recording(), np.errstate(all="warn"):
        a = np.full((2, 2), 1e200)
        a @ a  # overflows for real

    (site,) = recorder.table()
    assert site["executions_rechecked"] == 1 and site["finite"] is False


def test_publish_is_create_once_and_requires_identical_receipts(tmp_path):
    storage = ResearchStorage(
        LocalLabStore(tmp_path / "source"), LocalLabStore(tmp_path / "output")
    )
    receipts = {"a.json": {"value": 1}}

    first = analysis.publish(storage, "c" * 40, receipts, {"seconds": 1})
    second = analysis.publish(storage, "c" * 40, receipts, {"seconds": 2})

    assert first["stage_sha256"] == second["stage_sha256"]
    with pytest.raises(ValueError, match="differs on rerun"):
        analysis.publish(storage, "c" * 40, {"a.json": {"value": 2}}, {})

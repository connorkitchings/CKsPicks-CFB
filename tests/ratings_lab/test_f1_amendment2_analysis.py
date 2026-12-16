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
        season_gains={2022: 0.2},
    )
    return js.StepEvidence(**values | changes)


@pytest.mark.parametrize("paused", [False, True])
def test_policy_a_equals_step_outcome(paused):
    rng = np.random.default_rng(2)
    for _ in range(200):
        gain, early = rng.normal(0.1, 0.3, 2)
        evidence = _evidence(
            overall=js.Comparison(gain, gain - 0.1, gain + 0.1, rng.random() / 5),
            early=js.Comparison(early, early - 0.1, early + 0.1, rng.random() / 5),
            team_score_lower=rng.normal(0, 0.1),
            total_lower=rng.normal(0, 0.2),
        )

        result = analysis.policy_outcome("A", "A", evidence, -9.0, -9.0, paused=paused)

        assert result == js.step_outcome("A", evidence, paused=paused)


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

    assert result == js.step_outcome("A", evidence, paused=False) != "retain"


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

            np.testing.assert_array_equal(exact[0], analysis.flags(approximate(d)))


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
    assert result["A"]["outcomes"] == expected["outcomes"]
    assert list(result["A"]["eligible"]) == expected["eligible"]
    assert result["A"]["survivor"] == expected["survivor"]
    for step in js.STEPS:
        own = result["steps"][step]
        assert own.overall.p_holm == expected["steps"][step]["overall"]["p_holm"]
        assert own.season_gains == {
            int(s): v for s, v in expected["steps"][step]["season_gains"].items()
        }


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

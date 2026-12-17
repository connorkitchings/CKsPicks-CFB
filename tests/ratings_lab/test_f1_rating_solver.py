"""F1 joint solver: contract §11 tests that do not need the runner."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from itertools import permutations

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import joint_solver as js
from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import canonical_json, sha256
from scripts.research import f1_rating_solver as runner

CONFIG = js.Config(16, 32, 0.95)
SCALES = js.Scales(1.9, 0.6, 2.1, 0.7)
FBS = [f"F{i}" for i in range(6)]
FCS = ["X0", "X1"]
TEAMS = FBS + FCS


def _tiers(seasons=js.SEASONS):
    tiers = {}
    for season in seasons:
        for i, team in enumerate(FBS):
            tiers[season, team] = "P4" if i < 3 else "G5"
        for team in FCS:
            tiers[season, team] = "FCS/other"
    return tiers


def _certified(season, teams=TEAMS, seed=1):
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        [
            {
                "season": season,
                "team": team,
                "unit_role": role,
                "prior_mean": rng.normal(),
                "prior_variance": rng.uniform(0.4, 1.0),
            }
            for team in teams
            for role in js.ROLES
        ]
    )


def _schedule(season=2022, weeks=5, teams=TEAMS, seed=2):
    """Offense rows for a random pairing of every team in every week."""
    rng = np.random.default_rng(seed)
    start = pd.Timestamp(f"{season}-09-03 18:00", tz="UTC")
    rows, game_id = [], season * 1000
    for week in range(1, weeks + 1):
        order = rng.permutation(teams)
        for home, away in zip(order[::2], order[1::2]):
            game_id += 1
            neutral = rng.random() < 0.2
            for team, opponent, venue in ((home, away, 1), (away, home, -1)):
                n = float(rng.integers(8, 15))
                rows.append(
                    {
                        "season": season,
                        "week": week,
                        "game_id": game_id,
                        "kickoff_utc": start + pd.Timedelta(weeks=week - 1),
                        "team": str(team),
                        "opponent": str(opponent),
                        "venue": 0.0 if neutral else float(venue),
                        "y": rng.normal(2.0, 0.8),
                        "n": n,
                    }
                )
    return pd.DataFrame(rows)


def _setup(season=2022, weeks=5, scales=SCALES, h_prior=0.1):
    priors = js.v5_priors(season, TEAMS, _certified(season), _tiers())
    observations = _schedule(season, weeks)
    data = js.design(observations, priors)
    return data, js.prior_system(priors, scales, h_prior), priors, observations


def _cutoff(season, week):
    return pd.Timestamp(f"{season}-09-03 18:00", tz="UTC") + pd.Timedelta(
        weeks=week - 1
    )


def _everything(data):
    return np.ones(len(data.y), dtype=bool)


def _z_term(seasons, teams=TEAMS, seed=3):
    rng = np.random.default_rng(seed)
    return {
        (season, team, role): float(rng.normal())
        for season in seasons
        for team in teams
        for role in js.ROLES
    }


# ------------------------------------------------------------ observations
def _long_rows(season=2022):
    game = {
        "season": season,
        "week": 1,
        "game_id": 1,
        "kickoff_utc": "2022-09-03T18:00:00Z",
        "measurement_id": "ppp",
        "coverage_status": "observed",
    }
    rows = []
    for team, opponent, numerator in (("F0", "F1", 21.0), ("F1", "F0", 10.0)):
        value = {"numerator": numerator, "denominator": 10.0}
        rows.append(
            game
            | value
            | {
                "team": team,
                "opponent": opponent,
                "unit_role": "offense",
                "raw_value": numerator / 10,
            }
        )
        rows.append(
            game
            | value
            | {
                "team": opponent,
                "opponent": team,
                "unit_role": "defense",
                "raw_value": numerator / 10,
            }
        )
    games = pd.DataFrame(
        [{"season": season, "game_id": 1, "home_team": "F0", "away_team": "F1"}]
    ).assign(neutral=False)
    return pd.DataFrame(rows), games


def test_ppp_observations_mirrored_game_yields_one_row_per_possession_set():
    observations, games = _long_rows()

    result = js.ppp_observations(observations, games, [])

    assert result[["team", "y", "n", "venue"]].values.tolist() == [
        ["F0", 2.1, 10.0, 1.0],
        ["F1", 1.0, 10.0, -1.0],
    ]


def test_ppp_observations_defense_mismatch_raises():
    observations, games = _long_rows()
    observations.loc[observations.unit_role.eq("defense"), "numerator"] += 1

    with pytest.raises(js.JointSolverError, match="mirror"):
        js.ppp_observations(observations, games, [])


def test_ppp_observations_postseason_game_is_excluded():
    observations, games = _long_rows()

    assert js.ppp_observations(observations, games, [(2022, 1)]).empty


@pytest.mark.parametrize("season", [2020, 2026])
def test_ppp_observations_forbidden_season_raises(season):
    observations, games = _long_rows(season)

    with pytest.raises(js.JointSolverError, match="refused"):
        js.ppp_observations(observations, games, [])


def test_require_regular_season_postseason_target_raises():
    games = pd.DataFrame({"season": [2022], "game_id": [7]})

    with pytest.raises(js.JointSolverError, match="postseason"):
        js.require_regular_season(games, [(2022, 7)])


# ------------------------------------------------------------ evidence and weights
def test_evidence_mask_applies_week_availability_and_target_exclusion():
    data, *_ = _setup()
    cutoff = _cutoff(2022, 3) + pd.Timedelta(hours=6)

    mask = js.evidence_mask(data, week=4, cutoff=cutoff, game_id=int(data.game_id[0]))

    assert set(data.week[mask]) == {1, 2, 3}
    assert data.game_id[0] not in data.game_id[mask]
    early = js.evidence_mask(data, week=4, cutoff=cutoff - pd.Timedelta(seconds=1))
    assert set(data.week[early]) == {1, 2}


def test_evidence_id_groups_targets_with_identical_evidence():
    data, *_ = _setup()

    first = js.evidence_mask(data, week=3, cutoff=_cutoff(2022, 3))
    later = js.evidence_mask(data, week=3, cutoff=_cutoff(2022, 3) + pd.Timedelta("1D"))
    other = js.evidence_mask(data, week=4, cutoff=_cutoff(2022, 4))

    assert js.evidence_id(data, first) == js.evidence_id(data, later)
    assert js.evidence_id(data, first) != js.evidence_id(data, other)


def test_group_targets_shares_one_solve_per_week_and_evidence_set():
    data, *_ = _setup()
    targets = pd.DataFrame(
        {
            "game_id": [9001, 9002, 9003, 9004],
            "week": [3, 3, 3, 4],
            "kickoff_utc": [
                _cutoff(2022, 3),
                _cutoff(2022, 3) + pd.Timedelta("1D"),
                _cutoff(2022, 2) + pd.Timedelta("1h"),
                _cutoff(2022, 4),
            ],
        }
    )

    groups = js.group_targets(data, targets)

    assert sorted(g.game_ids for g in groups) == [(9001, 9002), (9003,), (9004,)]


def test_weights_older_games_decay_by_week_age():
    data, *_ = _setup()
    mask = data.week < 4

    result = js.weights(data, mask, week=4, gamma=0.95)

    np.testing.assert_allclose(result, data.n[mask] * 0.95 ** (4 - data.week[mask]))


# ------------------------------------------------------------ solve
def test_solve_matches_dense_least_squares():
    data, system, *_ = _setup()
    mask = data.week < 4

    theta = js.solve(data, mask, system, CONFIG, week=4)

    np.testing.assert_allclose(
        theta, js.solve_dense(data, mask, system, CONFIG, week=4), atol=1e-9
    )


def test_season_solver_consecutive_weeks_same_evidence_are_solved_separately():
    data, system, *_ = _setup(weeks=3)
    solver = js.SeasonSolver(data, system, prior_id="A")

    fourth = solver.theta(week=4, cutoff=_cutoff(2022, 4), config=CONFIG)
    fifth = solver.theta(week=5, cutoff=_cutoff(2022, 5), config=CONFIG)

    mask = data.week < 4
    assert len(solver.solutions) == 2
    assert len({key.evidence_id for key in solver.solutions}) == 1
    for week, theta in ((4, fourth), (5, fifth)):
        direct = js.solve(data, mask, system, CONFIG, week=week)
        np.testing.assert_allclose(theta, direct, rtol=0, atol=1e-12)
    assert not np.allclose(fourth, fifth, rtol=0, atol=1e-8)


def test_season_solver_same_key_reuses_solution():
    data, system, *_ = _setup()
    solver = js.SeasonSolver(data, system, prior_id="A")

    first = solver.theta(week=3, cutoff=_cutoff(2022, 3), config=CONFIG, game_id=1)
    second = solver.theta(week=3, cutoff=_cutoff(2022, 3), config=CONFIG, game_id=2)

    assert first is second


def test_solve_2015_first_cutoff_states_equal_prior_z():
    data, system, priors, observations = _setup(2015, scales=js.Scales(0, 1, 0, 1))
    solver = js.SeasonSolver(data, system, prior_id="A")

    theta = solver.theta(week=1, cutoff=_cutoff(2015, 1), config=CONFIG)
    states = js.rating_states(theta, priors, system.scales)

    assert theta[0] == theta[1] == 0
    np.testing.assert_allclose(states.z_off, priors.z0_off, rtol=0, atol=1e-12)
    np.testing.assert_allclose(states.z_def, priors.z0_def, rtol=0, atol=1e-12)
    mask = js.evidence_mask(data, week=1, cutoff=_cutoff(2015, 1))
    assert js.working_covariance(data, mask, system, CONFIG, week=1, sigma2=2.0) is None


def test_solve_2015_first_cutoff_ignores_unavailable_observations():
    data, system, priors, observations = _setup(2015, scales=js.Scales(0, 1, 0, 1))
    changed = observations.assign(y=observations.y + 5)
    extra = changed.iloc[:2].assign(game_id=1, week=2)
    altered = js.design(pd.concat([changed, extra], ignore_index=True), priors)

    results = [
        js.SeasonSolver(d, system, prior_id="A").theta(
            week=1, cutoff=_cutoff(2015, 1), config=CONFIG
        )
        for d in (data, altered)
    ]

    assert results[0].tobytes() == results[1].tobytes()


def test_solve_2015_with_evidence_uses_normal_solver():
    data, system, *_ = _setup(2015, scales=js.Scales(0, 1, 0, 1), h_prior=9.0)
    mask = data.week < 2

    theta = js.solve(data, mask, system, CONFIG, week=2)

    assert system.kappa_mu == 0 and system.mean[1] == 0
    assert theta[0] != 0
    np.testing.assert_allclose(
        theta, js.solve_dense(data, mask, system, CONFIG, week=2), atol=1e-9
    )


def test_solve_balanced_home_effect_matches_analytical_penalized_solution():
    # Every ordered pair plays once: each team hosts and visits P - 1 times.
    teams = FBS[:4]
    mu_true, h_true, n = 2.0, 0.3, 11.0
    rows = []
    for game_id, (home, away) in enumerate(permutations(teams, 2)):
        for team, opponent, venue in ((home, away, 1.0), (away, home, -1.0)):
            rows.append((game_id, team, opponent, venue, mu_true + h_true * venue))
    observations = pd.DataFrame(
        rows, columns=["game_id", "team", "opponent", "venue", "y"]
    ).assign(season=2022, week=1, kickoff_utc=pd.Timestamp("2022-09-03", tz="UTC"), n=n)
    certified = _certified(2022, teams).assign(prior_mean=0.0, prior_variance=1.0)
    priors = js.v5_priors(2022, teams, certified, _tiers())
    scales = js.Scales(1.7, 0.5, 1.7, 0.5)
    system = js.prior_system(priors, scales, h_prior=0.0)
    data = js.design(observations, priors)

    theta = js.solve(data, _everything(data), system, CONFIG, week=2)
    states = js.rating_states(theta, priors, scales)

    # By symmetry every o = a, every d = b and venue sums to zero, so with
    # residual r = mu_true - mu - a + b the normal equations reduce to
    # lam_off a = E r, lam_def b = -E r, kappa_mu (mu - m) = T r.
    weight = n * CONFIG.gamma
    per_team, total = weight * 2 * (len(teams) - 1), weight * len(observations)
    shrink = 1 / (1 + per_team / CONFIG.k_off + per_team / CONFIG.k_def)
    mu = (2000 * 1.7 + total * shrink * mu_true) / (2000 + total * shrink)
    h = total * h_true / (total + 1000)
    a = per_team * shrink * (mu_true - mu) / CONFIG.k_off
    b = -per_team * shrink * (mu_true - mu) / CONFIG.k_def
    expected = [mu, h, *[a] * 4, *[b] * 4]
    np.testing.assert_allclose(theta, expected, rtol=0, atol=1e-12)
    np.testing.assert_allclose(states.z_off, (mu + a - 1.7) / 0.5, atol=1e-12)
    np.testing.assert_allclose(states.z_def, -(mu - b - 1.7) / 0.5, atol=1e-12)
    js.require_venue_free(states, theta, priors, scales)


def test_require_venue_free_states_with_h_added_are_rejected():
    data, system, priors, _ = _setup()
    theta = js.solve(data, data.week < 4, system, CONFIG, week=4)
    states = js.rating_states(theta, priors, system.scales)
    contaminated = states.assign(z_off=states.z_off + theta[1] / system.scales.s_off)

    with pytest.raises(js.JointSolverError, match="venue-free"):
        js.require_venue_free(contaminated, theta, priors, system.scales)


@pytest.mark.parametrize("arm", ["A", "B"])
def test_solve_infinite_k_without_evidence_reproduces_prior_z(arm):
    certified = _certified(2022)
    z_term = _z_term([s for s in js.SEASONS if s < 2022])
    priors = (
        js.v5_priors(2022, TEAMS, certified, _tiers())
        if arm == "A"
        else js.tiered_priors(2022, TEAMS, certified, _tiers(), z_term)
    )
    data = js.design(_schedule(), priors)
    system = js.prior_system(priors, SCALES, 0.2)
    empty = np.zeros(len(data.y), dtype=bool)

    theta = js.solve(data, empty, system, js.Config(1e18, 1e18, 1.0), week=1)
    states = js.rating_states(theta, priors, SCALES)

    expected = js.priors_only_states(priors)
    np.testing.assert_allclose(states.z_off, expected.z_off, rtol=0, atol=1e-12)
    np.testing.assert_allclose(states.z_def, expected.z_def, rtol=0, atol=1e-12)
    # z -> PPP round trip is the identity.
    ppp_off = SCALES.c_off + SCALES.s_off * priors.z0_off
    np.testing.assert_allclose(
        (ppp_off - SCALES.c_off) / SCALES.s_off, priors.z0_off, rtol=0, atol=1e-12
    )


@pytest.mark.parametrize(("column", "key"), [(0, "z_off"), (1, "z_def")])
def test_solve_better_synthetic_unit_has_larger_quality_signed_z(column, key):
    teams = FBS[:4]
    strength = {team: i * 0.3 for i, team in enumerate(teams)}
    observations = _schedule(weeks=12, teams=teams)
    side = observations.team if column == 0 else observations.opponent
    sign = 1 if column == 0 else -1
    observations["y"] = 2.0 + sign * side.map(strength) + 0.4 * observations.venue
    priors = js.v5_priors(
        2022,
        teams,
        _certified(2022, teams).assign(prior_mean=0.0, prior_variance=1.0),
        _tiers(),
    )
    data = js.design(observations, priors)
    system = js.prior_system(priors, SCALES)

    theta = js.solve(data, _everything(data), system, js.Config(8, 8, 1.0), week=13)
    states = js.rating_states(theta, priors, SCALES)

    assert states[key].is_monotonic_increasing
    assert theta[1] > 0.05


def test_rating_states_centre_on_fbs_and_exclude_venue():
    data, system, priors, _ = _setup()
    theta = js.solve(data, data.week < 5, system, CONFIG, week=5)
    shifted = theta.copy()
    shifted[1] += 10

    states = js.rating_states(theta, priors, system.scales)

    fbs = states[states.fbs]
    assert abs(fbs.O.mean()) < 1e-12 and abs(fbs.D.mean()) < 1e-12
    np.testing.assert_allclose(states.R, states.O + states.D)
    np.testing.assert_allclose(
        states.mu_centred, theta[0] + fbs.o.mean() - fbs.d.mean()
    )
    pd.testing.assert_frame_equal(
        states, js.rating_states(shifted, priors, system.scales)
    )


# ------------------------------------------------------------ uncertainty
def test_end_of_season_fit_denominator_matches_brute_force_smoother():
    data, system, *_ = _setup(weeks=8)
    x = data.dense()
    root = np.sqrt(data.n)
    a = x.T @ np.diag(data.n) @ x + np.diag(system.precision(js.Config(8, 16, 1)))
    hat = np.diag(root) @ x @ np.linalg.inv(a) @ x.T @ np.diag(root)

    fit = js.end_of_season_fit(data, system, k_off=8, k_def=16)

    dof = len(data.y) - np.trace(2 * hat - hat @ hat.T)
    rss = (data.n * (data.y - x @ fit.theta) ** 2).sum()
    assert fit.dof == pytest.approx(dof, rel=1e-10)
    assert fit.sigma2 == pytest.approx(rss / dof, rel=1e-10)
    assert not fit.floored and fit.h == fit.theta[1]


def test_end_of_season_fit_noiseless_data_hits_floor():
    data, system, *_ = _setup()
    flat = replace(data, y=np.full(len(data.y), system.mean[0]))
    level = replace(system, mean=np.r_[system.mean[0], 0.0, np.zeros(data.size - 2)])

    fit = js.end_of_season_fit(flat, level, k_off=8, k_def=8)

    assert fit.sigma2 == 1.0 and fit.floored


def test_working_covariance_propagation_matches_monte_carlo():
    data, system, priors, _ = _setup()
    mask = data.week < 5
    sigma2 = 1.7
    covariance = js.working_covariance(
        data, mask, system, CONFIG, week=5, sigma2=sigma2
    )
    maps = js.linear_maps(priors, system.scales)
    difference = js.game_difference(maps, 0, 1)

    # theta_hat = A^-1 (X'W y + Lambda m), y and m drawn with working variances.
    rng = np.random.default_rng(7)
    x = data.dense()[mask]
    w = js.weights(data, mask, week=5, gamma=CONFIG.gamma)
    precision = system.precision(CONFIG)
    a_inv = np.linalg.inv(x.T @ (x * w[:, None]) + np.diag(precision))
    draws = 40000
    noise = rng.standard_normal((draws, mask.sum())) * np.sqrt(sigma2 / data.n[mask])
    pseudo = rng.standard_normal((draws, data.size)) * np.sqrt(sigma2 / precision)
    theta = (noise * w @ x + pseudo * precision) @ a_inv

    for linear in (maps["R"], maps["z_off"], maps["mu_centred"], difference):
        simulated = (theta @ linear.matrix.T).var(axis=0)
        np.testing.assert_allclose(simulated, linear.variance(covariance), rtol=0.04)
        np.testing.assert_allclose(
            linear.variance(covariance), np.diag(linear.covariance(covariance))
        )


def test_working_covariance_without_decay_reduces_to_scaled_inverse():
    data, system, *_ = _setup()
    mask = data.week < 4
    config = js.Config(16, 16, 1.0)
    x = data.dense()[mask]
    a = x.T @ (x * data.n[mask][:, None]) + np.diag(system.precision(config))

    result = js.working_covariance(data, mask, system, config, week=4, sigma2=2.0)

    np.testing.assert_allclose(result, 2.0 * np.linalg.inv(a), atol=1e-10)


# ------------------------------------------------------------ tiered prior
def test_with_neutral_fallbacks_adds_no_predecessor_prior_for_absent_team():
    certified = _certified(2022)

    result, added = js.with_neutral_fallbacks(certified, 2022, [*TEAMS, "New"])
    priors = js.v5_priors(2022, [*TEAMS, "New"], result, _tiers())

    i = priors.teams.index("New")
    assert added == (("New", "offense"), ("New", "defense"))
    assert (priors.z0_off[i], priors.v0_off[i]) == (0.0, 1.0)
    with pytest.raises(js.JointSolverError, match="no certified"):
        js.v5_priors(2022, [*TEAMS, "New"], certified, _tiers())


def test_with_neutral_fallbacks_fills_only_the_missing_role():
    certified = _certified(2022)
    missing = certified.team.eq("F0") & certified.unit_role.eq("defense")

    result, added = js.with_neutral_fallbacks(certified[~missing], 2022, TEAMS)
    priors = js.v5_priors(2022, TEAMS, result, _tiers())

    i = priors.teams.index("F0")
    offense = certified.loc[certified.team.eq("F0") & ~missing, "prior_mean"]
    assert added == (("F0", "defense"),)
    assert (priors.z0_def[i], priors.v0_def[i]) == (0.0, 1.0)
    assert priors.z0_off[i] == offense.item()


def test_learn_tiers_recovers_bounded_carryover():
    tiers = _tiers()
    z_term = {}
    for season in (2015, 2016, 2017, 2018, 2019, 2021):
        for i, team in enumerate(TEAMS):
            for role in js.ROLES:
                z_term[season, team, role] = (i - 3.5) * 0.5 ** js.SEASONS.index(season)

    fit = js.learn_tiers(z_term, tiers, 2022, "offense")

    assert fit.season_pairs == 5
    assert all(0 <= rho <= 1 for rho in fit.rho.values())
    assert all(0.05 <= v <= 2.0 for v in fit.v0.values())
    assert fit.pooled == ()


def test_learn_tiers_uses_only_earlier_seasons():
    z_term = _z_term(js.SEASONS)
    changed = {k: (v + 5 if k[0] >= 2022 else v) for k, v in z_term.items()}

    assert js.learn_tiers(z_term, _tiers(), 2022, "offense") == js.learn_tiers(
        changed, _tiers(), 2022, "offense"
    )


def test_learn_tiers_thin_tier_uses_pooled_carryover():
    tiers = _tiers()
    for season in js.SEASONS:
        for team in FBS[1:]:
            tiers[season, team] = "G5"
    z_term = _z_term(js.SEASONS)

    fit = js.learn_tiers(z_term, tiers, 2022, "offense")

    assert fit.pairs["P4"] < 10 <= fit.pairs["G5"]
    assert fit.pooled == ("P4",)


def test_fit_rho_two_season_gap_is_least_squares_optimum():
    previous = np.array([1.0, -2.0, 0.5, 1.5])
    gap = np.array([1, 2, 2, 1])
    current = 0.7**gap * previous

    assert js._fit_rho(current, previous, gap) == pytest.approx(0.7)
    assert js._fit_rho(-current, previous, gap) == 0.0
    assert js._fit_rho(3 * current, previous, gap) == 1.0


@pytest.mark.parametrize("season", [2015, 2016, 2017])
def test_tiered_priors_early_seasons_keep_v5_individual_priors(season):
    certified = _certified(season)
    z_term = _z_term([s for s in js.SEASONS if s < season])
    v5 = js.v5_priors(season, TEAMS, certified, _tiers())

    result = js.tiered_priors(season, TEAMS, certified, _tiers(), z_term)

    np.testing.assert_array_equal(result.z0_off[:6], v5.z0_off[:6])
    np.testing.assert_array_equal(result.v0_def[:6], v5.v0_def[:6])
    assert result.labels[-1] == js.FCS_COMPOSITE
    assert result.z0_off[-1] == pytest.approx(v5.z0_off[6:].mean())
    assert result.v0_off[-1] == 0.25  # fewer than three earlier seasons


def test_tiered_priors_fcs_teams_share_composite_parameter():
    z_term = _z_term([2015, 2016, 2017, 2018, 2019])
    for (season, team, role), _ in list(z_term.items()):
        if team in FCS:
            z_term[season, team, role] = (season - 2015) * 2.0

    result = js.tiered_priors(2021, TEAMS, _certified(2021), _tiers(), z_term)

    assert result.column[6] == result.column[7] == len(result.labels) - 1
    assert result.z0_off[-1] == pytest.approx(4.0)  # mean of 0, 2, 4, 6, 8
    assert result.v0_off[-1] == 2.0  # across-season variance 8, clipped


def test_tiered_priors_membership_change_carries_previous_tier_deviation():
    tiers = _tiers()
    tiers[2021, "F5"] = "FCS/other"  # leaves FCS/other in 2022
    tiers[2022, "F0"] = "G5"  # P4 to G5
    z_term = _z_term([2015, 2016, 2017, 2018, 2019, 2021])
    fit = js.learn_tiers(z_term, tiers, 2022, "offense")

    result = js.tiered_priors(2022, TEAMS, _certified(2022), tiers, z_term)

    for team, now, before in (("F0", "G5", "P4"), ("F5", "G5", "FCS/other")):
        i = result.labels.index(team)
        deviation = z_term[2021, team, "offense"] - fit.mean[before]
        assert result.z0_off[i] == pytest.approx(
            fit.mean[now] + fit.rho[now] * deviation
        )
        assert result.v0_off[i] == fit.v0[now]


def test_tiered_priors_2021_uses_two_season_gap():
    z_term = _z_term([2015, 2016, 2017, 2018, 2019])
    fit = js.learn_tiers(z_term, _tiers(), 2021, "defense")

    result = js.tiered_priors(2021, TEAMS, _certified(2021), _tiers(), z_term)

    deviation = z_term[2019, "F0", "defense"] - fit.mean["P4"]
    assert result.z0_def[0] == pytest.approx(
        fit.mean["P4"] + fit.rho["P4"] ** 2 * deviation
    )


def test_tiered_priors_team_without_predecessor_gets_tier_cold_start():
    z_term = _z_term([2015, 2016, 2017, 2018, 2019, 2021])
    del z_term[2021, "F4", "offense"]
    fit = js.learn_tiers(z_term, _tiers(), 2022, "offense")

    result = js.tiered_priors(2022, TEAMS, _certified(2022), _tiers(), z_term)

    i = result.labels.index("F4")
    assert (result.z0_off[i], result.v0_off[i]) == (fit.mean["G5"], fit.v0["G5"])


def test_tiered_priors_decompositions_add_one_piece_at_a_time():
    z_term = _z_term([2015, 2016, 2017, 2018, 2019, 2021])
    certified = _certified(2022)
    v5 = js.v5_priors(2022, TEAMS, certified, _tiers())
    args = (2022, TEAMS, certified, _tiers(), z_term)

    b1 = js.tiered_priors(*args, variant="B1")
    b2 = js.tiered_priors(*args, variant="B2")
    b = js.tiered_priors(*args)

    fit = js.learn_tiers(z_term, _tiers(), 2022, "offense")
    assert b1.z0_off[0] == pytest.approx(fit.rho["P4"] * z_term[2021, "F0", "offense"])
    np.testing.assert_array_equal(b1.v0_off, v5.v0_off)
    np.testing.assert_array_equal(b2.z0_off[6:], v5.z0_off[6:])
    np.testing.assert_array_equal(b2.z0_off[:6], b.z0_off[:6])
    assert len(b2.labels) == 8 and len(b.labels) == 7


def test_terminal_z_and_scales_use_previous_season_standardization():
    terminal = pd.DataFrame(
        [
            {
                "season": season,
                "team": team,
                "measurement_id": "ppp",
                "unit_role": role,
                "adjusted_value": value,
                "primary_exposure": 100.0,
            }
            for season in (2015, 2016)
            for role in js.ROLES
            for team, value in (("F0", 1.0), ("F1", 3.0))
        ]
    )

    z = js.terminal_z(terminal)

    assert js.season_scales(terminal, 2015) == js.Scales(0, 1, 0, 1)
    assert js.season_scales(terminal, 2016) == js.Scales(2, 1, 2, 1)
    assert z[2016, "F0", "offense"] == -1.0 and z[2016, "F0", "defense"] == 1.0


# ------------------------------------------------------------ diagnostics
def test_independent_shrinkage_matches_closed_form():
    data, system, priors, _ = _setup()
    mask = data.week < 4
    w = js.weights(data, mask, week=4, gamma=CONFIG.gamma)
    y, v = data.y[mask], data.values[mask, 1]
    m_mu, m_h = system.mean[:2]

    theta = js.independent_shrinkage(data, mask, system, CONFIG, week=4)

    for column, sign, k, v0, start in (
        (2, 1, CONFIG.k_off, priors.v0_off, 2),
        (3, -1, CONFIG.k_def, priors.v0_def, 2 + len(priors.labels)),
    ):
        rows = data.columns[mask, column] == start
        prior = k / v0[0]
        expected = (
            prior * system.mean[start] + sign * (w * (y - m_mu - m_h * v))[rows].sum()
        ) / (prior + w[rows].sum())
        assert theta[start] == pytest.approx(expected)
    assert tuple(theta[:2]) == (m_mu, m_h)


def test_prior_weight_proxy_without_evidence_is_one():
    data, system, *_ = _setup()

    off, defense = js.prior_weight_proxy(
        data, np.zeros(len(data.y), dtype=bool), system, CONFIG, week=1
    )

    assert (off == 1).all() and (defense == 1).all() and len(off) == 8


def test_prior_to_scale_ratio_matches_definition():
    result = js.prior_to_scale_ratio(2.0, js.Config(8, 32, 1.0), SCALES)

    assert result == pytest.approx((np.sqrt(2 / 8) / 0.6, np.sqrt(2 / 32) / 0.7))


# ------------------------------------------------------------ controls
def test_permute_opponents_keeps_offense_rows_and_defense_counts():
    observations = _schedule(weeks=6)

    result, unpermuted = js.permute_opponents(observations, _tiers())

    original = observations.sort_values(
        ["season", "week", "game_id", "team"], ignore_index=True
    )
    pd.testing.assert_frame_equal(
        result.drop(columns="opponent"), original.drop(columns="opponent")
    )
    for frame in (original, result):
        frame["stratum"] = frame.opponent.isin(FCS)
    counts = ["week", "stratum", "opponent"]
    pd.testing.assert_series_equal(
        result.groupby(counts).size(), original.groupby(counts).size()
    )
    permuted = result.opponent != original.opponent
    assert permuted.any()
    assert (result.team != result.opponent).all()
    pd.testing.assert_frame_equal(
        result,
        js.permute_opponents(observations, _tiers())[0].assign(stratum=result.stratum),
    )
    assert unpermuted < len(result)


def test_permute_opponents_single_row_stratum_stays_and_is_counted():
    observations = _schedule(weeks=1, teams=["F0", "X0"])

    result, unpermuted = js.permute_opponents(observations, _tiers())

    assert unpermuted == 2
    assert result.opponent.tolist() == ["X0", "F0"]


def test_permute_opponents_no_derangement_is_left_unpermuted():
    observations = _schedule(weeks=1, teams=["F0", "F1"]).assign(opponent="F0")

    result, unpermuted = js.permute_opponents(observations, _tiers())

    assert unpermuted == 2 and result.opponent.eq("F0").all()


def test_permute_prior_links_preserves_prior_distribution_by_tier():
    priors = js.v5_priors(2022, TEAMS, _certified(2022), _tiers())

    result, unpermuted = js.permute_prior_links(priors, _tiers())

    def bundles(p, rows):
        return sorted(zip(p.z0_off[rows], p.z0_def[rows], p.v0_off[rows]))

    assert unpermuted == 0
    assert bundles(result, slice(0, 6)) == bundles(priors, slice(0, 6))
    assert not np.array_equal(result.z0_off[:6], priors.z0_off[:6])
    np.testing.assert_array_equal(result.z0_off[6:], priors.z0_off[6:])


def test_permute_prior_links_singleton_tier_is_counted():
    tiers = _tiers()
    for team in FBS[1:]:
        tiers[2022, team] = "G5"
    priors = js.v5_priors(2022, TEAMS, _certified(2022), tiers)

    result, unpermuted = js.permute_prior_links(priors, tiers)

    assert unpermuted == 1 and result.z0_off[0] == priors.z0_off[0]


def test_permute_fcs_indicator_keeps_weekly_counts():
    games = pd.DataFrame(
        {
            "season": 2022,
            "week": [1] * 8 + [2],
            "game_id": range(9),
            "FCS": [1, 1, 1, 0, 0, 0, 0, 0, 1],
        }
    )

    result, unpermuted = js.permute_fcs_indicator(games)

    assert unpermuted == 1
    assert result.groupby("week").FCS.sum().tolist() == [3, 1]
    assert result.FCS.tolist() != games.FCS.tolist()


def test_require_control_coverage_above_five_percent_raises():
    js.require_control_coverage(5, 100)
    with pytest.raises(js.JointSolverError):
        js.require_control_coverage(6, 100)


# ------------------------------------------------------------ selection
def test_grid_has_75_configurations():
    assert len(set(js.GRID)) == 75


@pytest.mark.parametrize(
    ("mae", "expected"),
    [
        ({js.Config(8, 8, 0.95): 10.0, js.Config(8, 8, 1.0): 10.04}, (8, 8, 1.0)),
        ({js.Config(8, 8, 0.95): 10.0, js.Config(8, 8, 1.0): 10.06}, (8, 8, 0.95)),
        ({js.Config(128, 8, 1.0): 10.0, js.Config(8, 16, 1.0): 10.0}, (8, 16, 1.0)),
        ({js.Config(8, 8, 1.0): 10.0, js.Config(16, 8, 1.0): 10.0}, (16, 8, 1.0)),
    ],
)
def test_select_configuration_applies_tie_break(mae, expected):
    assert js.select_configuration(mae) == js.Config(*expected)


def test_select_for_season_pools_games_over_earlier_folds():
    configs = [js.Config(8, 8, 1.0), js.Config(16, 8, 1.0)]
    rows = [
        {"config": c.id, "season": season, "abs_error": error}
        for season in (2018, 2019, 2021, 2022)
        for c, error in zip(configs, (10.0, 12.0) if season < 2022 else (99.0, 1.0))
    ]

    chosen, surface = js.select_for_season(pd.DataFrame(rows), 2022, configs)

    assert chosen == configs[0] and surface[configs[1]] == 12.0
    assert js.fold_seasons(2024) == (2018, 2019, 2021, 2022, 2023)
    with pytest.raises(js.JointSolverError):
        js.select_for_season(pd.DataFrame(rows[:-3]), 2022, configs)


# ------------------------------------------------------------ decisions
def _evidence(**changes):
    values = {
        "overall": js.Comparison(0.2, 0.05, 0.35, 0.01),
        "early": js.Comparison(0.1, -0.1, 0.3, 0.2),
        "control_lower": 0.02,
        "team_score_lower": 0.0,
        "total_lower": 0.0,
        "team_score_gain": 0.0,
        "total_gain": 0.0,
        "season_gains": {2022: 0.1, 2023: 0.2},
    }
    return js.StepEvidence(**values | changes)


def test_step_outcome_all_conditions_met_retains():
    assert js.step_outcome("A", _evidence(), paused=False) == "retain"


@pytest.mark.parametrize(
    "changes",
    [
        {"overall": js.Comparison(0.1, 0.05, 0.35, 0.01)},
        {"overall": js.Comparison(0.2, 0.05, 0.35, 0.05)},
        {"overall": js.Comparison(0.2, 0.0, 0.35, 0.01)},
        {"control_lower": 0.0},
        {"early": js.Comparison(0.0, -0.20, 0.3, 0.5)},
        {"team_score_gain": -0.0501},
        {"total_gain": -0.1001},
        {"season_gains": {2022: -0.21}},
    ],
)
def test_step_outcome_failed_retain_condition_is_inconclusive(changes):
    assert js.step_outcome("A", _evidence(**changes), paused=False) == "inconclusive"


def test_step_outcome_retains_at_inclusive_secondary_points_whatever_the_bounds():
    evidence = _evidence(
        team_score_gain=-0.05,
        total_gain=-0.10,
        team_score_lower=-9.0,
        total_lower=-9.0,
    )

    assert js.step_outcome("A", evidence, paused=False) == "retain"


@pytest.mark.parametrize(
    ("lower", "expected"), [(-0.0499, "early_specialist"), (-0.05, "inconclusive")]
)
def test_step_outcome_specialist_still_needs_the_team_score_bound(lower, expected):
    evidence = _evidence(
        overall=js.Comparison(0.05, -0.04, 0.4, 0.5),
        early=js.Comparison(0.4, 0.1, 0.7, 0.01),
        team_score_lower=lower,
    )

    assert js.step_outcome("A", evidence, paused=False) == expected


def test_step_outcome_low_upper_bound_closes():
    evidence = _evidence(overall=js.Comparison(0.0, -0.1, 0.14, 0.5))

    assert js.step_outcome("A", evidence, paused=False) == "close"


@pytest.mark.parametrize("upper", [0.14, 0.4])
def test_step_outcome_early_specialist_is_not_closed(upper):
    evidence = _evidence(
        overall=js.Comparison(0.05, -0.04, upper, 0.5),
        early=js.Comparison(0.4, 0.1, 0.7, 0.01),
    )

    assert js.step_outcome("A", evidence, paused=False) == "early_specialist"


def test_step_outcome_paused_family_overrides_retain():
    assert js.step_outcome("A", _evidence(), paused=True) == "paused"


def test_paused_controls_only_passing_control_pauses():
    null = js.Comparison(0.0, -0.1, 0.1, 0.9)
    controls = {"P-A": null, "P-B": js.Comparison(0.11, 0.01, 0.2, 0.02), "P-C": null}

    assert js.paused_controls(controls) == ("P-B",)
    controls["P-B"] = js.Comparison(0.09, 0.01, 0.2, 0.02)
    assert js.paused_controls(controls) == ()


GOOD = js.Cumulative(0.2, 0.05, 0.0, 0.0, 0.0)


@pytest.mark.parametrize(
    ("outcomes", "c_lower", "expected"),
    [
        (("retain", "retain", "retain"), 0.1, ("A", "B", "C")),
        (("close", "retain", "retain"), 0.1, ("B", "C")),
        (("inconclusive", "retain", "close"), 0.1, ("B",)),
        (("retain", "close", "retain"), 0.1, ("A",)),
        (("retain", "retain", "retain"), 0.0, ("A", "B")),
        (("early_specialist", "inconclusive", "close"), 0.1, ()),
        (("paused", "paused", "paused"), 0.1, ()),
    ],
)
def test_eligible_arms_follow_survivor_rule(outcomes, c_lower, expected):
    cumulative = dict.fromkeys(js.STEPS, GOOD)

    result = js.eligible_arms(dict(zip(js.STEPS, outcomes)), cumulative, c_lower)

    assert result == expected
    assert js.survivor(result) == (expected[-1] if expected else None)


BAD = [
    GOOD._replace(gain=0.14),
    GOOD._replace(lower=0.0),
    GOOD._replace(early_lower=-0.20),
    GOOD._replace(team_gain=-0.0501),
    GOOD._replace(total_gain=-0.1001),
]


@pytest.mark.parametrize("bad", BAD)
@pytest.mark.parametrize(
    ("arm", "expected"), [("A", ("B", "C")), ("B", ("A",)), ("C", ("A", "B"))]
)
def test_eligible_arms_failed_cumulative_condition_excludes_the_arm(arm, expected, bad):
    outcomes = dict.fromkeys(js.STEPS, "retain")
    cumulative = dict.fromkeys(js.STEPS, GOOD) | {arm: bad}

    # A failing B also blocks C.
    assert js.eligible_arms(outcomes, cumulative, 0.1) == expected


def test_eligible_arms_cumulative_secondary_limits_are_inclusive():
    at_limits = GOOD._replace(team_gain=-0.05, total_gain=-0.10)

    result = js.eligible_arms(
        dict.fromkeys(js.STEPS, "retain"), dict.fromkeys(js.STEPS, at_limits), 0.1
    )

    assert result == js.STEPS


# ------------------------------------------------------------ runner fixtures
LEAGUE_FBS = [f"T{i:02d}" for i in range(12)]
LEAGUE_FCS = [f"S{i}" for i in range(4)]
PAIR = (js.Config(8, 8, 1.0), js.Config(64, 64, 0.95))


def _league(weeks=6, seed=11):
    """A small league over every development season, with one postseason game."""
    rng = np.random.default_rng(seed)
    games, observations = [], []
    for season in js.SEASONS:
        start = pd.Timestamp(f"{season}-09-03 18:00", tz="UTC")
        for week in range(1, weeks + 2):
            post = week == weeks + 1
            fbs = list(rng.permutation(LEAGUE_FBS))
            pairs = [(fbs[i], team) for i, team in enumerate(LEAGUE_FCS)]
            pairs += list(zip(fbs[4::2], fbs[5::2]))
            for number, (home, away) in enumerate(pairs[-1:] if post else pairs):
                game = season * 1000 + week * 20 + number
                row = {
                    "season": season,
                    "week": 1 if post else week,
                    "game_id": game,
                    "kickoff_utc": start + pd.Timedelta(weeks=week - 1),
                }
                for team, opponent in ((home, away), (away, home)):
                    n = float(rng.integers(9, 15))
                    num = float(rng.poisson(2 * n))
                    for unit, other, role in (
                        (team, opponent, "offense"),
                        (opponent, team, "defense"),
                    ):
                        observations.append(
                            row
                            | {
                                "team": str(unit),
                                "opponent": str(other),
                                "unit_role": role,
                                "measurement_id": "ppp",
                                "coverage_status": "observed",
                                "numerator": num,
                                "denominator": n,
                                "raw_value": num / n,
                            }
                        )
                games.append(
                    row
                    | {
                        "home_team": str(home),
                        "away_team": str(away),
                        "neutral": bool(rng.random() < 0.2),
                        "population": "fbs_fcs" if away in LEAGUE_FCS else "fbs_fbs",
                        "post": post,
                    }
                )
    return pd.DataFrame(games), pd.DataFrame(observations)


def _inputs(seed=11):
    rng = np.random.default_rng(seed)
    games, raw = _league(seed=seed)
    postseason = list(zip(games.season[games.post], games.game_id[games.post]))
    games = games.loc[~games.post].drop(columns="post")
    teams = LEAGUE_FBS + LEAGUE_FCS
    tiers = {
        (s, t): "FCS/other" if t in LEAGUE_FCS else ("P4" if t < "T06" else "G5")
        for s in js.SEASONS
        for t in teams
    }
    priors = pd.concat(_certified(s, teams, seed=s) for s in js.SEASONS).assign(
        candidate_id=runner.PRIOR_CANDIDATE
    )
    exposure = raw.groupby(["season", "team", "unit_role"]).denominator.sum()
    terminal = exposure.rename("primary_exposure").reset_index()
    terminal = terminal.assign(
        measurement_id="ppp", adjusted_value=rng.normal(2.0, 0.4, len(terminal))
    )
    size = len(games)
    frame = games[
        ["season", "game_id", "kickoff_utc", "home_team", "away_team"]
    ].assign(
        completed_game_stage=games.week - 1,
        home_host=1.0,
        venue_unknown=1.0,
        actual_margin=rng.normal(3, 14, size),
        actual_total=rng.normal(52, 14, size),
        offset_margin=rng.normal(0, 1, size),
        offset_total=rng.normal(4, 1, size),
        FCS=games.population.eq("fbs_fcs").astype(float),
        **{column: rng.normal(size=size) for column in runner.STATE_COLUMNS},
    )
    saved = games[["season", "game_id"]].assign(
        v5_margin=rng.normal(3, 8, size),
        v5_total=rng.normal(52, 4, size),
        ridge_home=rng.normal(28, 4, size),
        ridge_away=rng.normal(24, 4, size),
        p3=rng.normal(3, 8, size),
    )
    return runner.build_inputs(
        games, frame, raw, priors, terminal, tiers, saved, postseason
    )


@pytest.fixture(scope="module")
def league():
    return _inputs()


def test_look_on_fixture_inputs_runs_every_arm_end_to_end(league):
    tables, summary = runner.look(league, PAIR)

    evaluation = summary["evaluation"]
    assert set(evaluation["outcomes"]) == set(js.STEPS)
    assert set(evaluation["controls"]) == {"P-A", "P-B", "P-C"}
    assert set(summary["selection"]) == {"a", "b", "p_a", "p_b"}
    assert set(summary["selection"]["a"]) == {"2022", "2023", "2024", "2025"}
    assert set(tables["games"].season) == set(runner.SCORED)
    ratings = tables["ratings"]
    assert set(ratings.team) == set(LEAGUE_FBS)
    assert ratings.loc[ratings.season.gt(2015), "var_O"].gt(0).all()
    canonical_json(summary)  # JSON-safe


def test_arm_states_match_a_direct_uncached_solve_and_exclude_h(league):
    priors = runner.arm_priors(league, "v5")
    config = PAIR[1]

    values = runner.arm_states(league, league.observations, priors, [config])

    for season, data, systems, _ in runner.season_passes(
        league, league.observations, priors, [(config.k_off, config.k_def)]
    ):
        row = np.flatnonzero(league.frame.season.to_numpy() == season)[-1]
        game = league.frame.iloc[row]
        week = int(game.week)
        mask = js.evidence_mask(
            data, week=week, cutoff=game.kickoff_utc, game_id=int(game.game_id)
        )
        theta = js.solve(
            data, mask, systems[config.k_off, config.k_def], config, week=week
        )
        states = js.rating_states(theta, priors[season], league.scales[season])
        states = states.set_index("team")
        expected = [
            states.z_off[game.home_team],
            states.z_def[game.home_team],
            states.z_off[game.away_team],
            states.z_def[game.away_team],
        ]
        assert values[row, 0] == pytest.approx(expected, abs=1e-12)


def test_rs_predict_uses_only_earlier_seasons(league):
    changed = league.frame.copy()
    changed.loc[changed.season.ge(2023), "actual_margin"] += 100

    before = runner.rs_predict(league.frame, [2023], targets=("margin",))
    after = runner.rs_predict(changed, [2023], targets=("margin",))

    pd.testing.assert_frame_equal(before, after)


def test_input_receipts_pass_on_fixture_inputs(league):
    structure = runner.structure_receipt(league)
    identities = runner.identity_receipt(league)
    signs = runner.sign_checks(league)

    assert structure["controls"]["P-C"]["total"] == len(league.frame)
    assert structure["venue_features"]["home_host"] == [1.0]
    assert max(identities["A"].values()) <= 1e-12
    assert signs["offense_z_gain"] > 0 and signs["venue_h"] > 0


def test_synthetic_receipts_never_see_real_outcomes(league):
    other = replace(
        league,
        frame=league.frame.assign(actual_margin=1.0, actual_total=2.0),
    )

    first, timing = runner.synthetic_run(league, PAIR)

    assert canonical_json(first) == canonical_json(runner.synthetic_run(other, PAIR)[0])
    assert timing["full_look_seconds"] > 0
    assert canonical_json(runner.warmup_receipt(league, PAIR)) == canonical_json(
        runner.warmup_receipt(other, PAIR)
    )


def test_synthetic_run_over_budget_stops(league, monkeypatch):
    monkeypatch.setattr(runner, "BUDGET_SECONDS", 0)

    with pytest.raises(ValueError, match="budget"):
        runner.synthetic_run(league, PAIR)


def _audit_inputs(league):
    keys = set(league.postseason)
    frame = league.raw_observations.drop_duplicates(["season", "game_id"])
    kickoffs = frame[["season", "game_id", "kickoff_utc"]]
    states = league.frame[["season", "game_id"]].assign(evidence_game_ids="[]")
    return keys, states, kickoffs


def test_postseason_audit_passes_and_counts_previous_season_exposure(league):
    _, states, kickoffs = _audit_inputs(league)

    result = runner.postseason_audit(league, states, kickoffs)

    played = result["terminal_team_units_with_postseason_games"]
    assert played == result["terminal_exposure_equals_all_games"] > 0
    assert result["terminal_exposure_equals_regular_only"] == 0


def test_postseason_audit_same_season_leak_stops(league):
    keys, states, kickoffs = _audit_inputs(league)
    season, game = sorted(keys)[0]
    leaked = states.copy()
    leaked.loc[leaked.season.eq(season), "evidence_game_ids"] = json.dumps([int(game)])

    with pytest.raises(ValueError, match="same-season postseason"):
        runner.postseason_audit(league, leaked, kickoffs)

    early = kickoffs.copy()
    early.loc[early.game_id.eq(game), "kickoff_utc"] = early.kickoff_utc.min()
    with pytest.raises(ValueError, match="precedes"):
        runner.postseason_audit(league, states, early)


def test_power_receipt_reports_joint_probability_per_step():
    rng = np.random.default_rng(3)
    games = _scored_games({}).assign(population="fbs_fbs")
    size = len(games)
    games = games.assign(
        home_points=games.actual_home,
        away_points=games.actual_away,
        ridge_home=games.actual_home + rng.normal(0, 3, size),
        ridge_away=games.actual_away + rng.normal(0, 3, size),
        p3_margin=games.actual_home - games.actual_away + rng.normal(0, 14, size),
    )

    result = runner.power_receipt(games)

    for step in js.STEPS:
        cell = result["steps"][step]["at_true_gain"]
        low, high = (cell[k]["team_gain_half"] for k in ("1.0x", "2.0x"))
        assert low["joint_pass_unadjusted"] <= high["joint_pass_unadjusted"]
        assert cell["1.0x"]["true_gain"] == js.DELTA[step]
    assert canonical_json(result) == canonical_json(runner.power_receipt(games))


# ------------------------------------------------------------ decisions end to end
MODELS = ("v5", "v5_rs", "a", "b", "c", "p_a", "p_b", "p_c")


def _scored_games(factors, *, weeks=14, per_week=5, seed=5):
    """Margin error = one shared draw times a per-model factor; totals are exact."""
    rng = np.random.default_rng(seed)
    rows = [
        {"season": s, "week": w, "game_id": s * 1000 + w * 20 + g}
        for s in runner.SCORED
        for w in range(1, weeks + 1)
        for g in range(per_week)
    ]
    games = pd.DataFrame(rows)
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
        factor = factors.get(model, 1.0)
        factor = factor(games) if callable(factor) else factor
        predicted = margin + error * factor
        games[f"{model}_home"] = (total + predicted) / 2
        games[f"{model}_away"] = (total - predicted) / 2
    return games


RETAIN_A_B = {"a": 0.95, "b": 0.90, "p_b": 0.95, "c": 0.90, "p_c": 0.90}


def test_evaluate_retains_a_and_b_closes_c_and_b_survives():
    result = runner.evaluate(_scored_games(RETAIN_A_B))

    assert result["outcomes"] == {"A": "retain", "B": "retain", "C": "close"}
    assert result["eligible"] == ["A", "B"] and result["survivor"] == "B"
    assert not result["family_paused"]
    assert result["controls_clearing_v5_gates"] == ["p_b", "p_c"]
    assert result["amendment_16_blocks_adoption"]


def test_evaluate_control_beating_its_comparator_pauses_every_arm():
    result = runner.evaluate(_scored_games(RETAIN_A_B | {"p_a": 0.90}))

    assert result["paused_controls"] == ["P-A"]
    assert set(result["outcomes"].values()) == {"paused"}
    assert result["eligible"] == [] and result["survivor"] is None


def test_evaluate_a_closes_and_b_still_qualifies():
    factors = {"b": 0.90, "c": 0.90, "p_c": 0.90}

    result = runner.evaluate(_scored_games(factors))

    assert result["outcomes"]["A"] == "close"
    assert result["eligible"] == ["B"] and result["survivor"] == "B"


def test_evaluate_c_needs_an_eligible_b():
    factors = RETAIN_A_B | {"c": 0.85}
    assert runner.evaluate(_scored_games(factors))["survivor"] == "C"

    # Operational V5 is better than every arm: steps Retain, nothing is eligible.
    result = runner.evaluate(_scored_games(factors | {"v5": 0.80}))

    assert result["outcomes"] == {"A": "retain", "B": "retain", "C": "retain"}
    assert result["eligible"] == [] and result["survivor"] is None


def test_evaluate_early_only_gain_is_a_specialist_never_a_survivor():
    factors = {"a": lambda g: np.where(g.week <= 4, 0.96, 1.0)}

    result = runner.evaluate(_scored_games(factors))

    assert result["outcomes"]["A"] == "early_specialist"
    assert "A" not in result["eligible"]


def test_evaluate_noisy_null_arm_is_inconclusive():
    def noisy(games):
        rng = np.random.default_rng(17)
        _, block = np.unique(
            games.season.astype(str) + "-" + games.week.astype(str),
            return_inverse=True,
        )
        draw = rng.normal(0, 0.1, block.max() + 1)
        return 1 + (draw - draw.mean())[block]

    result = runner.evaluate(_scored_games({"a": noisy, "p_a": noisy}))

    overall = result["steps"]["A"]["overall"]
    assert overall["lower"] < 0 < js.DELTA["A"] < overall["upper"]
    assert result["outcomes"]["A"] == "inconclusive"


@pytest.mark.parametrize("season", [2020, 2026, 2021])
def test_evaluate_refuses_unscored_seasons(season):
    games = _scored_games({})
    games.loc[0, "season"] = season

    with pytest.raises(js.JointSolverError):
        runner.evaluate(games)


def test_evaluate_refuses_postseason_games():
    games = _scored_games({})

    with pytest.raises(js.JointSolverError, match="postseason"):
        runner.evaluate(games, [(2022, int(games.game_id.iloc[0]))])


def test_evaluate_cumulative_total_harm_leaves_retain_but_nothing_eligible():
    games = _scored_games(RETAIN_A_B | {"c": 0.85})
    for model in MODELS:  # every model but Operational V5 misses each total by 0.2
        if model != "v5":
            games[f"{model}_home"] += 0.1
            games[f"{model}_away"] += 0.1

    result = runner.evaluate(games)

    assert result["outcomes"] == {"A": "retain", "B": "retain", "C": "retain"}
    assert result["eligible"] == [] and result["survivor"] is None
    over_v5 = result["steps"]["A"]["over_operational_v5"]
    assert over_v5["total"]["gain"] == pytest.approx(-0.2)
    assert {"lower", "upper"} <= set(over_v5["team_score"])


def test_evaluate_refuses_a_non_finite_decision_quantity():
    games = _scored_games(RETAIN_A_B)
    games.loc[0, "b_home"] = np.nan

    with pytest.raises(ValueError, match="non-finite decision quantity"):
        runner.evaluate(games)


# ------------------------------------------------------------ Amendment 2
TIERED_KINDS = ("B", "B1", "B2", "p_b")
PRIOR_ARRAYS = ("column", "z0_off", "z0_def", "v0_off", "v0_def")


def _prior_bytes(inp, kind):
    return [
        getattr(priors, name).tobytes()
        for priors in runner.arm_priors(inp, kind).values()
        for name in PRIOR_ARRAYS
    ]


def test_tiered_priors_ignore_every_2015_terminal_value(league, monkeypatch):
    original = js.terminal_z

    def shifted(terminal):
        return {
            key: z + 10.0 if key[0] == 2015 else z
            for key, z in original(terminal).items()
        }

    monkeypatch.setattr(js, "terminal_z", shifted)
    changed = _inputs()

    assert changed.z_term != league.z_term
    for kind in (*TIERED_KINDS, "v5"):
        assert _prior_bytes(changed, kind) == _prior_bytes(league, kind)


def test_v5_priors_do_not_depend_on_tier_learning_terms(league):
    emptied = replace(league, tier_z_term={})

    assert _prior_bytes(emptied, "v5") == _prior_bytes(league, "v5")


def test_fbs_teams_keep_v5_priors_through_2018_and_the_composite_default(league):
    v5, tiered = (runner.arm_priors(league, kind) for kind in ("v5", "B"))

    for season in js.SEASONS:
        fbs = tiered[season].fbs
        own, certified = (
            np.stack(
                [
                    getattr(p[season], name)[p[season].column[fbs]]
                    for name in PRIOR_ARRAYS[1:]
                ]
            )
            for p in (tiered, v5)
        )
        assert np.array_equal(own, certified) == (season <= 2018)
        if season <= 2018:
            composite = tiered[season].labels.index(js.FCS_COMPOSITE)
            assert tiered[season].v0_off[composite] == js.FCS_DEFAULT_VARIANCE
            assert tiered[season].v0_def[composite] == js.FCS_DEFAULT_VARIANCE


def test_structure_receipt_reports_changed_control_assignments(league):
    controls = runner.structure_receipt(league)["controls"]

    priors = runner.arm_priors(league, "B")
    changed = 0
    for season in js.SEASONS:
        own = priors[season]
        permuted, _ = js.permute_prior_links(own, league.tiers)
        column = own.column[own.fbs]
        changed += int(
            np.any(
                [
                    getattr(own, name)[column] != getattr(permuted, name)[column]
                    for name in PRIOR_ARRAYS[1:]
                ],
                axis=0,
            ).sum()
        )
    assert controls["P-B"]["changed"] == changed > 0
    for cell in controls.values():
        assert 0 < cell["changed"] <= cell["total"]
    assert "games_in_constant_indicator_weeks" in controls["P-C"]


@pytest.mark.parametrize("failures", [[], ["solve differs"]])
def test_numerics_receipt_stops_on_any_failure(league, monkeypatch, failures):
    from scripts.research import f1_amendment2_analysis as analysis

    # Never the real numerics here: it runs this test file.
    monkeypatch.setattr(analysis, "numerics", lambda inp: {"failures": failures})

    if failures:
        with pytest.raises(ValueError, match="numerical checks failed"):
            runner.numerics_receipt(league)
    else:
        assert runner.numerics_receipt(league) == {"failures": []}


# ------------------------------------------------------------ mirror and one look
def test_mirror_fetches_missing_lineage_objects_once(tmp_path, monkeypatch):
    for name in list(os.environ):
        if name.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(tmp_path))
    table = pd.DataFrame({"season": [2015, 2025]}).to_parquet()
    summary = json.dumps(
        {"rows": {"observations": 2, "priors": 2, "terminal": 2}}
    ).encode()
    prefix = "rebuild/6a/run-1"
    lake = {
        f"{prefix}/ratings/{name}": table
        for name in ("observations.parquet", "priors.parquet", "terminal.parquet")
    } | {f"{prefix}/ratings/summary.json": summary}
    root_manifest = canonical_json(
        {"run_id": "run-1", "objects": {k: sha256(v) for k, v in lake.items()}}
    )
    bridge = canonical_json(
        {
            "parents": {
                "corrected_rebuild": {
                    "uri": f"{prefix}/root-manifest.json",
                    "raw_sha256": sha256(root_manifest),
                }
            }
        }
    )
    for path, data in (
        ("bridge.json", bridge),
        (f"source/{prefix}/root-manifest.json", root_manifest),
        (f"source/{prefix}/ratings/summary.json", summary),
    ):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_bytes(data)
    monkeypatch.setattr(
        runner, "BRIDGE_MANIFEST", {"path": "bridge.json", "sha256": sha256(bridge)}
    )
    monkeypatch.setattr(
        runner.signals,
        "ROOT_MANIFEST",
        {
            "path": f"source/{prefix}/root-manifest.json",
            "sha256": sha256(root_manifest),
        },
    )
    monkeypatch.setattr(
        runner, "MIRROR_ROWS", {"observations": 2, "priors": 2, "terminal": 2}
    )
    reads = []

    class Source:
        def read_bytes(self, key):
            reads.append(key)
            return lake[key]

    first = runner.mirror(tmp_path, Source())
    second = runner.mirror(tmp_path, Source())

    assert len(reads) == 3 and second["fetched"] == []
    assert (first["key"], first["sha256"]) == (second["key"], second["sha256"])


def test_missing_lab_root_fails_loudly(monkeypatch):
    monkeypatch.delenv("CFB_LAB_LOCAL_ROOT", raising=False)

    with pytest.raises(RuntimeError, match="CFB_LAB_LOCAL_ROOT"):
        runner._root()


@pytest.fixture
def lab(monkeypatch, tmp_path):
    """Preflight, declaration and the real ledger over a temporary lab."""
    for name in list(os.environ):
        if name.startswith("CFB_R2_LAB_"):
            monkeypatch.delenv(name)
    commit = runner.benchmarks._git("rev-parse", "HEAD").decode().strip()
    real_git = runner.benchmarks._git
    read_protocol = ledger.git_protocol_reader

    def git(*args):
        if args[0] == "show":  # the runner under test may be uncommitted
            return (ledger.REPO_ROOT / args[1].split(":", 1)[1]).read_bytes()
        return real_git(*args)

    monkeypatch.setattr(runner.benchmarks, "_git", git)
    monkeypatch.setattr(ledger, "git_protocol_reader", lambda _: read_protocol(commit))
    monkeypatch.setattr(runner.benchmarks, "_require_clean", lambda: commit)
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(tmp_path))
    (tmp_path / "input.bin").write_bytes(b"pinned")
    receipts = {"input_hashes.json": {"inputs": {"input.bin": sha256(b"pinned")}}}
    result = {
        "evaluation": {
            "family_paused": False,
            "outcomes": {"A": "close"},
            "survivor": None,
            "amendment_16_blocks_adoption": False,
        }
    }
    for name, value in {
        "CONFIG": tmp_path / "config.json",
        "EXPECTED_LOOK": 1,
        "preflight_receipts": lambda root, storage: (receipts, {"seconds": 1.0}),
        "assemble": lambda root, storage: None,
        "look": lambda data: ({"games": pd.DataFrame({"a": [1]})}, result),
    }.items():
        monkeypatch.setattr(runner, name, value)
    storage = runner.benchmarks._local_storage()
    return type(
        "Lab", (), {"root": tmp_path, "storage": storage, "receipts": receipts}
    )()


def _looks(lab):
    return ledger.read_all(lab.storage, "offseason_2027_v1")


def test_preflight_rerun_must_reproduce_the_receipts(lab):
    first = runner.preflight(lab.root)
    assert runner.preflight(lab.root)["stage_sha256"] == first["stage_sha256"]

    lab.receipts["input_hashes.json"]["inputs"]["input.bin"] = "changed"
    with pytest.raises(ValueError, match="differs on rerun"):
        runner.preflight(lab.root)


def test_declare_score_and_report_register_one_look(lab):
    config = runner.declare(runner.preflight(lab.root)["stage_key"])
    assert config["retention_policy"] == "B+"
    assert config["secondary_limits"] == {"team_score": -0.05, "total": -0.10}
    with pytest.raises(ValueError, match="no registered look"):
        runner.run(lab.root, report=True)
    assert _looks(lab) == []

    first = runner.run(lab.root, report=False)
    with pytest.raises(ValueError, match="second scoring look is refused"):
        runner.run(lab.root, report=False)

    assert runner.run(lab.root, report=True) == first
    assert [(e["family"], e["look_count"]) for e in _looks(lab)] == [(runner.FAMILY, 1)]


def test_interrupted_run_resumes_the_registered_look(lab, monkeypatch):
    runner.declare(runner.preflight(lab.root)["stage_key"])
    working = runner.look

    def interrupted(data):
        raise KeyboardInterrupt

    monkeypatch.setattr(runner, "look", interrupted)
    with pytest.raises(KeyboardInterrupt):
        runner.run(lab.root, report=False)
    monkeypatch.setattr(runner, "look", working)

    assert runner.run(lab.root, report=False)["look_count"] == 1
    assert len(_looks(lab)) == 1


def test_wrong_ledger_position_or_changed_input_registers_nothing(lab, monkeypatch):
    runner.declare(runner.preflight(lab.root)["stage_key"])
    monkeypatch.setattr(runner, "EXPECTED_LOOK", 9)
    with pytest.raises(ValueError, match="Expected ledger look 9"):
        runner.run(lab.root, report=False)
    (lab.root / "input.bin").write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum mismatch"):
        runner.run(lab.root, report=False)
    assert _looks(lab) == []

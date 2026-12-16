"""F1 joint solver: contract §11 tests that do not need the runner."""

from __future__ import annotations

from dataclasses import replace
from itertools import permutations

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import joint_solver as js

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
    assert added == ("New",)
    assert (priors.z0_off[i], priors.v0_off[i]) == (0.0, 1.0)
    with pytest.raises(js.JointSolverError, match="no certified"):
        js.v5_priors(2022, [*TEAMS, "New"], certified, _tiers())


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
        {"team_score_lower": -0.05},
        {"total_lower": -0.10},
        {"season_gains": {2022: -0.21}},
    ],
)
def test_step_outcome_failed_retain_condition_is_inconclusive(changes):
    assert js.step_outcome("A", _evidence(**changes), paused=False) == "inconclusive"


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


GOOD = js.Cumulative(0.2, 0.05, 0.0)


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


@pytest.mark.parametrize(
    "bad",
    [
        js.Cumulative(0.14, 0.05, 0.0),
        js.Cumulative(0.2, 0.0, 0.0),
        js.Cumulative(0.2, 0.05, -0.20),
    ],
)
def test_eligible_arms_failed_cumulative_condition_excludes_b_and_c(bad):
    outcomes = dict.fromkeys(js.STEPS, "retain")
    cumulative = {"A": GOOD, "B": bad, "C": GOOD}

    assert js.eligible_arms(outcomes, cumulative, 0.1) == ("A",)

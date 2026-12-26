"""Tests for e2_placebo (contract section 8 / section 14); synthetic fixtures only."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import e2_placebo as ep
from cks_picks_cfb.ratings_lab.predictive_distributions import (
    assert_no_candidate_metric_keys,
)

BASE = pd.Timestamp("2022-09-01 17:00", tz="UTC")


# ------------------------------------------------------------------ fixtures
def games_structure(
    season: int, weeks: dict[int, list[tuple[str, str]]], band_of_team=None
):
    """Structure rows from explicit (home, away) games per week."""
    band_of_team = band_of_team or (lambda team: "0-1")
    rows = []
    for week, games in weeks.items():
        for g, (a, b) in enumerate(games):
            kick = BASE + pd.Timedelta(days=7 * week, hours=3 * (g % 3))
            for team, opp in ((a, b), (b, a)):
                rows.append(
                    {
                        "season": season,
                        "week": week,
                        "game_id": f"{season}-{week}-{g}",
                        "team": team,
                        "opponent": opp,
                        "kickoff_utc": kick,
                        "band_opp": band_of_team(opp),
                    }
                )
    return pd.DataFrame(rows)


def xor_weeks(season: int, weeks: range, n_teams: int = 16):
    """Perfect matchings (team j plays j ^ w) with two opponent bands."""
    games = {}
    for w in weeks:
        games[w] = [
            (f"T{j:02d}", f"T{j ^ w:02d}") for j in range(n_teams) if j < (j ^ w)
        ]
    half = n_teams // 2
    return games_structure(
        season,
        games,
        lambda t: ep.BANDS[int(t[1:]) // half],
    )


def tiny_weeks(season: int, n_weeks: int):
    """Week 1 has one game (2 rows); later weeks have two games (4 rows)."""
    teams = [f"U{i}" for i in range(8)]
    weeks = {1: [(teams[0], teams[1])]}
    for w in range(2, n_weeks + 1):
        r = w % 4
        weeks[w] = [
            (teams[(2 * r) % 8], teams[(2 * r + 1) % 8]),
            (teams[(2 * r + 2) % 8], teams[(2 * r + 3) % 8]),
        ]
    return games_structure(season, weeks)


def comp_value(team: str, week: int, ci: int, kick_shift: float = 0.0) -> float:
    return ((int(team[1:]) * 7 + week * 3 + ci * 5) % 11) / 11 + kick_shift


def profiles_for(structure: pd.DataFrame, vary_team: str | None = None):
    """Profile table T: every team in the structure at every kickoff of its week."""
    teams = sorted(set(structure["team"]) | set(structure["opponent"]))
    rows = []
    for (season, week), g in structure.groupby(["season", "week"]):
        for kick in sorted(set(g["kickoff_utc"])):
            for team in teams:
                shift = 0.01 * kick.hour if team == vary_team else 0.0
                row = {
                    "season": season,
                    "week": week,
                    "cutoff_utc": kick,
                    "team": team,
                    "games_played": (int(team[1:]) // 8) * 2,
                }
                for ci, c in enumerate(ep.COMPONENTS):
                    row[c] = comp_value(team, week, ci, shift)
                    row[f"{c}_n"] = 100.0
                    row[f"{c}_state"] = "data_informed"
                rows.append(row)
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def structure() -> pd.DataFrame:
    return xor_weeks(2022, range(1, 7))


# ------------------------------------------------------------ constraints
@pytest.mark.parametrize("side", ["defense", "both"])
def test_derange_never_assigns_own_team_or_true_opponent(structure, side):
    dm = ep.derange(structure, 3, side=side)
    t = dm.table
    assert dm.valid
    assert (t["donor_defense"] != t["team"]).all()
    assert (t["donor_defense"] != t["opponent"]).all()
    if side == "both":
        assert (t["donor_offense"] != t["team"]).all()


@pytest.mark.parametrize("side", ["defense", "both"])
def test_derange_is_bijection_inside_each_stratum(structure, side):
    t = ep.derange(structure, 5, side=side).table
    for _, g in t.groupby("stratum_id"):
        assert sorted(g["donor_defense"]) == sorted(g["opponent"])
        assert g["donor_defense"].is_unique  # single-week strata: no reuse
        if side == "both":
            assert sorted(g["donor_offense"]) == sorted(g["team"])


def test_derange_stays_within_week_and_band_when_strata_are_valid(structure):
    t = ep.derange(structure, 1, side="defense").table
    assert not t["week_merged"].any() and not t["band_merged"].any()
    # donor sources come from the same week
    assert (t["defense_src_week"] == t["week"]).all()


def test_derange_both_sides_use_independent_machinery(structure):
    t = ep.derange(structure, 2, side="both").table
    # offense donors are permutations of own teams, defenses of opponents
    assert (t["donor_offense"] != t["donor_defense"]).any()
    assert ep.stratum_seed(2, 2022, 1, "0-1", "offense") != ep.stratum_seed(
        2, 2022, 1, "0-1", "defense"
    )


# ------------------------------------------------------------------- seeds
def test_seeds_reproducible_and_distinct_per_variant_and_stratum(structure):
    a = ep.derange(structure, 4, side="defense").table
    b = ep.derange(structure, 4, side="defense").table
    c = ep.derange(structure, 5, side="defense").table
    pd.testing.assert_frame_equal(a, b)
    assert (a["donor_defense"] != c["donor_defense"]).any()
    seeds = {
        ep.stratum_seed(m, 2022, w, band)
        for m in (1, 2)
        for w in (1, 2)
        for band in ep.BANDS
    }
    assert len(seeds) == 2 * 2 * len(ep.BANDS)
    assert ep.stratum_seed(1, 2022, 1, "0-1") == ep.stratum_seed(1, 2022, 1, "0-1")


def test_cycle_swap_repair_fixes_adversarial_tiny_strata():
    team = np.array(list("ABCDEF"), dtype=object)
    opp = np.array(list("BADCFE"), dtype=object)
    ok = (opp[None, :] != team[:, None]) & (opp[None, :] != opp[:, None])
    repaired = first_bad = 0
    for seed in range(60):
        first = np.random.default_rng(seed).permutation(6)
        perm = ep._derange_stratum(opp, [team, opp], seed, retry_cap=0)
        if not ok[np.arange(6), first].all():
            first_bad += 1
            if perm is not None:
                repaired += 1
                assert ok[np.arange(6), perm].all()
                assert sorted(perm) == list(range(6))
    assert first_bad > 10 and repaired > 0


def test_infeasible_stratum_returns_none_instead_of_reusing_donors():
    team = np.array(list("ABAB"), dtype=object)
    opp = np.array(list("BABA"), dtype=object)
    assert ep._derange_stratum(opp, [team, opp], 1, ep.RETRY_CAP) is None


# --------------------------------------------------------- merge algorithm
def two_group_week(sizes: dict[str, int]):
    """One week where each band group is a block of games among its own teams."""
    games, band = [], {}
    n = 0
    for b, rows in sizes.items():
        teams = [f"G{n + i:02d}" for i in range(rows)]
        n += rows
        band.update({t: b for t in teams})
        games += [(teams[i], teams[i + 1]) for i in range(0, rows, 2)]
    return games, band


def week_structure(sizes, season=2017, week=1):
    games, band = two_group_week(sizes)
    return games_structure(season, {week: games}, band.__getitem__)


def test_small_band_stratum_merges_into_next_higher_band():
    s = week_structure({"0-1": 2, "2-3": 6, "4-5": 6})
    t = ep.derange(s, 1, side="defense").table
    assert t["stratum_valid"].all()
    low = t[t["band_opp"].isin(["0-1", "2-3"])]
    assert low["band_merged"].all() and low["stratum_id"].nunique() == 1
    top = t[t["band_opp"] == "4-5"]
    assert not top["band_merged"].any()
    assert t["stratum_id"].nunique() == 2


def test_small_top_band_merges_into_next_lower_band():
    s = week_structure({"0-1": 6, "2-3": 6, "4-5": 2})
    t = ep.derange(s, 1, side="defense").table
    assert t["stratum_valid"].all()
    merged = t[t["band_opp"].isin(["2-3", "4-5"])]
    assert merged["band_merged"].all() and merged["stratum_id"].nunique() == 1
    assert not t[t["band_opp"] == "0-1"]["band_merged"].any()


def test_invalid_week_merges_with_next_week_and_flags_rows():
    s = games_structure(
        2017,
        {
            1: [("A", "B")],
            2: [("A", "B"), ("C", "D"), ("E", "F")],
            3: [("A", "C"), ("B", "D"), ("E", "F")],
        },
    )
    t = ep.derange(s, 1, side="defense").table
    assert t["stratum_valid"].all()
    early = t[t["week"] <= 2]
    assert (early["weeks_span"] == 2).all() and early["week_merged"].all()
    assert early["stratum_id"].nunique() == 1
    assert not t[t["week"] == 3]["week_merged"].any()
    # donor values are re-evaluated at the recipient's cutoff, from a source week
    assert set(early["defense_src_week"]) <= {1, 2}


def test_last_week_merges_with_previous_week():
    s = games_structure(
        2017,
        {
            1: [("A", "B"), ("C", "D"), ("E", "F")],
            2: [("A", "C"), ("B", "D"), ("E", "F")],
            3: [("A", "B")],
        },
    )
    t = ep.derange(s, 1, side="defense").table
    last = t[t["week"] >= 2]
    assert t["stratum_valid"].all()
    assert (last["weeks_span"] == 2).all() and last["stratum_id"].nunique() == 1
    assert not t[t["week"] == 1]["week_merged"].any()


def test_week_merge_can_extend_twice_to_span_three():
    s = games_structure(
        2017,
        {
            1: [("A", "B")],
            2: [("A", "B")],
            3: [("C", "D"), ("E", "F"), ("G", "H")],
            4: [("A", "C"), ("B", "D"), ("E", "G"), ("F", "H")],
        },
    )
    t = ep.derange(s, 1, side="defense").table
    assert t["stratum_valid"].all()
    assert (t[t["week"] <= 3]["weeks_span"] == 3).all()
    assert (t[t["week"] == 4]["weeks_span"] == 1).all()


def test_week_merge_beyond_span_three_is_invalid_and_rows_keep_no_donor():
    s = games_structure(2017, {w: [("A", "B")] for w in range(1, 6)})
    dm = ep.derange(s, 1, side="defense")
    assert not dm.valid
    assert dm.table["donor_defense"].isna().all()
    assert not dm.table["stratum_valid"].any()
    assert (dm.table["weeks_span"] <= ep.MAX_WEEK_SPAN).all()


def test_merging_never_crosses_seasons():
    small = games_structure(2016, {1: [("A", "B")]})
    big = xor_weeks(2017, range(1, 3))
    dm = ep.derange(pd.concat([small, big]), 1, side="defense")
    t = dm.table
    assert not dm.valid
    assert not t[t["season"] == 2016]["stratum_valid"].any()
    assert t[t["season"] == 2017]["stratum_valid"].all()
    assert not t[t["season"] == 2017]["week_merged"].any()


# ------------------------------------------------------------- failure rule
def test_week_merged_share_over_five_percent_invalidates_without_dropping_rows():
    s = tiny_weeks(2022, 20)
    dm = ep.derange(s, 1, side="defense")
    assert dm.week_merged_share["headline"] > ep.WEEK_MERGED_ROW_CAP
    assert not dm.valid
    assert any("cap" in f and "headline" in f for f in dm.failures)
    assert len(dm.table) == len(s)
    assert dm.table["stratum_valid"].all()  # rows are still honestly assigned
    with pytest.raises(ep.DerangementInvalidError):
        ep.validate_derangements([dm])


def test_week_merged_share_under_cap_is_valid():
    dm = ep.derange(tiny_weeks(2022, 40), 1, side="defense")
    assert 0 < dm.week_merged_share["headline"] <= ep.WEEK_MERGED_ROW_CAP
    assert dm.valid
    assert ep.validate_derangements([dm])["all_valid"]


def test_cap_applies_separately_to_training_and_headline_rows():
    ok = tiny_weeks(2022, 40)
    bad = tiny_weeks(2018, 20)
    dm = ep.derange(pd.concat([ok, bad]), 1, side="defense")
    assert dm.week_merged_share["training"] > ep.WEEK_MERGED_ROW_CAP
    assert dm.week_merged_share["headline"] <= ep.WEEK_MERGED_ROW_CAP
    assert not dm.valid
    assert any("training" in f for f in dm.failures)
    report = ep.validate_derangements([dm], raise_on_invalid=False)
    assert report["n_invalid"] == 1 and not report["all_valid"]


def test_derange_all_returns_twenty_valid_variants_per_family(structure):
    out = ep.derange_all(structure)
    assert set(out) == {"int_plc", "add_plc"}
    for maps in out.values():
        assert [dm.m for dm in maps] == list(range(1, 21))
        assert ep.validate_derangements(maps)["all_valid"]
    assert all(dm.side == "both" for dm in out["add_plc"])


# ------------------------------------------------------ outcome independence
def test_extra_outcome_columns_and_row_order_do_not_change_the_map(structure):
    base = ep.derange(structure, 7, side="both").table
    noisy = structure.assign(
        home_points=np.arange(len(structure), dtype=float),
        pred=np.linspace(0, 1, len(structure)),
    )
    shuffled = noisy.sample(frac=1.0, random_state=3)
    other = ep.derange(shuffled, 7, side="both").table
    cols = ["donor_defense", "donor_offense", "stratum_id"]
    keys = ["season", "game_id", "team"]
    a = base.set_index(keys)[cols]
    b = other.set_index(keys)[cols].loc[a.index]
    pd.testing.assert_frame_equal(a, b)


# --------------------------------------------------- kickoffs / preservation
def test_identical_across_kickoffs_lists_only_varying_team_weeks(structure):
    same = profiles_for(structure)
    assert ep.identical_across_kickoffs(same) == []
    varying = profiles_for(structure, vary_team="T03")
    found = ep.identical_across_kickoffs(varying)
    assert found and all(team == "T03" for _, _, team in found)
    assert {(s, w) for s, w, _ in found} <= {(2022, w) for w in range(1, 7)}


def make_x(structure: pd.DataFrame) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    x = structure[["season", "game_id", "team"]].copy()
    for k in ep.INPUTS:
        x[k] = rng.normal(size=len(x))
        x[f"{k}_state"] = "data_informed"
    x["games_played_def"] = 3
    return x


def test_apply_derangement_keeps_kept_inputs_bitwise_and_uses_recipient_cutoff(
    structure,
):
    profiles = profiles_for(structure)
    x = make_x(structure)
    dm = ep.derange(structure, 1, side="defense")
    out = ep.apply_derangement(x, dm, profiles)
    for col in ["season", "game_id", "team", "games_played_def", *ep.OFFENSE_INPUTS]:
        assert out[col].to_numpy().tobytes() == x[col].to_numpy().tobytes() or (
            out[col].equals(x[col])
        )
    for k in ep.OFFENSE_INPUTS:
        assert out[f"{k}_state"].equals(x[f"{k}_state"])
    t = dm.table
    expected_vd = [
        comp_value(d, w, 4) - comp_value(d, w, 5)
        for d, w in zip(t["donor_defense"], t["week"])
    ]
    np.testing.assert_allclose(out["V_D"].to_numpy(), expected_vd)
    expected_x20 = [comp_value(d, w, 6) for d, w in zip(t["donor_defense"], t["week"])]
    np.testing.assert_allclose(out["X20_D"].to_numpy(), expected_x20)
    assert not np.allclose(out["V_D"], x["V_D"])


def test_apply_derangement_both_replaces_offense_inputs_with_donor_offense(structure):
    profiles = profiles_for(structure)
    x = make_x(structure).sample(frac=1.0, random_state=1)
    dm = ep.derange(structure, 2, side="both")
    out = ep.apply_derangement(x, dm, profiles)
    keyed = dm.table.set_index(["season", "game_id", "team"])
    for (season, gid, team), row in out.set_index(
        ["season", "game_id", "team"]
    ).iterrows():
        rec = keyed.loc[(season, gid, team)]
        w, d = rec["week"], rec["donor_offense"]
        assert row["X20_O"] == pytest.approx(comp_value(d, w, 2))
        assert row["PROE_O"] == pytest.approx(comp_value(d, w, 3))
    assert out["season"].equals(x["season"])


def test_apply_derangement_rejects_invalid_map():
    s = games_structure(2017, {w: [("T01", "T02")] for w in range(1, 4)})
    dm = ep.derange(s, 1, side="defense")
    with pytest.raises(ep.DerangementInvalidError):
        ep.apply_derangement(make_x(s), dm, profiles_for(s))


# -------------------------------------------------------------- diagnostics
def test_diagnostics_report_exact_marginal_for_verified_identical_week_strata(
    structure,
):
    profiles = profiles_for(structure)
    dm = ep.derange(structure, 1, side="both")
    rep = ep.derangement_diagnostics(dm, profiles)
    assert rep["marginal_exact_row_share"] == 1.0
    assert rep["week_merged_share"] == 0.0 and rep["non_identical_team_weeks"] == []
    for role in ("defense", "offense"):
        info = rep["roles"][role]
        assert info["exact_band_match_share"] == 1.0
        assert info["mean_abs_games_played_diff"] == 0.0
        assert set(info["ks_distance_by_season"][2022]) == set(ep._role_inputs(role))
        assert all(0 <= v <= 1 for v in info["ks_distance_by_season"][2022].values())
    assert_no_candidate_metric_keys(rep)


@pytest.mark.filterwarnings(
    "ignore:ks_2samp. Exact calculation unsuccessful:RuntimeWarning"
)
def test_diagnostics_drop_exact_claim_when_a_team_varies_across_kickoffs(structure):
    profiles = profiles_for(structure, vary_team="T03")
    rep = ep.derangement_diagnostics(ep.derange(structure, 1, side="defense"), profiles)
    assert rep["marginal_exact_row_share"] < 1.0
    assert rep["non_identical_team_weeks"]


def test_week_merged_rows_report_value_shift_in_training_sd_units():
    s = games_structure(
        2018,
        {
            1: [("T01", "T02")],
            2: [("T01", "T02"), ("T03", "T04"), ("T05", "T06")],
            3: [("T01", "T03"), ("T02", "T04"), ("T05", "T06")],
        },
    )
    rep = ep.derangement_diagnostics(
        ep.derange(s, 1, side="defense"),
        profiles_for(s),
        training_sd={"V_D": 1.0, "X20_D": 1.0},
    )
    info = rep["roles"]["defense"]
    assert (
        info["week_merged_value_shift_max"]["V_D"]
        >= info["week_merged_value_shift_mean"]["V_D"]
        >= 0
    )
    assert_no_candidate_metric_keys(rep)

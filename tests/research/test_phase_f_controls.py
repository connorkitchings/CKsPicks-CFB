"""Phase F control construction, point-in-time audit and freeze (synthetic data only)."""

from __future__ import annotations

import inspect
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.ratings_lab import e2_placebo as placebo
from scripts.research import phase_f_controls as controls
from scripts.research import phase_f_fits as fits
from scripts.research import phase_f_rehearsal as rehearsal

BASE = pd.Timestamp("2026-10-17 17:00", tz="UTC")


# ------------------------------------------------------------------ fixtures
def synthetic_schedule(seed: int = 5) -> pd.DataFrame:
    """2026 Weeks 7-15 with the amendment 22 game counts (identity columns only)."""
    rng = np.random.default_rng(seed)
    teams = [f"T{i:03d}" for i in range(140)]
    rows, gid = [], 0
    for week, n in zip(
        controls.POPULATION_WEEKS, controls.POPULATION_GAMES_PER_WEEK, strict=True
    ):
        order = rng.permutation(len(teams))[: 2 * n]
        for k in range(n):
            gid += 1
            rows.append(
                {
                    "season": 2026,
                    "week": week,
                    "game_id": gid,
                    "home_team": teams[order[2 * k]],
                    "away_team": teams[order[2 * k + 1]],
                    "kickoff_utc": BASE
                    + pd.Timedelta(days=7 * (week - 7), hours=3 * (k % 4)),
                }
            )
    return pd.DataFrame(rows)


def synthetic_weekly(seed: int = 2) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for season in (2018, 2019):
        for week in range(1, 9):
            for team in range(30):
                for unit in ("offense", "defense"):
                    active = rng.random() < 0.9
                    rows.append(
                        {
                            "season": season,
                            "week": week,
                            "team": f"T{team:02d}",
                            "unit": unit,
                            "ppp_x": rng.normal(),
                            "ppp_w": 0.6 if active else 0.0,
                        }
                    )
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def schedule():
    return synthetic_schedule()


@pytest.fixture(scope="module")
def report(schedule):
    return controls.strata_record(schedule)


# ------------------------------------------------------------------ p_a
def test_p_a_fit_and_blend_are_deterministic_and_use_the_pinned_rule():
    rows = rehearsal.synthetic_f3a_rows()
    _, first = controls.fit_p_a(rows)
    _, second = controls.fit_p_a(rows)
    assert fits.canonical_bytes(first) == fits.canonical_bytes(second)
    out = controls.blend_pa_v5([10.0, 20.0], [30.0, 40.0])
    assert out.tolist() == [20.0, 30.0]


def test_p_a_refuses_a_2026_row():
    rows = rehearsal.synthetic_f3a_rows().copy()
    rows.loc[rows.index[-1], "season"] = 2026
    with pytest.raises(fits.FrozenFitError):
        controls.fit_p_a(rows)


def test_p_a_shuffle_uses_no_value_from_a_later_cutoff():
    weekly = synthetic_weekly()
    result = controls.p_a_point_in_time(weekly, cutoffs=((2018, 3), (2019, 5)))
    assert result["passes"]
    assert all(
        r["later_rows_changed_in_output"] > 0 for r in result["later_week_invariance"]
    )


def test_invariance_audit_detects_a_cross_week_shuffle():
    weekly = synthetic_weekly()

    def leaky(frame: pd.DataFrame) -> pd.DataFrame:  # shuffles a whole season at once
        out = frame.copy()
        for _, idx in out.groupby("season").groups.items():
            rng = np.random.default_rng(1)
            out.loc[idx, "ppp_x"] = out.loc[idx, "ppp_x"].to_numpy()[
                rng.permutation(len(idx))
            ]
        return out

    result = controls.placebo_later_week_invariance(weekly, [(2018, 3)], shuffle=leaky)
    assert not result[0]["unchanged_through_cutoff"]


# ------------------------------------------------------------------ add_plc
def test_add_plc_fits_twenty_variants_and_refuses_2026():
    rng = np.random.default_rng(0)
    season = np.repeat(fits.STACK_TRAIN_SEASONS, 200)
    n = len(season)
    plc = rng.normal(size=(controls.N_VARIANTS, n, 5))
    blend, y = rng.normal(27, 5, n), rng.normal(27, 9, n)
    variants = controls.fit_add_plc(season, plc, blend, y)
    assert len(variants) == controls.N_VARIANTS
    assert not np.allclose(variants[0].ridge.beta, variants[1].ridge.beta)
    later = season.copy()
    later[-1] = 2026
    with pytest.raises(fits.FrozenFitError):
        controls.fit_add_plc(later, plc, blend, y)


def test_strata_are_built_on_the_2026_weeks_7_to_15_structure(report):
    assert report["population"]["games_per_week"] == list(
        controls.POPULATION_GAMES_PER_WEEK
    )
    assert report["population"]["games"] == 446
    base = report["by_played_offset"]["0"]
    assert base["weeks"] == list(controls.POPULATION_WEEKS)
    assert base["n_rows"] == 892
    assert base["variants"] == controls.N_VARIANTS and base["all_variants_valid"]


def test_week_merges_are_recorded(report):
    base = report["by_played_offset"]["0"]
    assert base["merges"]["merged_week_sets"] == [(14, 15)]
    assert (
        base["merges"]["week_merged_rows"] == 22
    )  # Week 14 (20 rows) plus Week 15 (2)
    assert any(s["weeks"] == [14, 15] for s in base["strata"])
    assert all(v["week_merged_rows"] == 22 for v in base["per_variant"])


def test_add_plc_fails_point_in_time_only_through_the_week_14_15_merge(report):
    base = report["by_played_offset"]["0"]
    assert base["passes"] is False
    assert base["recipient_weeks_with_future_week_donor"] == [14]
    for offset in report["sensitivity"].values():  # holds under every band assumption
        assert offset["recipient_weeks_with_future_week_donor"] == [14]


def test_unmerged_weeks_do_not_depend_on_later_weeks(schedule):
    full = placebo.derange(controls.schedule_structure(schedule), 3, side="both").table
    early = schedule.loc[schedule.week <= 13]
    part = placebo.derange(controls.schedule_structure(early), 3, side="both").table
    keys = ["game_id", "team"]
    a = full.loc[full.week <= 13].set_index(keys)[["donor_defense", "donor_offense"]]
    b = part.set_index(keys)[["donor_defense", "donor_offense"]]
    # bands depend on earlier weeks only, so the Week 7-13 assignment is identical
    assert a.sort_index().equals(b.sort_index())


def test_assigned_values_come_from_the_recipients_own_cutoff(schedule):
    structure = controls.schedule_structure(schedule)
    dm = placebo.derange(structure, 2, side="both")
    stamp = {
        t: i
        for i, t in enumerate(sorted(set(structure.team) | set(structure.opponent)))
    }
    profiles = []
    for (week, kick), g in structure.groupby(["week", "kickoff_utc"]):
        for team in stamp:
            row = {
                "season": 2026,
                "week": week,
                "cutoff_utc": kick,
                "team": team,
                "games_played": 6,
            }
            for c in placebo.COMPONENTS:
                row[c] = week * 1000.0 + kick.hour  # stamps the cutoff, not the team
                row[f"{c}_n"] = 100.0
                row[f"{c}_state"] = "data_informed"
            profiles.append(row)
    x = structure[["season", "game_id", "team"]].copy()
    for k in placebo.INPUTS:
        x[k], x[f"{k}_state"] = 0.0, "data_informed"
    out = placebo.apply_derangement(x, dm, pd.DataFrame(profiles))
    expected = structure.week * 1000.0 + structure.kickoff_utc.dt.hour
    for k in ("PROE_O", "X20_O", "X20_D"):  # single-component inputs
        assert (out[k].to_numpy() == expected.to_numpy()).all()


# ------------------------------------------------------------------ B_perm
def test_b_perm_hands_games_later_week_inputs(schedule):
    games = controls.b_perm_rows_2026(schedule)
    result = controls.b_perm_point_in_time(
        games.season.to_numpy(), games.week.to_numpy()
    )
    assert result["n"] == 446
    assert result["passes"] is False
    assert result["by_recipient_week"][7]["future"] > 0
    assert (
        result["by_recipient_week"][15]["future"] == 0
    )  # the last week cannot look ahead


def test_b_perm_donor_index_is_the_real_permutation():
    seasons = np.repeat([2024, 2025], 50)
    g = np.arange(100, dtype=float)
    sigma = g * 2 + 1
    donor = controls.b_perm_donor_index(seasons)
    assert (controls.b_perm_sigma(seasons, g, sigma) == sigma[donor]).all()
    assert (donor[:50] < 50).all() and (donor[50:] >= 50).all()  # within season


def test_a_within_week_permutation_would_pass_the_audit():
    weeks = np.repeat([7, 8], 5)
    assert controls.future_donor_summary(weeks, weeks)["passes"]


# ------------------------------------------------------------------ outcome blindness
FORBIDDEN = {
    "y",
    "outcome",
    "outcomes",
    "actual",
    "points",
    "home_points",
    "away_points",
    "margin",
}


@pytest.mark.parametrize(
    "fn",
    [
        controls.placebo_term_rows,
        controls.b_perm_sigma,
        controls.b_perm_point_in_time,
        controls.schedule_structure,
        controls.derangement_report,
        controls.strata_record,
        controls.p_a_point_in_time,
        controls.blend_pa_v5,
    ],
)
def test_forecast_side_functions_accept_no_outcome(fn):
    assert not FORBIDDEN & set(inspect.signature(fn).parameters)


def test_schedule_identity_has_no_score_column(schedule):
    assert set(controls.SCHEDULE_COLUMNS) >= set(schedule.columns) - {"season"}
    assert not any("point" in c or "score" in c for c in controls.SCHEDULE_COLUMNS)


# ------------------------------------------------------------------ freeze
def synthetic_sources(seed: int = 7) -> controls.ControlSources:
    rng = np.random.default_rng(seed)
    season = np.repeat(fits.STACK_TRAIN_SEASONS, 150)
    n = len(season)
    blend = rng.normal(27, 6, n)
    structure = SimpleNamespace(
        arrays={
            "season": season,
            "plc_add": rng.normal(size=(controls.N_VARIANTS, n, 5)),
            "blend": blend,
        },
        sha256="synthetic",
    )
    y = blend + rng.normal(0, 9, n)
    rows = rehearsal.synthetic_f3a_rows()
    schedule = synthetic_schedule()
    games = controls.b_perm_rows_2026(schedule)
    return controls.ControlSources(
        structure=lambda: structure,
        outcome_vector=lambda _: y,
        placebo_rows=lambda: rows,
        weekly=synthetic_weekly,
        schedule=lambda: schedule,
        b_rows_2025=lambda: games.assign(season=2025),
        anchors=lambda _: {"synthetic": {"passed": True}},
        input_hashes=lambda: {"synthetic": "yes"},
        commit=lambda: rehearsal.REHEARSAL_COMMIT,
        repo_root=Path(__file__).resolve().parents[2],
    )


@pytest.fixture(scope="module")
def sources():
    return synthetic_sources()


def test_freeze_then_verify_reproduces_and_records_the_verdicts(sources, tmp_path):
    storage = rehearsal.temporary_storage(tmp_path)
    result = controls.freeze(sources, storage)
    assert controls.verify(sources, storage)["reproduced"] is True
    loaded = controls.load_controls(storage, result["prefix"])
    assert loaded["point_in_time"]["verdicts"] == {
        "blend_pa_v5": "PASS",
        "add_plc": "FAIL",
        "B_perm": "FAIL",
    }
    assert len(loaded["add_plc"]["variants"]) == controls.N_VARIANTS
    assert "no_2026_statement" in loaded["manifest"]


def test_freeze_refuses_to_overwrite_and_a_failed_anchor_writes_nothing(
    sources, tmp_path
):
    storage = rehearsal.temporary_storage(tmp_path)
    controls.freeze(sources, storage)
    with pytest.raises(fits.OverwriteRefusedError):
        controls.freeze(sources, storage)
    bad = controls.ControlSources(
        **{**sources.__dict__, "anchors": lambda _: {"p_a": {"passed": False}}}
    )
    fresh = rehearsal.temporary_storage(tmp_path / "fresh")
    with pytest.raises(fits.AnchorFailureError):
        controls.freeze(bad, fresh)
    with pytest.raises(FileNotFoundError):
        fresh.output.read(
            f"{controls.controls_prefix(rehearsal.REHEARSAL_COMMIT)}/{controls.MANIFEST}"
        )


def test_verify_detects_a_changed_fit(sources, tmp_path):
    storage = rehearsal.temporary_storage(tmp_path)
    controls.freeze(sources, storage)
    with pytest.raises(fits.FrozenFitError):
        controls.verify(synthetic_sources(seed=8), storage)

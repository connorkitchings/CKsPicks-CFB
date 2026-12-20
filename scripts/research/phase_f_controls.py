"""Phase F amendment 16 controls (Task 5b): construction, anchors, point-in-time audit, freeze.

    uv run python -m scripts.research.phase_f_controls freeze --lab-root LAB
    uv run python -m scripts.research.phase_f_controls verify --lab-root LAB [--commit C]

Literal amendment 16 governs Phase F (amendment 21 is inoperative), so each candidate
family needs a negative control run through the same procedure. The owner named the
existing development controls; nothing here redesigns, tunes or simulates one.

| Candidate | Control | Construction reused unchanged |
|---|---|---|
| blend | `blend_pa_v5` = 0.5 * p_a + 0.5 * V5 | `f3_possession.placebo_weekly(weekly, "a")` (ppp shuffled jointly for offense and defense among the active FBS teams of each season-week cutoff, seed `[20261214, season, week, 0]`), then the F3-A fit `phase_d_selection.fit_fold` on the shuffled rows |
| stack | `add_plc` (20 variants) = blend + beta * z(M^(m)) | `e2_placebo.derange` (`side="both"`, season x week-group strata) and `e2_layer.fit_fold(..., arm="add")` once per variant |
| B | `B_perm` | `predictive_distributions.permute_shape_inputs(season, g, sigma, SEED)` on B's scale |

Strict point-in-time eligibility (owner ruling 2026-12-20): a control may use no input
from after the recipient's cutoff, with or without score information, and future-week
inputs are inadmissible. This module records the test for each control and never
softens it: `p_a` shuffles only among teams of one cutoff; `add_plc` looks values up at the
recipient's own kickoff but its week-merged strata pool donors across weeks; `B_perm`
permutes (g, sigma) across every game of a season. A failing control is reported, not
repaired.

Nothing here reads a 2026 outcome. The only 2026 input is the pinned schedule's identity
columns (game id, week, teams, kickoff); fits read 2015-2025 evidence only (the same
hash-pinned stages as the Phase F frozen fits) and refuse any later season.
"""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_layer
from cks_picks_cfb.ratings_lab import e2_placebo as placebo
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
from cks_picks_cfb.ratings_lab.artifacts import ResearchStorage, sha256
from cks_picks_cfb.ratings_lab.e2_measurements import games_band
from scripts.research import phase_f_fits as fits

CONTROL_OF = {"blend": "blend_pa_v5", "stack": "add_plc", "b": "B_perm"}
PLACEBO_ARM = "a"
N_VARIANTS = placebo.N_VARIANTS
POPULATION_SEASON = 2026
POPULATION_WEEKS = (7, 8, 9, 10, 11, 12, 13, 14, 15)
POPULATION_GAMES_PER_WEEK = (59, 56, 56, 62, 67, 66, 69, 10, 1)
SCHEDULE_COLUMNS = (
    "season",
    "week",
    "game_id",
    "home_team",
    "away_team",
    "kickoff_utc",
)
PLAYED_OFFSETS = (0, 1, 2)  # pinned schedule omits FCS games; sensitivity for the band
SCHEMA = "phase_f_control_fits_v1"
MANIFEST = "manifest.json"
FIT_FILES = ("p_a.json", "blend_pa_v5.json", "add_plc.json", "b_perm.json")
EVIDENCE_FILES = ("point_in_time.json", "strata_2026.json")
ALL_FILES = (*FIT_FILES, *EVIDENCE_FILES)
ANCHOR_TOL = 1e-12
MODULES = (
    "scripts/research/phase_f_controls.py",
    "scripts/research/phase_f_fits.py",
    "src/cks_picks_cfb/ratings_lab/e2_layer.py",
    "src/cks_picks_cfb/ratings_lab/e2_placebo.py",
    "src/cks_picks_cfb/ratings_lab/predictive_distributions.py",
    "src/cks_picks_cfb/ratings_lab/scoring.py",
    "scripts/research/phase_d_selection.py",
    "scripts/research/f3_possession.py",
)


class ControlError(RuntimeError):
    """A control refusal: leakage guard, failed anchor, overwrite or hash mismatch."""


canonical_bytes = fits.canonical_bytes


# ================================================================== p_a and blend_pa_v5
def placebo_term_rows(base: pd.DataFrame, weekly: pd.DataFrame) -> pd.DataFrame:
    """F3-A term rows built from the placebo-shuffled weekly table (outcome-free)."""
    from scripts.research import f3_possession as f3

    return f3.term_rows(base, f3.placebo_weekly(weekly, PLACEBO_ARM))


def fit_p_a(rows: pd.DataFrame, train_seasons=fits.F3A_TRAIN_SEASONS):
    """The registered F3-A fit on placebo term rows; refuses any season after 2025."""
    fold, record = fits.fit_f3a(rows, train_seasons)
    record["control"] = "p_a"
    record["placebo"] = {
        "arm": PLACEBO_ARM,
        "shuffle": "ppp offense and defense jointly among active FBS teams of one "
        "season-week cutoff, by observed-unit group",
        "seed": "[20261214, season, week, 0]",
    }
    return fold, record


def blend_pa_v5(p_a_points, v5_points) -> np.ndarray:
    """The blend control: the pinned 50/50 rule with p_a in place of F3-A."""
    return fits.apply_blend(p_a_points, v5_points)


def blend_pa_v5_record(p_a_sha256: str) -> dict:
    return {
        **fits.blend_record(p_a_sha256),
        "control": "blend_pa_v5",
        "rule": "blend_pa_v5 = 0.5 * p_a + 0.5 * V5, per team row",
        "f3a_fit_sha256": None,
        "p_a_fit_sha256": p_a_sha256,
    }


# ================================================================== add_plc
def fit_add_plc(
    season, plc_add, blend, y, *, through: int = fits.FROZEN_THROUGH
) -> list[e2_layer.FoldFit]:
    """One additive E2 fit per derangement variant (target `y - blend`), seasons <= through."""
    season = np.asarray(season)
    fits.require_through_2025("add_plc structure", season)
    plc_add = np.asarray(plc_add, float)
    if plc_add.shape[0] != N_VARIANTS:
        raise ControlError(f"expected {N_VARIANTS} add_plc variants")
    mask = np.isin(season, fits.STACK_TRAIN_SEASONS) & (season <= through)
    r = np.asarray(y, float)[mask] - np.asarray(blend, float)[mask]
    if not np.isfinite(r).all():
        raise ControlError("add_plc target has a non-finite value")
    return [
        e2_layer.fit_fold(plc_add[m][mask], r, arm="add") for m in range(N_VARIANTS)
    ]


def add_plc_record(
    variant_fits: list[e2_layer.FoldFit], season, plc_add, blend, y
) -> dict:
    season = np.asarray(season)
    mask = np.isin(season, fits.STACK_TRAIN_SEASONS)
    r = np.asarray(y, float)[mask] - np.asarray(blend, float)[mask]
    return {
        "control": "add_plc",
        "fit_through_season": int(season[mask].max()),
        "training_seasons": sorted({int(s) for s in season[mask]}),
        "n_train": int(mask.sum()),
        "tau_main": e2_layer.TAU_MAIN,
        "target": "points minus blend expectation, per team row",
        "inputs": list(e2_layer.INPUTS),
        "variants": [
            {
                "m": m + 1,
                "fit": fits._fit_record(f),
                "input_sha256": fits.array_sha256(
                    np.asarray(plc_add, float)[m][mask], r
                ),
            }
            for m, f in enumerate(variant_fits)
        ],
    }


# ================================================================== B_perm
def b_perm_sigma(seasons, g, sigma_b, seed: int = pl.SEED) -> np.ndarray:
    """B's scale with (g, sigma) permuted within season; the mean stays with its game."""
    return pl.permute_shape_inputs(seasons, g, sigma_b, seed)[1]


def b_perm_donor_index(seasons, seed: int = pl.SEED) -> np.ndarray:
    """Position of the game whose (g, sigma) each game receives (the real permutation)."""
    n = len(np.asarray(seasons))
    label = np.arange(n, dtype=float)
    return pl.permute_shape_inputs(seasons, label, label, seed)[1].astype(int)


def future_donor_summary(recipient_week, donor_week) -> dict:
    """Recipients that receive an input from a later week than their own."""
    recipient, donor = np.asarray(recipient_week), np.asarray(donor_week)
    later = donor > recipient
    by_week = {
        int(w): {
            "n": int((recipient == w).sum()),
            "future": int(later[recipient == w].sum()),
        }
        for w in sorted(set(recipient.tolist()))
    }
    return {
        "n": int(len(recipient)),
        "recipients_with_future_week_input": int(later.sum()),
        "share": float(later.mean()) if len(recipient) else 0.0,
        "by_recipient_week": by_week,
        "passes": bool(not later.any()),
    }


def b_perm_point_in_time(seasons, weeks, seed: int = pl.SEED) -> dict:
    """Does permuting (g, sigma) within season hand any game a later week's value?"""
    weeks = np.asarray(weeks)
    donor = b_perm_donor_index(seasons, seed)
    return future_donor_summary(weeks, weeks[donor])


# ================================================================== p_a point in time
def placebo_later_week_invariance(
    weekly: pd.DataFrame,
    cutoffs: Iterable[tuple[int, int]],
    shuffle: Callable[[pd.DataFrame], pd.DataFrame] | None = None,
) -> list[dict]:
    """The shuffle at (season, week) must not move when every later cutoff is perturbed.

    For each cutoff, the placebo values of rows at or before the cutoff are compared
    between the real weekly table and one whose later rows carry reversed values.
    """
    from scripts.research import f3_possession as f3

    shuffle = shuffle or (lambda w: f3.placebo_weekly(w, PLACEBO_ARM))
    weekly = weekly.reset_index(drop=True)
    x = f"{f3.PLACEBO_MEASURE[PLACEBO_ARM]}_x"
    base = shuffle(weekly)[x].to_numpy(float)
    out = []
    for season, week in cutoffs:
        later = (
            (weekly.season > season)
            | ((weekly.season == season) & (weekly.week > week))
        ).to_numpy()
        perturbed = weekly.copy()
        perturbed.loc[later, x] = weekly.loc[later, x].to_numpy(float)[::-1]
        moved = shuffle(perturbed)[x].to_numpy(float)
        same = np.array_equal(base[~later], moved[~later], equal_nan=True)
        out.append(
            {
                "cutoff": [int(season), int(week)],
                "rows_checked": int((~later).sum()),
                "later_rows_perturbed": int(later.sum()),
                "later_rows_changed_in_output": int(
                    (~np.isclose(base[later], moved[later], equal_nan=True)).sum()
                ),
                "unchanged_through_cutoff": bool(same),
            }
        )
    return out


def p_a_point_in_time(
    weekly: pd.DataFrame, cutoffs=((2022, 3), (2024, 7), (2025, 10))
) -> dict:
    from scripts.research import f3_possession as f3

    shuffled = f3.placebo_weekly(weekly, PLACEBO_ARM)
    within = f3.check_placebo(
        weekly, shuffled, PLACEBO_ARM
    )  # same-cutoff donor values only
    invariance = placebo_later_week_invariance(weekly, cutoffs)
    return {
        "control": "blend_pa_v5",
        "rule": "every moved value is a value of the same season-week cutoff; the "
        "shuffle at a cutoff is a function of that cutoff's rows and its own seed",
        "within_cutoff_check": within,
        "later_week_invariance": invariance,
        "passes": bool(all(r["unchanged_through_cutoff"] for r in invariance)),
    }


# ================================================================== add_plc strata (2026)
def schedule_structure(
    schedule: pd.DataFrame, *, season: int = POPULATION_SEASON, played_offset: int = 0
) -> pd.DataFrame:
    """Placebo structure rows (schema S) for the population weeks from schedule identity.

    `band_opp` is the opponent's games-played band at the week: its scheduled games in
    earlier weeks plus `played_offset` (the pinned schedule omits FCS games). Identity
    columns only; no score is read.
    """
    s = schedule.loc[
        schedule.season.eq(season) & schedule.week.isin(POPULATION_WEEKS)
    ].reset_index(drop=True)
    played = (
        pd.concat(
            [
                schedule[["week", "home_team"]].rename(columns={"home_team": "team"}),
                schedule[["week", "away_team"]].rename(columns={"away_team": "team"}),
            ]
        )
        .groupby(["team", "week"])
        .size()
    )

    def games_before(team: str, week: int) -> int:
        weeks = (
            played.loc[team].index if team in played.index.get_level_values(0) else []
        )
        return (
            int(sum(played.loc[(team, w)] for w in weeks if w < week)) + played_offset
        )

    rows = []
    for g in s.itertuples(index=False):
        for team, opp in ((g.home_team, g.away_team), (g.away_team, g.home_team)):
            rows.append(
                {
                    "season": season,
                    "week": int(g.week),
                    "game_id": g.game_id,
                    "team": team,
                    "opponent": opp,
                    "kickoff_utc": pd.Timestamp(g.kickoff_utc),
                    "band_opp": games_band(games_before(opp, int(g.week))),
                }
            )
    return pd.DataFrame(rows)


def donor_point_in_time(table: pd.DataFrame, roles=("defense", "offense")) -> dict:
    """Source-week and source-kickoff of every assigned donor against its recipient."""
    week = table["week"].to_numpy()
    kick = pd.to_datetime(table["kickoff_utc"]).to_numpy()
    valid = table["stratum_valid"].to_numpy()
    future = np.zeros(len(table), dtype=bool)
    later_kickoff = np.zeros(len(table), dtype=bool)
    assignments = 0
    for role in roles:
        if f"{role}_src_week" not in table:
            continue
        src_week = table[f"{role}_src_week"].to_numpy()
        src_kick = pd.to_datetime(table[f"{role}_src_kickoff"]).to_numpy()
        assigned = valid & (src_week >= 0)
        assignments += int(assigned.sum())
        future |= assigned & (src_week > week)
        later_kickoff |= assigned & (src_week == week) & (src_kick > kick)
    return {
        "rows": int(len(table)),
        "assignments": assignments,
        "rows_with_future_week_donor": int(future.sum()),
        "future_week_donor_by_recipient_week": {
            int(w): int((future & (week == w)).sum())
            for w in sorted(set(week.tolist()))
            if (future & (week == w)).any()
        },
        "rows_with_same_week_later_kickoff_donor": int(later_kickoff.sum()),
    }


def derangement_report(structure: pd.DataFrame, n_variants: int = N_VARIANTS) -> dict:
    """Strata, merges and point-in-time record of the `add_plc` derangements on a structure."""
    maps = [
        placebo.derange(structure, m, side="both") for m in range(1, n_variants + 1)
    ]
    per_variant, strata_sets = [], []
    for dm in maps:
        t = dm.table
        strata = (
            t.groupby("stratum_id")
            .agg(
                rows=("team", "size"),
                first_week=("week", "min"),
                last_week=("week", "max"),
            )
            .reset_index()
        )
        strata_sets.append(tuple(map(tuple, strata.to_numpy().tolist())))
        pit = donor_point_in_time(t)
        per_variant.append(
            {
                "m": dm.m,
                "valid": bool(dm.valid),
                "failures": list(dm.failures),
                "week_merged_rows": int(t["week_merged"].sum()),
                "band_merged_rows": int(t["band_merged"].sum()),
                **pit,
            }
        )
    first = maps[0].table
    strata = [
        {
            "stratum_id": r.stratum_id,
            "rows": int(r.rows),
            "weeks": [int(r.first_week), int(r.last_week)],
        }
        for r in (
            first.groupby("stratum_id")
            .agg(
                rows=("team", "size"),
                first_week=("week", "min"),
                last_week=("week", "max"),
            )
            .reset_index()
            .itertuples()
        )
    ]
    future_total = sum(v["rows_with_future_week_donor"] for v in per_variant)
    affected = sorted(
        {w for v in per_variant for w in v["future_week_donor_by_recipient_week"]}
    )
    return {
        "control": "add_plc",
        "n_rows": int(len(first)),
        "weeks": sorted({int(w) for w in first["week"]}),
        "variants": n_variants,
        "all_variants_valid": bool(all(v["valid"] for v in per_variant)),
        "strata_identical_across_variants": bool(len(set(strata_sets)) == 1),
        "strata": strata,
        "merges": {
            "band_merged_rows": int(first["band_merged"].sum()),
            "week_merged_rows": int(first["week_merged"].sum()),
            "week_merged_share": float(first["week_merged"].mean()),
            "merged_week_sets": sorted(
                {tuple(s["weeks"]) for s in strata if s["weeks"][0] != s["weeks"][1]}
            ),
        },
        "value_lookup": "assigned inputs are the donor team's profile at the recipient's own "
        "kickoff (e2_placebo._role_values 'assigned'); no value from a later cutoff",
        "future_week_donor_rows_total_over_variants": int(future_total),
        "recipient_weeks_with_future_week_donor": affected,
        "per_variant": per_variant,
        "passes": bool(future_total == 0),
    }


def strata_record(schedule: pd.DataFrame) -> dict:
    """The 2026 Weeks 7-15 strata record, with the games-played band sensitivity."""
    counts = [
        int(
            schedule.loc[
                schedule.season.eq(POPULATION_SEASON) & schedule.week.eq(w)
            ].shape[0]
        )
        for w in POPULATION_WEEKS
    ]
    if tuple(counts) != POPULATION_GAMES_PER_WEEK:
        raise ControlError(
            f"schedule holds {counts} games per week; amendment 22 declares "
            f"{list(POPULATION_GAMES_PER_WEEK)}"
        )
    by_offset = {
        str(offset): derangement_report(
            schedule_structure(schedule, played_offset=offset)
        )
        for offset in PLAYED_OFFSETS
    }
    return {
        "population": {
            "season": POPULATION_SEASON,
            "weeks": list(POPULATION_WEEKS),
            "games_per_week": counts,
            "games": int(sum(counts)),
        },
        "band_rule": "opponent games played = scheduled games in earlier weeks + offset; "
        "the pinned schedule holds FBS-vs-FBS games only, so offsets 1 and 2 stand in "
        "for omitted FCS games. Real bands come from the E2 profiles at forecast time.",
        "reported_offset": "0",
        "by_played_offset": {
            k: {**v, "per_variant": v["per_variant"]} for k, v in by_offset.items()
        },
        "sensitivity": {
            k: {
                "week_merged_rows": v["merges"]["week_merged_rows"],
                "band_merged_rows": v["merges"]["band_merged_rows"],
                "merged_week_sets": [list(s) for s in v["merges"]["merged_week_sets"]],
                "recipient_weeks_with_future_week_donor": v[
                    "recipient_weeks_with_future_week_donor"
                ],
                "future_week_donor_rows_total_over_variants": v[
                    "future_week_donor_rows_total_over_variants"
                ],
            }
            for k, v in by_offset.items()
        },
        "passes": bool(all(v["passes"] for v in by_offset.values())),
    }


# ================================================================== sources and freezing
@dataclass(frozen=True)
class ControlSources:
    """Everything the control fits and audits read, injected; `real()` builds production."""

    structure: Callable[[], object]
    outcome_vector: Callable[[object], np.ndarray]
    placebo_rows: Callable[[], pd.DataFrame]
    weekly: Callable[[], pd.DataFrame]
    schedule: Callable[[], pd.DataFrame]
    b_rows_2025: Callable[[], pd.DataFrame]
    anchors: Callable[[Mapping], dict]
    input_hashes: Callable[[], dict]
    commit: Callable[[], str]
    repo_root: Path

    @classmethod
    def real(cls, lab_root: str | Path | None = None) -> ControlSources:
        from scripts.research import phase_f_controls_wiring as wiring

        return wiring.real_sources(lab_root)


def b_perm_rows_2026(schedule: pd.DataFrame) -> pd.DataFrame:
    """The 2026 forecast games in machinery order (week, game_id): season and week only."""
    games = schedule.loc[
        schedule.season.eq(POPULATION_SEASON) & schedule.week.isin(POPULATION_WEEKS),
        ["season", "week", "game_id"],
    ]
    return games.sort_values(["week", "game_id"], ignore_index=True)


def point_in_time_record(sources: ControlSources) -> dict:
    schedule = sources.schedule()
    games = b_perm_rows_2026(schedule)
    rows_2025 = sources.b_rows_2025()
    p_a = p_a_point_in_time(sources.weekly())
    strata = strata_record(schedule)
    b_2026 = b_perm_point_in_time(games.season.to_numpy(), games.week.to_numpy())
    b_2025 = b_perm_point_in_time(
        rows_2025.season.to_numpy(), rows_2025.week.to_numpy()
    )
    verdicts = {
        "blend_pa_v5": "PASS" if p_a["passes"] else "FAIL",
        "add_plc": "PASS" if strata["passes"] else "FAIL",
        "B_perm": "PASS" if b_2026["passes"] else "FAIL",
    }
    return {
        "rule": "strict point-in-time eligibility: no input from after the recipient's "
        "cutoff; future-week inputs are inadmissible even without score information "
        "(owner ruling, 2026-12-20)",
        "verdicts": verdicts,
        "blend_pa_v5": p_a,
        "add_plc": {
            "passes": strata["passes"],
            "recipient_weeks_with_future_week_donor": strata["sensitivity"][
                strata["reported_offset"]
            ]["recipient_weeks_with_future_week_donor"],
            "merged_week_sets": strata["sensitivity"][strata["reported_offset"]][
                "merged_week_sets"
            ],
            "see": "strata_2026.json",
        },
        "B_perm": {
            "rule": "permutation of (g, sigma) across all games of the season, so a game "
            "can receive the g and sigma of any other week",
            "population_2026": b_2026,
            "development_2025_phase_e_rows": b_2025,
            "passes": b_2026["passes"],
            "redesign": "none made (owner instruction)",
        },
    }


def compute_control_files(sources: ControlSources) -> dict[str, bytes]:
    """Every control file (canonical JSON bytes) plus the anchors; no storage."""
    structure = sources.structure()
    a = structure.arrays
    y = sources.outcome_vector(structure)
    placebo_rows = sources.placebo_rows()
    p_a_fold, p_a_rec = fit_p_a(placebo_rows)
    p_a_sha = sha256(canonical_bytes(p_a_rec))
    variant_fits = fit_add_plc(a["season"], a["plc_add"], a["blend"], y)
    files = {
        "p_a.json": p_a_rec,
        "blend_pa_v5.json": blend_pa_v5_record(p_a_sha),
        "add_plc.json": add_plc_record(
            variant_fits, a["season"], a["plc_add"], a["blend"], y
        ),
        "b_perm.json": {
            "control": "B_perm",
            "rule": "sigma_perm = permute_shape_inputs(season, g, sigma_B, seed)[1]; the "
            "blend mean stays with its game; B's scale is the frozen b_scale.json fit",
            "seed": pl.SEED,
            "fitted_constants": [],
            "point_in_time": "see point_in_time.json",
        },
    }
    pit = point_in_time_record(sources)
    files["point_in_time.json"] = pit
    files["strata_2026.json"] = strata_record(sources.schedule())
    anchors = sources.anchors(
        {
            "structure": structure,
            "y": y,
            "placebo_rows": placebo_rows,
            "p_a_fold": p_a_fold,
        }
    )
    failed = [name for name, r in anchors.items() if not r.get("passed")]
    if failed:
        raise fits.AnchorFailureError(f"control anchors failed: {failed}: {anchors}")
    out = {name: canonical_bytes(files[name]) for name in ALL_FILES}
    out["_anchors"] = canonical_bytes(anchors)
    return out


def build_manifest(
    sources: ControlSources, files: Mapping[str, bytes], commit: str
) -> dict:
    from scripts.research import e2_feasibility as e2

    return {
        "schema": SCHEMA,
        "commit": commit,
        "fit_through_season": fits.FROZEN_THROUGH,
        "controls": dict(CONTROL_OF),
        "files": {name: sha256(files[name]) for name in ALL_FILES},
        "anchors_sha256": sha256(files["_anchors"]),
        "input_sha256": sources.input_hashes(),
        "module_sha256": e2.module_hashes(MODULES, sources.repo_root),
        "no_2026_statement": (
            "No season after 2025 entered any fit; the only 2026 input is the pinned "
            "schedule's identity columns (game, week, teams, kickoff). No 2026 forecast, "
            "residual, label or outcome was read."
        ),
    }


def controls_prefix(commit: str) -> str:
    return f"{fits.FITS_ROOT}/phase-f-controls-{commit[:12]}"


def freeze(sources: ControlSources, storage: ResearchStorage) -> dict:
    """Write the control fits and manifest once; refuses any existing manifest."""
    commit = sources.commit()
    prefix = controls_prefix(commit)
    try:
        storage.output.read(f"{prefix}/{MANIFEST}")
    except FileNotFoundError:
        pass
    else:
        raise fits.OverwriteRefusedError(
            f"{prefix}/{MANIFEST} exists; refusing to overwrite"
        )
    files = compute_control_files(sources)
    manifest = build_manifest(sources, files, commit)
    for name in (*ALL_FILES, "_anchors"):
        key = f"{prefix}/{'anchors.json' if name == '_anchors' else name}"
        storage.write(key=key, data=files[name])
    storage.write(key=f"{prefix}/{MANIFEST}", data=canonical_bytes(manifest))
    return {
        "prefix": prefix,
        "manifest_sha256": sha256(canonical_bytes(manifest)),
        **manifest,
    }


def load_controls(storage: ResearchStorage, prefix: str) -> dict:
    """Read and hash-verify a control-fit directory; returns the parsed files."""
    manifest_bytes = storage.output.read(f"{prefix}/{MANIFEST}")
    manifest = json.loads(manifest_bytes)
    if manifest.get("schema") != SCHEMA:
        raise fits.FrozenFitError("unknown control-fit manifest schema")
    parsed = {}
    for name, digest in manifest["files"].items():
        data = storage.output.read(f"{prefix}/{name}")
        if sha256(data) != digest:
            raise fits.FrozenFitError(
                f"control file {name} does not match its manifest hash"
            )
        parsed[name.removesuffix(".json")] = json.loads(data)
    return {"manifest": manifest, "manifest_sha256": sha256(manifest_bytes), **parsed}


def verify(
    sources: ControlSources, storage: ResearchStorage, commit: str | None = None
) -> dict:
    """Recompute every control file and require each hash to equal the manifest."""
    commit = commit or sources.commit()
    prefix = controls_prefix(commit)
    stored = json.loads(storage.output.read(f"{prefix}/{MANIFEST}"))
    files = compute_control_files(sources)
    now = build_manifest(sources, files, stored["commit"])
    differing = sorted(
        k
        for k in {*stored["files"], *now["files"]}
        if stored["files"].get(k) != now["files"].get(k)
    )
    if now["anchors_sha256"] != stored["anchors_sha256"]:
        differing.append("anchors")
    if canonical_bytes(now) != canonical_bytes(stored):
        differing.append("manifest")
    if differing:
        raise fits.FrozenFitError(
            f"recomputation differs from the manifest: {differing}"
        )
    return {"prefix": prefix, "reproduced": True, "files": now["files"]}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("freeze", "verify"))
    parser.add_argument("--lab-root", default=os.environ.get("CFB_LAB_LOCAL_ROOT"))
    parser.add_argument("--commit", help="verify against this freeze commit's manifest")
    args = parser.parse_args(argv)
    if not args.lab_root:
        parser.error("--lab-root is required (or set CFB_LAB_LOCAL_ROOT)")
    os.environ["CFB_LAB_LOCAL_ROOT"] = args.lab_root
    from scripts.research import simple_benchmarks as benchmarks

    sources = ControlSources.real(args.lab_root)
    storage = benchmarks._local_storage()
    if args.command == "freeze":
        result = freeze(sources, storage)
    else:
        result = verify(sources, storage, args.commit)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

"""Production wiring and reproduction anchors for the Phase F control fits.

Each anchor refits a control on the seasons its development result used and requires
that result at zero gap: `p_a` through 2024 reproduces look 8's pinned 2025 `p_a` (and
the earlier folds), the 20 `add_plc` fits through 2024 reproduce look 13's 2025
`add_plc_01..20` predictions, and `B_perm` on B's 2024 scale reproduces Phase E look
12's 2025 `B_perm` win probability and interval. Only 2015-2025 evidence is read from
hash-pinned stages. The 2026 input is the pinned schedule's identity columns.
"""

from __future__ import annotations

import io
import json
import os
from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_layer
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import phase_f_anchors as an
from scripts.research import phase_f_controls as controls
from scripts.research import phase_f_fits as fits

SCHEDULE_MANIFEST = "conf/season/2026/revision_manifest_w16_v1.json"
TOL = controls.ANCHOR_TOL


def p_a_anchor(fits_in: Mapping, root: Path) -> dict:
    from scripts.research import phase_d_selection as d

    rows = fits_in["placebo_rows"]
    look8 = d._read(root, "look8_rows", ["season", "game_id", "role", "p_a"])
    folds = {}
    for season in d.f3.SCORED:
        fold = d.fit_fold(rows, season, d.frozen_training_seasons(season))
        forecast = d.forecast_fold(rows, fold)[rows.season.eq(season)]
        mine = rows.loc[forecast.index, ["game_id", "role"]].assign(
            p_a=forecast.to_numpy()
        )
        ref = look8.loc[look8.season.eq(season), ["game_id", "role", "p_a"]]
        both = mine.merge(
            ref, on=["game_id", "role"], suffixes=("", "_ref"), validate="1:1"
        )
        gap = float(np.abs(both.p_a - both.p_a_ref).max()) if len(both) else np.inf
        folds[str(season)] = {
            "max_abs_gap": gap,
            "rows": int(len(both)),
            "rows_pinned": int(len(ref)),
            "passed": bool(gap <= TOL and len(both) == len(ref)),
        }
    return {"folds": folds, "passed": bool(all(f["passed"] for f in folds.values()))}


def add_plc_anchor(fits_in: Mapping, root: Path) -> dict:
    structure, y = fits_in["structure"], fits_in["y"]
    a = structure.arrays
    variant_fits = controls.fit_add_plc(
        a["season"], a["plc_add"], a["blend"], y, through=2024
    )
    stored = pd.read_parquet(root / an.RUNS / an.LOOK13_RUN / "predictions.parquet")
    stored = stored.loc[stored.season.eq(2025)].reset_index(drop=True)
    table = structure.table.reset_index(drop=True)
    rows = table.season.to_numpy() == 2025
    keys = ["season", "week", "game_id", "is_home"]
    aligned = bool(
        len(stored) == int(rows.sum())
        and (
            table.loc[rows, keys].reset_index(drop=True).to_numpy()
            == stored[keys].to_numpy()
        ).all()
    )
    gaps = []
    for m, fit in enumerate(variant_fits):
        mine = e2_layer.predict(fit, structure.blend_eval, structure.plc_add_eval[m])[
            rows
        ]
        theirs = stored[f"add_plc_{m + 1:02d}"].to_numpy(float)
        gaps.append(float(np.max(np.abs(mine - theirs))) if aligned else np.inf)
    return {
        "max_abs_gap_2025_by_variant": gaps,
        "max_abs_gap_2025": float(max(gaps)),
        "rows_aligned_with_look_13": aligned,
        "passed": bool(aligned and max(gaps) <= TOL),
    }


def b_perm_anchor(evidence: pd.DataFrame, rows_2025: pd.DataFrame, root: Path) -> dict:
    model, _ = fits.fit_b(evidence, through=2024)
    mu, g = rows_2025.mu.to_numpy(float), rows_2025.g.to_numpy(float)
    sigma = controls.b_perm_sigma(rows_2025.season.to_numpy(), g, model.sigma(mu, g))
    lower, upper = pl.gaussian_interval(mu, sigma)
    mine = rows_2025[["game_id"]].assign(
        wp=pl.gaussian_home_win_probability(mu, sigma),
        lo=np.asarray(lower, float),
        hi=np.asarray(upper, float),
    )
    stored = pd.read_parquet(
        root / an.RUNS / an.PHASE_E_RUN / "forecast_rows.parquet",
        columns=[
            "season",
            "game_id",
            "B_perm_win_prob",
            "B_perm_lower",
            "B_perm_upper",
        ],
    )
    both = mine.merge(stored.loc[stored.season.eq(2025)], on="game_id", validate="1:1")
    gap = float(
        max(
            np.abs(both.wp - both.B_perm_win_prob).max(),
            np.abs(both.lo - both.B_perm_lower).max(),
            np.abs(both.hi - both.B_perm_upper).max(),
        )
        if len(both)
        else np.inf
    )
    return {
        "max_abs_gap_2025_win_prob_and_interval": gap,
        "rows": int(len(both)),
        "rows_stored": int((stored.season == 2025).sum()),
        "passed": bool(gap <= TOL and len(both) == int((stored.season == 2025).sum())),
    }


def read_schedule_identity(repo_root: Path) -> tuple[pd.DataFrame, str]:
    """Identity columns of the pinned final-close schedule (hash-verified; no score column)."""
    import pyarrow.parquet as pq
    from dotenv import load_dotenv

    from cks_picks_cfb.data.storage import get_storage
    from cks_picks_cfb.season.inputs import read_ref

    load_dotenv(repo_root / ".env")
    ref = json.loads((repo_root / SCHEDULE_MANIFEST).read_bytes())["inputs"]["schedule"]
    raw = read_ref(get_storage(environment="preview"), ref)
    present = pq.ParquetFile(io.BytesIO(raw)).schema_arrow.names
    wanted = [
        c
        for c in (
            "season",
            "week",
            "game_id",
            "season_type",
            "home_team",
            "away_team",
            "kickoff_utc",
        )
        if c in present
    ]
    s = pd.read_parquet(io.BytesIO(raw), columns=wanted)
    s = s.loc[s.season.eq(2026) & s.season_type.eq("regular")].drop(
        columns="season_type"
    )
    return s.sort_values(["week", "game_id"], ignore_index=True), ref["sha256"]


def real_sources(lab_root: str | Path | None = None) -> controls.ControlSources:
    from scripts.research import f3_possession as f3
    from scripts.research import phase_e_distributions as pe
    from scripts.research import simple_benchmarks as benchmarks

    root = Path(lab_root or os.environ["CFB_LAB_LOCAL_ROOT"])
    base = an.real_sources(root)
    pe_env = pe.Environment.real()
    repo_root = base.repo_root
    cache: dict[str, object] = {}

    def once(name, build):
        if name not in cache:
            cache[name] = build()
        return cache[name]

    data = lambda: once("f3", lambda: f3.assemble(root, pe_env.storage))  # noqa: E731
    placebo_rows = lambda: once(  # noqa: E731
        "placebo_rows", lambda: controls.placebo_term_rows(data().base, data().weekly)
    )
    schedule = lambda: once("schedule", lambda: read_schedule_identity(repo_root))  # noqa: E731
    rows_2025 = lambda: once(  # noqa: E731
        "rows_2025",
        lambda: pe.season_rows(pe_env.load_context(root, pe_env.storage), 2025),
    )

    def anchors(fits_in):
        return {
            "p_a": p_a_anchor(fits_in, root),
            "add_plc": add_plc_anchor(fits_in, root),
            "B_perm": b_perm_anchor(base.evidence(), rows_2025(), root),
        }

    def input_hashes():
        sched, pin = schedule()
        return {
            **base.input_hashes(),
            "placebo_rows_sha256": fits.array_sha256(
                placebo_rows()[["w_ppp_offense", "w_ppp_defense"]].to_numpy(float),
                placebo_rows()[["x_ppp_offense", "x_ppp_defense"]]
                .fillna(0)
                .to_numpy(float),
            ),
            "pinned_schedule_sha256": pin,
            "schedule_identity_sha256": sha256(
                sched.assign(kickoff_utc=sched.kickoff_utc.astype(str))
                .to_csv(index=False)
                .encode()
            ),
        }

    return controls.ControlSources(
        structure=base.structure,
        outcome_vector=base.outcome_vector,
        placebo_rows=placebo_rows,
        weekly=lambda: data().weekly,
        schedule=lambda: schedule()[0],
        b_rows_2025=rows_2025,
        anchors=anchors,
        input_hashes=input_hashes,
        commit=benchmarks._require_clean,
        repo_root=repo_root,
    )

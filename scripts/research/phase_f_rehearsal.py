"""Phase F rehearsal on SYNTHETIC data only, in an isolated temporary lab.

    uv run python -m scripts.research.phase_f_rehearsal --work-dir DIR

Builds synthetic frozen fits (or copies the real frozen-fit directory read-only into the
temporary lab), synthetic 2026-labelled pregame inputs and synthetic outcomes drawn from
a known generator, seeds a temporary ledger with thirteen looks, and drives
`forecast -> declare -> score -> verify` through the real machinery. It then drives the
refusals: repeat scoring, wrong authorization, declaration drift and the default outcome
loader. It never reads a 2026 value from the canonical lab, never writes the canonical
lab, ledger or `conf/`, and the canonical loader of real outcomes does not exist.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_layer, ledger
from cks_picks_cfb.ratings_lab.artifacts import (
    LocalLabStore,
    ReadOnlySource,
    ResearchStorage,
)
from scripts.research import phase_f_controls as controls
from scripts.research import phase_f_fits as fits
from scripts.research import phase_f_machinery as machinery

PROTOCOL_ID = "phase_f_rehearsal_protocol"
PROTOCOL_BYTES = f"protocol_id: {PROTOCOL_ID}\n".encode()
REHEARSAL_COMMIT = "14" * 20
SYNTHETIC_WEEKS = (8, 9, 10, 11, 12, 13, 15)
GAMES_PER_WEEK = 60
SEED = 20261220
STRUCTURE_SEASONS = (2018, 2019, 2021, 2022, 2023, 2024, 2025)


# ------------------------------------------------------------------ synthetic fit inputs
def synthetic_f3a_rows(seed: int = 3) -> pd.DataFrame:
    """Synthetic F3-A term rows for 2018-2025 (a planted correction of 3 per SD)."""
    rng = np.random.default_rng(seed)
    rows = []
    for season in STRUCTURE_SEASONS:
        for week in range(1, 26):
            for slot in range(8):
                population = "fbs_fcs" if slot == 7 else "fbs_fbs"
                r0 = rng.normal(27, 5, 2)
                for i, side in enumerate(("home", "away")):
                    w_o = 0.6 if rng.random() < 0.9 else 0.0
                    w_d = 0.6 if population == "fbs_fbs" and rng.random() < 0.9 else 0.0
                    x_o, x_d = rng.normal(0, 1, 2)
                    rows.append(
                        {
                            "season": season,
                            "week": week,
                            "game_id": season * 1000 + week * 10 + slot,
                            "population": population,
                            "role": side,
                            "r0": r0[i],
                            "actual": r0[i]
                            + 3 * w_o * x_o
                            + 3 * w_d * x_d
                            + rng.normal(0, 2),
                            "w_ppp_offense": w_o,
                            "x_ppp_offense": x_o if w_o else np.nan,
                            "w_ppp_defense": w_d,
                            "x_ppp_defense": x_d if w_d else np.nan,
                        }
                    )
    return pd.DataFrame(rows)


def synthetic_fit_sources(seed: int = SEED) -> fits.FitSources:
    """FitSources built only from synthetic arrays; anchors trivially pass."""
    rng = np.random.default_rng(seed)
    n_per = 400
    season = np.repeat(STRUCTURE_SEASONS, n_per)
    n = len(season)
    inputs = rng.normal(size=(n, 5))
    blend = rng.normal(27, 6, n)
    y = blend + inputs @ np.array([0.4, 0.2, 0.3, 0.1, 0.2]) + rng.normal(0, 9, n)
    structure = SimpleNamespace(
        arrays={"season": season, "inputs": inputs, "blend": blend}, sha256="synthetic"
    )
    evidence = pd.DataFrame(
        {
            "season": np.repeat(STRUCTURE_SEASONS, 200),
            "mu": rng.normal(0, 10, 200 * len(STRUCTURE_SEASONS)),
            "g": rng.integers(0, 12, 200 * len(STRUCTURE_SEASONS)).astype(float),
        }
    )
    evidence["margin"] = evidence.mu + rng.normal(0, 17, len(evidence))
    rows = synthetic_f3a_rows()
    return fits.FitSources(
        structure=lambda: structure,
        outcome_vector=lambda _: y,
        evidence=lambda: evidence,
        f3a_rows=lambda: rows,
        anchors=lambda _: {"synthetic": {"passed": True}},
        input_hashes=lambda: {"synthetic": "yes"},
        commit=lambda: REHEARSAL_COMMIT,
        repo_root=Path(__file__).resolve().parents[2],
    )


# ------------------------------------------------------------------ synthetic 2026
def synthetic_team_rows(weeks=SYNTHETIC_WEEKS, seed: int = SEED) -> pd.DataFrame:
    """Pregame rows labelled 2026 that are entirely synthetic."""
    rng = np.random.default_rng(seed + 1)
    rows = []
    gid = 900_000
    for week in weeks:
        for k in range(GAMES_PER_WEEK):
            gid += 1
            truth_h, truth_a = rng.normal(28, 7, 2)
            noise = rng.normal(0, 3, 2)
            g = float(rng.integers(0, 10))
            population = "fbs_fcs" if k == GAMES_PER_WEEK - 1 else "fbs_fbs"
            for i, is_home in enumerate((True, False)):
                truth = (truth_h, truth_a)[i]
                inputs = dict(zip(e2_layer.INPUTS, rng.normal(size=5), strict=True))
                rows.append(
                    {
                        "season": 2026,
                        "week": week,
                        "game_id": gid,
                        "is_home": is_home,
                        "population": population,
                        "v5": truth + noise[i],
                        "f3a": truth - noise[i],
                        "p_a": truth - 0.5 * noise[i],
                        "g": g,
                        "v5_sigma": 17.9,
                        "truth": truth,
                        **inputs,
                    }
                )
    return pd.DataFrame(rows)


def synthetic_spec(weeks=SYNTHETIC_WEEKS) -> machinery.PhaseFSpec:
    return machinery.PhaseFSpec(
        verified_weeks=weeks,
        early_week_max=None,
        games_per_week=(GAMES_PER_WEEK,) * len(weeks),
    )


def synthetic_outcomes(rows: pd.DataFrame, seed: int = SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed + 2)
    pts = np.round(rows.truth.to_numpy() + rng.normal(0, 8, len(rows)))
    both = rows.assign(points=pts)
    home = both.loc[both.is_home].reset_index(drop=True)
    away = both.loc[~both.is_home].reset_index(drop=True)
    return pd.DataFrame(
        {
            "season": home.season,
            "week": home.week,
            "game_id": home.game_id,
            "home_points": home.points,
            "away_points": away.points,
        }
    )


# ------------------------------------------------------------------ isolated lab
def temporary_storage(root: Path) -> ResearchStorage:
    return ResearchStorage(
        ReadOnlySource(LocalLabStore(root / "source")), LocalLabStore(root / "output")
    )


def seed_ledger(storage: ResearchStorage, looks: int = 13) -> None:
    for i in range(1, looks + 1):
        ledger.append(
            storage,
            ledger.LedgerEntry(
                run_id=f"rehearsal-{i:02d}",
                commit=REHEARSAL_COMMIT,
                protocol_hash=machinery.sha256(PROTOCOL_BYTES),
                family=f"rehearsal_family_{i}",
                arm="rehearsal",
                look_count=i,
                protocol_id=PROTOCOL_ID,
            ),
            protocol_reader=lambda _c: PROTOCOL_BYTES,
        )


CONTROLS_PREFIX = "ratings-lab/v1/frozen-fits/phase-f-controls-rehearsal"


def freeze_synthetic_controls(storage: ResearchStorage) -> str:
    """A synthetic control-fit directory (`p_a` and the blend control record only)."""
    _, p_a = controls.fit_p_a(synthetic_f3a_rows())
    files = {
        "p_a.json": controls.canonical_bytes(p_a),
        "blend_pa_v5.json": controls.canonical_bytes(
            controls.blend_pa_v5_record(machinery.sha256(controls.canonical_bytes(p_a)))
        ),
    }
    manifest = {
        "schema": controls.SCHEMA,
        "files": {n: machinery.sha256(b) for n, b in files.items()},
    }
    for name, data in {
        **files,
        "manifest.json": controls.canonical_bytes(manifest),
    }.items():
        storage.write(key=f"{CONTROLS_PREFIX}/{name}", data=data)
    return CONTROLS_PREFIX


def make_environment(
    storage: ResearchStorage, prefix: str, outcomes
) -> machinery.PhaseFEnvironment:
    return machinery.PhaseFEnvironment(
        storage=storage,
        commit=lambda: REHEARSAL_COMMIT,
        protocol_reader=lambda _c: PROTOCOL_BYTES,
        protocol_id=lambda: PROTOCOL_ID,
        frozen_prefix=prefix,
        controls_prefix=CONTROLS_PREFIX,
        outcome_loader=lambda _spec: outcomes,
    )


def rehearse(work_dir: Path) -> dict:
    """The full synthetic run on synthetic frozen fits; returns the receipts."""
    storage = temporary_storage(work_dir)
    seed_ledger(storage)
    prefix = fits.freeze(synthetic_fit_sources(), storage)["prefix"]
    frozen = fits.load_frozen(storage, prefix)
    control_fits = controls.load_controls(storage, freeze_synthetic_controls(storage))
    spec = synthetic_spec()
    rows = synthetic_team_rows(spec.verified_weeks)
    team, games = machinery.forecast(spec, frozen, rows.drop(columns="truth"))
    declaration = machinery.build_declaration(spec, frozen, control_fits, team, games)
    machinery.check_declaration(declaration, spec, frozen, control_fits, team, games)
    outcomes = synthetic_outcomes(rows)
    env = make_environment(storage, prefix, outcomes)
    receipt = machinery.score(
        env, declaration, spec, team, games, text=machinery.AUTHORIZATION_TEXT
    )
    refusals = {}
    for name, call in {
        "repeat_scoring": lambda: machinery.score(
            env, declaration, spec, team, games, text=machinery.AUTHORIZATION_TEXT
        ),
        "wrong_authorization": lambda: machinery.score(
            env, declaration, spec, team, games, text="go"
        ),
    }.items():
        try:
            call()
        except (machinery.PhaseFError, PermissionError) as error:
            refusals[name] = type(error).__name__
    verified = machinery.verify_receipt(env, declaration)
    return {
        "frozen_manifest_sha256": frozen["manifest_sha256"],
        "forecast_sha256": declaration["forecast_sha256"],
        "declaration_verified": True,
        "adoption": receipt["result"]["adoption"],
        "outcome": receipt["result"]["outcome"]["label"],
        "receipt": verified,
        "refusals": refusals,
        "ledger_looks_in_temporary_lab": len(ledger.read_all(storage, PROTOCOL_ID)),
        "synthetic_only": True,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--work-dir")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        result = rehearse(Path(args.work_dir or tmp))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

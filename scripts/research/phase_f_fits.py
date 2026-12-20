"""Phase F frozen fits: the stack layer, the F3-A correction, the blend and B, through 2025.

    uv run python -m scripts.research.phase_f_fits freeze --lab-root LAB
    uv run python -m scripts.research.phase_f_fits verify --lab-root LAB

Each model is fit once on 2018-2025 evidence under its registered procedure, serialized
as canonical JSON and hashed before any 2026 forecast exists (amendment 19). No 2026
row can enter: every input frame is refused if it holds a season after 2025, and the
only outcomes read are development-season (2015-2025) finals that look 13 and Phase E
already used.

| Model | Registered procedure reused unchanged |
|---|---|
| stack layer | `e2_layer.fit_fold(..., arm="add")` on every 2018-2025 structure row, target `r = points - blend` (the expanding-window fit of `e2_supplement_worker.expanding_predictions`, extended through 2025) |
| F3-A correction | `phase_d_selection.fit_fold` with the frozen training seasons 2018, 2019, 2021-2025 |
| blend | the pinned rule `(F3-A + V5) / 2` per team (no fitted constant); checked against the Phase D pairs |
| B | `predictive_distributions.fit_scale_model` on every 2018-2025 evidence game (the `phase_e_distributions.fit_fold_models` scale fit, extended through 2025) |

`freeze` writes `frozen-fits/phase-f-<commit12>/` in the lab and refuses to overwrite it;
`verify` recomputes everything and requires every hash to equal the manifest. Before
fitting, each procedure must reproduce the registered fold it was extended from (the
reproduction anchors); a failed anchor stops the run and writes nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_layer
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
from cks_picks_cfb.ratings_lab.artifacts import ResearchStorage, sha256

FROZEN_THROUGH = 2025
FIRST_REFUSED_SEASON = FROZEN_THROUGH + 1
REFUSED_AT_OR_AFTER = FIRST_REFUSED_SEASON
STACK_TRAIN_SEASONS = (2018, 2019, 2021, 2022, 2023, 2024, 2025)
F3A_TRAIN_SEASONS = STACK_TRAIN_SEASONS
BLEND_WEIGHTS = {"f3a": 0.5, "v5": 0.5}
# `phase_d_selection.fit_fold` refuses season 2026 by design; its training set is chosen
# only by the explicit `train_seasons`, so the season argument may be any later season.
F3A_SEASON_ARGUMENT = 2027
FITS_ROOT = "ratings-lab/v1/frozen-fits"
FIT_FILES = ("stack.json", "f3a.json", "blend.json", "b_scale.json")
MANIFEST = "manifest.json"
SCHEMA = "phase_f_frozen_fits_v1"
ANCHOR_TOL = 1e-12
MODULES = (
    "scripts/research/phase_f_fits.py",
    "scripts/research/phase_f_anchors.py",
    "src/cks_picks_cfb/ratings_lab/e2_layer.py",
    "src/cks_picks_cfb/ratings_lab/predictive_distributions.py",
    "scripts/research/phase_d_selection.py",
    "scripts/research/phase_e_distributions.py",
    "scripts/research/f3_possession.py",
)

# Pinned development-season outcome stage read for the stack fit (look 13 outcomes).
LOOK13_OUTCOMES = {
    "stage": "e2-look13-scoring-ecf6be53c35c",
    "file": "outcomes.parquet",
    "sha256": "7d742c2b83b9873685d383c7889f1f58ee448d2f436dc2c536ca245c0ff4b34f",
}


class FrozenFitError(RuntimeError):
    """A frozen-fit refusal: leakage guard, failed anchor, overwrite or hash mismatch."""


class OverwriteRefusedError(FrozenFitError):
    """The frozen-fit directory already holds a manifest."""


class AnchorFailureError(FrozenFitError):
    """A procedure did not reproduce its registered fold."""


def canonical_bytes(value) -> bytes:
    """Deterministic JSON (sorted keys, no NaN); floats round-trip exactly via repr."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def array_sha256(*arrays: np.ndarray) -> str:
    digest = hashlib.sha256()
    for array in arrays:
        data = np.ascontiguousarray(np.asarray(array, dtype=np.float64))
        digest.update(str(data.shape).encode())
        digest.update(data.tobytes())
    return digest.hexdigest()


def require_through_2025(label: str, seasons) -> None:
    """No row of season 2026 or later may reach any fit."""
    latest = int(np.max(np.asarray(seasons)))
    if latest >= REFUSED_AT_OR_AFTER:
        raise FrozenFitError(
            f"{label}: season {latest} is after {FROZEN_THROUGH}; no 2026 data may "
            "enter a frozen fit"
        )


# ------------------------------------------------------------------ stack layer
def _fit_record(fit: e2_layer.FoldFit) -> dict:
    p, r = fit.params, fit.ridge
    return {
        "arm": fit.arm,
        "params": {
            "means": p.means.tolist(),
            "sds": p.sds.tolist(),
            "interaction_means": p.interaction_means.tolist(),
            "n_available": p.n_available.tolist(),
            "n_imputed": p.n_imputed.tolist(),
            "n_interaction_zeroed": p.n_interaction_zeroed.tolist(),
        },
        "ridge": {
            "beta": r.beta.tolist(),
            "gamma": r.gamma.tolist(),
            "sigma2": r.sigma2,
        },
        "training_column_means": fit.training_column_means.tolist(),
    }


def fit_from_record(record: Mapping) -> e2_layer.FoldFit:
    """Rebuild a `FoldFit` from its serialized record (exact float round trip)."""
    p, r = record["params"], record["ridge"]
    return e2_layer.FoldFit(
        arm=record["arm"],
        params=e2_layer.FoldParams(
            means=np.array(p["means"]),
            sds=np.array(p["sds"]),
            interaction_means=np.array(p["interaction_means"]),
            n_available=np.array(p["n_available"]),
            n_imputed=np.array(p["n_imputed"]),
            n_interaction_zeroed=np.array(p["n_interaction_zeroed"]),
        ),
        ridge=e2_layer.RidgeFit(
            beta=np.array(r["beta"]),
            gamma=np.array(r["gamma"]),
            sigma2=float(r["sigma2"]),
        ),
        training_column_means=np.array(record["training_column_means"]),
    )


def fit_stack_layer(
    season, inputs, blend, y, *, through: int = FROZEN_THROUGH
) -> tuple[e2_layer.FoldFit, dict]:
    """Additive E2 layer on every structure row of the seasons up to `through`."""
    season = np.asarray(season)
    require_through_2025("stack structure", season)
    mask = np.isin(season, STACK_TRAIN_SEASONS) & (season <= through)
    r = np.asarray(y, float)[mask] - np.asarray(blend, float)[mask]
    if not np.isfinite(r).all():
        raise FrozenFitError("stack target has a non-finite value")
    fit = e2_layer.fit_fold(np.asarray(inputs, float)[mask], r, arm="add")
    meta = {
        "fit_through_season": int(season[mask].max()),
        "training_seasons": sorted({int(s) for s in season[mask]}),
        "n_train": int(mask.sum()),
        "tau_main": e2_layer.TAU_MAIN,
        "target": "points minus blend expectation, per team row",
        "inputs": list(e2_layer.INPUTS),
        "input_sha256": array_sha256(
            np.asarray(inputs, float)[mask], np.asarray(blend, float)[mask], r
        ),
    }
    return fit, meta


# ------------------------------------------------------------------ F3-A and blend
def fit_f3a(rows: pd.DataFrame, train_seasons=F3A_TRAIN_SEASONS):
    """The registered Phase D F3-A fit on explicit seasons through 2025."""
    from scripts.research import phase_d_selection as d

    require_through_2025("F3-A rows", rows.season)
    fold = d.fit_fold(rows, F3A_SEASON_ARGUMENT, train_seasons)
    if not fold.valid:
        raise FrozenFitError(f"F3-A frozen fit failed its checks: {fold.checks}")
    record = fold.record()
    record["fit_season_argument"] = F3A_SEASON_ARGUMENT
    record["raw_beta"] = [float(b) for b in fold.beta]
    record["raw_sds"] = {d._term(t): float(v) for t, v in fold.sds.items()}
    return fold, record


def apply_f3a(rows: pd.DataFrame, record: Mapping) -> np.ndarray:
    """R0 plus the frozen correction for `rows` (pregame columns only)."""
    from scripts.research import f3_possession as f3
    from scripts.research import phase_d_selection as d

    sds = {t: record["raw_sds"][d._term(t)] for t in d.TERMS_A}
    beta = np.array(record["raw_beta"])
    return rows["r0"].to_numpy(float) + f3.design(rows, d.TERMS_A, sds) @ beta


def blend_record(f3a_sha256: str) -> dict:
    return {
        "rule": "blend = weights.f3a * F3-A + weights.v5 * V5, per team row",
        "weights": BLEND_WEIGHTS,
        "fitted_constants": [],
        "f3a_fit_sha256": f3a_sha256,
        "margin_total_identities": "margin = home - away, total = home + away",
    }


def apply_blend(f3a_points, v5_points) -> np.ndarray:
    return BLEND_WEIGHTS["f3a"] * np.asarray(f3a_points, float) + BLEND_WEIGHTS[
        "v5"
    ] * np.asarray(v5_points, float)


# ------------------------------------------------------------------ B
def fit_b(evidence: pd.DataFrame, *, through: int = FROZEN_THROUGH):
    """Variable-scale Gaussian: `fit_scale_model` on every evidence game through `through`."""
    require_through_2025("B evidence", evidence.season)
    use = evidence.loc[evidence.season <= through]
    mu, g = use.mu.to_numpy(float), use.g.to_numpy(float)
    margin = use.margin.to_numpy(float)
    model = pl.fit_scale_model(mu, g, margin - mu)
    meta = {
        "fit_through_season": int(use.season.max()),
        "training_seasons": sorted({int(s) for s in use.season}),
        "n_train": int(len(use)),
        "form": "log sigma = b0 + b1/(1+g) + b2*log(1+|mu|/7); b1, b2 >= 0",
        "mean": "frozen blend margin",
        "evidence_sha256": array_sha256(mu, g, margin),
    }
    return model, {"b0": model.b0, "b1": model.b1, "b2": model.b2, **meta}


def scale_model_from_record(record: Mapping) -> pl.ScaleModel:
    return pl.ScaleModel(record["b0"], record["b1"], record["b2"])


# ------------------------------------------------------------------ sources
@dataclass(frozen=True)
class FitSources:
    """Everything the fits read, injected; only `real()` builds the production wiring.

    `structure()` returns the pregame structure (arrays `season`, `inputs`, `blend`);
    `outcome_vector(structure)` the development-season final points for every
    structure row; `evidence()` the B evidence games (`season`, `mu`, `g`, `margin`);
    `f3a_rows()` the F3-A term rows; `anchors(fits)` returns the reproduction
    receipts; `commit()` the clean HEAD; `repo_root` the hashed modules' root.
    """

    structure: Callable[[], object]
    outcome_vector: Callable[[object], np.ndarray]
    evidence: Callable[[], pd.DataFrame]
    f3a_rows: Callable[[], pd.DataFrame]
    anchors: Callable[[Mapping], dict]
    input_hashes: Callable[[], dict]
    commit: Callable[[], str]
    repo_root: Path

    @classmethod
    def real(cls, lab_root: str | Path | None = None) -> FitSources:
        from scripts.research import phase_f_anchors as anchors

        return anchors.real_sources(lab_root)


def compute_fits(sources: FitSources) -> dict[str, bytes]:
    """All four frozen-fit files (canonical JSON bytes) plus the anchors, no storage."""
    structure = sources.structure()
    a = structure.arrays
    y = sources.outcome_vector(structure)
    stack, stack_meta = fit_stack_layer(a["season"], a["inputs"], a["blend"], y)
    evidence = sources.evidence()
    scale, scale_record = fit_b(evidence)
    f3a_fold, f3a_rec = fit_f3a(sources.f3a_rows())
    files = {
        "stack.json": {"fit": _fit_record(stack), **stack_meta},
        "f3a.json": f3a_rec,
        "b_scale.json": scale_record,
    }
    f3a_hash = sha256(canonical_bytes(files["f3a.json"]))
    files["blend.json"] = blend_record(f3a_hash)
    anchors = sources.anchors(
        {
            "stack": stack,
            "structure": structure,
            "y": y,
            "scale_evidence": evidence,
            "f3a_rows": sources.f3a_rows(),
            "f3a": f3a_fold,
        }
    )
    failed = [name for name, r in anchors.items() if not r.get("passed")]
    if failed:
        raise AnchorFailureError(f"reproduction anchors failed: {failed}: {anchors}")
    out = {name: canonical_bytes(files[name]) for name in FIT_FILES}
    out["_anchors"] = canonical_bytes(anchors)
    return out


def build_manifest(sources: FitSources, files: Mapping[str, bytes]) -> dict:
    from scripts.research import e2_feasibility as e2

    commit = sources.commit()
    return {
        "schema": SCHEMA,
        "commit": commit,
        "fit_through_season": FROZEN_THROUGH,
        "files": {name: sha256(files[name]) for name in FIT_FILES},
        "anchors_sha256": sha256(files["_anchors"]),
        "input_sha256": sources.input_hashes(),
        "module_sha256": e2.module_hashes(MODULES, sources.repo_root),
        "no_2026_statement": (
            "No season after 2025 and no 2026 forecast, residual, label or outcome "
            "entered any fit."
        ),
    }


def fits_prefix(commit: str) -> str:
    return f"{FITS_ROOT}/phase-f-{commit[:12]}"


def freeze(sources: FitSources, storage: ResearchStorage) -> dict:
    """Write the frozen fits and manifest once; refuses any existing manifest."""
    commit = sources.commit()
    prefix = fits_prefix(commit)
    try:
        storage.output.read(f"{prefix}/{MANIFEST}")
    except FileNotFoundError:
        pass
    else:
        raise OverwriteRefusedError(
            f"{prefix}/{MANIFEST} exists; refusing to overwrite"
        )
    files = compute_fits(sources)
    manifest = build_manifest(sources, files)
    for name in (*FIT_FILES, "_anchors"):
        key = f"{prefix}/{'anchors.json' if name == '_anchors' else name}"
        storage.write(key=key, data=files[name])
    storage.write(key=f"{prefix}/{MANIFEST}", data=canonical_bytes(manifest))
    return {
        "prefix": prefix,
        "manifest_sha256": sha256(canonical_bytes(manifest)),
        **manifest,
    }


def load_frozen(storage: ResearchStorage, prefix: str) -> dict:
    """Read and hash-verify a frozen-fit directory; returns the parsed files."""
    manifest_bytes = storage.output.read(f"{prefix}/{MANIFEST}")
    manifest = json.loads(manifest_bytes)
    if manifest.get("schema") != SCHEMA:
        raise FrozenFitError("unknown frozen-fit manifest schema")
    parsed = {}
    for name, digest in manifest["files"].items():
        data = storage.output.read(f"{prefix}/{name}")
        if sha256(data) != digest:
            raise FrozenFitError(f"frozen fit {name} does not match its manifest hash")
        parsed[name.removesuffix(".json")] = json.loads(data)
    return {
        "manifest": manifest,
        "manifest_sha256": sha256(manifest_bytes),
        **parsed,
    }


def verify(sources: FitSources, storage: ResearchStorage) -> dict:
    """Recompute every fit and require each hash to equal the written manifest."""
    commit = sources.commit()
    prefix = fits_prefix(commit)
    stored = json.loads(storage.output.read(f"{prefix}/{MANIFEST}"))
    files = compute_fits(sources)
    now = build_manifest(sources, files)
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
        raise FrozenFitError(f"recomputation differs from the manifest: {differing}")
    return {"prefix": prefix, "reproduced": True, "files": now["files"]}


# ------------------------------------------------------------------ command line
def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("freeze", "verify"))
    parser.add_argument("--lab-root", default=os.environ.get("CFB_LAB_LOCAL_ROOT"))
    args = parser.parse_args(argv)
    if not args.lab_root:
        parser.error("--lab-root is required (or set CFB_LAB_LOCAL_ROOT)")
    os.environ["CFB_LAB_LOCAL_ROOT"] = args.lab_root
    from scripts.research import simple_benchmarks as benchmarks

    sources = FitSources.real(args.lab_root)
    storage = benchmarks._local_storage()
    result = (freeze if args.command == "freeze" else verify)(sources, storage)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

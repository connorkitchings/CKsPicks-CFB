"""Phase F Task 5b: outcome-blind 2026 forecasts and the (not yet run) declaration.

    uv run python -m scripts.research.phase_f_forecasts forecast --lab-root LAB \\
        --inputs-dir DIR --inputs-manifest-sha256 H --frozen-prefix P \\
        --controls-prefix Q --output-dir OUT
    uv run python -m scripts.research.phase_f_forecasts declare --lab-root LAB \\
        --forecast-dir OUT --forecast-manifest-sha256 H --inputs-manifest-sha256 I \\
        --inputs-dir DIR --served-gate GATE.json \\
        --outcome-manifest-name N --finals-uri U --finals-sha256 F \\
        --schedule-uri SU --schedule-sha256 SF \\
        --frozen-prefix P --controls-prefix Q --output DECL.json

`forecast` reads only the hash-pinned pregame input files (no outcome column exists in
them), applies the frozen candidate fits (stack, blend, B) and the frozen `p_a` control fit
(to the placebo files, giving `blend_pa_v5`), and writes the team and game forecast
tables with a manifest. It refuses to overwrite and refuses a dirty working tree.
`declare` builds the declaration from those files, the two frozen-fit manifests, the team
identity frame re-derived from the inputs run (`--inputs-dir`; the lab root also comes from
`CFB_LAB_ROOT`) and the passing served-parity gate's per-game comparator releases
(`--served-gate`); it is run only after the owner approves finalization.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import e2_feasibility as e2
from scripts.research import phase_f_controls as controls
from scripts.research import phase_f_fits as fits
from scripts.research import phase_f_inputs as inputs_mod
from scripts.research import phase_f_machinery as machinery
from scripts.research.phase_f_outcomes import OutcomeSource

SCHEMA = "phase_f_task5b_forecasts_v1"
FORECAST_FILES = ("team_forecasts.parquet", "game_forecasts.parquet")
MODULES = (
    "scripts/research/phase_f_forecasts.py",
    "scripts/research/phase_f_machinery.py",
    "scripts/research/phase_f_inputs.py",
)


class ForecastError(RuntimeError):
    """An input hash, completeness, finiteness or identity refusal."""


def read_inputs(
    inputs_dir: Path, manifest_sha256: str
) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """The nine weeks of inputs and placebo rows, every file hash-checked."""
    raw = (inputs_dir / "manifest.json").read_bytes()
    if sha256(raw) != manifest_sha256:
        raise ForecastError("inputs manifest differs from the expected SHA-256")
    manifest = json.loads(raw)
    frames = {"inputs": [], "placebo_p_a": []}
    for week in machinery.POPULATION_WEEKS_2026:
        for kind in frames:
            name = f"{kind}_week{week:02d}.parquet"
            data = (inputs_dir / name).read_bytes()
            if sha256(data) != manifest["files"][name]:
                raise ForecastError(f"{name} differs from its manifest hash")
            frames[kind].append(pd.read_parquet(pd.io.common.BytesIO(data)))
    inputs = pd.concat(frames["inputs"], ignore_index=True)
    placebo = pd.concat(frames["placebo_p_a"], ignore_index=True)
    bad = sorted(inputs_mod.OUTCOME_COLUMN_NAMES & (set(inputs) | set(placebo)))
    if bad:
        raise ForecastError(f"input files carry outcome columns {bad}")
    return inputs, placebo, manifest


def build(inputs_dir: Path, inputs_sha: str, frozen: dict, control_fits: dict) -> dict:
    inputs, placebo, manifest = read_inputs(inputs_dir, inputs_sha)
    spec = machinery.population_spec()
    rows = inputs_mod.to_forecast_rows(inputs, frozen["f3a"])
    rows = machinery.with_control_points(rows, placebo, control_fits)
    team, games = machinery.forecast(spec, frozen, rows)
    checks = verify_forecasts(inputs, team, games)
    return {
        "spec": spec,
        "team": team,
        "games": games,
        "checks": checks,
        "inputs_manifest": manifest,
    }


def verify_forecasts(
    inputs: pd.DataFrame, team: pd.DataFrame, games: pd.DataFrame
) -> dict:
    """Coverage, finiteness, identities and the absence of any outcome column."""
    ids = set(inputs.game_id)
    if set(games.game_id) != ids or len(games) != len(ids) or len(ids) != 445:
        raise ForecastError("forecasts do not cover each of the 445 games exactly once")
    if len(team) != 2 * len(games):
        raise ForecastError("team forecasts do not hold two rows per game")
    numeric = [
        *team.select_dtypes("number").columns,
        *games.select_dtypes("number").columns,
    ]
    values = np.concatenate(
        [
            team.select_dtypes("number").to_numpy(float).ravel(),
            games.select_dtypes("number").to_numpy(float).ravel(),
        ]
    )
    if not np.isfinite(values).all():
        raise ForecastError("a forecast value is not finite")
    home = team.loc[team.is_home].set_index("game_id")
    away = team.loc[~team.is_home].set_index("game_id")
    g = games.set_index("game_id")
    worst = 0.0
    for name in ("v5", "blend", "stack", machinery.CONTROL):
        margin = (home[name] - away[name]).reindex(g.index)
        total = (home[name] + away[name]).reindex(g.index)
        worst = max(
            worst,
            float(np.abs(margin - g[f"{name}_margin"]).max()),
            float(np.abs(total - g[f"{name}_total"]).max()),
        )
    if worst > 1e-9:
        raise ForecastError(f"margin or total identity violated by {worst}")
    outcome_like = sorted(
        inputs_mod.OUTCOME_COLUMN_NAMES & (set(team.columns) | set(games.columns))
    )
    if outcome_like:
        raise ForecastError(f"forecast tables carry outcome columns {outcome_like}")
    return {
        "games": int(len(games)),
        "games_per_week": {
            str(w): int(n) for w, n in games.groupby("week").game_id.nunique().items()
        },
        "all_values_finite": True,
        "numeric_columns_checked": len(numeric),
        "max_identity_gap": worst,
        "outcome_columns": [],
    }


def _repo_state() -> tuple[str, bool]:
    repo = Path(__file__).resolve().parents[2]
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    )
    return head, dirty


def write_forecasts(output_dir: Path, built: dict, provenance: dict) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    payloads = {
        FORECAST_FILES[0]: e2.parquet_bytes(built["team"]),
        FORECAST_FILES[1]: e2.parquet_bytes(built["games"]),
    }
    for name, data in payloads.items():
        path = output_dir / name
        if path.exists():
            raise FileExistsError(path)
        path.write_bytes(data)
    manifest = {
        "schema": SCHEMA,
        "files": {n: sha256(d) for n, d in payloads.items()},
        "forecast_sha256": machinery.forecast_sha256(built["team"], built["games"]),
        "checks": built["checks"],
        "spec": built["spec"].to_dict(),
        "candidates": ["stack", "blend", "b"],
        "control": machinery.CONTROL,
        "no_outcome_statement": "No 2026 result or score of an evaluated game was loaded.",
        **provenance,
    }
    raw = json.dumps(manifest, sort_keys=True, indent=1).encode() + b"\n"
    (output_dir / "manifest.json").write_bytes(raw)
    return {"manifest_sha256": sha256(raw), **manifest}


def _storage(lab_root: str):
    os.environ["CFB_LAB_LOCAL_ROOT"] = lab_root
    from scripts.research import simple_benchmarks as benchmarks

    return benchmarks._local_storage()


def _fit_manifests(storage, frozen_prefix: str, controls_prefix: str):
    frozen = fits.load_frozen(storage, frozen_prefix)
    control_fits = controls.load_controls(storage, controls_prefix)
    return frozen, control_fits


def cmd_forecast(args) -> dict:
    storage = _storage(args.lab_root)
    frozen, control_fits = _fit_manifests(
        storage, args.frozen_prefix, args.controls_prefix
    )
    commit, dirty = _repo_state()
    if dirty:
        raise ForecastError(
            "working tree has tracked changes; commit before forecasting"
        )
    built = build(
        Path(args.inputs_dir), args.inputs_manifest_sha256, frozen, control_fits
    )
    provenance = {
        "code_commit": commit,
        "inputs_manifest_sha256": args.inputs_manifest_sha256,
        "candidate_fit_manifest_file_sha256": sha256(
            storage.output.read(f"{args.frozen_prefix}/{fits.MANIFEST}")
        ),
        "control_fit_manifest_file_sha256": sha256(
            storage.output.read(f"{args.controls_prefix}/{controls.MANIFEST}")
        ),
        "module_sha256": {
            m: sha256((Path(__file__).resolve().parents[2] / m).read_bytes())
            for m in MODULES
        },
    }
    return write_forecasts(Path(args.output_dir), built, provenance)


def cmd_declare(args) -> dict:
    """Build the declaration from written forecasts. Not run in Task 5b."""
    storage = _storage(args.lab_root)
    frozen, control_fits = _fit_manifests(
        storage, args.frozen_prefix, args.controls_prefix
    )
    out = Path(args.forecast_dir)
    raw_manifest = (out / "manifest.json").read_bytes()
    manifest = json.loads(raw_manifest)
    for name, given, expected in (
        (
            "forecast manifest",
            args.forecast_manifest_sha256,
            machinery.EXPECTED_FORECAST_MANIFEST_SHA256,
        ),
        (
            "inputs manifest",
            args.inputs_manifest_sha256,
            machinery.EXPECTED_INPUTS_MANIFEST_SHA256,
        ),
    ):
        if given != expected:
            raise ForecastError(f"{name} SHA-256 differs from the registered value")
    if sha256(raw_manifest) != args.forecast_manifest_sha256:
        raise ForecastError("forecast manifest differs from the expected SHA-256")
    if manifest["inputs_manifest_sha256"] != args.inputs_manifest_sha256:
        raise ForecastError("forecast manifest records a different inputs manifest")
    tables = []
    for name in FORECAST_FILES:
        data = (out / name).read_bytes()
        if sha256(data) != manifest["files"][name]:
            raise ForecastError(f"{name} differs from its manifest hash")
        tables.append(pd.read_parquet(pd.io.common.BytesIO(data)))
    team, games = tables
    spec = machinery.population_spec()
    repo_root = Path(__file__).resolve().parents[2]
    source = OutcomeSource(
        args.outcome_manifest_name,
        args.finals_uri,
        args.finals_sha256,
        args.schedule_uri,
        args.schedule_sha256,
    )
    identity = machinery.IdentitySource(Path(args.inputs_dir), args.lab_root)
    gate = json.loads(Path(args.served_gate).read_bytes())
    if not gate["summary"]["gate_passed"]:
        raise ForecastError("the served-parity gate has not passed")
    declaration = machinery.build_declaration(
        spec,
        frozen,
        control_fits,
        team,
        games,
        repo_root=repo_root,
        outcome_source=source,
        identity=identity,
        inputs_manifest_sha256=args.inputs_manifest_sha256,
        forecast_manifest_sha256=args.forecast_manifest_sha256,
        comparator_releases=gate["games"],
    )
    machinery.check_declaration(
        declaration,
        spec,
        frozen,
        control_fits,
        team,
        games,
        repo_root=repo_root,
        outcome_source=source,
        identity=identity,
        forecast_manifest=raw_manifest,
    )
    if declaration["protocol_yaml_sha256"] != machinery.EXPECTED_PROTOCOL_YAML_SHA256:
        raise ForecastError("protocol.yaml differs from the registered SHA-256")
    for key, expected in (
        ("protocol_md_sha256", machinery.EXPECTED_PROTOCOL_MD_SHA256),
        ("comparator_clause_sha256", machinery.EXPECTED_COMPARATOR_CLAUSE_SHA256),
    ):
        if declaration[key] != expected:
            raise ForecastError(f"{key} differs from the registered SHA-256")
    if declaration["forecast_sha256"] != manifest["forecast_sha256"]:
        raise ForecastError(
            "declaration forecast hash differs from the forecast manifest"
        )
    raw = json.dumps(declaration, sort_keys=True, indent=1).encode() + b"\n"
    target = Path(args.output)
    if target.exists():
        raise FileExistsError(target)
    target.write_bytes(raw)
    return {"declaration_sha256": sha256(raw), **declaration}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    lab_root = os.environ.get("CFB_LAB_ROOT")
    for name in ("forecast", "declare"):
        p = sub.add_parser(name)
        p.add_argument("--lab-root", required=lab_root is None, default=lab_root)
        p.add_argument("--frozen-prefix", required=True)
        p.add_argument("--controls-prefix", required=True)
    f = sub.choices["forecast"]
    f.add_argument("--inputs-dir", required=True)
    f.add_argument("--inputs-manifest-sha256", required=True)
    f.add_argument("--output-dir", required=True)
    d = sub.choices["declare"]
    d.add_argument("--forecast-dir", required=True)
    d.add_argument("--forecast-manifest-sha256", required=True)
    d.add_argument("--inputs-manifest-sha256", required=True)
    d.add_argument("--outcome-manifest-name", required=True)
    d.add_argument("--finals-uri", required=True)
    d.add_argument("--finals-sha256", required=True)
    d.add_argument("--schedule-uri", required=True)
    d.add_argument("--schedule-sha256", required=True)
    d.add_argument("--inputs-dir", required=True)
    d.add_argument("--served-gate", required=True)
    d.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    result = (cmd_forecast if args.command == "forecast" else cmd_declare)(args)
    print(json.dumps(result, indent=1, sort_keys=True, default=str))


if __name__ == "__main__":
    main()

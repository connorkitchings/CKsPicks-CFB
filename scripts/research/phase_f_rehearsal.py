"""Phase F rehearsal on SYNTHETIC data only, in an isolated temporary lab.

    uv run python -m scripts.research.phase_f_rehearsal --work-dir DIR

Builds synthetic frozen fits, synthetic 2026-labelled pregame inputs, forecasts, schedule
pins and outcomes, a temporary git repository (copies of the two protocol documents plus
synthetic evidence, revision manifests and command module) and a temporary ledger with
thirteen looks. It drives `forecast -> declare -> commit -> verify` through the real
machinery, evaluates the synthetic outcomes through the real outcome functions, and drives
the declaration refusals. It reads no 2026 value and writes nothing outside the work
directory. The one-time scoring lifecycle is not rehearsed here.
"""

from __future__ import annotations

import argparse
import dataclasses
import io
import json
import shutil
import subprocess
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
from scripts.research import phase_f_outcomes as outcome_loader
from scripts.research import phase_f_teams_frame as teams_frame

REPO = Path(__file__).resolve().parents[2]
#: The real protocol's id: the declaration reads it from the copied yaml mirror.
PROTOCOL_ID = "offseason_2027_v1"
PROTOCOL_BYTES = f"protocol_id: {PROTOCOL_ID}\n".encode()
REHEARSAL_COMMIT = "14" * 20
SYNTHETIC_WEEKS = tuple(range(7, 16))  # the nine identity-frame weeks
GAMES_PER_WEEK = 60
SEED = 20261220
TEAM_POOL = 30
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
                        "team": f"T{(gid * 7 + 11 * i) % TEAM_POOL}",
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


def synthetic_games(rows: pd.DataFrame) -> pd.DataFrame:
    """One identity row per game from the pregame rows; team ids are 1000 + pool index."""
    home = rows.loc[rows.is_home].reset_index(drop=True)
    away = rows.loc[~rows.is_home].reset_index(drop=True)
    return pd.DataFrame(
        {
            "game_id": home.game_id,
            "week": home.week,
            "home_id": home.team.str[1:].astype(int) + 1000,
            "away_id": away.team.str[1:].astype(int) + 1000,
            "home_team": home.team,
            "away_team": away.team,
            "neutral_site": False,
        }
    )


def _parquet(frame: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    return buffer.getvalue()


class SyntheticPins:
    """A pin reader serving synthetic bytes by uri and recording every call."""

    def __init__(self, blobs: dict[str, bytes]):
        self.blobs = blobs
        self.calls: list[str] = []

    def read_bytes(self, uri: str) -> bytes:
        self.calls.append(uri)
        return self.blobs[uri]


def write_identity_inputs(
    root: Path,
    rows: pd.DataFrame,
    *,
    revisions: Path | None = None,
    pin_names: dict[str, str] | None = None,
    input_names: dict[str, str] | None = None,
) -> tuple[Path, SyntheticPins]:
    """Synthetic inputs run (manifest, `inputs_weekNN.parquet`), nine schedule pins and
    their revision manifests, so the real frame builder runs on synthetic bytes.

    `pin_names` / `input_names` respell a synthetic team in the schedule pins / in the
    inputs files only, to exercise the alias table."""
    pin_names, input_names = pin_names or {}, input_names or {}
    inputs_dir, revisions = root / "inputs", revisions or root / "revisions"
    inputs_dir.mkdir()
    revisions.mkdir(parents=True, exist_ok=True)
    games = synthetic_games(rows)
    blobs, files, pins = {}, {}, {}
    for week in sorted(games.week.unique()):
        week_games = games[games.week == week]
        sides = [
            {
                "game_id": g.game_id,
                "week": week,
                "is_home": is_home,
                "team": input_names.get(mine, mine),
                "opponent": input_names.get(other, other),
            }
            for g in week_games.itertuples()
            for is_home, mine, other in (
                (True, g.home_team, g.away_team),
                (False, g.away_team, g.home_team),
            )
        ]
        name = f"inputs_week{week:02d}.parquet"
        raw = _parquet(pd.DataFrame(sides))
        (inputs_dir / name).write_bytes(raw)
        files[name] = machinery.sha256(raw)
        uri = f"lake/silver/dataset=games/synthetic/week{week:02d}.parquet"
        pin = _parquet(
            week_games.assign(
                week=week,
                home_team=week_games.home_team.replace(pin_names),
                away_team=week_games.away_team.replace(pin_names),
            )
        )
        blobs[uri] = pin
        (revisions / f"revision_manifest_w{week}.json").write_text(
            json.dumps(
                {"inputs": {"schedule": {"uri": uri, "sha256": machinery.sha256(pin)}}}
            )
        )
        pins[str(week)] = {"manifest": f"w{week}", "pins_read": [uri]}
    manifest = {"files": files, "pins": pins, "total_games": len(games)}
    (inputs_dir / "manifest.json").write_bytes(controls.canonical_bytes(manifest))
    return inputs_dir, SyntheticPins(blobs)


def synthetic_schedule(rows: pd.DataFrame, swapped=(), edit=None) -> bytes:
    """The final-close schedule's identity columns: the declared orientation except for
    `swapped` game ids, plus one game outside the declared population; `edit` may
    rewrite the identity frame (drop, duplicate or corrupt rows) before it is encoded."""
    games = synthetic_games(rows)
    flip = games.game_id.isin(list(swapped))
    schedule = pd.DataFrame(
        {
            "game_id": games.game_id,
            "season": 2026,
            "home_id": games.home_id.where(~flip, games.away_id),
            "away_id": games.away_id.where(~flip, games.home_id),
            "neutral_site": games.neutral_site,
        }
    )
    extra = pd.DataFrame(
        [
            {
                "game_id": 1,
                "season": 2026,
                "home_id": 1,
                "away_id": 2,
                "neutral_site": True,
            }
        ]
    )
    schedule = pd.concat([schedule, extra], ignore_index=True)
    return _parquet(edit(schedule) if edit else schedule)


# ------------------------------------------------------------------ isolated lab
def temporary_storage(root: Path) -> ResearchStorage:
    return ResearchStorage(
        ReadOnlySource(LocalLabStore(root / "source")), LocalLabStore(root / "output")
    )


def seed_ledger_look(storage: ResearchStorage, look: int) -> None:
    ledger.append(
        storage,
        ledger.LedgerEntry(
            run_id=f"rehearsal-{look:02d}",
            commit=REHEARSAL_COMMIT,
            protocol_hash=machinery.sha256(PROTOCOL_BYTES),
            family=f"rehearsal_family_{look}",
            arm="rehearsal",
            look_count=look,
            protocol_id=PROTOCOL_ID,
        ),
        protocol_reader=lambda _c: PROTOCOL_BYTES,
    )


def seed_ledger(storage: ResearchStorage, looks: int = 13) -> None:
    for look in range(1, looks + 1):
        seed_ledger_look(storage, look)


CONTROLS_PREFIX = "ratings-lab/v1/frozen-fits/phase-f-controls-rehearsal"


def freeze_synthetic_controls(storage: ResearchStorage, repo_root: Path = REPO) -> str:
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
        "module_sha256": {
            m: machinery.sha256((repo_root / m).read_bytes()) for m in controls.MODULES
        },
    }
    for name, data in {
        **files,
        "manifest.json": controls.canonical_bytes(manifest),
    }.items():
        storage.write(key=f"{CONTROLS_PREFIX}/{name}", data=data)
    return CONTROLS_PREFIX


SYNTHETIC_CLAUSE = "synthetic comparator clause"


def write_protocol_scaffold(repo: Path, clause: str = SYNTHETIC_CLAUSE) -> None:
    """Synthetic Markdown protocol and yaml mirror that bind the same clause text."""
    markdown, mirror = (
        repo / machinery.PROTOCOL_MD_PATH,
        repo / machinery.PROTOCOL_YAML_PATH,
    )
    for path in (markdown, mirror):
        path.parent.mkdir(parents=True, exist_ok=True)
    markdown.write_text(f"{machinery.CLAUSE_START}\n{clause}\n{machinery.CLAUSE_END}\n")
    digest = machinery.sha256(
        machinery.comparator_clause_text(markdown.read_text()).encode()
    )
    mirror.write_text(f"phase_f_comparator:\n  clause_sha256: {digest}\n")


# ------------------------------------------------------------------ temporary repository
TIMING_PATH = "evidence/timing.json"
SERVED_PATHS = ("evidence/served_one.json", "evidence/served_two.json")
AUDIT_PATH = "evidence/audit.md"
AUDIT_TEXT = """# Synthetic audit

## Shared components

| Component | Where it appears |
|---|---|
| Operational V5 forecast | Comparator |
| R0 ratings chain | Inside F3-A |
"""
COMMAND_MODULE = "scripts.research.rehearsal_command"
COMMAND_FILES = {
    "scripts/__init__.py": "",
    "scripts/research/__init__.py": "",
    "scripts/research/rehearsal_command.py": (
        "import numpy\n\nfrom scripts.research import rehearsal_helper\n"
    ),
    "scripts/research/rehearsal_helper.py": "VALUE = 1\n",
}


def git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=r", "-c", "user.email=r@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def commit_all(repo: Path) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "rehearsal", "--no-verify", "--allow-empty")


def _write(path: Path, data: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return machinery.sha256(data)


def write_repository(repo: Path) -> None:
    """The committed files a declaration reads, all but the two protocol documents
    synthetic."""
    for rel in (machinery.PROTOCOL_MD_PATH, machinery.PROTOCOL_YAML_PATH):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, repo / rel)
    for rel, text in COMMAND_FILES.items():
        _write(repo / rel, text.encode())
    for rel in {*fits.MODULES, *controls.MODULES}:
        _write(repo / rel, f"synthetic {rel}\n".encode())
    _write(repo / AUDIT_PATH, AUDIT_TEXT.encode())


def synthetic_registration(
    repo: Path, finals: bytes, schedule: bytes, input_sha256: dict
) -> machinery.Registration:
    """Writes the synthetic evidence and final-close manifest and registers them."""
    timing = {
        "weeks": [
            {"week": w, "determination": "verified", "unproven_inputs": []}
            for w in SYNTHETIC_WEEKS
        ]
    }
    timing_sha = _write(repo / TIMING_PATH, controls.canonical_bytes(timing))
    served = tuple(
        (path, _write(repo / path, controls.canonical_bytes({"file": path})))
        for path in SERVED_PATHS
    )
    manifest = {
        "inputs": {
            "finals": {
                "uri": "synthetic://finals",
                "sha256": machinery.sha256(finals),
            },
            "schedule": {
                "uri": "synthetic://schedule",
                "sha256": machinery.sha256(schedule),
            },
        }
    }
    _write(
        repo / teams_frame.REVISION_DIR_PATH / "revision_manifest_final.json",
        controls.canonical_bytes(manifest),
    )
    # one fbs_fcs game a week is forecast but not scored
    return machinery.Registration(
        SYNTHETIC_WEEKS,
        (GAMES_PER_WEEK - 1,) * len(SYNTHETIC_WEEKS),
        spec=synthetic_spec(),
        input_sha256=input_sha256,
        timing_evidence=(TIMING_PATH, timing_sha),
        served_equality_evidence=served,
        lineage_audit_path=AUDIT_PATH,
        final_close_manifest="final",
        command_module=COMMAND_MODULE,
        code_root=REPO,  # the synthetic repository holds no code that runs
    )


def write_forecasts(directory: Path, team, games, inputs_manifest: bytes) -> dict:
    """The forecast tables and manifest; returns their registered hashes."""
    hashes = {
        key: _write(directory / name, _parquet(frame))
        for key, name, frame in (
            ("team_forecasts_sha256", machinery.FORECAST_FILES[0], team),
            ("game_forecasts_sha256", machinery.FORECAST_FILES[1], games),
        )
    }
    manifest = {
        "files": dict(zip(machinery.FORECAST_FILES, hashes.values(), strict=True)),
        "inputs_manifest_sha256": machinery.sha256(inputs_manifest),
    }
    return hashes | {
        "forecast_manifest_sha256": _write(
            directory / "manifest.json", controls.canonical_bytes(manifest)
        ),
        "inputs_manifest_sha256": machinery.sha256(inputs_manifest),
    }


def build_world(work_dir: Path, *, swapped=(), schedule_edit=None) -> dict:
    """Synthetic lab, frozen fits, forecasts, committed repository and declaration.

    `swapped` game ids are published in the reverse orientation (schedule ids and finals
    points both swapped), as a provider's final-close export may do."""
    work_dir = Path(work_dir)
    repo, forecast_dir = work_dir / "repo", work_dir / "forecasts"
    storage = temporary_storage(work_dir)
    seed_ledger(storage)
    write_repository(repo)
    sources = dataclasses.replace(synthetic_fit_sources(), repo_root=repo)
    prefix = fits.freeze(sources, storage)["prefix"]
    frozen = fits.load_frozen(storage, prefix)
    control_fits = controls.load_controls(
        storage, freeze_synthetic_controls(storage, repo)
    )
    spec = synthetic_spec()
    rows = synthetic_team_rows(spec.verified_weeks)
    team, games = machinery.forecast(spec, frozen, rows.drop(columns="truth"))
    inputs_dir, pins = write_identity_inputs(
        work_dir, rows, revisions=repo / teams_frame.REVISION_DIR_PATH
    )
    hashes = write_forecasts(
        forecast_dir, team, games, (inputs_dir / "manifest.json").read_bytes()
    )
    outcomes = synthetic_outcomes(rows)
    flip = outcomes.game_id.isin(list(swapped))
    outcomes.loc[flip, ["home_points", "away_points"]] = outcomes.loc[
        flip, ["away_points", "home_points"]
    ].to_numpy()
    finals = _parquet(
        outcomes[["season", "game_id", "home_points", "away_points"]].astype("int64")
    )
    schedule = synthetic_schedule(rows, swapped, schedule_edit)
    registration = synthetic_registration(
        repo,
        finals,
        schedule,
        hashes
        | {
            "frozen_fits_manifest_sha256": frozen["manifest_sha256"],
            "control_fits_manifest_sha256": control_fits["manifest_sha256"],
        },
    )
    git(repo, "init", "-q")
    commit_all(repo)
    declaration_sources = machinery.DeclarationSources(
        repo, storage, prefix, CONTROLS_PREFIX, forecast_dir, inputs_dir
    )
    declaration = machinery.build_declaration(
        declaration_sources,
        pins,
        authorization=machinery.DECLARE_AUTHORIZATION_TEXT,
        registration=registration,
    )
    return {
        "work": work_dir,
        "sources": declaration_sources,
        "registration": registration,
        "declaration": declaration,
        "pins": pins,
        "spec": spec,
        "team": team,
        "games": games,
        "rows": rows,
        "frozen": frozen,
        "finals": finals,
        "schedule": schedule,
    }


def commit_declaration(world: dict) -> Path:
    path = world["sources"].repo_root / "declaration.json"
    path.write_bytes(machinery.declaration_bytes(world["declaration"]))
    commit_all(world["sources"].repo_root)
    return path


def evaluate_synthetic(world: dict, declaration: dict, games: pd.DataFrame) -> dict:
    """The synthetic finals and schedule through the real outcome and decision
    functions, in the order a scoring run uses them."""
    source = outcome_loader.OutcomeSource.from_dict(declaration["outcome_source"])
    finals, schedule = world["finals"], world["schedule"]
    outcome_loader.verify_bytes(finals, source.finals_sha256, "finals")
    outcome_loader.verify_bytes(schedule, source.schedule_sha256, "schedule")
    outcome_loader.check_finals_schema(finals)
    outcome_loader.check_schedule_schema(schedule)
    outcome_loader.preflight_keys(world["spec"], finals, games.game_id)
    aligned = outcome_loader.align_outcomes(
        outcome_loader.load_outcomes(world["spec"], finals, games.game_id),
        outcome_loader.load_schedule_identity(schedule),
        machinery.declared_teams(declaration),
    )
    return machinery.evaluate(
        world["spec"],
        games,
        aligned.points.assign(season=world["spec"].season),
        declaration,
        aligned.swapped_game_ids,
        registration=world["registration"],
    )


def rehearse(work_dir: Path) -> dict:
    """The synthetic run; returns the label, hashes and refusals."""
    w = build_world(work_dir)
    path = commit_declaration(w)
    refusals = {}

    def refuse(name, call):
        try:
            call()
        except (RuntimeError, PermissionError) as error:
            refusals[name] = type(error).__name__

    declaration, _, games = machinery.verify_declaration(
        path, w["sources"], registration=w["registration"]
    )
    refuse(
        "wrong_authorization",
        lambda: machinery.build_declaration(
            w["sources"], w["pins"], authorization="go", registration=w["registration"]
        ),
    )
    refuse(
        "declaration_drift",
        lambda: machinery.check_declaration(
            {**declaration, "forecast_sha256": "0" * 64},
            w["sources"],
            registration=w["registration"],
        ),
    )
    result = evaluate_synthetic(w, declaration, games)
    return {
        "frozen_manifest_sha256": w["frozen"]["manifest_sha256"],
        "forecast_sha256": declaration["forecast_sha256"],
        "declaration_verified": True,
        "scientific_confirmation": result["scientific_confirmation"],
        "adoption_eligibility": result["adoption_eligibility"],
        "operational_status": result["operational_status"],
        "refusals": refusals,
        "pin_reads": len(w["pins"].calls),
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

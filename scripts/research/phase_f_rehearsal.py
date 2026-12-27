"""Phase F rehearsal on SYNTHETIC data only, in an isolated temporary lab.

    uv run python scripts/ops/run_scoped.py --scope offline -- \\
        uv run python -m scripts.research.phase_f_rehearsal --work-dir DIR

The rehearsal (contract section 6) keeps only the public game ids and weeks of the 445
registered games; teams, forecasts, probabilities, sigmas and scores are invented. It
copies this checkout's code into a temporary git repository, seeds a temporary ledger
with thirteen looks and runs the real command module as subprocesses: declare, commit,
verify, score, verify, readout. Each subprocess gets a synthetic registration and a lake
client that serves synthetic bytes from the work directory, and fails on a socket
connection, a real credential or a loaded module outside the declared closure.

The smaller helpers (`build_world` and its parts) serve the unit tests.
"""

from __future__ import annotations

import argparse
import dataclasses
import io
import json
import os
import pickle
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_layer, ledger
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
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
            "neutral_site": home["neutral_site"] if "neutral_site" in home else False,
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


def _copy(rel: str, repo: Path) -> None:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / rel, repo / rel)


def copy_code(repo: Path) -> None:
    """This checkout's code and configuration, as the command imports them."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "-co", "--exclude-standard", "--"]
        + ["src", "scripts", "contracts", "conf"],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    for rel in filter(None, listed.split("\0")):
        if (REPO / rel).is_file():
            _copy(rel, repo)


def write_repository(repo: Path, *, real_code: bool = False) -> None:
    """The committed files a declaration reads: the two real protocol documents, a
    synthetic audit and either synthetic stand-in code or a copy of the real code."""
    if real_code:
        copy_code(repo)
    else:
        for rel, text in COMMAND_FILES.items():
            _write(repo / rel, text.encode())
        for rel in {*fits.MODULES, *controls.MODULES}:
            _write(repo / rel, f"synthetic {rel}\n".encode())
    for rel in (machinery.PROTOCOL_MD_PATH, machinery.PROTOCOL_YAML_PATH):
        _copy(rel, repo)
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


# ------------------------------------------------------------------ the 445-game rehearsal
NEUTRAL_BY_WEEK = {9: 2, 10: 1, 14: 5, 15: 1}
#: synthetic team -> (schedule pin spelling, inputs spelling)
ALIASED = {"T1": ("UTSA", "UT San Antonio"), "T2": ("Hawai'i", "Hawai_i")}
BUCKET_VARIABLE = "CFB_R2_PREVIEW_BUCKET"
LAKE_VARIABLES = (
    "CFB_R2_LAKE_READ_ACCOUNT_ID",
    "CFB_R2_LAKE_READ_ACCESS_KEY",
    "CFB_R2_LAKE_READ_SECRET_KEY",
    BUCKET_VARIABLE,
)
#: name -> (label, blend eligible, B passes)
SCENARIOS = {
    "confirmed_stack": ("confirmed_stack", False, False),
    "confirmed_blend": ("confirmed_blend", True, False),
    "blend_blocked_by_control": ("confirmed_blend", False, False),
    "stack_descriptive": ("v5_retained_stack_descriptive", False, False),
    "b_passes": ("partial_confirmation", False, True),
    "b_fails": ("partial_confirmation", False, False),
    "unsuccessful": ("unsuccessful", False, False),
}


def public_population() -> pd.DataFrame:
    """Game id and week of the 445 registered games, from the committed outcome-free
    gate evidence. No other field of it is kept."""
    path, digest = machinery.REGISTERED.served_equality_evidence[0]
    raw = machinery._registered_file(REPO, path, digest)
    games = pd.DataFrame(
        [(g["game_id"], g["week"]) for g in json.loads(raw)["games"]],
        columns=["game_id", "week"],
    )
    return games.sort_values(["week", "game_id"], ignore_index=True)


def _pregame_rows(population: pd.DataFrame) -> pd.DataFrame:
    """Two invented team rows a game: no team plays twice in a game."""
    neutral = np.zeros(len(population), dtype=bool)
    for week, count in NEUTRAL_BY_WEEK.items():
        neutral[np.flatnonzero(population.week == week)[:count]] = True
    rows = []
    for i, game in enumerate(population.itertuples()):
        for side, is_home in enumerate((True, False)):
            rows.append(
                {
                    "week": game.week,
                    "game_id": game.game_id,
                    "is_home": is_home,
                    "team": f"T{(2 * i + side) % 130}",
                    "neutral_site": neutral[i],
                }
            )
    return pd.DataFrame(rows)


def planted(scenario: str, population: pd.DataFrame) -> tuple[pd.DataFrame, ...]:
    """(game forecasts, final scores in the declared orientation) whose result is
    `SCENARIOS[scenario]`.

    Each arm's error is a planted constant plus a jitter V5 shares, so its gain over V5
    is exactly 6 minus the constant. The two B scenarios use noisy margins instead."""
    rng = np.random.default_rng(1)
    n = len(population)
    games = population[["week", "game_id"]].assign(
        season=2026, population="fbs_fbs", g=3.0, v5_sigma=17.9, sigma_b=17.0
    )
    games["win_prob_b"] = games["win_prob_v5"] = 0.6
    if scenario.startswith("b_"):
        mu = rng.normal(0, 14, n)
        margin = np.rint(mu + rng.normal(0, 14, n))
        margin[margin == 0] = 1
        total = np.abs(margin) + 2 * rng.integers(10, 25, n)
        home, away = (total + margin) / 2, (total - margin) / 2
        noisy = mu + rng.normal(0, 8, n)
        for arm in ("v5", "stack", "blend", machinery.CONTROL):
            games[f"{arm}_margin"] = mu if arm == "blend" else noisy
            games[f"{arm}_total"] = total + 1.0
        games["sigma_b"] = 14.0 if scenario == "b_passes" else 40.0
        games["win_prob_b"] = pl.gaussian_home_win_probability(
            games.blend_margin.to_numpy(), games.sigma_b.to_numpy()
        )
        games["win_prob_v5"] = pl.gaussian_home_win_probability(
            games.v5_margin.to_numpy(), games.v5_sigma.to_numpy()
        )
    else:
        home, away = rng.integers(14, 42, n), rng.integers(7, 35, n)
        odd = np.arange(n) % 2
        arms = {
            "confirmed_stack": {"stack": (1, 1), "blend": (3, 3)},
            "confirmed_blend": {"blend": (1, 1)},
            "blend_blocked_by_control": {"blend": (1, 1), machinery.CONTROL: (3, 3)},
            # both stack MAEs beat V5, but its two errors fall on different games, so
            # its team-score error is larger than the blend's
            "stack_descriptive": {
                "stack": (10 * odd, 10 * (1 - odd)),
                "blend": (1, 6),
            },
            "unsuccessful": {},
        }[scenario]
        sign, jitter = rng.choice([-1.0, 1.0], n), rng.uniform(0, 1, n)
        for arm in ("v5", "stack", "blend", machinery.CONTROL):
            errors = arms.get(arm, (6, 6))
            for target, actual, error in zip(
                ("margin", "total"), (home - away, home + away), errors, strict=True
            ):
                games[f"{arm}_{target}"] = actual + sign * (error + jitter)
    outcomes = pd.DataFrame(
        {
            "season": 2026,
            "game_id": population.game_id,
            "home_points": home,
            "away_points": away,
        }
    )
    return games, outcomes


def _team_forecasts(games: pd.DataFrame) -> pd.DataFrame:
    sides = []
    for is_home, sign in ((True, 1), (False, -1)):
        side = games[["season", "week", "game_id", "population"]].assign(
            is_home=is_home
        )
        for arm in ("v5", "blend", "stack", machinery.CONTROL):
            side[arm] = (games[f"{arm}_total"] + sign * games[f"{arm}_margin"]) / 2
        sides.append(side)
    return pd.concat(sides, ignore_index=True)


def build_public_world(
    work_dir: Path, scenario: str = "confirmed_blend", *, real_code: bool = False
) -> dict:
    """The lab, forecasts, inputs, lake objects and committed repository of one
    scenario over the public population; nothing is declared yet.

    Finals and the final-close schedule carry the excluded game and an unrelated one;
    every seventh game is published in the reverse orientation."""
    work_dir = Path(work_dir)
    repo, lab, forecast_dir = (
        work_dir / "repo",
        work_dir / "lab",
        work_dir / "forecasts",
    )
    storage = temporary_storage(lab)
    seed_ledger(storage)
    write_repository(repo, real_code=real_code)
    fit_sources = dataclasses.replace(synthetic_fit_sources(), repo_root=repo)
    frozen = fits.freeze(fit_sources, storage)
    control_prefix = freeze_synthetic_controls(storage, repo)
    control_fits = controls.load_controls(storage, control_prefix)

    population = public_population()
    rows = _pregame_rows(population)
    games, outcomes = planted(scenario, population)
    inputs_dir, pins = write_identity_inputs(
        work_dir,
        rows,
        revisions=repo / teams_frame.REVISION_DIR_PATH,
        pin_names={team: names[0] for team, names in ALIASED.items()},
        input_names={team: names[1] for team, names in ALIASED.items()},
    )
    hashes = write_forecasts(
        forecast_dir,
        _team_forecasts(games),
        games,
        (inputs_dir / "manifest.json").read_bytes(),
    )

    swapped = sorted(int(g) for g in population.game_id[::7])
    flip = outcomes.game_id.isin(swapped)
    outcomes.loc[flip, ["home_points", "away_points"]] = outcomes.loc[
        flip, ["away_points", "home_points"]
    ].to_numpy()
    excluded = machinery.EXCLUDED_GAME_IDS_2026[0]
    others = pd.DataFrame(
        {
            "season": 2026,
            "game_id": [excluded, 1],
            "home_points": [21.0, np.nan],
            "away_points": [14.0, np.nan],
        }
    )
    finals = _parquet(pd.concat([outcomes, others], ignore_index=True))
    schedule = synthetic_schedule(
        rows,
        swapped,
        lambda s: pd.concat([s, s.tail(1).assign(game_id=excluded)], ignore_index=True),
    )

    base = synthetic_registration(
        repo,
        finals,
        schedule,
        hashes
        | {
            "frozen_fits_manifest_sha256": frozen["manifest_sha256"],
            "control_fits_manifest_sha256": control_fits["manifest_sha256"],
        },
    )
    # synthetic gate evidence: the first four Week 7 games do not pass, leaving 111
    gate = controls.canonical_bytes(
        {
            "games": [
                {"game_id": int(g.game_id), "week": int(g.week), "pass": i >= 4}
                for i, g in enumerate(population.itertuples())
            ]
        }
    )
    served = (
        (SERVED_PATHS[0], _write(repo / SERVED_PATHS[0], gate)),
        base.served_equality_evidence[1],
    )
    real = machinery.REGISTERED
    registration = dataclasses.replace(
        base,
        games_per_week=real.games_per_week,
        excluded_game_ids=real.excluded_game_ids,
        spec=real.spec,
        served_equality_evidence=served,
        command_module=real.command_module if real_code else COMMAND_MODULE,
        code_root=None if real_code else REPO,
    )
    git(repo, "init", "-q")
    commit_all(repo)
    return {
        "work": work_dir,
        "repo": repo,
        "lab": lab,
        "forecast_dir": forecast_dir,
        "inputs_dir": inputs_dir,
        "declaration_path": repo / "declaration.json",
        "registration": registration,
        "sources": machinery.DeclarationSources(
            repo, storage, frozen["prefix"], control_prefix, forecast_dir, inputs_dir
        ),
        "pins": pins,
        "lake": pins.blobs
        | {"synthetic://finals": finals, "synthetic://schedule": schedule},
        "swapped": swapped,
    }


# ------------------------------------------------------------------ the real command
#: Runs `phase_f_cli.main` with a synthetic registration and lake; lives outside the
#: repository, so it is not part of the closure it checks.
_DRIVER = """
import json, os, pickle, re, socket, sys
from pathlib import Path

work = Path(sys.argv[1])

def credentials():
    shaped = re.compile("KEY|SECRET|TOKEN|PASSWORD|DATABASE_URL|ACCOUNT_ID|BUCKET")
    held = {n: v for n, v in os.environ.items() if shaped.search(n)}
    assert set(held.values()) <= {"synthetic"}, sorted(held)
    return set(held)

def refuse_network(*args, **kwargs):
    raise AssertionError("a socket connection in the rehearsal")

before = credentials()
socket.socket.connect = socket.socket.connect_ex = refuse_network
socket.create_connection = refuse_network

from scripts.research import phase_f_binding as binding
from scripts.research import phase_f_cli as cli
from scripts.research import phase_f_execution as execution
from scripts.research import phase_f_machinery as machinery
from scripts.research import phase_f_readouts as readouts

registration = pickle.loads((work / "registration.pickle").read_bytes())
objects = pickle.loads((work / "lake.pickle").read_bytes())

class Lake:
    def __init__(self, **kwargs):
        pass
    def read(self, uri):
        with (work / "lake.log").open("a") as log:
            log.write(uri + "\\n")
        return objects[uri]

execution.R2LabStore = Lake
execution.lab_sources.__defaults__ = (registration,)
for function in (execution.declare, execution.score, machinery.verify_declaration,
                 readouts.run):
    function.__kwdefaults__["registration"] = registration

argv = sys.argv[2:]
code = cli.main(argv)
assert credentials() == before
if code == 0 and "--declaration" in argv:
    declared = json.loads(Path(argv[argv.index("--declaration") + 1]).read_bytes())
    binding.require_loaded_in_closure(declared["code"]["files"], cli.REPO)
    with (work / "closure.log").open("a") as log:
        log.write(argv[0] + "\\n")
sys.exit(code)
"""


def run_command(world: dict, command: str) -> subprocess.CompletedProcess:
    """One real Phase F command as its own process, in the scope it needs."""
    work, repo = Path(world["work"]), Path(world["work"]) / "repo"
    (work / "registration.pickle").write_bytes(pickle.dumps(world["registration"]))
    (work / "lake.pickle").write_bytes(pickle.dumps(world["lake"]))
    (work / "driver.py").write_text(_DRIVER)
    lab, declaration = str(work / "lab"), str(repo / "declaration.json")
    frozen = ["--lab-root", lab, "--forecast-dir", str(work / "forecasts")]
    frozen += ["--inputs-dir", str(work / "inputs")]
    remote = ["--bucket-var", BUCKET_VARIABLE, "--authorization"]
    argv = {
        "declare": [*frozen, "--output", declaration, *remote]
        + [machinery.DECLARE_AUTHORIZATION_TEXT],
        "score": [*frozen, "--declaration", declaration, *remote]
        + [machinery.AUTHORIZATION_TEXT],
        "verify": [*frozen, "--declaration", declaration],
        "readout": ["--lab-root", lab, "--declaration", declaration],
    }[command]
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR") if k in os.environ}
    env |= {
        "PYTHONPATH": os.pathsep.join((str(repo / "src"), str(repo))),
        "PYTHON_DOTENV_DISABLED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "CKS_CREDENTIAL_SCOPE": "offline",
    }
    if command in ("declare", "score"):
        env["CKS_CREDENTIAL_SCOPE"] = "lake-read"
        env |= dict.fromkeys(LAKE_VARIABLES, "synthetic")
    return subprocess.run(
        [sys.executable, str(work / "driver.py"), str(work), command, *argv],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
    )


def rehearse(work_dir: Path) -> dict:
    """The one-time lifecycle through the real command; returns the label and each
    command's stage lines. Refuses at the first command that fails."""
    w = build_public_world(work_dir, real_code=True)
    stages = []
    for command in ("declare", "verify", "score", "verify", "readout"):
        done = run_command(w, command)
        if done.returncode:
            raise machinery.PhaseFError(f"{command} failed: {done.stderr.strip()}")
        stages.append(done.stdout.split("\n")[:-1])
        if command == "declare":
            commit_all(w["repo"])
    decisions = next(
        (w["lab"] / "output" / machinery.PHASE_F_ROOT).glob("*/decisions.json")
    )
    return {
        "label": json.loads(decisions.read_bytes())["scientific_confirmation"]["label"],
        "stages": stages,
        "synthetic_only": True,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--work-dir", help="an empty directory to keep; default temporary"
    )
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as tmp:
        result = rehearse(Path(args.work_dir or tmp).resolve())
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

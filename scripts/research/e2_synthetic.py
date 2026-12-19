"""E2 synthetic sensitivity study: orchestrator and CLI (contract section 11).

    uv run python -m scripts.research.e2_synthetic calibrate   --work-dir DIR
    uv run python -m scripts.research.e2_synthetic benchmark   --work-dir DIR
    uv run python -m scripts.research.e2_synthetic declare     --work-dir DIR
    uv run python -m scripts.research.e2_synthetic run         --work-dir DIR
    uv run python -m scripts.research.e2_synthetic reproduce   --work-dir DIR
    uv run python -m scripts.research.e2_synthetic summarize   --work-dir DIR

`calibrate` reads the published pregame structure (measurements stage, frozen blend
forecasts, derangements derived in-process by `e2_placebo.derange_all`), writes the
shared structure and the noise / signal calibration into the work directory. Every
later command works from those files plus synthetic stages only: synthetic outcomes
REPLACE every 2018-2025 target and the study never opens a real outcome file (the
receipt records the storage access log). Workers are fresh subprocesses
(`e2_synthetic_worker`), at most four at a time, one thread each.

Budget (contract section 11): 48 CPU-hours over benchmark, study, oracle and the
reproducibility rerun; 3 GiB per worker. Reaching either is a stop (workers killed,
status written); the declared set is never trimmed mid-run. Batches write their
result file last, so a restart with the identical declaration skips finished batches.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import resource
import subprocess
import sys
import time
from collections import Counter, deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import e2_placebo as e2p
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import e2_feasibility as e2
from scripts.research import e2_synthetic_worker as core
from scripts.research.e2_synthetic_worker import (
    EXIT_MEMORY,
    RSS_LIMIT_BYTES,
    THREAD_VARIABLES,
    Scenario,
    StudyStructure,
    canonical_bytes,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNTHETIC_MODULES = (
    "scripts/research/e2_synthetic.py",
    "scripts/research/e2_synthetic_worker.py",
)
BUDGET_CPU_SECONDS = 48 * 3600.0
MAX_WORKERS = 4
SAFETY_FACTOR = 1.25
REPRODUCIBILITY_DATASETS = 20
BENCHMARK_DATASETS = 10
BENCHMARK_SCENARIO = Scenario(0.0, 0.0, "D3", "gaussian")
BENCHMARK_SEED_KEY = "benchmark|" + BENCHMARK_SCENARIO.id
BATCH_SIZE = 50
DELTA = 0.03
Z95 = 1.959963984540054
STOP_MANDATORY = "stop: mandatory set does not fit"
REPRODUCE_SCENARIOS = (
    Scenario(0.0, 0.0, "D1", "gaussian"),
    Scenario(0.0, 0.0, "D3", "laplace"),
    Scenario(0.8, 0.0, "D3", "gaussian"),
    Scenario(0.0, 0.8, "D2", "gaussian"),
)
REPRODUCE_REPLICATES = (1, 2, 3, 4, 5)
KIND = "synthetic"

MEASUREMENTS_PIN = e2.StagePin(
    f"{e2.RUNS}/e2-feasibility-measurements-0e8e97b8489c/measurements.json",
    "18e02ca3753f502947e20f9b6d111f570a0da542ba8f6c8380b8696c8e06c7f9",
    frozenset({"input_frame.parquet", "rows.parquet", "profiles.parquet"}),
)
DERANGEMENT_CHILD = "donor_maps.parquet"
STUDY_CHILDREN = frozenset(
    {"replicates.json", "oracle.json", "runtime.json", "declaration.json"}
)


# ------------------------------------------------------------------ small helpers
def plain(value):
    """JSON-safe copy: numpy scalars and arrays converted, non-finite floats None."""
    if isinstance(value, Mapping):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, np.ndarray):
        return plain(value.tolist())
    if isinstance(value, np.generic):
        return plain(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def create_once(path: Path, data: bytes) -> None:
    """Immutable file: identical rewrite is a no-op, a different one is refused."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as stream:
            stream.write(data)
    except FileExistsError:
        if path.read_bytes() != data:
            raise ValueError(f"{path.name} already exists and differs (immutable)")


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(canonical_bytes(plain(value)))
    tmp.replace(path)


def read_json(path: Path):
    return json.loads(path.read_text())


def wilson(k: int, n: int, z: float = Z95) -> list[float]:
    if n == 0:
        return [float("nan")] * 2
    p = k / n
    denom = 1 + z**2 / n
    centre = (p + z**2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
    return [0.0 if k == 0 else centre - half, 1.0 if k == n else centre + half]


def count_rate(k: int, n: int) -> dict:
    return {"k": k, "n": n, "p": k / n if n else float("nan"), "wilson95": wilson(k, n)}


def rate(flags) -> dict:
    flags = np.asarray(flags, bool)
    return count_rate(int(flags.sum()), int(flags.size))


def mean_se(values) -> dict:
    """Mean with Monte Carlo SE = SD / sqrt(n) and a 95% normal interval."""
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    n = int(v.size)
    if n == 0:
        return {"n": 0, "mean": float("nan"), "se": float("nan"), "ci95": [None, None]}
    mean = float(v.mean())
    se = float(v.std(ddof=1) / math.sqrt(n)) if n > 1 else float("nan")
    return {"n": n, "mean": mean, "se": se, "ci95": [mean - Z95 * se, mean + Z95 * se]}


# ------------------------------------------------------------------ structure
def _stage_frame(reader: e2.SelectiveStageReader, name: str) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(reader.child(MEASUREMENTS_PIN, name)))


def build_structure(
    env: e2.Environment, derangement_pin: e2.StagePin | None = None
) -> tuple[StudyStructure, dict]:
    """The shared structure from the published pregame stages (no outcome is read)."""
    reader = env.reader()
    inputs = _stage_frame(reader, "input_frame.parquet")
    rows = _stage_frame(reader, "rows.parquet")
    profiles = _stage_frame(reader, "profiles.parquet")
    forecasts = env.forecast_loader(reader)
    keys = ["season", "game_id", "team"]
    frame = rows.merge(inputs, on=keys, how="inner", validate="one_to_one")
    if len(frame) != len(rows):
        raise ValueError("input frame does not cover every modeled row")
    frame = frame.merge(
        forecasts[["season", "game_id", "blend_home", "blend_away"]],
        on=["season", "game_id"],
        how="left",
        validate="many_to_one",
    )
    frame["blend"] = np.where(frame.is_home, frame.blend_home, frame.blend_away)
    frame = frame.sort_values(
        ["season", "week", "game_id", "is_home"], ignore_index=True
    )
    maps = e2p.derange_all(frame[list(e2p.STRUCTURE_COLUMNS)])
    for side in maps.values():
        e2p.validate_derangements(side)
    deranged = {
        side: np.stack(
            [
                e2p.apply_derangement(frame, dm, profiles)[list(e2p.INPUTS)].to_numpy()
                for dm in variants
            ]
        )
        for side, variants in maps.items()
    }
    team_season = pd.factorize(
        np.concatenate(
            [
                frame.season.astype(str) + "|" + frame.team,
                frame.season.astype(str) + "|" + frame.opponent,
            ]
        )
    )[0]
    n = len(frame)
    structure = StudyStructure(
        season=frame.season,
        week=frame.week,
        game_id=frame.game_id,
        is_home=frame.is_home,
        inputs=frame[list(e2p.INPUTS)].to_numpy(),
        blend=frame.blend,
        plc_int=deranged["int_plc"],
        plc_add=deranged["add_plc"],
        geo_week=frame.season * 100 + frame.week,
        geo_game=frame.game_id,
        geo_offense=team_season[:n],
        geo_defense=team_season[n:],
    )
    report = {
        "rows": n,
        "headline_rows": int(structure.headline.sum()),
        "training_rows": int(structure.train.sum()),
        "input_stage": {"key": MEASUREMENTS_PIN.key, "sha256": MEASUREMENTS_PIN.sha256},
        "derangement_stage_check": check_derangement_stage(
            reader, derangement_pin, maps
        ),
    }
    return structure, report


def check_derangement_stage(
    reader: e2.SelectiveStageReader,
    pin: e2.StagePin | None,
    maps: Mapping[str, Sequence[e2p.DonorMap]],
) -> dict:
    """Compare the in-process derangements with the published stage (flag, never fail)."""
    if pin is None:
        return {"status": "not_checked"}
    try:
        frame = pd.read_parquet(io.BytesIO(reader.child(pin, DERANGEMENT_CHILD)))
    except (e2.StageAccessError, KeyError, OSError):
        return {"status": "absent"}
    wanted = {"m", "side", "season", "game_id", "team", "donor_defense"}
    if not wanted <= set(frame.columns):
        return {"status": "present_format_unknown", "columns": sorted(frame.columns)}
    mismatches = []
    for side_name, variants in maps.items():
        for dm in variants:
            published = frame[(frame.m == dm.m) & (frame.side == dm.side)]
            mine = dm.table[["season", "game_id", "team", "donor_defense"]]
            merged = mine.merge(
                published[["season", "game_id", "team", "donor_defense"]],
                on=["season", "game_id", "team"],
                how="outer",
                suffixes=("", "_stage"),
            )
            if (
                not merged.donor_defense.fillna("")
                .eq(merged.donor_defense_stage.fillna(""))
                .all()
            ):
                mismatches.append(f"{side_name}:{dm.m}")
    return {"status": "mismatch" if mismatches else "match", "mismatches": mismatches}


def build_calibration(structure: StudyStructure, draws: int) -> dict:
    """Noise multipliers (one per family x dependence) and the signal coefficients."""
    settings = {
        f"{error}-{dep}": core.calibrate_setting(error, dep, draws=draws)
        for error in core.ERRORS
        for dep in core.DEPENDENCES
    }
    coefficients = core.signal_coefficients(
        structure.add_basis, structure.int_basis, structure.headline
    )
    rms = {}
    for label, basis, group in (
        ("additive", structure.add_basis, coefficients["additive"]),
        ("interaction", structure.int_basis, coefficients["interaction"]),
    ):
        rms[label] = {
            t: float(c * np.sqrt(np.mean(basis[structure.headline] ** 2)))
            for t, c in group.items()
        }
    return {
        "draws": draws,
        "settings": settings,
        "signals": coefficients,
        "achieved_headline_rms": rms,
        "structure_sha256": structure.sha256,
    }


# ------------------------------------------------------------------ declaration rule
def projection(benchmark_cpu: float, datasets: int, p95: float) -> float:
    """benchmark cost + (declared datasets + 20 reproducibility) x p95 x 1.25."""
    return benchmark_cpu + (datasets + REPRODUCIBILITY_DATASETS) * p95 * SAFETY_FACTOR


def plan_declaration(
    benchmark_cpu: float, p95: float, budget: float = BUDGET_CPU_SECONDS
) -> dict:
    """Mandatory set must fit; optional scenarios join in the fixed order while it fits."""
    mandatory = core.mandatory_scenarios()
    datasets = sum(s.datasets for s in mandatory)
    if projection(benchmark_cpu, datasets, p95) > budget:
        return {
            "status": STOP_MANDATORY,
            "mandatory_projection_cpu_seconds": projection(
                benchmark_cpu, datasets, p95
            ),
        }
    executed = list(mandatory)
    for scenario in core.optional_scenarios():
        if projection(benchmark_cpu, datasets + scenario.datasets, p95) > budget:
            break
        executed.append(scenario)
        datasets += scenario.datasets
    omitted = core.optional_scenarios()[len(executed) - len(mandatory) :]
    return {
        "status": "declared",
        "executed": executed,
        "omitted_optional": omitted,
        "datasets": datasets,
        "projection_cpu_seconds": projection(benchmark_cpu, datasets, p95),
    }


# ------------------------------------------------------------------ budget and pool
class BudgetExceededError(RuntimeError):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(f"stop: {reason} {detail}".strip())
        self.reason = reason


class WorkerFailedError(RuntimeError):
    pass


@dataclass(frozen=True)
class BudgetGuard:
    cpu_ceiling_seconds: float = BUDGET_CPU_SECONDS
    rss_ceiling_bytes: int = RSS_LIMIT_BYTES

    def check(self, cpu_seconds: float, rss_bytes: Iterable[int]) -> str | None:
        if cpu_seconds >= self.cpu_ceiling_seconds:
            return "cpu"
        if any(r > self.rss_ceiling_bytes for r in rss_bytes):
            return "memory"
        return None


def _ps(pid: int, field: str) -> str:
    out = subprocess.run(  # noqa: S603
        ["ps", "-o", f"{field}=", "-p", str(pid)],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    return out.stdout.strip()


def _cputime_seconds(text: str) -> float:
    total = 0.0
    for part in text.split(":"):
        total = total * 60 + float(part)
    return total


def children_cpu_seconds() -> float:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


class SystemMeter:
    """Aggregate worker CPU (children rusage delta + live workers) and live RSS."""

    def __init__(self) -> None:
        self.base = children_cpu_seconds()

    def cpu_seconds(self, running_pids: Iterable[int]) -> float:
        live = sum(
            _cputime_seconds(t) for p in running_pids if (t := _ps(p, "cputime"))
        )
        return children_cpu_seconds() - self.base + live

    def rss_bytes(self, pid: int) -> int:
        text = _ps(pid, "rss")
        return int(text) * 1024 if text else 0


def worker_environment() -> dict[str, str]:
    return {**os.environ, **{v: "1" for v in THREAD_VARIABLES}}


def spawn_worker(job: Mapping) -> subprocess.Popen:
    job_file = Path(job["output"]).with_suffix(".job.json")
    write_json(job_file, job)
    return subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "scripts.research.e2_synthetic_worker", str(job_file)],
        cwd=REPO_ROOT,
        env=worker_environment(),
    )


def run_jobs(
    jobs: Iterable[Mapping],
    *,
    spawn: Callable[[Mapping], object],
    meter,
    guard: BudgetGuard,
    prior_cpu_seconds: float = 0.0,
    max_workers: int = MAX_WORKERS,
    poll_seconds: float = 0.2,
    sleep: Callable[[float], None] = time.sleep,
    on_done: Callable[[Mapping], None] | None = None,
) -> dict:
    """Run jobs on a bounded pool; stop (killing every worker) on a budget breach."""
    pending = deque(jobs)
    running: list[tuple[object, Mapping]] = []
    peak_rss: dict[str, int] = {}

    def kill_all() -> None:
        for handle, _ in running:
            handle.kill()

    while pending or running:
        while pending and len(running) < max_workers:
            job = pending.popleft()
            running.append((spawn(job), job))
        sleep(poll_seconds)
        alive, rss = [], []
        for handle, job in running:
            code = handle.poll()
            if code is None:
                size = meter.rss_bytes(handle.pid)
                peak_rss[job["output"]] = max(peak_rss.get(job["output"], 0), size)
                rss.append(size)
                alive.append((handle, job))
            elif code == EXIT_MEMORY:
                kill_all()
                raise BudgetExceededError("memory", f"worker exited {code}")
            elif code != 0:
                kill_all()
                raise WorkerFailedError(f"worker exited {code}: {job['output']}")
            elif on_done is not None:
                on_done(job)
        running = alive
        used = prior_cpu_seconds + meter.cpu_seconds(
            [h.pid for h, _ in running if hasattr(h, "pid")]
        )
        if reason := guard.check(used, rss):
            kill_all()
            raise BudgetExceededError(reason, f"cpu_seconds={used:.0f}")
    return {"peak_rss_bytes": peak_rss}


# ------------------------------------------------------------------ work directory
class Work:
    """Paths and the CPU ledger of one work directory."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.structure = self.root / "structure.npz"
        self.structure_report = self.root / "structure.json"
        self.calibration = self.root / "calibration.json"
        self.benchmark = self.root / "benchmark.json"
        self.declaration = self.root / "declaration.json"
        self.status = self.root / "status.json"
        self.progress = self.root / "progress.json"
        self.budget = self.root / "budget.json"

    def stage_ref(self, name: str) -> Path:
        return self.root / f"{name}_stage.json"

    def meta_paths(self) -> list[Path]:
        return sorted(self.root.rglob("*.meta.json"))

    def metas(self) -> list[dict]:
        return [read_json(p) for p in self.meta_paths()]

    def lost_cpu(self) -> float:
        return sum(
            e["lost_cpu_seconds"]
            for e in (read_json(self.budget) if self.budget.exists() else [])
        )

    def cpu_used(self) -> float:
        return sum(m["process_cpu_seconds"] for m in self.metas()) + self.lost_cpu()

    def record_invocation(self, phase: str, entry: dict) -> None:
        log = read_json(self.budget) if self.budget.exists() else []
        write_json(self.budget, [*log, {"phase": phase, **entry}])


def batch_jobs(
    work: Work,
    directory: Path,
    scenario: Scenario,
    replicates: Sequence[int],
    *,
    seed_key: str | None = None,
    batch_size: int = BATCH_SIZE,
    oracle_draws: int = core.ORACLE_DRAWS,
    resamples: int = core.RESAMPLES,
    batches: int | None = None,
) -> list[dict]:
    """One job per replicate chunk; chunks are fixed by the replicate list alone."""
    reps = list(replicates)
    if batches:
        chunks = [list(c) for c in np.array_split(reps, batches) if len(c)]
    else:
        chunks = [reps[i : i + batch_size] for i in range(0, len(reps), batch_size)]
    return [
        {
            "structure": str(work.structure),
            "calibration": str(work.calibration),
            "scenario": scenario.id,
            "seed_key": seed_key,
            "replicates": [int(r) for r in chunk],
            "oracle_draws": oracle_draws,
            "resamples": resamples,
            "rss_limit_bytes": RSS_LIMIT_BYTES,
            "output": str(directory / scenario.id / f"{chunk[0]}-{chunk[-1]}.json"),
        }
        for chunk in chunks
    ]


def execute(
    work: Work,
    phase: str,
    jobs: Sequence[Mapping],
    *,
    workers: int = MAX_WORKERS,
    spawn=spawn_worker,
    meter=None,
    on_done=None,
    guard: BudgetGuard | None = None,
) -> dict:
    """Run the unfinished jobs, record this invocation in the CPU ledger, report."""
    todo = [j for j in jobs if not Path(j["output"]).exists()]
    meter = meter or SystemMeter()
    guard = guard or BudgetGuard()
    prior, started = work.cpu_used(), time.monotonic()
    metas_before = set(work.meta_paths())
    outcome: dict = {}
    try:
        outcome = run_jobs(
            todo,
            spawn=spawn,
            meter=meter,
            guard=guard,
            prior_cpu_seconds=prior,
            max_workers=workers,
            on_done=on_done,
        )
    finally:
        rusage = meter.cpu_seconds([]) if hasattr(meter, "base") else 0.0
        completed = sum(
            read_json(p)["process_cpu_seconds"]
            for p in work.meta_paths()
            if p not in metas_before
        )
        work.record_invocation(
            phase,
            {
                "children_cpu_seconds": rusage,
                "lost_cpu_seconds": max(0.0, rusage - completed),
                "wall_seconds": time.monotonic() - started,
                "jobs_run": len(todo),
            },
        )
    return {"jobs_run": len(todo), **outcome}


def load_results(jobs: Sequence[Mapping]) -> tuple[list[dict], list[dict], list[dict]]:
    """Records, oracle records and meta of finished jobs, in job order."""
    records, oracles, metas = [], [], []
    for job in jobs:
        out = Path(job["output"])
        result = read_json(out)
        records += result["replicates"]
        oracles += result["oracle"]
        metas.append(read_json(out.with_suffix(".meta.json")))
    return records, oracles, metas


def runtime_report(metas: Sequence[Mapping], ledger: Sequence[Mapping]) -> dict:
    cpu = [m["process_cpu_seconds"] for m in metas]
    return {
        "synthetic": True,
        "worker_cpu_seconds": float(sum(cpu)),
        "worker_cpu_hours": float(sum(cpu)) / 3600,
        "children_cpu_seconds": float(sum(e["children_cpu_seconds"] for e in ledger)),
        "wall_seconds": float(sum(e["wall_seconds"] for e in ledger)),
        "peak_rss_bytes_per_worker": [m["peak_rss_bytes"] for m in metas],
        "peak_rss_bytes_max": max((m["peak_rss_bytes"] for m in metas), default=0),
        "batches": len(metas),
        "threads_verified": all(m["threads"]["verified"] for m in metas),
        "thread_environment": metas[0]["threads"]["environment"] if metas else None,
        "thread_pools": metas[0]["threads"]["pools"] if metas else None,
        "invocations": list(ledger),
    }


# ------------------------------------------------------------------ publishing
def _git_head() -> str:
    return subprocess.run(  # noqa: S603
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        cwd=REPO_ROOT,
    ).stdout.strip()


def dry_env(env: e2.Environment) -> e2.Environment:
    return replace(env, commit=_git_head)


def stage_name(name: str, commit: str) -> str:
    return f"{e2.SYNTHETIC_PREFIX}{name}-{commit[:12]}"


def publish_synthetic(
    env: e2.Environment,
    name: str,
    commit: str,
    receipts: Mapping[str, object],
    metadata: Mapping[str, object],
):
    """Publish `e2-feasibility-synthetic-<name>-<commit12>` after the allowlist B checks."""
    identity = stage_name(name, commit)
    receipts = {k: plain(v) for k, v in receipts.items()}
    e2.validate_export(KIND, receipts, identity)
    children = [
        env.storage.write(
            key=f"{e2.RUNS}/{identity}/{child}", data=canonical_bytes(value)
        )
        for child, value in sorted(receipts.items())
    ]
    return env.storage.publish_stage(
        stage=e2.STAGE_ARGUMENT[KIND],
        identity=identity,
        children=children,
        metadata={**metadata, "synthetic": True},
    )


def stage_metadata(
    env: e2.Environment, pre: Mapping, work: Work, extra: Mapping | None = None
) -> dict:
    """Provenance: commit, contract pins, module hashes, seeds, input hashes, threads."""
    inputs = {}
    if work.structure_report.exists():
        report = read_json(work.structure_report)
        inputs["structure_content_sha256"] = report["content_sha256"]
    if work.calibration.exists():
        inputs["calibration_file_sha256"] = file_sha256(work.calibration)
    base = e2.stage_metadata(env, pre, inputs=inputs, upstream={})
    base["module_sha256"] = {
        **base["module_sha256"],
        **e2.module_hashes(SYNTHETIC_MODULES),
        **e2.module_hashes(["src/cks_picks_cfb/ratings_lab/e2_measurements.py"]),
    }
    base["seeds"] = {
        "base": core.SEED_BASE,
        "bootstrap": core.SEED_BASE,
        "resamples": core.RESAMPLES,
        "oracle_draws": core.ORACLE_DRAWS,
        "calibration_draws": core.CALIBRATION_DRAWS,
    }
    return {**base, **(extra or {})}


def no_real_outcome_receipt(env: e2.Environment, work: Work) -> dict:
    """Allowlist B receipt: no real outcome file was opened (instrumented access log)."""
    log = getattr(env.storage.output, "log", [])
    touched = sorted({key.rsplit("/", 1)[-1] for _, key in log})
    opened = sorted(e2.PROHIBITED_CHILDREN & set(touched))
    if opened:
        raise e2.StageAccessError(f"prohibited files were opened: {opened}")
    built = (
        read_json(work.structure_report).get("access")
        if work.structure_report.exists()
        else None
    )
    return {
        "synthetic": True,
        "real_outcome_file_opened": False,
        "synthetic_outcomes_replace_every_target_2018_2025": True,
        "this_process_storage_files_touched": touched,
        "structure_build_access": built,
        "workers_have_no_storage_access": True,
    }


def environment_report() -> dict:
    return {
        "python": sys.version,
        "numpy": np.__version__,
        "platform": sys.platform,
        "thread_variables": {v: os.environ.get(v) for v in THREAD_VARIABLES},
        "cpu_count": os.cpu_count(),
    }


def _git_stage_ref(work: Work, name: str, stage) -> dict:
    ref = {"key": stage.key, "sha256": stage.sha256}
    write_json(work.stage_ref(name), ref)
    return ref


# ------------------------------------------------------------------ commands
def run_calibrate(
    env: e2.Environment,
    work: Work,
    *,
    draws: int = core.CALIBRATION_DRAWS,
    derangement_key: str | None = None,
    derangement_sha256: str | None = None,
    **_unused,
) -> dict:
    """Build the shared structure and the calibration; both are files, not stages."""
    pin = (
        e2.StagePin(derangement_key, derangement_sha256, frozenset({DERANGEMENT_CHILD}))
        if derangement_key
        else None
    )
    started = time.process_time()
    structure, report = build_structure(env, pin)
    work.root.mkdir(parents=True, exist_ok=True)
    structure.save(work.structure)
    log = getattr(env.storage.output, "log", [])
    report |= {
        "content_sha256": structure.sha256,
        "file_sha256": file_sha256(work.structure),
        "access": sorted({key.rsplit("/", 1)[-1] for _, key in log}),
    }
    write_json(work.structure_report, report)
    calibration = build_calibration(structure, draws)
    write_json(work.calibration, calibration)
    work.record_invocation(
        "calibrate",
        {
            "children_cpu_seconds": 0.0,
            "lost_cpu_seconds": time.process_time() - started,
            "wall_seconds": 0.0,
            "jobs_run": 0,
        },
    )
    return {"structure": report, "calibration": calibration}


def run_benchmark(
    env: e2.Environment,
    work: Work,
    *,
    datasets: int = BENCHMARK_DATASETS,
    workers: int = MAX_WORKERS,
    dry: bool = False,
    **_unused,
) -> dict:
    """10 null Gaussian D3 datasets, end to end including the oracle, on 4 workers."""
    directory = work.root / "benchmark"
    jobs = batch_jobs(
        work,
        directory,
        BENCHMARK_SCENARIO,
        range(1, datasets + 1),
        seed_key=BENCHMARK_SEED_KEY,
        batches=min(workers, datasets),
    )
    execute(work, "benchmark", jobs, workers=workers)
    records, oracles, metas = load_results(jobs)
    per_dataset = [c for m in metas for c in m["cpu_seconds_per_dataset"]]
    summary = {
        "synthetic": True,
        "scenario": BENCHMARK_SCENARIO.id,
        "seed_key": BENCHMARK_SEED_KEY,
        "datasets": len(per_dataset),
        "cpu_seconds_per_dataset": per_dataset,
        "median_cpu_seconds": float(np.median(per_dataset)),
        "p95_cpu_seconds": float(np.percentile(per_dataset, 95)),
        "benchmark_cpu_seconds": float(sum(m["process_cpu_seconds"] for m in metas)),
        "peak_rss_bytes_per_worker": [m["peak_rss_bytes"] for m in metas],
    }
    result = {**summary, "stage": None}
    if not dry:
        pre = e2.preflight(env)
        ledger = [e for e in read_json(work.budget) if e["phase"] == "benchmark"]
        runtime = runtime_report(metas, ledger)
        stage = publish_synthetic(
            env,
            "benchmark",
            pre["commit"],
            {
                "replicates.json": records,
                "oracle.json": oracles,
                "scenario_summary.json": [summary],
                "runtime.json": runtime,
                "environment.json": environment_report(),
                "no_real_outcome_receipt.json": no_real_outcome_receipt(env, work),
            },
            stage_metadata(env, pre, work),
        )
        result["stage"] = _git_stage_ref(work, "benchmark", stage)
    write_json(work.benchmark, result)
    return result


def run_declare(
    env: e2.Environment, work: Work, *, dry: bool = False, **_unused
) -> dict:
    """Pre-run declaration: projection rule, mandatory fit check, immutable file + stage."""
    bench = read_json(work.benchmark)
    plan = plan_declaration(bench["benchmark_cpu_seconds"], bench["p95_cpu_seconds"])
    if plan["status"] != "declared":
        write_json(work.status, plan)
        raise SystemExit(f"{STOP_MANDATORY}: {plan}")
    pre = e2.preflight(env)
    declaration = {
        "synthetic": True,
        "commit": pre["commit"],
        "benchmark": {
            "stage": bench["stage"],
            "cpu_seconds": bench["benchmark_cpu_seconds"],
            "median_cpu_seconds": bench["median_cpu_seconds"],
            "p95_cpu_seconds": bench["p95_cpu_seconds"],
            "datasets": bench["datasets"],
        },
        "rule": {
            "budget_cpu_seconds": BUDGET_CPU_SECONDS,
            "safety_factor": SAFETY_FACTOR,
            "reproducibility_datasets": REPRODUCIBILITY_DATASETS,
            "formula": "benchmark cpu + (declared datasets + 20) * p95 * 1.25 <= budget",
        },
        "projection_cpu_seconds": plan["projection_cpu_seconds"],
        "declared_datasets": plan["datasets"],
        "executed": [
            {
                "order": i,
                "scenario": s.id,
                "datasets": s.datasets,
                "mandatory": s.mandatory,
            }
            for i, s in enumerate(plan["executed"], 1)
        ],
        "omitted_optional": [s.id for s in plan["omitted_optional"]],
        "ordering": (
            "mandatory first (no-interaction, then Gaussian non-null); optional: "
            "interaction 0.8, 0.4, 1.5; D3, D2, D1; additive 0.8, 0"
        ),
        "structure_content_sha256": read_json(work.structure_report)["content_sha256"],
        "calibration_file_sha256": file_sha256(work.calibration),
    }
    create_once(work.declaration, canonical_bytes(plain(declaration)))
    result = {
        "declaration_sha256": sha256(work.declaration.read_bytes()),
        **declaration,
    }
    if not dry:
        stage = publish_synthetic(
            env,
            "declaration",
            pre["commit"],
            {"declaration.json": declaration},
            stage_metadata(
                env, pre, work, {"declaration_sha256": result["declaration_sha256"]}
            ),
        )
        result["stage"] = _git_stage_ref(work, "declaration", stage)
    return result


def load_declaration(
    env: e2.Environment, work: Work, *, dry: bool = False
) -> tuple[dict, str]:
    """The immutable declaration; refuses without it (or if the published copy differs)."""
    if not work.declaration.exists():
        raise SystemExit("refused: no declaration exists; run `declare` first")
    data = work.declaration.read_bytes()
    declaration = json.loads(data)
    if not dry:
        ref = read_json(work.stage_ref("declaration"))
        pin = e2.StagePin(ref["key"], ref["sha256"], frozenset({"declaration.json"}))
        published = env.reader().child(pin, "declaration.json")
        if published != data:
            raise SystemExit("refused: declaration differs from its published stage")
    for name, path in (
        ("structure_content_sha256", None),
        ("calibration_file_sha256", work.calibration),
    ):
        current = (
            file_sha256(path)
            if path
            else read_json(work.structure_report)["content_sha256"]
        )
        if declaration[name] != current:
            raise SystemExit(f"refused: {name} changed since the declaration")
    return declaration, sha256(data)


def study_jobs(work: Work, declaration: Mapping, digest: str) -> list[dict]:
    directory = work.root / "study" / digest[:12]
    return [
        job
        for row in declaration["executed"]
        for job in batch_jobs(
            work,
            directory,
            Scenario.parse(row["scenario"]),
            range(1, row["datasets"] + 1),
        )
    ]


def run_study(
    env: e2.Environment,
    work: Work,
    *,
    workers: int = MAX_WORKERS,
    dry: bool = False,
    **_unused,
) -> dict:
    """Execute the declared set once (mandatory first) and publish the study stage."""
    declaration, digest = load_declaration(env, work, dry=dry)
    jobs = study_jobs(work, declaration, digest)
    by_scenario: dict[str, list[dict]] = {}
    for job in jobs:
        by_scenario.setdefault(job["scenario"], []).append(job)
    total = len(by_scenario)
    done: set[str] = {
        s
        for s, js in by_scenario.items()
        if all(Path(j["output"]).exists() for j in js)
    }
    finished = {j["output"] for j in jobs if Path(j["output"]).exists()}

    def progress(job: Mapping) -> None:
        finished.add(job["output"])
        scenario = job["scenario"]
        if scenario not in done and all(
            j["output"] in finished for j in by_scenario[scenario]
        ):
            done.add(scenario)
            hours = work.cpu_used() / 3600
            line = f"scenario done {len(done)}/{total} cpu_hours={hours:.3f} {scenario}"
            print(line, flush=True)
            write_json(work.progress, {"done": len(done), "total": total, "line": line})

    try:
        execute(work, "study", jobs, workers=workers, on_done=progress)
    except BudgetExceededError as exc:
        write_json(work.status, {"status": str(exc), "reason": exc.reason})
        raise
    records, oracles, metas = load_results(jobs)
    ledger = read_json(work.budget)
    runtime = runtime_report(metas, [e for e in ledger if e["phase"] == "study"])
    summaries = [
        summarize_scenario(
            Scenario.parse(row["scenario"]),
            [r for r in records if r["scenario"] == row["scenario"]],
            [o for o in oracles if o["scenario"] == row["scenario"]],
        )
        for row in declaration["executed"]
    ]
    result = {"status": "complete", "scenarios": total, "datasets": len(records)}
    if dry:
        return result
    pre = e2.preflight(env)
    stage = publish_synthetic(
        env,
        "study",
        pre["commit"],
        {
            "replicates.json": records,
            "oracle.json": oracles,
            "scenario_summary.json": summaries,
            "declaration.json": declaration,
            "no_real_outcome_receipt.json": no_real_outcome_receipt(env, work),
            "runtime.json": runtime,
            "environment.json": environment_report(),
            "seeds.json": {
                "base": core.SEED_BASE,
                "scenario_seed": "SHA-256(20260928|scenario|replicate)",
            },
        },
        stage_metadata(env, pre, work, {"declaration_sha256": digest}),
    )
    return {**result, "stage": _git_stage_ref(work, "study", stage)}


def _read_stage(
    env: e2.Environment, work: Work, name: str, children
) -> tuple[e2.SelectiveStageReader, e2.StagePin]:
    ref = read_json(work.stage_ref(name))
    return env.reader(), e2.StagePin(ref["key"], ref["sha256"], frozenset(children))


def run_reproduce(
    env: e2.Environment,
    work: Work,
    *,
    workers: int = MAX_WORKERS,
    dry: bool = False,
    **_unused,
) -> dict:
    """Replicates 1-5 of four scenarios in fresh processes; compare bytes to the study."""
    declaration, _ = load_declaration(env, work, dry=dry)
    declared = {row["scenario"] for row in declaration["executed"]}
    if missing := [s.id for s in REPRODUCE_SCENARIOS if s.id not in declared]:
        raise SystemExit(f"refused: reproduction scenarios not declared: {missing}")
    directory = work.root / "reproduce"
    jobs = [
        job
        for s in REPRODUCE_SCENARIOS
        for job in batch_jobs(work, directory, s, REPRODUCE_REPLICATES)
    ]
    execute(work, "reproduce", jobs, workers=workers)
    records, oracles, metas = load_results(jobs)
    if dry:
        return {"datasets": len(records)}
    reader, pin = _read_stage(env, work, "study", {"replicates.json", "oracle.json"})
    study = {
        "replicates": {
            (r["scenario"], r["replicate"]): r
            for r in json.loads(reader.child(pin, "replicates.json"))
        },
        "oracle": {
            (r["scenario"], r["replicate"]): r
            for r in json.loads(reader.child(pin, "oracle.json"))
        },
    }
    comparisons = []
    for kind, rerun in (("replicates", records), ("oracle", oracles)):
        for rec in rerun:
            key = (rec["scenario"], rec["replicate"])
            a, b = canonical_bytes(study[kind][key]), canonical_bytes(rec)
            comparisons.append(
                {
                    "synthetic": True,
                    "record": kind,
                    "scenario": key[0],
                    "replicate": key[1],
                    "identical": a == b,
                    "study_sha256": sha256(a),
                    "rerun_sha256": sha256(b),
                }
            )
    summary = {
        "synthetic": True,
        "datasets": len(records),
        "comparisons": len(comparisons),
        "all_identical": all(c["identical"] for c in comparisons),
    }
    pre = e2.preflight(env)
    ledger = [e for e in read_json(work.budget) if e["phase"] == "reproduce"]
    stage = publish_synthetic(
        env,
        "reproduce",
        pre["commit"],
        {
            "replicates.json": comparisons,
            "scenario_summary.json": [summary],
            "runtime.json": runtime_report(metas, ledger),
            "no_real_outcome_receipt.json": no_real_outcome_receipt(env, work),
            "environment.json": environment_report(),
        },
        stage_metadata(
            env, pre, work, {"study_stage": read_json(work.stage_ref("study"))}
        ),
    )
    return {**summary, "stage": _git_stage_ref(work, "reproduce", stage)}


# ------------------------------------------------------------------ summaries
def _column(records: Sequence[Mapping], name: str, key: str) -> np.ndarray:
    return np.array([r["comparisons"][name].get(key, np.nan) for r in records], float)


def summarize_scenario(
    scenario: Scenario, records: Sequence[Mapping], oracles: Sequence[Mapping]
) -> dict:
    """Per-scenario rates, coverage, bias and f(0) accuracy (Wilson / mean +- MC SE)."""
    n = len(records)
    oracle = {o["replicate"]: o for o in oracles}
    out: dict = {
        "synthetic": True,
        "scenario": scenario.id,
        "role": scenario.role,
        "mandatory": scenario.mandatory,
        "datasets": n,
        "interaction": scenario.interaction,
        "additive": scenario.additive,
        "dependence": scenario.dependence,
        "error": scenario.error,
    }
    for name in ("H_int", "H_add", "U"):
        g, lo, hi = (_column(records, name, k) for k in ("gain", "L", "R"))
        stable = np.array(
            [bool(r["comparisons"][name].get("stability")) for r in records]
        )
        out[name] = {
            "P_L_gt_0": rate(lo > 0),
            "P_g_ge_delta": rate(g >= DELTA),
            "P_L_gt_delta": rate(lo > DELTA),
            "P_R_lt_delta": rate(hi < DELTA),
            "P_stability": rate(stable),
            "gain": mean_se(g),
        }
    s_int = np.array([r["S_int"] for r in records], bool)
    s_add = np.array([r["S_add"] for r in records], bool)
    u = np.array([r["U"] for r in records], bool)
    above = np.array([r["classes"]["H_int"] == "Above" for r in records], bool)
    out["P_S_int"] = rate(s_int)
    out["P_S_add"] = rate(s_add)
    out["P_U"] = rate(u)
    out["top_row_rate"] = rate(s_int & above & u)
    out["P_S_int_or_S_add"] = rate(s_int | s_add)
    counts = Counter(r["disposition"] for r in records)
    out["dispositions"] = {k: count_rate(v, n) for k, v in sorted(counts.items())}
    out["placebo_pass"] = {
        "int_placebo_L_gt_0": rate(_column(records, "int_placebo", "L") > 0),
        "add_placebo_L_gt_0": rate(_column(records, "add_placebo", "L") > 0),
    }
    if scenario.role == "joint_null":
        out["FWER_joint_null"] = out["P_S_int_or_S_add"]
    if scenario.role == "additive_only":
        out["P_S_int_under_additive_only"] = out["P_S_int"]
    if scenario.interaction == 0:
        out["block_interval_false_positive_H_int"] = out["H_int"]["P_L_gt_0"]
    if scenario.additive == 0:
        out["block_interval_false_positive_H_add"] = out["H_add"]["P_L_gt_0"]
    oracle_summary = {}
    for name in core.COMPARISONS:
        g, lo, hi = (_column(records, name, k) for k in ("gain", "L", "R"))
        theta = np.array([oracle[r["replicate"]]["theta"][name] for r in records])
        se = np.array([oracle[r["replicate"]]["mc_se"][name] for r in records])
        near = (np.abs(theta - lo) <= 2 * se) | (np.abs(theta - hi) <= 2 * se)
        entry = {
            "coverage_of_expected_gain": rate((lo <= theta) & (theta <= hi)),
            "expected_gain": mean_se(theta),
            "bias": mean_se(g - theta),
            "interval_half_width_se": mean_se((hi - lo) / 2 / Z95),
            "mc_se_median": float(np.median(se)) if n else float("nan"),
            "share_theta_within_2_mc_se_of_endpoint": float(near.mean())
            if n
            else float("nan"),
        }
        if name in core.APPROXIMATED:
            approx = np.array(
                [oracle[r["replicate"]]["f0_approx"][name] for r in records]
            )
            d2 = np.array([oracle[r["replicate"]]["mean_d2"][name] for r in records])
            entry["f0_approximation"] = {
                "f0": float(core.F0[scenario.error]),
                "mean_approx": float(approx.mean()),
                "mean_theta": float(theta.mean()),
                "ratio_of_means": float(approx.mean() / theta.mean())
                if theta.mean()
                else None,
                "approx_minus_theta": mean_se(approx - theta),
                "mean_d2": mean_se(d2),
            }
        oracle_summary[name] = entry
    out["oracle"] = oracle_summary
    return out


def laplace_power_statement(declaration: Mapping) -> str:
    omitted = declaration["omitted_optional"]
    if not omitted:
        return "available: all 18 optional Laplace non-null scenarios were declared"
    if len(omitted) == len(core.optional_scenarios()):
        return "unavailable: every optional Laplace non-null scenario was omitted"
    return f"partial: {len(omitted)} of 18 optional Laplace non-null scenarios omitted"


def run_summarize(
    env: e2.Environment, work: Work, *, dry: bool = False, **_unused
) -> dict:
    """Aggregate the study stage into the summary stage."""
    reader, pin = _read_stage(env, work, "study", STUDY_CHILDREN)
    records = json.loads(reader.child(pin, "replicates.json"))
    oracles = json.loads(reader.child(pin, "oracle.json"))
    declaration = json.loads(reader.child(pin, "declaration.json"))
    runtime = json.loads(reader.child(pin, "runtime.json"))
    summaries = [
        summarize_scenario(
            Scenario.parse(row["scenario"]),
            [r for r in records if r["scenario"] == row["scenario"]],
            [o for o in oracles if o["scenario"] == row["scenario"]],
        )
        for row in declaration["executed"]
    ]
    reproduction = None
    if work.stage_ref("reproduce").exists():
        r_reader, r_pin = _read_stage(env, work, "reproduce", {"scenario_summary.json"})
        reproduction = json.loads(r_reader.child(r_pin, "scenario_summary.json"))[0]
    overall = {
        "synthetic": True,
        "scenarios": len(summaries),
        "datasets": len(records),
        "omitted_optional": declaration["omitted_optional"],
        "laplace_power": laplace_power_statement(declaration),
        "FWER_joint_null": {
            s["scenario"]: s["FWER_joint_null"]
            for s in summaries
            if "FWER_joint_null" in s
        },
        "P_S_int_additive_only": {
            s["scenario"]: s["P_S_int_under_additive_only"]
            for s in summaries
            if "P_S_int_under_additive_only" in s
        },
        "block_interval_false_positive_H_int": {
            s["scenario"]: s["block_interval_false_positive_H_int"]
            for s in summaries
            if "block_interval_false_positive_H_int" in s
        },
        "resources": {
            k: runtime[k]
            for k in (
                "worker_cpu_hours",
                "peak_rss_bytes_max",
                "wall_seconds",
                "batches",
                "threads_verified",
            )
        },
        "reproducibility": reproduction,
        "declaration_sha256": sha256(canonical_bytes(declaration)),
    }
    if dry:
        return overall
    pre = e2.preflight(env)
    stage = publish_synthetic(
        env,
        "summary",
        pre["commit"],
        {
            "scenario_summary.json": summaries,
            "summary.json": overall,
            "no_real_outcome_receipt.json": no_real_outcome_receipt(env, work),
        },
        stage_metadata(
            env, pre, work, {"study_stage": read_json(work.stage_ref("study"))}
        ),
    )
    return {**overall, "stage": _git_stage_ref(work, "summary", stage)}


# ------------------------------------------------------------------ command line
HANDLERS = {
    "calibrate": run_calibrate,
    "benchmark": run_benchmark,
    "declare": run_declare,
    "run": run_study,
    "reproduce": run_reproduce,
    "summarize": run_summarize,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab-root", default=os.environ.get("CFB_LAB_LOCAL_ROOT"))
    parser.add_argument("--work-dir", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in HANDLERS:
        sub = commands.add_parser(name)
        if name != "calibrate":
            sub.add_argument("--workers", type=int, default=MAX_WORKERS)
        sub.add_argument("--dry", action="store_true", help="publish nothing")
        if name == "calibrate":
            sub.add_argument(
                "--draws", type=int, default=core.CALIBRATION_DRAWS, help="tests only"
            )
            sub.add_argument("--derangement-key")
            sub.add_argument("--derangement-sha256")
        if name == "benchmark":
            sub.add_argument("--datasets", type=int, default=BENCHMARK_DATASETS)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    options = {
        k: v
        for k, v in vars(args).items()
        if k not in {"command", "lab_root", "work_dir"}
    }
    if args.lab_root:
        os.environ["CFB_LAB_LOCAL_ROOT"] = args.lab_root
    env = e2.Environment.real(args.lab_root)
    if args.dry:
        env = dry_env(env)
    try:
        result = HANDLERS[args.command](env, Work(Path(args.work_dir)), **options)
    except BudgetExceededError as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(plain(result), indent=2))


if __name__ == "__main__":
    main()

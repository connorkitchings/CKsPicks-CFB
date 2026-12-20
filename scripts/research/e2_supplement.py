"""E2 synthetic supplement: orchestrator and CLI (supplement execution contract).

    uv run python -m scripts.research.e2_supplement prepare   --lab-root LAB --work-dir DIR
    uv run python -m scripts.research.e2_supplement benchmark --lab-root LAB --work-dir DIR
    uv run python -m scripts.research.e2_supplement declare   --lab-root LAB --work-dir DIR
    uv run python -m scripts.research.e2_supplement run       --lab-root LAB --work-dir DIR
    uv run python -m scripts.research.e2_supplement reproduce --lab-root LAB --work-dir DIR
    uv run python -m scripts.research.e2_supplement summarize --lab-root LAB --work-dir DIR

The twin of `e2_synthetic`: it reuses that module's pool, budget guard, work-directory
ledger and publishing rules and swaps in `e2_supplement_worker` (procedures F and E,
interaction patterns, extra levels). No real outcome file is ever opened. The budget is
16 CPU-hours over benchmark, study, oracle and both reproducibility checks, and 3 GiB per
worker; reaching either is a stop.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import e2_feasibility as e2
from scripts.research import e2_supplement_worker as sw
from scripts.research import e2_synthetic as syn
from scripts.research import e2_synthetic_worker as core

BUDGET_CPU_SECONDS = 16 * 3600.0
MAX_WORKERS = 4
SAFETY_FACTOR = 1.25
REPRODUCIBILITY_DATASETS = 40
BENCHMARK_DATASETS = 10
BATCH_SIZE = 50
TOLERANCE = 1e-12
MIN_TRAINING_SD = 1e-9
STOP_MANDATORY = "stop: mandatory set does not fit"
KIND = "synthetic"
STAGE_NAMES = ("benchmark", "declaration", "study", "reproduce", "summary")
SUPPLEMENT_MODULES = (
    "scripts/research/e2_supplement.py",
    "scripts/research/e2_supplement_worker.py",
    "scripts/research/e2_supplement_analysis.py",
)
BENCHMARK_SCENARIO = sw.SupplementScenario(
    "benchmark", 0.0, 0.0, "D3", "gaussian", "eq"
)
BENCHMARK_SEED_KEY = "supplement-benchmark|" + BENCHMARK_SCENARIO.id
SEED_NOTE = {"supplement_seed": "SHA-256(20260928|supplement|<scenario id>|replicate)"}

STRUCTURE_CONTENT_SHA256 = (
    "52e58ba5aa7058c8c8d690b7d30d9f63a5076b49960837b1915524abd8e41767"
)
CALIBRATION_FILE_SHA256 = (
    "f60282acca5d9cd5cf039002462ec0b2028ecfeb10f80c2b098a8a3f240044bc"
)
COMPARATORS = {
    "int_add_pooled": 0.15675161880559177,
    "int_add_2022": 0.16452715901134873,
    "add_blend_pooled": 1.2080871980532188,
}
FOLD_2022_PIN = e2.StagePin(
    f"{e2.RUNS}/e2-feasibility-fold-2022-0e8e97b8489c/fold-first-headline.json",
    "35eb4f5c07eaba70f4b86c05f5d4039ef15d99b287863359ebfab33b29d7db30",
    frozenset({"prediction_differences.json"}),
)
ORIGINAL_STUDY_PIN = e2.StagePin(
    f"{e2.RUNS}/e2-feasibility-synthetic-study-5287e26795b7/synthetic.json",
    "fb7b4897164af817c12b17594e1a54bba494219993ccc5f99b0ec1e94da3c1d2",
    frozenset({"replicates.json", "oracle.json"}),
)
_RUNS = e2.RUNS
COMPLETED_STAGES = {
    "measurements": (
        f"{_RUNS}/e2-feasibility-measurements-0e8e97b8489c/measurements.json",
        "18e02ca3753f502947e20f9b6d111f570a0da542ba8f6c8380b8696c8e06c7f9",
    ),
    "reliability": (
        f"{_RUNS}/e2-feasibility-reliability-0e8e97b8489c/reliability.json",
        "1bfc941269126950be4c5350560d38ff70300b86e0d467e7d4f5798a53b875d5",
    ),
    "derangements": (
        f"{_RUNS}/e2-feasibility-derangements-0e8e97b8489c/derangements.json",
        "902e4d90fc6f424310dc6296fe49ede3e6799430a0a66e067eb2498a071e80e8",
    ),
    "fold-2022": (FOLD_2022_PIN.key, FOLD_2022_PIN.sha256),
    "history": (
        f"{_RUNS}/e2-feasibility-history-0e8e97b8489c/history.json",
        "969b6587582bbe9d3d3f99b31beb0f5703c10d42e84c0fe27a4e98c74a6dc612",
    ),
    "synthetic-study": (ORIGINAL_STUDY_PIN.key, ORIGINAL_STUDY_PIN.sha256),
    "synthetic-benchmark": (
        f"{_RUNS}/e2-feasibility-synthetic-benchmark-5287e26795b7/synthetic.json",
        "95bad8e5c74ad929504292533939740092c583405431ca5c4c64ab1d867e7e7b",
    ),
    "synthetic-declaration": (
        f"{_RUNS}/e2-feasibility-synthetic-declaration-5287e26795b7/synthetic.json",
        "ed02d937f157473fe3103b54e52c08601278769a61d1c8e0c0aac557fb6d393e",
    ),
    "synthetic-reproduce": (
        f"{_RUNS}/e2-feasibility-synthetic-reproduce-5287e26795b7/synthetic.json",
        "54d889dae8b0e473fa54df386f064ca49a792a5877f9a7742af3110704751940",
    ),
    "synthetic-summary": (
        f"{_RUNS}/e2-feasibility-synthetic-summary-5287e26795b7/synthetic.json",
        "afb90fb99d18717708aa406effa1cab854fae21c3347235a21a4184fb1bad2ca",
    ),
    "receipts-summary": (
        f"{_RUNS}/e2-feasibility-summary-088e063980ee/acceptance-summary.json",
        "0b800112b31090a55e80ec75bc93073563ab369d0f6f0d52f422087e18d081ac",
    ),
}
NOT_COVERED_BY_CURRENCY = "receipts-summary"
REAL_KINDS = ("measurements", "reliability", "derangements", "fold-2022", "history")
CHECK1_ORIGINAL_IDS = (
    "int0-add0-D1-gaussian",
    "int0-add0-D3-laplace",
    "int0.8-add0-D3-gaussian",
    "int0-add0.8-D2-gaussian",
)
CHECK2_SCENARIOS = (
    "int0-add0-D1-gaussian-eq",
    "int0.25-add0.8-D2-gaussian-eq",
    "int0.8-add0-D2-gaussian-mix",
    "int0-add1.2-D3-laplace-eq",
)
REPLICATES = (1, 2, 3, 4, 5)
EXTRA_F_KEYS = frozenset({"stability_detail", "fitted_rms", "early_share", "folds"})
ORDERING = (
    "R, W, N, H, P (mandatory), then L: interaction 0.8, 0.4, 1.5 x additive 0.8, 0"
)
STUDY_CHILDREN = frozenset(
    {
        "replicates.json",
        "oracle.json",
        "declaration.json",
        "runtime.json",
        "no_real_outcome_receipt.json",
    }
)
ALLOWED_DIFF = re.compile(
    r"scripts/research/e2_supplement[^/]*\.py"
    r"|tests/research/test_e2_supplement[^/]*\.py"
    r"|docs/.*|session_logs/.*"
)


# ------------------------------------------------------------------ work directory
class Work(syn.Work):
    """`e2_synthetic.Work` plus the supplement's own files."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.signals = self.root / "signals.json"
        self.extras = self.root / "structure_extras.json"
        self.comparators = self.root / "comparators.json"
        self.prepare_report = self.root / "prepare.json"
        self.tables = self.root / "tables.md"


def stage_name(name: str, commit: str) -> str:
    return syn.stage_name(f"supplement-{name}", commit)


def supplement_metadata(
    env: e2.Environment, pre: Mapping, work: Work, extra: Mapping | None = None
) -> dict:
    """`e2_synthetic` provenance plus the supplement modules and the seed rule."""
    base = syn.stage_metadata(env, pre, work, extra)
    base["module_sha256"] = {
        **base["module_sha256"],
        **e2.module_hashes(SUPPLEMENT_MODULES),
    }
    base["seeds"] = {**base["seeds"], **SEED_NOTE}
    return base


def publish(
    env: e2.Environment,
    work: Work,
    name: str,
    pre: Mapping,
    receipts: Mapping[str, object],
    extra: Mapping | None = None,
) -> dict:
    """Publish stage `supplement-<name>` and save its reference in the work directory."""
    stage = syn.publish_synthetic(
        env,
        f"supplement-{name}",
        pre["commit"],
        receipts,
        supplement_metadata(env, pre, work, extra),
    )
    return syn._git_stage_ref(work, f"supplement-{name}", stage)


def guard() -> syn.BudgetGuard:
    return syn.BudgetGuard(
        cpu_ceiling_seconds=BUDGET_CPU_SECONDS, rss_ceiling_bytes=core.RSS_LIMIT_BYTES
    )


def spawn_worker(job: Mapping) -> subprocess.Popen:
    """`e2_synthetic.spawn_worker` for the supplement worker module."""
    job_file = Path(job["output"]).with_suffix(".job.json")
    syn.write_json(job_file, job)
    return subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "scripts.research.e2_supplement_worker", str(job_file)],
        cwd=syn.REPO_ROOT,
        env=syn.worker_environment(),
    )


def supplement_jobs(
    work: Work,
    directory: Path,
    scenario: sw.SupplementScenario,
    replicates: Sequence[int],
    *,
    seed_key: str | None = None,
    procedures: Sequence[str] = sw.PROCEDURES,
    batches: int | None = None,
) -> list[dict]:
    jobs = syn.batch_jobs(
        work,
        directory,
        scenario,
        replicates,
        seed_key=seed_key,
        batch_size=BATCH_SIZE,
        batches=batches,
    )
    return [{**job, "procedures": list(procedures)} for job in jobs]


def _read_children(env, work: Work, name: str, children) -> dict:
    """JSON children of a published stage whose reference is in the work directory."""
    reader, pin = syn._read_stage(env, work, name, children)
    return {c: json.loads(reader.child(pin, c)) for c in sorted(children)}


# ------------------------------------------------------------------ pins
def require_pin(name: str, found, pinned) -> None:
    if found != pinned:
        raise SystemExit(f"stop: {name} differs from the pin (found {found})")


def comparators_from(differences: Mapping) -> dict:
    return {
        "int_add_pooled": differences["int_minus_add"]["pooled"]["rms"],
        "int_add_2022": differences["int_minus_add"]["by_season"]["2022"]["rms"],
        "add_blend_pooled": differences["add_minus_blend"]["pooled"]["rms"],
    }


def check_comparators(differences: Mapping) -> dict:
    """The fold-2022 fitted-RMS comparators must equal the frozen values exactly."""
    found = comparators_from(differences)
    require_pin("fitted-RMS comparators", found, COMPARATORS)
    return found


def check_calibration_accuracy(calibration: Mapping) -> dict:
    """Achieved E|eps| per setting must be 9.303 +/- 0.005."""
    achieved = {k: v["achieved_mean_abs"] for k, v in calibration["settings"].items()}
    off = {
        k: v
        for k, v in achieved.items()
        if abs(v - core.TARGET_MAE) > core.MAE_TOLERANCE
    }
    if off:
        raise SystemExit(f"stop: calibration E|eps| outside 9.303 +/- 0.005: {off}")
    return achieved


def week_bucket(week: int) -> str:
    return str(week) if week <= 4 else "5-8" if week <= 8 else "9+"


def input_state_mix(inputs: pd.DataFrame, rows: pd.DataFrame) -> dict:
    """Counts of each input state by headline season and week bucket (pregame only)."""
    frame = rows.merge(inputs, on=e2.ROW_KEY, how="inner", validate="one_to_one")
    frame = frame[frame.season >= e2.FIRST_HEADLINE]
    frame = frame.assign(bucket=frame.week.map(week_bucket))
    out: dict = {}
    for column in sorted(c for c in frame.columns if c.endswith("_state")):
        nested: dict = {}
        for (season, bucket, state), n in (
            frame.groupby(["season", "bucket", column]).size().items()
        ):
            nested.setdefault(str(season), {}).setdefault(bucket, {})[str(state)] = int(
                n
            )
        out[column] = nested
    return out


def early_signal_share(structure, table: sw.SignalTable) -> dict:
    """Share of the injected signal's sum of squares in weeks <= 4 over headline rows."""
    headline = structure.headline
    early = headline & (structure.arrays["week"] <= 4)

    def share(c: float, basis: np.ndarray) -> float:
        return float(
            ((c * basis[early]) ** 2).sum() / ((c * basis[headline]) ** 2).sum()
        )

    coefficients = table.coefficients
    return {
        "additive": {
            level: share(c, table.add_basis)
            for level, c in coefficients["additive"].items()
            if c
        },
        "interaction": {
            pattern: {
                level: share(c, table.int_bases[pattern])
                for level, c in levels.items()
                if c
            }
            for pattern, levels in coefficients["interaction"].items()
        },
    }


# ------------------------------------------------------------------ prepare
def run_prepare(
    env: e2.Environment,
    work: Work,
    *,
    calibration_draws: int = core.CALIBRATION_DRAWS,
    **_unused,
) -> dict:
    """Pre-run checks; writes structure, calibration, signals, comparators, extras."""
    started = time.process_time()
    pre = e2.preflight(env)
    structure, report = syn.build_structure(env)
    require_pin("structure content SHA-256", structure.sha256, STRUCTURE_CONTENT_SHA256)
    work.root.mkdir(parents=True, exist_ok=True)
    structure.save(work.structure)
    log = getattr(env.storage.output, "log", [])
    report |= {
        "content_sha256": structure.sha256,
        "file_sha256": syn.file_sha256(work.structure),
        "access": sorted({key.rsplit("/", 1)[-1] for _, key in log}),
    }
    syn.write_json(work.structure_report, report)
    calibration = syn.build_calibration(structure, calibration_draws)
    syn.write_json(work.calibration, calibration)
    calibration_sha = syn.file_sha256(work.calibration)
    if calibration_draws == core.CALIBRATION_DRAWS:
        require_pin(
            "calibration file SHA-256", calibration_sha, CALIBRATION_FILE_SHA256
        )
    achieved = check_calibration_accuracy(calibration)
    table = sw.signal_table(structure, calibration)
    syn.write_json(
        work.signals,
        {
            "coefficients": table.to_json(),
            "structure_content_sha256": structure.sha256,
            "calibration_file_sha256": calibration_sha,
        },
    )
    reader = env.reader()
    comparators = check_comparators(
        json.loads(reader.child(FOLD_2022_PIN, "prediction_differences.json"))
    )
    syn.write_json(work.comparators, comparators)
    extras = {
        "input_state_mix": input_state_mix(
            syn._stage_frame(reader, "input_frame.parquet"),
            syn._stage_frame(reader, "rows.parquet"),
        ),
        "early_signal_share": early_signal_share(structure, table),
    }
    syn.write_json(work.extras, extras)
    result = {
        "synthetic": True,
        "ledger_count": pre["ledger_count"],
        "structure_content_sha256": structure.sha256,
        "calibration_file_sha256": calibration_sha,
        "calibration_achieved_mean_abs": achieved,
        "comparators": comparators,
        "structure_access": report["access"],
    }
    syn.write_json(work.prepare_report, result)
    work.record_invocation(
        "prepare",
        {
            "children_cpu_seconds": 0.0,
            "lost_cpu_seconds": time.process_time() - started,
            "wall_seconds": 0.0,
            "jobs_run": 0,
        },
    )
    return result


# ------------------------------------------------------------------ benchmark
def run_benchmark(
    env: e2.Environment,
    work: Work,
    *,
    datasets: int = BENCHMARK_DATASETS,
    workers: int = MAX_WORKERS,
    dry: bool = False,
    **_unused,
) -> dict:
    """Null Gaussian D3 datasets, procedures F and E with the oracle, on 4 workers."""
    jobs = supplement_jobs(
        work,
        work.root / "benchmark",
        BENCHMARK_SCENARIO,
        range(1, datasets + 1),
        seed_key=BENCHMARK_SEED_KEY,
        batches=min(workers, datasets),
    )
    syn.execute(
        work, "benchmark", jobs, workers=workers, spawn=spawn_worker, guard=guard()
    )
    records, oracles, metas = syn.load_results(jobs)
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
        ledger = [e for e in syn.read_json(work.budget) if e["phase"] == "benchmark"]
        result["stage"] = publish(
            env,
            work,
            "benchmark",
            pre,
            {
                "replicates.json": records,
                "oracle.json": oracles,
                "scenario_summary.json": [summary],
                "runtime.json": syn.runtime_report(metas, ledger),
                "environment.json": syn.environment_report(),
                "no_real_outcome_receipt.json": syn.no_real_outcome_receipt(env, work),
            },
        )
    syn.write_json(work.benchmark, result)
    return result


# ------------------------------------------------------------------ declaration
def projection(benchmark_cpu: float, datasets: int, p95: float) -> float:
    """benchmark cost + (declared datasets + 40 reproducibility) x p95 x 1.25."""
    return benchmark_cpu + (datasets + REPRODUCIBILITY_DATASETS) * p95 * SAFETY_FACTOR


def plan_declaration(
    benchmark_cpu: float, p95: float, budget: float = BUDGET_CPU_SECONDS
) -> dict:
    """Mandatory set must fit; optional block L joins in order while the projection fits."""
    mandatory = sw.mandatory_scenarios()
    datasets = sum(s.datasets for s in mandatory)
    if projection(benchmark_cpu, datasets, p95) > budget:
        return {
            "status": STOP_MANDATORY,
            "mandatory_projection_cpu_seconds": projection(
                benchmark_cpu, datasets, p95
            ),
        }
    executed = list(mandatory)
    optional = sw.optional_scenarios()
    for scenario in optional:
        if projection(benchmark_cpu, datasets + scenario.datasets, p95) > budget:
            break
        executed.append(scenario)
        datasets += scenario.datasets
    return {
        "status": "declared",
        "executed": executed,
        "omitted_optional": optional[len(executed) - len(mandatory) :],
        "datasets": datasets,
        "projection_cpu_seconds": projection(benchmark_cpu, datasets, p95),
    }


def run_declare(
    env: e2.Environment, work: Work, *, dry: bool = False, **_unused
) -> dict:
    """Declaration rule, immutable file, and the stage published before any study result."""
    bench = syn.read_json(work.benchmark)
    plan = plan_declaration(bench["benchmark_cpu_seconds"], bench["p95_cpu_seconds"])
    if plan["status"] != "declared":
        syn.write_json(work.status, plan)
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
            "formula": "benchmark cpu + (declared datasets + 40) * p95 * 1.25 <= budget",
        },
        "projection_cpu_seconds": plan["projection_cpu_seconds"],
        "declared_datasets": plan["datasets"],
        "executed": [
            {
                "order": i,
                "scenario": s.id,
                "block": s.block,
                "interaction": s.interaction,
                "additive": s.additive,
                "dependence": s.dependence,
                "error": s.error,
                "pattern": s.pattern,
                "datasets": s.datasets,
                "mandatory": s.block != "L",
            }
            for i, s in enumerate(plan["executed"], 1)
        ],
        "omitted_optional": [s.id for s in plan["omitted_optional"]],
        "ordering": ORDERING,
        "comparators": syn.read_json(work.comparators),
        "structure_content_sha256": syn.read_json(work.structure_report)[
            "content_sha256"
        ],
        "calibration_file_sha256": syn.file_sha256(work.calibration),
        "signals_file_sha256": syn.file_sha256(work.signals),
        "check1_scenarios": [f"{i}-eq" for i in CHECK1_ORIGINAL_IDS],
        "check2_scenarios": list(CHECK2_SCENARIOS),
        "module_sha256": e2.module_hashes(SUPPLEMENT_MODULES),
    }
    syn.create_once(work.declaration, core.canonical_bytes(syn.plain(declaration)))
    result = {
        "declaration_sha256": sha256(work.declaration.read_bytes()),
        **declaration,
    }
    if not dry:
        result["stage"] = publish(
            env,
            work,
            "declaration",
            pre,
            {"declaration.json": declaration},
            {"declaration_sha256": result["declaration_sha256"]},
        )
    return result


def load_declaration(
    env: e2.Environment, work: Work, *, dry: bool = False
) -> tuple[dict, str]:
    """The immutable declaration; refused if missing, differing from its stage, or stale."""
    if not work.declaration.exists():
        raise SystemExit("refused: no declaration exists; run `declare` first")
    data = work.declaration.read_bytes()
    declaration = json.loads(data)
    if not dry:
        published = _read_children(
            env, work, "supplement-declaration", {"declaration.json"}
        )["declaration.json"]
        if published != declaration:
            raise SystemExit("refused: declaration differs from its published stage")
    current = {
        "structure_content_sha256": syn.read_json(work.structure_report)[
            "content_sha256"
        ],
        "calibration_file_sha256": syn.file_sha256(work.calibration),
        "signals_file_sha256": syn.file_sha256(work.signals),
    }
    for name, value in current.items():
        if declaration[name] != value:
            raise SystemExit(f"refused: {name} changed since the declaration")
    return declaration, sha256(data)


# ------------------------------------------------------------------ study
def study_jobs(work: Work, declaration: Mapping, digest: str) -> list[dict]:
    directory = work.root / "study" / digest[:12]
    return [
        job
        for row in declaration["executed"]
        for job in supplement_jobs(
            work,
            directory,
            sw.SupplementScenario.parse(row["scenario"]),
            range(1, row["datasets"] + 1),
        )
    ]


def make_progress(work: Work, jobs: Sequence[Mapping]):
    """Per-batch callback: writes progress.json, prints at 25, 50, 75 and 100 percent."""
    total = sum(len(j["replicates"]) for j in jobs)
    scenarios = {j["scenario"] for j in jobs}
    finished = {j["output"] for j in jobs if Path(j["output"]).exists()}
    printed: set[int] = set()

    def snapshot() -> dict:
        done = [j for j in jobs if j["output"] in finished]
        datasets = sum(len(j["replicates"]) for j in done)
        open_scenarios = {j["scenario"] for j in jobs if j["output"] not in finished}
        percent = 100.0 * datasets / total if total else 100.0
        return {
            "done_scenarios": len(scenarios - open_scenarios),
            "total_scenarios": len(scenarios),
            "done_datasets": datasets,
            "total_datasets": total,
            "percent": percent,
            "cpu_hours": work.cpu_used() / 3600,
        }

    printed.update(m for m in (25, 50, 75, 100) if snapshot()["percent"] >= m)

    def on_done(job: Mapping) -> None:
        finished.add(job["output"])
        state = snapshot()
        state["line"] = (
            f"{state['percent']:.1f}% datasets {state['done_datasets']}/{total} "
            f"scenarios {state['done_scenarios']}/{state['total_scenarios']} "
            f"cpu_hours={state['cpu_hours']:.3f}"
        )
        syn.write_json(work.progress, state)
        for milestone in (25, 50, 75, 100):
            if state["percent"] >= milestone and milestone not in printed:
                printed.add(milestone)
                print(state["line"], flush=True)

    return on_done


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
    try:
        syn.execute(
            work,
            "study",
            jobs,
            workers=workers,
            spawn=spawn_worker,
            on_done=make_progress(work, jobs),
            guard=guard(),
        )
    except syn.BudgetExceededError as exc:
        syn.write_json(work.status, {"status": str(exc), "reason": exc.reason})
        raise
    records, oracles, metas = syn.load_results(jobs)
    runtime = syn.runtime_report(
        metas, [e for e in syn.read_json(work.budget) if e["phase"] == "study"]
    )
    result = {
        "status": "complete",
        "scenarios": len(declaration["executed"]),
        "datasets": len(records),
    }
    if dry:
        return result
    pre = e2.preflight(env)
    stage = publish(
        env,
        work,
        "study",
        pre,
        {
            "replicates.json": records,
            "oracle.json": oracles,
            "declaration.json": declaration,
            "runtime.json": runtime,
            "environment.json": syn.environment_report(),
            "seeds.json": {"base": core.SEED_BASE, **SEED_NOTE},
            "no_real_outcome_receipt.json": syn.no_real_outcome_receipt(env, work),
        },
        {"declaration_sha256": digest},
    )
    return {**result, "stage": stage}


# ------------------------------------------------------------------ reproducibility
def _walk(original, new, path: str, out: list[dict]) -> None:
    """Collect `{path, kind, difference}` for every disagreement or numeric pair."""
    if isinstance(original, Mapping) and isinstance(new, Mapping):
        for key in sorted(set(original) | set(new)):
            if key not in original or key not in new:
                out.append({"path": f"{path}.{key}", "kind": "missing"})
            else:
                _walk(original[key], new[key], f"{path}.{key}", out)
    elif isinstance(original, list) and isinstance(new, list):
        if len(original) != len(new):
            out.append({"path": path, "kind": "missing"})
            return
        for i, (a, b) in enumerate(zip(original, new, strict=True)):
            _walk(a, b, f"{path}[{i}]", out)
    elif (
        isinstance(original, (int, float))
        and isinstance(new, (int, float))
        and not isinstance(original, bool)
        and not isinstance(new, bool)
    ):
        out.append({"path": path, "kind": "number", "difference": abs(original - new)})
    elif original != new or type(original) is not type(new):
        out.append({"path": path, "kind": "label"})


def compare_records(original, new, tol: float = TOLERANCE) -> list[dict]:
    """Mismatches: labels and structure exactly, numbers within `tol` absolute."""
    found: list[dict] = []
    _walk(original, new, "$", found)
    return [m for m in found if m["kind"] != "number" or m["difference"] > tol]


def max_abs_difference(original, new) -> float:
    found: list[dict] = []
    _walk(original, new, "$", found)
    return max((m["difference"] for m in found if m["kind"] == "number"), default=0.0)


def _entry(
    check: int, kind: str, scenario: str, replicate: int, a, b, **fields
) -> dict:
    return {
        "synthetic": True,
        "check": check,
        "kind": kind,
        "scenario": scenario,
        "replicate": replicate,
        "original_sha256": sha256(core.canonical_bytes(syn.plain(a))),
        "rerun_sha256": sha256(core.canonical_bytes(syn.plain(b))),
        **fields,
    }


def compare_check1(kind: str, scenario: str, replicate: int, original, new) -> dict:
    mismatches = compare_records(original, new)
    return _entry(
        1,
        kind,
        scenario,
        replicate,
        original,
        new,
        identical=not mismatches,
        max_abs_difference=max_abs_difference(original, new),
        mismatches=len(mismatches),
        label_mismatches=sum(m["kind"] != "number" for m in mismatches),
    )


def compare_check2(kind: str, scenario: str, replicate: int, study, rerun) -> dict:
    same = core.canonical_bytes(syn.plain(study)) == core.canonical_bytes(
        syn.plain(rerun)
    )
    return _entry(
        2,
        kind,
        scenario,
        replicate,
        study,
        rerun,
        identical=same,
        max_abs_difference=None,
        mismatches=int(not same),
    )


def original_view(record: Mapping) -> dict:
    """An original study record or oracle without its identity keys."""
    return {
        k: v
        for k, v in record.items()
        if k not in {"synthetic", "scenario", "replicate"}
    }


def new_record_view(record: Mapping) -> dict:
    """The supplement's F record shaped like an original study record."""
    f = {k: v for k, v in record["F"].items() if k not in EXTRA_F_KEYS}
    return {"seed": record["seed"], **f}


def reproduction_audit(
    comparisons: Sequence[Mapping], ledger: Sequence[Mapping]
) -> dict:
    one = [c for c in comparisons if c["check"] == 1]
    two = [c for c in comparisons if c["check"] == 2]
    return {
        "synthetic": True,
        "check1": {
            "comparisons": len(one),
            "all_match": bool(one) and all(c["identical"] for c in one),
            "max_abs_difference": max(
                (c["max_abs_difference"] for c in one), default=0.0
            ),
            "label_mismatches": sum(c["label_mismatches"] for c in one),
        },
        "check2": {
            "comparisons": len(two),
            "all_identical": bool(two) and all(c["identical"] for c in two),
        },
        "ran_with_ledger_entries": any(e["phase"] == "reproduce" for e in ledger),
    }


def _by_key(records: Sequence[Mapping]) -> dict:
    return {(r["scenario"], r["replicate"]): r for r in records}


def run_reproduce(
    env: e2.Environment,
    work: Work,
    *,
    workers: int = MAX_WORKERS,
    dry: bool = False,
    **_unused,
) -> dict:
    """Check 1 (original study, F only, 1e-12) and check 2 (supplement study, bytes)."""
    declaration, _ = load_declaration(env, work, dry=dry)
    declared = {row["scenario"] for row in declaration["executed"]}
    if missing := [s for s in CHECK2_SCENARIOS if s not in declared]:
        raise SystemExit(f"refused: reproduction scenarios not declared: {missing}")
    directory = work.root / "reproduce"
    jobs1 = [
        job
        for original_id in CHECK1_ORIGINAL_IDS
        for job in supplement_jobs(
            work,
            directory / "check1",
            sw.SupplementScenario.parse(f"{original_id}-eq"),
            REPLICATES,
            seed_key=original_id,
            procedures=("F",),
        )
    ]
    jobs2 = [
        job
        for scenario_id in CHECK2_SCENARIOS
        for job in supplement_jobs(
            work,
            directory / "check2",
            sw.SupplementScenario.parse(scenario_id),
            REPLICATES,
        )
    ]
    syn.execute(
        work,
        "reproduce",
        [*jobs1, *jobs2],
        workers=workers,
        spawn=spawn_worker,
        guard=guard(),
    )
    records1, oracles1, metas1 = syn.load_results(jobs1)
    records2, oracles2, metas2 = syn.load_results(jobs2)
    if dry:
        return {"datasets": len(records1) + len(records2)}
    reader = env.reader()
    original = {
        kind: _by_key(json.loads(reader.child(ORIGINAL_STUDY_PIN, f"{kind}.json")))
        for kind in ("replicates", "oracle")
    }
    study = _read_children(
        env, work, "supplement-study", {"replicates.json", "oracle.json"}
    )
    study = {
        "replicates": _by_key(study["replicates.json"]),
        "oracle": _by_key(study["oracle.json"]),
    }
    comparisons = []
    for kind, rerun in (("replicates", records1), ("oracle", oracles1)):
        for rec in rerun:
            original_id = rec["scenario"].removesuffix("-eq")
            old = original[kind][(original_id, rec["replicate"])]
            new = new_record_view(rec) if kind == "replicates" else rec["F"]
            comparisons.append(
                compare_check1(
                    kind, original_id, rec["replicate"], original_view(old), new
                )
            )
    for kind, rerun in (("replicates", records2), ("oracle", oracles2)):
        for rec in rerun:
            key = (rec["scenario"], rec["replicate"])
            comparisons.append(
                compare_check2(kind, key[0], key[1], study[kind][key], rec)
            )
    pre = e2.preflight(env)
    ledger = [e for e in syn.read_json(work.budget) if e["phase"] == "reproduce"]
    audit = reproduction_audit(comparisons, ledger)
    result = {
        "datasets": len(records1) + len(records2),
        "comparisons": len(comparisons),
        "audit": audit,
    }
    result["stage"] = publish(
        env,
        work,
        "reproduce",
        pre,
        {
            "replicates.json": comparisons,
            "scenario_summary.json": [{"synthetic": True, **audit}],
            "runtime.json": syn.runtime_report([*metas1, *metas2], ledger),
            "environment.json": syn.environment_report(),
            "no_real_outcome_receipt.json": syn.no_real_outcome_receipt(env, work),
            "audit.json": audit,
        },
        {"study_stage": syn.read_json(work.stage_ref("supplement-study"))},
    )
    return result


# ------------------------------------------------------------------ acceptance
def acceptance_matrix(facts: Mapping) -> list[dict]:
    """The twelve contract acceptance items from collected facts; none is relaxable."""
    looks = e2.EXPECTED_LOOKS
    opened = sorted(e2.PROHIBITED_CHILDREN & set(facts["opened_files"]))
    settings = facts["calibration_mean_abs"]
    items = [
        (
            "every receipt passes",
            bool(facts["receipt_flags"])
            and not any(facts["receipt_flags"])
            and facts["ledger_before"] == looks,
            {
                "receipts": len(facts["receipt_flags"]),
                "opened": sum(facts["receipt_flags"]),
            },
            "no real outcome opened in any receipt; ledger recorded at 12",
        ),
        (
            "ledger holds 12 looks before and after",
            facts["ledger_before"] == facts["ledger_after"] == looks,
            [facts["ledger_before"], facts["ledger_after"]],
            looks,
        ),
        (
            "check 1 within 1e-12 with identical labels",
            facts["check1_comparisons"] > 0
            and facts["check1_label_mismatches"] == 0
            and facts["check1_max_abs_difference"] <= TOLERANCE,
            {
                "comparisons": facts["check1_comparisons"],
                "max_abs_difference": facts["check1_max_abs_difference"],
                "label_mismatches": facts["check1_label_mismatches"],
            },
            TOLERANCE,
        ),
        (
            "check 2 byte-identical",
            facts["check2_comparisons"] > 0 and facts["check2_all_identical"],
            facts["check2_comparisons"],
            "all identical",
        ),
        (
            "E 2022 fold equals F bitwise on every dataset",
            facts["datasets"] > 0 and facts["fold_2022_equal"] == facts["datasets"],
            [facts["fold_2022_equal"], facts["datasets"]],
            "equal on every dataset",
        ),
        (
            "every fold fit centered with no zero-variance column",
            facts["max_training_column_mean"] <= TOLERANCE
            and facts["min_training_sd"] >= MIN_TRAINING_SD,
            {
                "max_training_column_mean": facts["max_training_column_mean"],
                "min_training_sd": facts["min_training_sd"],
            },
            {"max_training_column_mean": TOLERANCE, "min_training_sd": MIN_TRAINING_SD},
        ),
        (
            "calibration E|eps| is 9.303 +/- 0.005 for each setting",
            len(settings) == len(core.ERRORS) * len(core.DEPENDENCES)
            and all(
                abs(v - core.TARGET_MAE) <= core.MAE_TOLERANCE
                for v in settings.values()
            ),
            settings,
            [core.TARGET_MAE, core.MAE_TOLERANCE],
        ),
        (
            "declared set within 16 CPU-hours and 3 GiB per worker",
            facts["cpu_hours"] <= BUDGET_CPU_SECONDS / 3600
            and facts["peak_rss_bytes"] <= core.RSS_LIMIT_BYTES
            and facts["threads_verified"],
            {
                "cpu_hours": facts["cpu_hours"],
                "peak_rss_bytes": facts["peak_rss_bytes"],
                "threads_verified": facts["threads_verified"],
            },
            {
                "cpu_hours": BUDGET_CPU_SECONDS / 3600,
                "peak_rss_bytes": core.RSS_LIMIT_BYTES,
            },
        ),
        (
            "verify_currency reports no stale completed stage",
            not facts["stale_stages"],
            facts["stale_stages"],
            [],
        ),
        (
            "no real outcome file opened",
            not opened,
            opened,
            "neither outcomes.parquet nor pairs.parquet",
        ),
        (
            "diff touches only supplement modules and tests, docs and session logs",
            all(ALLOWED_DIFF.fullmatch(p) for p in facts["diff_paths"]),
            [p for p in facts["diff_paths"] if not ALLOWED_DIFF.fullmatch(p)],
            "no other path",
        ),
        (
            "feasibility contract SHA-256 unchanged",
            facts["contract_sha256"] == e2.CONTRACT_SHA256,
            facts["contract_sha256"],
            e2.CONTRACT_SHA256,
        ),
    ]
    return [
        {
            "item": n,
            "name": name,
            "passed": bool(ok),
            "value": value,
            "threshold": threshold,
        }
        for n, (name, ok, value, threshold) in enumerate(items, 1)
    ]


def matrix_table(matrix: Sequence[Mapping]) -> str:
    rows = [
        f"| {m['item']} | {m['name']} | {'PASS' if m['passed'] else 'FAIL'} |"
        for m in matrix
    ]
    return "\n".join(["| Item | Check | Result |", "|---|---|---|", *rows])


def changed_paths() -> list[str]:
    """Paths changed on HEAD since its merge-base with `dev`."""

    def git(*args: str) -> list[str]:
        out = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
            cwd=syn.REPO_ROOT,
        )
        return out.stdout.splitlines()

    base = git("merge-base", "HEAD", "dev")[0]
    return git("diff", "--name-only", f"{base}...HEAD")


def check_currency(env: e2.Environment, work: Work) -> dict:
    """`verify_currency` over the completed stages and every supplement stage."""
    reader = env.reader()
    pins = {k: v for k, v in COMPLETED_STAGES.items() if k != NOT_COVERED_BY_CURRENCY}
    for name in STAGE_NAMES:
        if work.stage_ref(f"supplement-{name}").exists():
            ref = syn.read_json(work.stage_ref(f"supplement-{name}"))
            pins[f"supplement-{name}"] = (ref["key"], ref["sha256"])
    real = {k: pins[k] for k in REAL_KINDS}
    first = e2.verify_currency(reader, {**real, "synthetic": pins["synthetic-study"]})
    reports = {**first["stages"], "synthetic-study": first["stages"]["synthetic"]}
    del reports["synthetic"]
    for label in pins.keys() - reports.keys():
        reports[label] = e2.verify_currency(reader, {"synthetic": pins[label]})[
            "stages"
        ]["synthetic"]
    reader.manifest(*COMPLETED_STAGES[NOT_COVERED_BY_CURRENCY])
    return {
        "stages": reports,
        "stale": sorted(
            k for k, r in reports.items() if r["stale"] or r["stale_upstream"]
        ),
        "not_covered_by_verify_currency": [NOT_COVERED_BY_CURRENCY],
    }


def collect_facts(
    env: e2.Environment, work: Work, stages: Mapping, stale: Sequence[str]
) -> dict:
    """Facts for `acceptance_matrix` from the published stages and the work directory."""
    study, reproduce, bench = stages["study"], stages["reproduce"], stages["benchmark"]
    fresh = syn.no_real_outcome_receipt(env, work)
    receipts = [
        s["no_real_outcome_receipt.json"] for s in (bench, study, reproduce)
    ] + [fresh]
    records = study["replicates.json"]
    folds = [f for r in records for f in r["E"]["folds"]]
    runtimes = [s["runtime.json"] for s in (bench, study, reproduce)]
    audit = reproduce["audit.json"]
    contract = env.read_repo_file(e2.CONTRACT_PATH)
    return {
        "receipt_flags": [r["real_outcome_file_opened"] for r in receipts],
        "ledger_before": syn.read_json(work.prepare_report)["ledger_count"],
        "ledger_after": len(e2.ledger.read_all(env.storage, env.protocol_id())),
        "check1_comparisons": audit["check1"]["comparisons"],
        "check1_label_mismatches": audit["check1"]["label_mismatches"],
        "check1_max_abs_difference": audit["check1"]["max_abs_difference"],
        "check2_comparisons": audit["check2"]["comparisons"],
        "check2_all_identical": audit["check2"]["all_identical"],
        "datasets": len(records),
        "fold_2022_equal": sum(r["E"]["fold_2022_equals_F"] is True for r in records),
        "max_training_column_mean": max(
            f["max_abs_training_column_mean"] for f in folds
        ),
        "min_training_sd": min(f["min_training_sd"] for f in folds),
        "calibration_mean_abs": {
            k: v["achieved_mean_abs"]
            for k, v in syn.read_json(work.calibration)["settings"].items()
        },
        "cpu_hours": sum(r["worker_cpu_hours"] for r in runtimes),
        "peak_rss_bytes": max(r["peak_rss_bytes_max"] for r in runtimes),
        "threads_verified": all(r["threads_verified"] for r in runtimes),
        "stale_stages": list(stale),
        "opened_files": sorted(
            {
                f
                for r in receipts
                for f in [
                    *r["this_process_storage_files_touched"],
                    *(r["structure_build_access"] or []),
                ]
            }
        ),
        "diff_paths": changed_paths(),
        "contract_sha256": sha256(contract),
    }


def run_summarize(
    env: e2.Environment, work: Work, *, dry: bool = False, **_unused
) -> dict:
    """Analysis tables, acceptance matrix and the summary stage."""
    from scripts.research import e2_supplement_analysis as ana  # lazy: pure analysis

    stages = {
        "study": _read_children(env, work, "supplement-study", STUDY_CHILDREN),
        "reproduce": _read_children(
            env,
            work,
            "supplement-reproduce",
            {"audit.json", "runtime.json", "no_real_outcome_receipt.json"},
        ),
        "benchmark": _read_children(
            env,
            work,
            "supplement-benchmark",
            {"runtime.json", "no_real_outcome_receipt.json"},
        ),
    }
    study = stages["study"]
    declaration = study["declaration.json"]
    published = _read_children(
        env, work, "supplement-declaration", {"declaration.json"}
    )["declaration.json"]
    if published != declaration:
        raise SystemExit(
            "refused: study declaration differs from the declaration stage"
        )
    built = ana.build_summary(
        study["replicates.json"],
        study["oracle.json"],
        declaration,
        syn.read_json(work.extras),
    )
    currency = check_currency(env, work)
    facts = collect_facts(env, work, stages, currency["stale"])
    matrix = acceptance_matrix(facts)
    all_passed = all(m["passed"] for m in matrix)
    work.tables.write_text(
        ana.render_markdown(built["summary"]) + "\n\n" + matrix_table(matrix) + "\n"
    )
    summary = {
        **built["summary"],
        "synthetic": True,
        "acceptance": {
            "passed": sum(m["passed"] for m in matrix),
            "total": len(matrix),
            "all_passed": all_passed,
        },
        "resources": {
            k: facts[k] for k in ("cpu_hours", "peak_rss_bytes", "threads_verified")
        },
        "currency": currency,
    }
    result = {"summary": summary, "matrix": matrix, "stage": None}
    if dry:
        return result
    pre = e2.preflight(env)
    result["stage"] = publish(
        env,
        work,
        "summary",
        pre,
        {
            "summary.json": summary,
            "scenario_summary.json": [
                {"synthetic": True, **s} for s in built["scenario_summary"]
            ],
            "receipt.json": {
                "synthetic": True,
                "matrix": matrix,
                "all_passed": all_passed,
            },
            "no_real_outcome_receipt.json": syn.no_real_outcome_receipt(env, work),
        },
        {"study_stage": syn.read_json(work.stage_ref("supplement-study"))},
    )
    return result


# ------------------------------------------------------------------ command line
HANDLERS = {
    "prepare": run_prepare,
    "benchmark": run_benchmark,
    "declare": run_declare,
    "run": run_study,
    "reproduce": run_reproduce,
    "summarize": run_summarize,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--lab-root", default=os.environ.get("CFB_LAB_LOCAL_ROOT"))
    parser.add_argument("--work-dir", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in HANDLERS:
        sub = commands.add_parser(name)
        sub.add_argument("--workers", type=int, default=MAX_WORKERS)
        sub.add_argument("--dry", action="store_true", help="publish nothing")
        if name == "prepare":
            sub.add_argument(
                "--calibration-draws",
                type=int,
                default=core.CALIBRATION_DRAWS,
                help="tests only",
            )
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
        env = syn.dry_env(env)
    try:
        result = HANDLERS[args.command](env, Work(Path(args.work_dir)), **options)
    except syn.BudgetExceededError as exc:
        print(f"STOPPED: {exc}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(syn.plain(result), indent=2))


if __name__ == "__main__":
    main()

"""E2 look 13 runner: preflight, declare, score, report (execution contract 2026-12-20).

    uv run python -m scripts.research.e2_look13 preflight --lab-root LAB --work-dir DIR
    uv run python -m scripts.research.e2_look13 declare --authorized --lab-root LAB --work-dir DIR
    uv run python -m scripts.research.e2_look13 score --authorized --lab-root LAB --work-dir DIR
    uv run python -m scripts.research.e2_look13 report --lab-root LAB --work-dir DIR

`preflight` is outcome-blind: it verifies the frozen pins, the 16 expected receipt
stages, the structure and calibration pins, derives the power disclosure from the
published supplement summary stage and publishes `e2-look13-preflight-<commit12>`.
It never calls an outcome or V5 loader. `declare --authorized` writes the committed
configuration. `score --authorized` verifies the declaration, appends ledger look 13
(family `v6_e2_matchup_interaction`, refusing unless exactly 12 earlier looks exist)
and only then calls the training-target, headline-target and V5 loaders; it refuses a
second completed scoring. `report` recomputes in memory, registers nothing and refuses
unless every output hash equals the registered one.

Every command reads the outside world through a `LookEnvironment`; only
`LookEnvironment.real` builds the production wiring. Tests and the rehearsal inject
fakes. Wall-clock time goes only to `runtime.json`, never into a hashed output.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from cks_picks_cfb.ratings_lab import e2_decisions as decisions
from cks_picks_cfb.ratings_lab import e2_layer, ledger
from cks_picks_cfb.ratings_lab import predictive_distributions as pl
from cks_picks_cfb.ratings_lab.artifacts import sha256
from scripts.research import e2_feasibility as e2
from scripts.research import e2_look13_scoring as scoring
from scripts.research import e2_supplement as supp
from scripts.research import e2_synthetic as syn
from scripts.research import simple_benchmarks as benchmarks
from scripts.research.replay_frozen_p3 import _verified_file

FAMILY = scoring.FAMILY
ARM = scoring.ARM
EXPECTED_LOOK = scoring.EXPECTED_LOOK
LOOKS_BEFORE = EXPECTED_LOOK - 1
RUNS = e2.RUNS
CONFIG_IN_REPO = "conf/research/offseason_2027/e2_look13.json"
CONFIG = ledger.REPO_ROOT / CONFIG_IN_REPO
CONTRACT_DOC = "docs/plans/2026-12-20/e2-look13-execution-contract.md"
RESULTS_DOC = "docs/plans/2026-12-19/e2-synthetic-supplement-results.md"
RESULTS_DOC_SHA256 = "640b9bcb6ad08b9bf20bdbfc1a6b43dfc8323acea0232439219abc39bcc27266"
SUPPLEMENT_CONTRACT = "docs/plans/2026-12-19/e2-synthetic-supplement-contract.md"
SUPPLEMENT_CONTRACT_COMMIT = "a832c16c"  # the contract was later amended by results
SUPPLEMENT_CONTRACT_SHA256 = (
    "8f0ea95d24b17ff45796bc91e552a7fa845aa5b7b4ec997f8f97dfebb3e777e0"
)
STRUCTURE_CONTENT_SHA256 = supp.STRUCTURE_CONTENT_SHA256
CALIBRATION_FILE_SHA256 = supp.CALIBRATION_FILE_SHA256
EXPECTED_HEADLINE_GAMES = e2.EXPECTED_HEADLINE_FBS_GAMES

LOOK13_MODULES = (
    "scripts/research/e2_look13_scoring.py",
    "scripts/research/e2_look13.py",
    "scripts/research/e2_look13_rehearsal.py",
)
MODULES = tuple(
    sorted(
        {
            *LOOK13_MODULES,
            *e2.DEPENDENCY_MODULES,
            *supp.SUPPLEMENT_MODULES,
            *syn.SYNTHETIC_MODULES,
            "src/cks_picks_cfb/ratings_lab/ledger.py",
            "src/cks_picks_cfb/ratings_lab/artifacts.py",
        }
    )
)

# Frozen by the feasibility contract (revision 2) and the look 13 execution contract.
CONSTANTS = {
    "family": FAMILY,
    "arm": ARM,
    "expected_look": EXPECTED_LOOK,
    "ledger_looks_before": LOOKS_BEFORE,
    "delta": decisions.DELTA,
    "tau_main": e2_layer.TAU_MAIN,
    "tau_interaction": e2_layer.TAU_INTERACTION,
    "holm_family": list(decisions.FAMILY),
    "season_tolerance": decisions.SEASON_TOLERANCE,
    "early_week_max": decisions.EARLY_WEEK_MAX,
    "feasibility_contract_sha256": e2.CONTRACT_SHA256,
    "headline_games": EXPECTED_HEADLINE_GAMES,
}

# ------------------------------------------------------------------ the 16 stages
_SUPPLEMENT_COMMIT = "5b4440cb9f5b"


def _supplement_stage(name: str, digest: str) -> tuple[str, str]:
    identity = f"e2-feasibility-synthetic-supplement-{name}-{_SUPPLEMENT_COMMIT}"
    return f"{RUNS}/{identity}/synthetic.json", digest


SUPPLEMENT_STAGES = {
    "supplement-benchmark": _supplement_stage(
        "benchmark",
        "b1824649dd5387d4c106bd673b00b41f946ae545777ac8df073827a350e3b2b5",
    ),
    "supplement-declaration": _supplement_stage(
        "declaration",
        "3db7bc7d9a27e94beef0f8afd76194df73db487a7aab6e874979be05ef8714d4",
    ),
    "supplement-study": _supplement_stage(
        "study",
        "3eddd4261e637d8b3987140de5c45df29eca21cefcb9aa4ca424096712c07cef",
    ),
    "supplement-reproduce": _supplement_stage(
        "reproduce",
        "f58e58ee2b9462c5edd7987e603d9615a6103e4e0b599a0a9360c0272deec7ce",
    ),
    "supplement-summary": _supplement_stage(
        "summary",
        "9dd9d9bd5c9e6706ee631051e677808e40f7a3550afa8211f2109293b3efd519",
    ),
}
EXPECTED_STAGES = {**supp.COMPLETED_STAGES, **SUPPLEMENT_STAGES}
EXPECTED_LABELS = tuple(EXPECTED_STAGES)
assert len(EXPECTED_LABELS) == 16
SUMMARY_PIN = e2.StagePin(
    *SUPPLEMENT_STAGES["supplement-summary"], frozenset({"summary.json"})
)
_SYNTHETIC_LABELS = tuple(
    label
    for label in EXPECTED_LABELS
    if label.startswith(("synthetic-", "supplement-")) and label != "synthetic-study"
)

PREFLIGHT_ALLOWLIST = frozenset(
    {
        "receipt.json",
        "stage_pins.json",
        "inputs.json",
        "currency.json",
        "exposure.json",
        "power_disclosure.json",
    }
)
UNGUARDED_CHILDREN = frozenset({"power_disclosure.json"})  # synthetic, flagged as such
EXPOSURE_STATEMENT = (
    "No outcome file, headline-outcome loader or V5 loader was touched; the power "
    "disclosure is derived from synthetic supplement receipts only."
)


class StageVerificationError(RuntimeError):
    """The expected receipt stages are not exactly the verified, current set."""


class DeclarationError(ValueError):
    """The declaration does not match the preflight, the constants, disk or HEAD."""


# ------------------------------------------------------------------ real loaders
def _require_registered(entry) -> None:
    """Outcome loaders run only for the registered look 13 ledger entry."""
    if not (
        isinstance(entry, Mapping)
        and entry.get("family") == FAMILY
        and entry.get("arm") == ARM
        and entry.get("look_count") == EXPECTED_LOOK
    ):
        raise PermissionError(
            "outcome loaders need the registered look 13 ledger entry; none given"
        )


def headline_game_keys(root: Path) -> pd.DataFrame:
    """`(season, game_id)` of the 2022-2025 FBS-FBS regular-season games; outcome-free.

    Mirrors the `e2.load_schedule` population rule and never reads a points column.
    """
    games = e2._read_pinned(
        root,
        e2.FEATURE_FRAME,
        columns=["season", "week", "game_id"],
        filters=[("season", "in", list(e2.SEASONS_HEADLINE))],
    )
    if games.game_id.duplicated().any():
        raise ValueError("game_id is not unique across the headline seasons")
    postseason = e2._regular_season_keys(root)  # the postseason list, despite the name
    games = games.loc[
        [
            (int(s), str(g)) not in postseason
            for s, g in zip(games.season, games.game_id)
        ]
    ]
    population = e2._read_pinned(
        root,
        benchmarks.GAME_POPULATION,
        columns=[
            "season",
            "week",
            "game_id",
            "home_classification",
            "away_classification",
        ],
    )
    games = games.merge(
        population, on=["season", "week", "game_id"], validate="one_to_one"
    )
    fbs = games.home_classification.eq("fbs") & games.away_classification.eq("fbs")
    keys = games.loc[fbs, ["season", "game_id"]]
    if len(keys) != EXPECTED_HEADLINE_GAMES:
        raise ValueError(
            f"expected {EXPECTED_HEADLINE_GAMES} headline games, found {len(keys)}"
        )
    return keys.sort_values(["season", "game_id"], ignore_index=True)


def load_headline_targets(root: Path, entry: Mapping) -> pd.DataFrame:
    """Final points of the 2022-2025 headline games; refuses unless look 13 is registered."""
    _require_registered(entry)
    keys = headline_game_keys(root)
    # Filtering on game_id alone is sound only because headline game_ids are unique;
    # the exact (season, game_id) join below still drops any cross-season match.
    frame = e2._read_pinned(
        root,
        e2.FEATURE_FRAME,
        columns=e2.TARGET_COLUMNS,
        filters=[
            ("season", "in", list(e2.SEASONS_HEADLINE)),
            ("game_id", "in", keys.game_id.tolist()),
        ],
    )
    frame = frame.merge(keys, on=["season", "game_id"], how="inner")
    if (
        len(frame) != EXPECTED_HEADLINE_GAMES
        or frame.duplicated(["season", "game_id"]).any()
    ):
        raise ValueError(
            f"expected {EXPECTED_HEADLINE_GAMES} headline games, found {len(frame)}"
        )
    return frame.sort_values(["season", "game_id"], ignore_index=True)


def load_v5_team_points(root: Path, entry: Mapping) -> pd.DataFrame:
    """Pinned V5 headline predictions (margin and total), the `actual` column excluded."""
    _require_registered(entry)
    path = _verified_file(root, benchmarks.V5_PINS["headline"])
    return pq.read_table(
        path, columns=["season", "game_id", "target", "prediction"]
    ).to_pandas()


# ------------------------------------------------------------------ environment
@dataclass(frozen=True)
class LookEnvironment:
    """Everything a look 13 command reads from the outside world, injected explicitly.

    `base` is the feasibility `Environment` (storage, lab root, commit, git, repo files,
    protocol id). `base_preflight(base)` is the frozen feasibility preflight;
    `structure_builder(base)` returns `(structure, report)`; `training_loader(root)`
    returns the 2018/2019/2021 targets; `headline_loader(root, entry)` and
    `v5_loader(root, entry)` return the headline targets and V5 predictions and are
    called only by `score` and `report`, after look 13 is registered.
    `headline_keys_loader(root)` returns the outcome-free headline game keys for
    preflight. `protocol_reader`
    reads protocol.yaml at a commit; `module_paths` and `repo_root` name the hashed
    modules; `clock` times `runtime.json` only.
    """

    base: e2.Environment
    config_path: Path
    work_dir: Path
    supplement_work_dir: Path
    repo_root: Path
    module_paths: tuple[str, ...]
    protocol_reader: Callable[[str], bytes]
    base_preflight: Callable[[e2.Environment], dict]
    structure_builder: Callable[[e2.Environment], tuple]
    training_loader: Callable[[Path], pd.DataFrame]
    headline_loader: Callable[[Path, Mapping], pd.DataFrame]
    v5_loader: Callable[[Path, Mapping], pd.DataFrame]
    headline_keys_loader: Callable[[Path], pd.DataFrame]
    clock: Callable[[], float] = time.perf_counter

    @classmethod
    def real(
        cls, lab_root: str | Path | None = None, work_dir: str | Path | None = None
    ) -> LookEnvironment:
        base = e2.Environment.real(lab_root)
        return cls(
            base=base,
            config_path=CONFIG,
            work_dir=Path(work_dir or base.lab_root / "work" / "e2-look13"),
            supplement_work_dir=base.lab_root / "work" / "e2-synthetic-supplement",
            repo_root=ledger.REPO_ROOT,
            module_paths=MODULES,
            protocol_reader=ledger.git_protocol_reader,
            base_preflight=e2.preflight,
            structure_builder=syn.build_structure,
            training_loader=e2.load_training_targets,
            headline_loader=load_headline_targets,
            v5_loader=load_v5_team_points,
            headline_keys_loader=headline_game_keys,
        )

    def module_hashes(self) -> dict[str, str]:
        hashes = e2.module_hashes(self.module_paths, self.repo_root)
        if missing := sorted(p for p, h in hashes.items() if h == "missing"):
            raise e2.PreflightError(f"hashed modules are missing: {missing}")
        return hashes

    def with_base(self, **changes) -> LookEnvironment:
        return replace(self, base=replace(self.base, **changes))


def stage_identity(name: str, commit: str) -> str:
    return f"e2-look13-{name}-{commit[:12]}"


def stage_key(name: str, commit: str) -> str:
    return f"{RUNS}/{stage_identity(name, commit)}/{name}.json"


def _json_bytes(value) -> bytes:
    return syn.canonical_bytes(syn.plain(value))


def _publish(
    env: LookEnvironment,
    name: str,
    commit: str,
    children: Mapping[str, bytes],
    metadata: Mapping,
):
    identity = stage_identity(name, commit)
    refs = [
        env.base.storage.write(key=f"{RUNS}/{identity}/{child}", data=data)
        for child, data in sorted(children.items())
    ]
    stage = env.base.storage.publish_stage(
        stage=name, identity=identity, children=refs, metadata=dict(metadata)
    )
    return stage, refs


def _finish(stage, refs) -> dict:
    return {
        "stage_key": stage.key,
        "stage_sha256": stage.sha256,
        "receipt_sha256": {c.key.rsplit("/", 1)[-1]: c.sha256 for c in refs},
    }


# ------------------------------------------------------------------ receipt verification
def verify_stages(
    env: LookEnvironment, stages: Mapping[str, tuple[str, str]] | None = None
) -> dict[str, dict]:
    """Explicitly verify the 16 expected stages by label; any deviation is a stop.

    The 11 completed feasibility stages (10 through `verify_currency`, plus the
    receipts-summary stage read through its hash-checked manifest) and the 5
    supplement stages. Raises on a missing, extra or silently skipped stage and on any
    stale stage. Returns label -> summary in the expected order.
    """
    pins = dict(EXPECTED_STAGES if stages is None else stages)
    missing = [label for label in EXPECTED_LABELS if label not in pins]
    extra = [label for label in pins if label not in EXPECTED_LABELS]
    if missing or extra:
        raise StageVerificationError(
            f"stage set differs: missing {missing}, extra {extra}"
        )
    reader = env.base.reader()
    root = env.repo_root
    first = e2.verify_currency(
        reader,
        {**{k: pins[k] for k in supp.REAL_KINDS}, "synthetic": pins["synthetic-study"]},
        repo_root=root,
    )
    reports = {**first["stages"], "synthetic-study": first["stages"].get("synthetic")}
    reports.pop("synthetic", None)
    for label in _SYNTHETIC_LABELS:
        single = e2.verify_currency(reader, {"synthetic": pins[label]}, repo_root=root)
        reports[label] = single["stages"].get("synthetic")
    summaries: dict[str, dict] = {}
    for label in EXPECTED_LABELS:
        key, digest = pins[label]
        if label == supp.NOT_COVERED_BY_CURRENCY:
            reader.manifest(key, digest)  # hash-checked against the pin
            summaries[label] = {"key": key, "sha256": digest, "check": "manifest"}
            continue
        report = reports.get(label)
        if report is None:
            raise StageVerificationError(
                f"stage {label} was skipped by the currency check"
            )
        upstream = report.get("stale_upstream") or []
        if report.get("stale") or upstream:
            raise StageVerificationError(
                f"stage {label} is stale: modules {report.get('changed_modules')}, "
                f"upstream {upstream}"
            )
        summaries[label] = {
            "key": key,
            "sha256": digest,
            "check": "currency",
            "stale": False,
        }
    if list(summaries) != list(EXPECTED_LABELS):
        raise StageVerificationError("verified stages differ from the expected set")
    return summaries


# ------------------------------------------------------------------ power disclosure
INTERACTION_LEVELS = ("0", "0.15", "0.25", "0.4", "0.8", "1.5")
ADDITIVE_LEVELS = ("0", "0.8", "1.2")
FITTED_F_EXPECTED = {  # supplement results, 2026-12-20 correction (percent, 1 decimal)
    "0": 45.7,
    "0.15": 32.7,
    "0.25": 19.2,
    "0.4": 4.9,
}
ADD_BLEND_F_EXPECTED = {"0": 0.0, "0.8": 0.20, "1.2": 33.9}
INTERPRETATION_RULE = (
    "Comparisons with the observed fitted adjustments 0.157 and 1.21 use the "
    "fixed-fold procedure F; prospective look 13 power, gate behavior and expected "
    "dispositions use the expanding-window procedure E. Additive 1.2 is a "
    "sensitivity scenario, not an estimate."
)
EARLY_WEEK_NOTE = (
    "Diagnostic only: the early-week stability finding changes no threshold and "
    "triggers no further synthetic study."
)


def _hypothesis(level: Mapping, key: str, fitted: str) -> dict:
    gates = level["gates"][key]
    return {
        "datasets": gates["datasets"],
        "support": gates["S_int" if key == "H_int" else "S_add"],
        "g_ge_delta": gates["g_ge_delta"],
        "L_gt_delta": gates["L_gt_delta"],
        "R_lt_delta": gates["R_lt_delta"],
        "unresolved": gates["unresolved"],
        "dispositions": gates.get("dispositions", gates.get("additive_labels")),
        "gate_cumulative": gates["cumulative"],
        "gate_individual": gates["individual"],
        "sole_failing": gates["sole_failing"],
        "interval_width": level["interval_width"][key],
        "coverage_conditional": level["oracle_conditional"][key],
        "coverage_unconditional": level["oracle_unconditional"][key],
        "fitted": level["fitted_rms"][fitted],
    }


def _early_week(level: Mapping, key: str) -> dict:
    gates = level["gates"][key]
    return {
        "individual": gates["individual"]["early_week"],
        "cumulative": gates["cumulative"]["early_week"],
        "sole_failing": gates["sole_failing"]["early_week"],
    }


def derive_power_disclosure(summary: Mapping) -> dict:
    """Deterministic power disclosure from the supplement summary (no timestamps).

    Procedure E carries prospective power, gate decomposition, dispositions, interval
    widths and coverage; procedure F carries the comparisons with the observed fitted
    adjustments. The values quoted in the supplement results correction are checked.
    """
    if summary["delta"] != decisions.DELTA:
        raise e2.PreflightError("supplement delta differs from the frozen delta")
    by_int, by_add = summary["by_interaction_level"], summary["by_additive_level"]
    f_interaction = {
        lvl: by_int[f"eq|{lvl}"]["F"]["fitted_rms"]["int_add"]["P_pooled_le_comparator"]
        for lvl in INTERACTION_LEVELS
    }
    f_additive = {
        lvl: by_add[lvl]["F"]["fitted_rms"]["add_blend"]["P_pooled_ge_comparator"]
        for lvl in ADDITIVE_LEVELS
    }
    for lvl, pct in FITTED_F_EXPECTED.items():
        if round(f_interaction[lvl]["p"] * 100, 1) != pct:
            raise e2.PreflightError(
                f"F fitted-RMS comparison at {lvl} differs from the results"
            )
    for lvl in ("0.8", "1.5"):
        if f_interaction[lvl]["k"] != 0 or f_interaction[lvl]["n"] != 2800:
            raise e2.PreflightError(
                f"F fitted-RMS comparison at {lvl} is not 0 of 2800"
            )
    if f_additive["0"]["k"] != 0 or round(f_additive["0.8"]["p"] * 100, 2) != 0.20:
        raise e2.PreflightError("F add-blend comparison differs from the results")
    if round(f_additive["1.2"]["p"] * 100, 1) != ADD_BLEND_F_EXPECTED["1.2"]:
        raise e2.PreflightError(
            "F add-blend comparison at 1.2 differs from the results"
        )
    e_interaction = {
        lvl: _hypothesis(by_int[f"eq|{lvl}"]["E"], "H_int", "int_add")
        for lvl in INTERACTION_LEVELS
    }
    e_additive = {
        lvl: {
            **_hypothesis(by_add[lvl]["E"], "H_add", "add_blend"),
            "sensitivity": bool(by_add[lvl]["sensitivity"]),
            "label": "sensitivity scenario, not an estimate"
            if by_add[lvl]["sensitivity"]
            else "pooled additive level",
        }
        for lvl in ADDITIVE_LEVELS
    }
    return {
        "synthetic": True,
        "interpretation_rule": INTERPRETATION_RULE,
        "delta": summary["delta"],
        "comparators": summary["comparators"],
        "datasets": summary["datasets"],
        "procedure_E": {
            "interaction_by_injected_rms": e_interaction,
            "additive_by_injected_rms": e_additive,
        },
        "procedure_F": {
            "P_fitted_int_add_le_comparator_by_injected_rms": f_interaction,
            "P_fitted_add_blend_ge_comparator_by_injected_rms": f_additive,
        },
        "early_week_stability": {
            "diagnostic_only": True,
            "note": EARLY_WEEK_NOTE,
            "interaction_E": {
                lvl: _early_week(by_int[f"eq|{lvl}"]["E"], "H_int")
                for lvl in INTERACTION_LEVELS
            },
            "additive_E": {
                lvl: _early_week(by_add[lvl]["E"], "H_add") for lvl in ADDITIVE_LEVELS
            },
            "early_signal_share": summary["mechanism"]["early_signal_share"],
        },
    }


def power_disclosure(reader: e2.SelectiveStageReader) -> dict:
    summary = json.loads(reader.child(SUMMARY_PIN, "summary.json"))
    return derive_power_disclosure(summary)


# ------------------------------------------------------------------ ledger
def _earlier_looks(env: LookEnvironment) -> list[dict]:
    return ledger.read_all(env.base.storage, env.base.protocol_id())


def _check_ledger_before(looks: list[dict]) -> None:
    if len(looks) != LOOKS_BEFORE or any(e["family"] == FAMILY for e in looks):
        raise e2.PreflightError(
            f"ledger must hold exactly {LOOKS_BEFORE} earlier looks and none of "
            f"{FAMILY}; found {len(looks)}"
        )


# ------------------------------------------------------------------ preflight
def _key_set(frame: pd.DataFrame) -> set[tuple[int, str]]:
    return {(int(s), str(g)) for s, g in zip(frame.season, frame.game_id)}


def preflight(env: LookEnvironment) -> dict:
    """Outcome-blind, deterministic; publishes `e2-look13-preflight-<commit12>`."""
    base = env.base
    commit = base.commit()
    pre = env.base_preflight(base)
    looks = _earlier_looks(env)
    _check_ledger_before(looks)
    documents = {
        RESULTS_DOC: sha256(base.read_repo_file(RESULTS_DOC)),
        SUPPLEMENT_CONTRACT: sha256(
            base.git_show(f"{SUPPLEMENT_CONTRACT_COMMIT}:{SUPPLEMENT_CONTRACT}")
        ),
        CONTRACT_DOC: sha256(base.read_repo_file(CONTRACT_DOC)),
    }
    if documents[RESULTS_DOC] != RESULTS_DOC_SHA256:
        raise e2.PreflightError("supplement results document differs from its pin")
    if documents[SUPPLEMENT_CONTRACT] != SUPPLEMENT_CONTRACT_SHA256:
        raise e2.PreflightError("supplement contract differs from its pin")
    if pre["contract"]["sha256"] != e2.CONTRACT_SHA256:
        raise e2.PreflightError("feasibility contract SHA-256 differs from the pin")
    stages = verify_stages(env)
    structure, _ = env.structure_builder(base)
    if structure.sha256 != STRUCTURE_CONTENT_SHA256:
        raise e2.PreflightError("structure content SHA-256 differs from the pin")
    calibration = env.supplement_work_dir / "calibration.json"
    calibration_sha = syn.file_sha256(calibration)
    if calibration_sha != CALIBRATION_FILE_SHA256:
        raise e2.PreflightError("calibration file SHA-256 differs from the pin")
    power = power_disclosure(base.reader())
    modules = env.module_hashes()
    log = getattr(base.storage.output, "log", [])
    touched = {key.rsplit("/", 1)[-1] for _, key in log}
    if opened := sorted(e2.PROHIBITED_CHILDREN & touched):
        raise e2.StageAccessError(f"prohibited files were opened: {opened}")
    pins = {label: {"key": k, "sha256": s} for label, (k, s) in EXPECTED_STAGES.items()}
    keys = env.headline_keys_loader(base.lab_root)
    headline = structure.table.loc[
        structure.table.season.isin(e2.SEASONS_HEADLINE), ["season", "game_id"]
    ].drop_duplicates()
    if _key_set(keys) != _key_set(headline):
        raise e2.PreflightError("headline game keys differ from the structure's")
    key_bytes = "\n".join(f"{s},{g}" for s, g in sorted(_key_set(keys))).encode()
    inputs = {
        "headline_games": len(keys),
        "headline_keys_sha256": sha256(key_bytes),
        "structure_content_sha256": structure.sha256,
        "calibration_file_sha256": calibration_sha,
        "supplement_summary_stage_sha256": SUMMARY_PIN.sha256,
        **{f"document:{path}": digest for path, digest in documents.items()},
    }
    receipts = {
        "receipt.json": {
            "commit": commit,
            "contract": pre["contract"],
            "review_pin": pre["review_pin"],
            "ledger_count": len(looks),
            "stages_verified": list(stages),
            "constants": CONSTANTS,
        },
        "stage_pins.json": pins,
        "inputs.json": inputs,
        "currency.json": stages,
        "exposure.json": {
            "statement": EXPOSURE_STATEMENT,
            "prohibited_files_opened": False,
            "headline_loader_called": False,
            "v5_loader_called": False,
            "ledger_looks": len(looks),
        },
        "power_disclosure.json": power,
    }
    if unlisted := sorted(set(receipts) - PREFLIGHT_ALLOWLIST):
        raise e2.ExportRefusedError(f"children not on the allowlist: {unlisted}")
    for name, value in receipts.items():
        if name not in UNGUARDED_CHILDREN:
            e2.assert_e2_guard(value)
    metadata = {
        "commit": commit,
        "module_sha256": modules,
        "stages": pins,
        "input_sha256": inputs,
        "constants": CONSTANTS,
    }
    stage, refs = _publish(
        env,
        "preflight",
        commit,
        {n: _json_bytes(v) for n, v in receipts.items()},
        metadata,
    )
    syn.write_json(
        env.work_dir / "preflight_stage.json",
        {"key": stage.key, "sha256": stage.sha256},
    )
    return _finish(stage, refs)


# ------------------------------------------------------------------ declaration
def build_config(stage: Mapping[str, str], meta: Mapping) -> dict:
    """The declaration: everything `score` holds fixed."""
    return {
        "family": FAMILY,
        "arm": ARM,
        "expected_look": EXPECTED_LOOK,
        "preflight_stage": dict(stage),
        "stages": meta["stages"],
        "modules": meta["module_sha256"],
        "inputs": meta["input_sha256"],
        "constants": meta["constants"],
    }


def _verify_preflight(env: LookEnvironment, payload: Mapping) -> None:
    """The preflight stage still describes the code, constants and receipts at HEAD."""
    meta = payload["metadata"]
    expected_pins = {
        label: {"key": k, "sha256": s} for label, (k, s) in EXPECTED_STAGES.items()
    }
    if meta["constants"] != json.loads(_json_bytes(CONSTANTS)):
        raise DeclarationError("preflight constants differ from the frozen constants")
    if meta["stages"] != expected_pins:
        raise DeclarationError("preflight stage pins differ from the expected stages")
    verify_stages(env)


def declare(
    env: LookEnvironment, preflight_key: str | None = None, *, authorized: bool = False
) -> dict:
    """Write the config from a verified preflight stage; registers and computes nothing."""
    if not authorized:
        raise PermissionError("declare needs --authorized: the owner has not approved")
    key = preflight_key or stage_key("preflight", env.base.commit())
    ref, payload = benchmarks.load_stage(env.base.storage, key)
    _verify_preflight(env, payload)
    _check_ledger_before(_earlier_looks(env))
    if payload["metadata"]["module_sha256"] != env.module_hashes():
        raise DeclarationError("module hashes changed since the preflight")
    config = build_config({"key": ref.key, "sha256": ref.sha256}, payload["metadata"])
    env.config_path.parent.mkdir(parents=True, exist_ok=True)
    env.config_path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n")
    return config


def load_config(env: LookEnvironment) -> dict:
    if not env.config_path.exists():
        raise DeclarationError(
            f"missing {env.config_path}: the declaration is not written"
        )
    return json.loads(env.config_path.read_text())


def _at_head(env: LookEnvironment, path: str) -> bytes:
    """The bytes of `path` at HEAD; absent at HEAD means not committed."""
    try:
        return env.base.git_show(f"HEAD:{path}")
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        raise DeclarationError(f"{path} is not committed at HEAD") from exc


def check_declaration(env: LookEnvironment, config: dict, payload: Mapping) -> None:
    """Committed config, preflight, constants, stages, disk modules and HEAD all agree."""
    committed = _at_head(env, CONFIG_IN_REPO)
    if committed != env.config_path.read_bytes():
        raise DeclarationError("the declaration is not committed at HEAD")
    if config != build_config(config["preflight_stage"], payload["metadata"]):
        raise DeclarationError("the declaration differs from the preflight stage")
    _verify_preflight(env, payload)
    disk = env.module_hashes()
    if set(config["modules"]) != set(disk):
        raise DeclarationError("declared modules differ from the hashed module set")
    for path, digest in disk.items():
        head = sha256(_at_head(env, path))
        if not digest == config["modules"][path] == head:
            raise DeclarationError(f"module SHA-256 mismatch for {path}")


# ------------------------------------------------------------------ registration
def register_look(env: LookEnvironment, config: dict, *, report: bool) -> dict:
    """Append ledger look 13 or resume the identical registered one.

    Refuses unless exactly twelve earlier looks exist; runs before any outcome loader.
    """
    commit, storage = env.base.commit(), env.base.storage
    pid = env.base.protocol_id()
    looks = ledger.read_all(storage, pid)
    family = [e for e in looks if e["family"] == FAMILY]
    if report and not family:
        raise ValueError(f"{FAMILY} has no registered look; report registers none")
    run_id = stage_identity("scoring", commit)
    declared = {
        "outputs": list(scoring.OUTPUT_NAMES),
        "output_prefix": f"{RUNS}/{run_id}/",
        "preflight_stage": config["preflight_stage"],
        "stages": config["stages"],
        "module_sha256": config["modules"],
        "input_sha256": config["inputs"],
        "constants": config["constants"],
    }
    pl.assert_no_candidate_metric_keys(declared)
    e2.assert_e2_guard(declared)
    if not family:
        if len(looks) != LOOKS_BEFORE:
            raise ValueError(
                f"Expected {LOOKS_BEFORE} earlier ledger looks, found {len(looks)}"
            )
        protocol_bytes = env.protocol_reader(commit)
        ledger.append(
            storage,
            ledger.LedgerEntry(
                run_id=run_id,
                commit=commit,
                protocol_hash=sha256(protocol_bytes),
                family=FAMILY,
                arm=ARM,
                look_count=EXPECTED_LOOK,
                protocol_id=pid,
                metadata=declared,
            ),
            protocol_reader=env.protocol_reader,
        )
        family = [e for e in ledger.read_all(storage, pid) if e["family"] == FAMILY]
    if len(family) != 1:
        raise ValueError(f"{FAMILY} has {len(family)} looks; expected exactly one")
    (entry,) = family
    if (entry["run_id"], entry["commit"], entry["metadata"]) != (
        run_id,
        commit,
        json.loads(_json_bytes(declared)),
    ):
        raise ValueError(
            f"Registered look {entry['run_id']} differs from this commit and "
            "declaration; refusing to resume"
        )
    return entry


# ------------------------------------------------------------------ the look
def _load_outputs(env: LookEnvironment, structure, entry: Mapping) -> dict[str, bytes]:
    """Call the outcome loaders (look 13 registered) and score; returns output bytes."""
    root = env.base.lab_root
    training = env.training_loader(root)
    headline = env.headline_loader(root, entry)
    v5 = env.v5_loader(root, entry)
    y = scoring.build_outcome_vector(structure, training, headline)
    v5_team = scoring.align_v5_team_points(structure, v5)
    return scoring.serialize_outputs(scoring.compute_look(structure, y, v5_team))


def run(env: LookEnvironment, *, report: bool) -> dict:
    """The one look (`score`), or the verified recomputation of it (`report`)."""
    started = env.clock()
    commit, storage = env.base.commit(), env.base.storage
    config = load_config(env)
    _, payload = benchmarks.load_stage(
        storage, config["preflight_stage"]["key"], config["preflight_stage"]["sha256"]
    )
    check_declaration(env, config, payload)
    structure, _ = env.structure_builder(env.base)
    if structure.sha256 != STRUCTURE_CONTENT_SHA256:
        raise DeclarationError("structure content SHA-256 differs from the pin")
    entry = register_look(env, config, report=report)  # before any outcome loader
    prefix = entry["metadata"]["output_prefix"]
    try:
        registered = benchmarks.load_stage(storage, f"{prefix}scoring.json")
    except FileNotFoundError:
        registered = None
    if report and registered is None:
        raise ValueError(
            f"{entry['run_id']} has no completed scoring; report needs a score"
        )
    if not report and registered is not None:
        raise ValueError(f"{entry['run_id']} is complete; a second scoring is refused")
    outputs = _load_outputs(env, structure, entry)
    hashes = {name: sha256(data) for name, data in outputs.items()}
    decision = json.loads(outputs["decision.json"])
    metadata = {
        "ledger_entry": entry,
        "commit": commit,
        "preflight_stage": config["preflight_stage"],
        "output_sha256": hashes,
    }
    receipt = {
        "run_id": entry["run_id"],
        "commit": commit,
        "look_count": entry["look_count"],
        "decision": decision,
        "output_sha256": hashes,
    }
    if report:
        stage_ref, stage_payload = registered
        stored = {
            c["key"].rsplit("/", 1)[-1]: c["sha256"] for c in stage_payload["children"]
        }
        differing = sorted(
            n for n in {*stored, *hashes} if stored.get(n) != hashes.get(n)
        )
        if differing or stage_payload["metadata"] != json.loads(_json_bytes(metadata)):
            raise ValueError(
                f"report does not reproduce the registered outputs: {differing or 'metadata'}"
            )
        return {
            **receipt,
            "reproduced": True,
            "scoring_stage": {"key": stage_ref.key, "sha256": stage_ref.sha256},
        }
    refs = [
        storage.write(key=f"{prefix}{name}", data=outputs[name])
        for name in scoring.OUTPUT_NAMES
    ]
    stage = storage.publish_stage(
        stage="scoring", identity=entry["run_id"], children=refs, metadata=metadata
    )
    runtime = storage.write(
        key=f"{prefix}runtime.json",
        data=_json_bytes({"command": "score", "wall_seconds": env.clock() - started}),
    )
    return {
        **receipt,
        "scoring_stage": {"key": stage.key, "sha256": stage.sha256},
        "runtime": {"key": runtime.key, "sha256": runtime.sha256},
    }


def score(env: LookEnvironment, *, authorized: bool = False) -> dict:
    """Register look 13 and score; refuses without `authorized` and a second scoring."""
    if not authorized:
        raise PermissionError("score needs --authorized: the owner has not approved")
    return run(env, report=False)


def report(env: LookEnvironment) -> dict:
    """Recompute the registered run and verify every output hash; registers no look."""
    return run(env, report=True)


# ------------------------------------------------------------------ command line
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--lab-root", default=os.environ.get("CFB_LAB_LOCAL_ROOT"))
    parser.add_argument("--work-dir")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "preflight", help="outcome-blind pins, stages and power disclosure"
    )
    commands.add_parser("report", help="recompute and verify every output hash")
    for name in ("declare", "score"):
        sub = commands.add_parser(name)
        sub.add_argument("--authorized", action="store_true")
    commands.choices["declare"].add_argument("--preflight-stage")
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command in ("declare", "score") and not args.authorized:
        parser.error(f"{args.command} requires --authorized")
    if not args.lab_root:
        parser.error("--lab-root is required (or set CFB_LAB_LOCAL_ROOT)")
    os.environ["CFB_LAB_LOCAL_ROOT"] = args.lab_root
    env = LookEnvironment.real(args.lab_root, args.work_dir)
    if args.command == "preflight":
        result = preflight(env)
    elif args.command == "declare":
        result = declare(env, args.preflight_stage, authorized=True)
    elif args.command == "score":
        result = score(env, authorized=True)
    else:
        result = report(env)
    print(json.dumps(syn.plain(result), indent=2))


if __name__ == "__main__":
    main()

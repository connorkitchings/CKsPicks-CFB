"""The five amendment 25 descriptive tables, from the stored result bundle only.

A readout under amendment 20: it retrieves nothing, fits nothing, decides nothing and
neither reads nor writes the ledger. Every result file is checked against the scoring
receipt, and the registered MAEs, gains and intervals are reproduced exactly from
`scored_games.parquet` before any subset is taken.

Outputs under `ratings-lab/v1/readouts/phase-f-readout-<commit>/` (`tables.json`,
`receipt.json`) with one entry in the readout register. Every object is create-once, so a
second run must reproduce the stored bytes or it is refused.

Messages name files, tables and statistics, never a value.
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable, Mapping
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.ratings_lab import scoring
from cks_picks_cfb.ratings_lab.artifacts import ResearchStorage, sha256
from scripts.research import phase_f_execution as execution
from scripts.research import phase_f_machinery as machinery

READOUTS = "ratings-lab/v1/readouts"
REGISTER = f"{READOUTS}/register"
CLAUSE = "protocol amendment 20 (descriptive readout)"
TABLES_SCHEMA = "phase_f_readout_tables_v1"
RECEIPT_SCHEMA = "phase_f_readout_receipt_v1"
MODELS = (*machinery.CANDIDATES, machinery.CONTROL)
_DEFINED = {d["table"]: d for d in machinery.READOUT_DEFINITIONS}
#: Table 1: gate-v2 passing games of these weeks, and every game of the others.
SERVED_GATE_WEEKS, SERVED_GATE_GAMES = (7, 8), 111
SERVED_WHOLE_WEEKS = (13, 14)
NEUTRAL_GAMES_BY_WEEK = {9: 2, 10: 1, 14: 5, 15: 1}
COMMAND = (
    "uv run python scripts/ops/run_scoped.py --scope offline -- uv run python -m "
    "scripts.research.phase_f_cli readout --declaration <declaration> "
    "--lab-root <lab-root>"
)

Emit = Callable[[str, str | None], None]
lab_storage = execution.lab_storage


# ------------------------------------------------------------------ inputs
def load_bundle(storage: ResearchStorage, run_id: str) -> tuple[dict, dict, bytes]:
    """(receipt, result file bytes, receipt bytes) of a completed run; a run without a
    receipt, or with a file that differs from it, is refused."""
    execution.verify_receipt(storage, run_id)
    base = f"{execution.ROOT}/{run_id}"
    raw = storage.output.read(f"{base}/scoring.json")
    receipt = json.loads(raw)
    files = {n: storage.output.read(f"{base}/{n}") for n in execution.RESULT_FILES}
    if receipt["run_id"] != run_id or any(
        sha256(data) != receipt["files"][n] for n, data in files.items()
    ):
        raise machinery.PhaseFError("the result bundle differs from its receipt")
    return receipt, files, raw


def _errors(frame: pd.DataFrame, model: str, target: str) -> np.ndarray:
    sign = -1 if target == "margin" else 1
    actual = (frame.home_points + sign * frame.away_points).to_numpy(float)
    return np.abs(frame[f"{model}_{target}"].to_numpy(float) - actual)


def _index(frame: pd.DataFrame, spec: Mapping):
    blocks = (frame.season * 100 + frame.week).to_numpy()
    return blocks, scoring.block_index_matrix(blocks, spec["replicates"], spec["seed"])


def reproduce(frame: pd.DataFrame, decisions: Mapping, spec: Mapping) -> list[str]:
    """Recompute every registered MAE, gain and interval the tables overlap; refuse
    unless each is exactly equal. Returns the reproduced keys."""
    blocks, index = _index(frame, spec)
    keys = []
    for model in MODELS:
        for target in machinery.POINT_TARGETS:
            key = f"{model}_{target}"
            v5, own = _errors(frame, "v5", target), _errors(frame, model, target)
            gain = machinery._gain(v5 - own, blocks, index)
            got = [{"v5": float(v5.mean()), model: float(own.mean())}, gain]
            registered = [
                decisions["gates"][key]["pooled_mae"],
                {k: decisions["hypotheses"][key][k] for k in gain},
            ]
            # text comparison: exact floats, and a stored NaN equals itself
            if json.dumps(got, sort_keys=True) != json.dumps(
                registered, sort_keys=True
            ):
                raise machinery.PhaseFError(
                    f"the registered {key} is not reproduced from the stored games"
                )
            keys.append(key)
    return keys


def _served_gate_ids(
    frame: pd.DataFrame, repo_root: Path, registration: machinery.Registration
) -> tuple[set[int], list[dict]]:
    """Passing gate-v2 games of Weeks 7 and 8, after both evidence files match their
    registered hashes."""
    raw = [
        machinery._registered_file(repo_root, path, digest)
        for path, digest in registration.served_equality_evidence
    ]
    ids = {
        int(g["game_id"])
        for g in json.loads(raw[0])["games"]
        if g["pass"] and g["week"] in SERVED_GATE_WEEKS
    }
    scored = frame.loc[frame.week.isin(SERVED_GATE_WEEKS), "game_id"]
    if len(ids) != SERVED_GATE_GAMES or not ids <= set(scored):
        raise machinery.PhaseFError(
            "the served-equality gate games differ from the registered set"
        )
    evidence = [
        {"path": path, "sha256": digest}
        for path, digest in registration.served_equality_evidence
    ]
    return ids, evidence


# ------------------------------------------------------------------ tables
def _rows(
    frame: pd.DataFrame, spec: Mapping, *, interval: bool, decimals: int | None = None
) -> list[dict]:
    blocks, index = _index(frame, spec)
    rows = []
    for model in MODELS:
        for target in machinery.POINT_TARGETS:
            v5, own = _errors(frame, "v5", target), _errors(frame, model, target)
            values = {
                "v5_mae": float(v5.mean()),
                "model_mae": float(own.mean()),
                "mean_gain": float((v5 - own).mean()),
            }
            if decimals is not None:
                values = {k: round(v, decimals) for k, v in values.items()}
            rows.append(
                {
                    "model": model,
                    "target": target,
                    "games": len(frame),
                    "blocks": len(index.blocks),
                    **values,
                    "ci95": scoring.block_bootstrap(v5 - own, blocks, index)["ci95"]
                    if interval
                    else None,
                }
            )
    return rows


def build_tables(
    frame: pd.DataFrame,
    spec: Mapping,
    served_ids: set[int],
    registration: machinery.Registration,
) -> dict:
    """The five registered tables; a subset of the wrong size is refused."""
    served = frame.game_id.isin(served_ids) | frame.week.isin(SERVED_WHOLE_WEEKS)
    listed = frame.game_id.isin(_DEFINED["without_listed_games"]["excluded_game_ids"])
    neutral = frame.neutral_site.astype(bool)
    by_week = {int(w): int(n) for w, n in frame[neutral].week.value_counts().items()}
    if by_week != NEUTRAL_GAMES_BY_WEEK:
        raise machinery.PhaseFError("neutral-site games differ from the registration")
    tables = {}
    for name, mask in (
        ("v5_verified_as_served", served),
        ("without_listed_games", ~listed),
        ("without_neutral_site", ~neutral),
        ("neutral_site_only", neutral),
    ):
        if int(mask.sum()) != _DEFINED[name]["games"]:
            raise machinery.PhaseFError(f"{name} does not hold its registered games")
        interval = _DEFINED[name]["interval"] is not None
        tables[name] = _rows(
            frame.loc[mask],
            spec,
            interval=interval,
            decimals=None if interval else 1,
        )
    tables["each_week"] = [
        {"week": week, **row}
        for week in registration.weeks
        for row in _rows(frame.loc[frame.week.eq(week)], spec, interval=False)
    ]
    return tables


# ------------------------------------------------------------------ run
def _create_once(storage: ResearchStorage, key: str, data: bytes) -> str:
    try:
        return storage.write(key=key, data=data).sha256
    except ValueError:
        raise machinery.PhaseFError(f"stored {key} differs from this run") from None


def _register(storage: ResearchStorage, entry: dict) -> None:
    """Append to the readout register chain unless this exact receipt is in it."""
    chain = [
        p.read_bytes() for p in sorted((storage.output.root / REGISTER).glob("*.json"))
    ]
    if any(json.loads(e)["receipt_sha256"] == entry["receipt_sha256"] for e in chain):
        return
    entry = {
        **entry,
        "sequence": len(chain) + 1,
        "previous_entry_sha256": sha256(chain[-1]) if chain else None,
    }
    _create_once(
        storage,
        f"{REGISTER}/{entry['sequence']:06d}.json",
        execution._json(entry) + b"\n",
    )


def run(
    declaration_path: str | Path,
    repo_root: str | Path,
    storage: ResearchStorage,
    *,
    registration: machinery.Registration = machinery.REGISTERED,
    emit: Emit = lambda stage, digest: None,
) -> dict:
    """Write, or reproduce byte for byte, the readout of the completed run of this
    committed declaration. Returns the readout id and hashes."""
    try:
        return _run(declaration_path, repo_root, storage, registration, emit)
    except machinery.PhaseFError:
        raise
    except Exception as error:  # a library message could carry a value
        raise machinery.PhaseFError(f"readout failed: {type(error).__name__}") from None


def _run(declaration_path, repo_root, storage, registration, emit) -> dict:
    root = Path(repo_root)
    # a clean tree, so the recorded commit is the code and the definitions that ran
    declared = machinery.require_committed(root, Path(declaration_path))
    commit = execution._git(root, "rev-parse", "HEAD").decode().strip()
    declaration = json.loads(declared)
    # amendment 20 (a): the tables were declared before the look
    if declaration.get("readouts") != json.loads(
        json.dumps(machinery.READOUT_DEFINITIONS)
    ):
        raise machinery.PhaseFError("the declared tables differ from this code's")
    run_id = machinery.run_id(declaration)
    receipt, files, receipt_raw = load_bundle(storage, run_id)
    if receipt["declaration_sha256"] != sha256(declared):
        raise machinery.PhaseFError("the declaration differs from the one scored")
    spec = receipt["spec"]
    if spec != json.loads(json.dumps(registration.spec.to_dict())):
        raise machinery.PhaseFError("the scored spec differs from the registration")
    frame = pd.read_parquet(io.BytesIO(files["scored_games.parquet"]))
    machinery.require_registered_population(frame, registration)
    if frame.game_id.duplicated().any() or frame.neutral_site.isna().any():
        raise machinery.PhaseFError("the scored games are repeated or unidentified")
    served_ids, evidence = _served_gate_ids(frame, root, registration)
    emit("readout_inputs_verified", sha256(receipt_raw))

    reproduced = reproduce(frame, json.loads(files["decisions.json"]), spec)
    emit("readout_anchors_reproduced", None)

    readout_id = f"phase-f-readout-{commit[:12]}"
    statement = (
        "Descriptive readout produced after the registered look (ledger look "
        f"{receipt['look_count']}). It fits nothing, tests no new hypothesis and "
        "changes no decision or disposition."
    )
    tables = (
        execution._json(
            {
                "schema": TABLES_SCHEMA,
                "statement": statement,
                "tables": build_tables(frame, spec, served_ids, registration),
            }
        )
        + b"\n"
    )
    output_receipt = (
        execution._json(
            {
                "schema": RECEIPT_SCHEMA,
                "readout_id": readout_id,
                "clause": CLAUSE,
                "statement": statement,
                "code_commit": commit,
                "command": COMMAND,
                "inputs": {
                    "run_id": run_id,
                    "declaration_sha256": sha256(declared),
                    "scoring_receipt_sha256": sha256(receipt_raw),
                    "result_files": receipt["files"],
                    "served_equality_evidence": evidence,
                },
                "anchors_reproduced": reproduced,
                "outputs": {
                    "tables.json": {"sha256": sha256(tables), "size": len(tables)}
                },
            }
        )
        + b"\n"
    )
    base = f"{READOUTS}/{readout_id}"
    tables_sha = _create_once(storage, f"{base}/tables.json", tables)
    emit("readout_tables", tables_sha)
    receipt_sha = _create_once(storage, f"{base}/receipt.json", output_receipt)
    _register(
        storage,
        {
            "schema_version": "readout_register_entry_v1",
            "readout_id": readout_id,
            "clause": CLAUSE,
            "code_commit": commit,
            "receipt_key": f"{base}/receipt.json",
            "receipt_sha256": receipt_sha,
        },
    )
    emit("readout_receipt", receipt_sha)
    return {
        "readout_id": readout_id,
        "tables_sha256": tables_sha,
        "receipt_sha256": receipt_sha,
    }

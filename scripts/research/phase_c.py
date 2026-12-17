"""Local-only Phase C power ratings. Only score may open a new ledger look."""

import argparse
import json
import os
from pathlib import Path

import numpy as np
import yaml

from cks_picks_cfb.ratings_lab import ledger
from cks_picks_cfb.ratings_lab.artifacts import canonical_json, sha256
from scripts.research import phase_c_inputs as inputs
from scripts.research import phase_c_ratings as ratings
from scripts.research import phase_c_scorecard as scorecard
from scripts.research import simple_benchmarks as bench
from scripts.research.repeatable_signals import _json
from scripts.research.success_rate_ridge import _exists

FAMILY = "v6_phase_c_ratings"
EXPECTED_LOOK = 10
CONFIG = ledger.REPO_ROOT / "conf/research/offseason_2027/phase_c.json"
CONTRACT = "docs/plans/2026-12-17/phase-c-power-ratings.md"
SEED = 20260928
DRAWS = 200
MODULES = (
    "scripts/research/phase_c.py",
    "scripts/research/phase_c_inputs.py",
    "scripts/research/phase_c_ratings.py",
    "scripts/research/phase_c_scorecard.py",
    "scripts/research/simple_benchmarks.py",
    "scripts/research/simple_benchmark_models.py",
    "scripts/research/f3_possession.py",
    "scripts/research/repeatable_signals.py",
    "scripts/research/success_rate_ridge.py",
    "src/cks_picks_cfb/ratings_lab/artifacts.py",
    "src/cks_picks_cfb/ratings_lab/ledger.py",
    "src/cks_picks_cfb/ratings_lab/multiple_comparisons.py",
    "src/cks_picks_cfb/ratings_lab/scoring.py",
    "scripts/research/expected_score_selection.py",
    "scripts/research/replay_frozen_p3.py",
    "scripts/research/pooled_team_score_totals.py",
    "scripts/research/verify_v5_total_replay.py",
    "src/cks_picks_cfb/ratings_lab/reanchoring.py",
    "conf/research/offseason_2027/p3_reference.json",
    ledger.PROTOCOL_PATH,
)


def pins(root):
    return {
        "modules": {key: bench._file_sha256(ledger.REPO_ROOT / key) for key in MODULES},
        "inputs": inputs.pins(root),
    }


def _snapshots(frame, hashes, commit):
    table = frame.copy()
    table.attrs.clear()
    if table.duplicated(["arm", "season", "week", "team_id"]).any():
        raise ValueError("Duplicate team rating")
    keys = ["season", "week", "arm"]
    table["reference_sha256"] = table.groupby(keys).team_id.transform(
        lambda ids: sha256(canonical_json(sorted(map(str, ids))))
    )
    table["schema_version"] = "team_power_rating_v1"
    table["producer"] = FAMILY
    table["commit"] = commit
    for key in ("modules", "inputs"):
        table[f"{key}_sha256"] = sha256(canonical_json(hashes[key]))
    table["row_sha256"] = [
        sha256(canonical_json(r))
        for r in json.loads(
            table.to_json(orient="records", date_format="iso", double_precision=15)
        )
    ]
    return table


def _references(games, snaps):
    games.attrs.clear()
    for side in ("home", "away"):
        keys = ["arm", "season", "week"]
        field = f"{side}_snapshot_sha256"
        other = snaps[keys + ["team_id", "row_sha256"]].rename(
            columns={"team_id": f"{side}_id", "row_sha256": field}
        )
        games = games.merge(
            other, how="left", on=keys + [f"{side}_id"], validate="many_to_one"
        )
        if games[field].isna().any():
            raise ValueError(f"Missing {side} snapshot")
    return games


def execute(root, hashes, commit, *, synthetic):
    games, components = inputs.load(root)
    check = inputs.validate(games, components)
    frame, diagnostics = ratings.build(games, components, draws=DRAWS, seed=SEED)
    snaps = _snapshots(frame, hashes, commit)
    games.attrs.clear()
    if synthetic:
        # Only the already-frozen ratings and forecast references enter unchanged.
        rng = np.random.default_rng(SEED)
        games = games.assign(
            home_points=rng.poisson(28, len(games)),
            away_points=rng.poisson(24, len(games)),
        )
    headline = inputs.intervals(games, snaps)
    summary, evidence = scorecard.evaluate(headline, snaps)
    result = {
        "checks": check,
        "construction": diagnostics,
        "evaluation": summary,
        "synthetic": synthetic,
    }
    return {
        "team_power_rating_v1": snaps,
        "games": _references(evidence, snaps),
    }, json.loads(canonical_json(_json(result)))


def _require_next(storage, commit):
    protocol = ledger.git_protocol_reader(commit)
    name = yaml.safe_load(protocol)["protocol_id"]
    chain = ledger.read_all(storage, name)
    if len(chain) + 1 != EXPECTED_LOOK or any(e["family"] == FAMILY for e in chain):
        raise ValueError("Phase C requires the next unused ledger look")
    return name, protocol


def preflight(root):
    commit = bench._require_clean()
    storage = bench._local_storage()
    _require_next(storage, commit)
    identity = f"phase-c-preflight-{commit[:12]}"
    prefix = f"{bench.RUNS}/{identity}/"
    key = prefix + "preflight.json"
    hashes = pins(root)
    tables, receipt = execute(root, hashes, commit, synthetic=True)
    data = {
        "checks.json": canonical_json(receipt),
        "digests.json": canonical_json(
            {n: sha256(bench._parquet(f)) for n, f in tables.items()}
        ),
    }
    meta = {
        "commit": commit,
        "family": FAMILY,
        "power": receipt["checks"]["power"],
        **hashes,
    }
    rerun = _exists(storage, key)
    if rerun:
        ref, payload = bench.load_stage(storage, key)
        if payload["metadata"] != meta or any(
            bench.stage_child(storage, payload, n) != v for n, v in data.items()
        ):
            raise ValueError("Preflight rerun mismatch")
        storage.write(key=prefix + "verified.json", data=canonical_json(ref.as_dict()))
    else:
        children = [storage.write(key=prefix + n, data=v) for n, v in data.items()]
        ref = storage.publish_stage(
            stage="preflight", identity=identity, children=children, metadata=meta
        )
    return {
        "key": ref.key,
        "sha256": ref.sha256,
        "verified_rerun": rerun,
        "checks": receipt["checks"],
    }


def declaration(root, storage, key):
    ref, payload = bench.load_stage(storage, key)
    meta = payload["metadata"]
    if payload["stage"] != "preflight" or meta["family"] != FAMILY:
        raise ValueError("Expected a Phase C preflight")
    receipt = key.removesuffix("preflight.json") + "verified.json"
    if not _exists(storage, receipt) or storage.output.read(receipt) != canonical_json(
        ref.as_dict()
    ):
        raise ValueError("Missing verified rerun")
    hashes = pins(root)
    if any(meta[k] != v for k, v in hashes.items()):
        raise ValueError("Preflight modules or inputs changed")
    return {
        "preflight_stage": {"key": key, "sha256": ref.sha256},
        **hashes,
        "family": FAMILY,
        "contract": CONTRACT,
        "expected_look": EXPECTED_LOOK,
        "arms": ["r0", "a"],
        "controls": ["control", "p_a"],
        "seasons": [2022, 2023, 2024, 2025],
        "seed": SEED,
        "bootstrap": 2000,
        "uncertainty_draws": DRAWS,
        "power": meta["power"],
        "criteria": {
            "slope": [0.85, 1.15],
            "absolute_bias": 1.0,
            "absolute_intercept": 1.0,
            "increment": 0.15,
            "margin_noninferiority": 0.25,
            "coverage": [0.87, 0.93],
            "component_gain_min": 0,
            "placebo_lower_min": 0,
            "holm_alpha": 0.05,
        },
    }


def declare(root, key):
    storage = bench._local_storage()
    _require_next(storage, bench._require_clean())
    config = declaration(root, storage, key)
    with CONFIG.open("x") as out:
        out.write(json.dumps(config, indent=2, sort_keys=True) + "\n")
    return config


def run(root, *, report):
    commit = bench._require_clean()
    storage = bench._local_storage()
    config = json.loads(CONFIG.read_text())
    if config != declaration(root, storage, config["preflight_stage"]["key"]):
        raise ValueError("Declaration differs from pinned preflight")
    identity = f"phase-c-{commit[:12]}"
    prefix = f"{bench.RUNS}/{identity}/"
    if report:
        name = yaml.safe_load(ledger.git_protocol_reader(commit))["protocol_id"]
        bench.load_stage(storage, prefix + "scoring.json")
    else:
        name, protocol = _require_next(storage, commit)
        ledger.append(
            storage,
            ledger.LedgerEntry(
                run_id=identity,
                commit=commit,
                protocol_hash=sha256(protocol),
                family=FAMILY,
                arm="r0_f3a",
                look_count=EXPECTED_LOOK,
                protocol_id=name,
                metadata=config,
            ),
        )
    (entry,) = [e for e in ledger.read_all(storage, name) if e["family"] == FAMILY]
    if (
        entry["commit"] != commit
        or entry["metadata"] != config
        or entry["look_count"] != EXPECTED_LOOK
    ):
        raise ValueError("Ledger declaration mismatch")
    tables, summary = execute(root, config, commit, synthetic=False)
    refs = [
        storage.write(key=prefix + n + ".parquet", data=bench._parquet(f))
        for n, f in tables.items()
    ]
    refs.append(
        storage.write(key=prefix + "metrics.json", data=canonical_json(summary))
    )
    stage = storage.publish_stage(
        stage="scoring",
        identity=identity,
        children=refs,
        metadata={"ledger_entry": entry},
    )
    return {
        "stage": stage.as_dict(),
        "look": entry["look_count"],
        "disposition": summary["evaluation"]["disposition"],
        "selected": summary["evaluation"]["selected"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser("declare").add_argument("--preflight-stage", required=True)
    for command in ("preflight", "score", "report"):
        subs.add_parser(command)
    args = parser.parse_args()
    root = Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser()
    if args.command == "preflight":
        result = preflight(root)
    elif args.command == "declare":
        result = declare(root, args.preflight_stage)
    else:
        result = run(root, report=args.command == "report")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

"""Phase F served-forecast digest audit (local files only, outcome-blind).

    uv run python -m scripts.research.phase_f_served_digest_audit \\
        [--repo-main DIR] [--lab-root DIR] --output EVIDENCE.json

Builds the evidence hierarchy for historical served-forecast parity from retained
registered prediction digests, local candidate predictions, prune-export prediction rows
and the Production activation history. No database is touched. Outcome tables are never
read: from `serving-projections.json` only the `predictions` array is decoded (located by
regex on the raw text, decoded with `raw_decode`), and from the 2026-12-13 prune CSVs only
`season_releases`, `season_release_history` and `season_release_predictions` are opened.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from cks_picks_cfb.season.release import projection_check
from scripts.research.phase_f_v5_parity import sha256_file, write_canonical

SCHEMA = "phase_f_served_digest_audit_v1"
WEEKS = tuple(range(7, 16))
ENVS = ("production", "preview")

EXPORT_1207 = "session_logs/2026-12-07/01-neon-release-prune-export.json"
EXPORT_1115 = "session_logs/2026-11-15/04-preview-release-prune-export.json"
PRUNE_DIR = "artifacts/season/2026/prune-2026-12-13"
PRUNE_FILES = (
    "season_releases.csv",
    "season_release_history.csv",
    "season_release_predictions.csv",
)
CANDIDATE_GLOB = "artifacts/season/2026/preview/season-2026-*"
PARITY_AUDIT = "docs/plans/2026-12-21/evidence/week14-parity-audit-2026-12-21.json"
INPUTS_SUBDIR = "output/phase-f-task5b-inputs-2026-12-20/run1"
LEDGER_SUBDIR = "output/ratings-lab/v1/ledger/offseason_2027_v1"
LEDGER_SCHEMA = "research_ledger_entry_v1"
LEDGER_PROTOCOL = "offseason_2027_v1"
LEDGER_EXPECTED_ENTRIES = 13
LEDGER_EXPECTED_HEAD = (
    "44a22a3dedb979749553a5012e363bb183c3187ce127cce3a5dcb9abe301e738"
)

TIER1 = "tier1_direct_production_rows"
TIER2 = "tier2_digest_verified_equivalent"
TIER3 = "tier3_reconstructed_verified"
TIER4 = "tier4_reconstructed_unverified"
METADATA_ONLY = "metadata_only_digest_registered"
UNRESOLVED = "unresolved"

_PREDICTIONS_KEY = re.compile(r'"predictions"\s*:\s*\[')
_INT = {"game_id", "home_completed_games", "away_completed_games"}
_BOOL = {"high_confidence", "high_confidence_eligible"}
_STR = {
    "market_snapshot_id",
    "release_id",
    "run_id",
    "spread_lean",
    "total_lean",
    "regime",
    "spread_model_version",
    "total_model_version",
}


# --------------------------------------------------------------------------- helpers
def short_id(release_id: str) -> str:
    return release_id.rsplit("-", 1)[-1][:8]


def checks_sha256(checks: dict) -> str:
    """Canonical hash of `projection_checks`, as registered by the activation readback."""
    blob = json.dumps(checks, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()


def utc(value: str) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def iso(ts: pd.Timestamp | None) -> str | None:
    return None if ts is None else ts.isoformat()


def extract_predictions(text: str) -> list[dict]:
    """Decode only the `predictions` array; every other top-level key stays undecoded."""
    matches = list(_PREDICTIONS_KEY.finditer(text))
    if len(matches) != 1:
        raise ValueError(
            f"expected exactly one predictions array, found {len(matches)}"
        )
    value, _ = json.JSONDecoder().raw_decode(text, matches[0].end() - 1)
    if not isinstance(value, list):
        raise ValueError("predictions is not an array")
    return value


def typed_value(column: str, value: str):
    """Convert a Postgres CSV export cell to the Python type the digest was built on."""
    if value == "":
        return None
    if column in _BOOL:
        return value == "t"
    if column in _INT:
        return int(value)
    if column in _STR:
        return value
    if column == "created_at":
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    return float(value)


def read_prediction_csv(path: Path) -> dict[str, list[dict]]:
    by_release: dict[str, list[dict]] = {}
    with path.open(newline="") as handle:
        for raw in csv.DictReader(handle):
            row = {c: typed_value(c, v) for c, v in raw.items()}
            by_release.setdefault(raw["release_id"], []).append(row)
    return by_release


def digest_row(check: dict | None, release_id: str | None = None) -> dict | None:
    if check is None:
        return None
    return {"rows": check["rows"], "sha256": check["sha256"]}


# --------------------------------------------------------------------- 1 registered
def load_registered(worktree: Path, main: Path) -> dict:
    """Registered release rows and activation histories from every retained export."""
    source_hashes: dict[str, str] = {}
    releases: dict[tuple[str, str], dict] = {}
    history: dict[str, dict[int, dict]] = {e: {} for e in ENVS}

    def add_release(env, row, checks, source):
        key = (env, row["release_id"])
        entry = releases.setdefault(key, {"sources": [], "checks": {}})
        entry["sources"].append(source)
        entry["checks"][source] = checks
        entry.update(active_week=int(row["active_week"]), status=row["status"])

    def add_history(env, row, source):
        activation = int(row["activation_id"])
        norm = {
            "activation_id": activation,
            "action": row["action"],
            "release_id": row["release_id"],
            "readback_sha256": row["readback_sha256"],
            "ts": utc(row["created_at"]),
            "source": source,
        }
        prior = history[env].get(activation)
        if prior is not None and {k: prior[k] for k in norm if k != "source"} != {
            k: norm[k] for k in norm if k != "source"
        }:
            raise ValueError(
                f"conflicting history rows for {env} activation {activation}"
            )
        history[env][activation] = prior or norm

    sources = [
        (EXPORT_1115, "preview", "2026-11-15-export"),
        (EXPORT_1207, "preview", "2026-12-07-export"),
        (EXPORT_1207, "production", "2026-12-07-export"),
    ]
    for rel, env, label in sources:
        path = worktree / rel
        source_hashes[rel] = sha256_file(path)
        blob = json.loads(path.read_bytes())
        part = blob if "season_releases" in blob else blob[env]
        for row in part["season_releases"]:
            add_release(env, row, row["projection_checks"], label)
        for row in part["season_release_history"]:
            add_history(env, row, label)
    for env in ENVS:
        base = main / PRUNE_DIR / env
        for name in PRUNE_FILES[:2]:
            source_hashes[f"{PRUNE_DIR}/{env}/{name}"] = sha256_file(base / name)
        with (base / "season_releases.csv").open(newline="") as handle:
            for row in csv.DictReader(handle):
                add_release(
                    env, row, json.loads(row["projection_checks"]), "2026-12-13-csv"
                )
        with (base / "season_release_history.csv").open(newline="") as handle:
            for row in csv.DictReader(handle):
                add_history(env, row, "2026-12-13-csv")
    return {"releases": releases, "history": history, "source_hashes": source_hashes}


def registered_table(registered: dict) -> list[dict]:
    out = []
    for (env, release_id), entry in sorted(registered["releases"].items()):
        hashes = {checks_sha256(c) for c in entry["checks"].values()}
        checks = next(iter(entry["checks"].values()))
        events = [
            h
            for h in registered["history"][env].values()
            if h["release_id"] == release_id
        ]
        readbacks = {
            action: sorted(
                h["readback_sha256"] for h in events if h["action"] == action
            )
            for action in ("activate", "rollback")
        }
        own = checks_sha256(checks)
        authenticated = (
            None if not events else any(own == h["readback_sha256"] for h in events)
        )
        out.append(
            {
                "environment": env,
                "release_id": release_id,
                "release": short_id(release_id),
                "active_week": entry["active_week"],
                "status": entry["status"],
                "predictions": digest_row(checks.get("predictions")),
                "games": digest_row(checks.get("games")),
                "checks_sha256": own,
                "checks_consistent_across_sources": len(hashes) == 1,
                "activation_readback_sha256": readbacks["activate"],
                "rollback_readback_sha256": readbacks["rollback"],
                "authenticated": authenticated,
                "sources": sorted(entry["sources"]),
            }
        )
    return out


# ------------------------------------------------------------------- 2 recomputed
def recompute_candidates(main: Path, registered_rows: list[dict]) -> tuple[dict, dict]:
    """Recompute each local candidate's prediction digest; returns (section, short->check)."""
    by_short: dict[str, list[dict]] = {}
    for row in registered_rows:
        by_short.setdefault(row["release"], []).append(row)
    candidates, missing, local_checks, hashes = [], [], {}, {}
    for directory in sorted(
        (main / "artifacts/season/2026/preview").glob("season-2026-*")
    ):
        short = short_id(directory.name)
        path = directory / "serving-projections.json"
        if not path.exists():
            missing.append(directory.name)
            continue
        rel = f"artifacts/season/2026/preview/{directory.name}/serving-projections.json"
        hashes[rel] = sha256_file(path)
        check = projection_check(extract_predictions(path.read_text()))
        local_checks[short] = check
        candidates.append(
            {
                "candidate": directory.name,
                "release": short,
                "recomputed": check,
                "registered": [
                    {
                        "environment": r["environment"],
                        "release_id": r["release_id"],
                        "predictions": r["predictions"],
                        "match": r["predictions"] == check,
                    }
                    for r in by_short.get(short, [])
                    if r["predictions"] is not None
                ],
            }
        )
    section = {
        "local_candidates": candidates,
        "no_serving_projections": missing,
        "serving_projections_sha256": hashes,
    }
    return section, local_checks


def recompute_prune_rows(
    main: Path, registered_rows: list[dict]
) -> tuple[list[dict], dict]:
    """Recompute digests of the retained prune-export prediction rows."""
    reg = {(r["environment"], r["release_id"]): r for r in registered_rows}
    out, checks, hashes = [], {}, {}
    for env in ENVS:
        path = main / PRUNE_DIR / env / "season_release_predictions.csv"
        hashes[f"{PRUNE_DIR}/{env}/season_release_predictions.csv"] = sha256_file(path)
        for release_id, rows in sorted(read_prediction_csv(path).items()):
            check = projection_check(rows)
            checks[(env, release_id)] = check
            registered = (reg.get((env, release_id)) or {}).get("predictions")
            out.append(
                {
                    "environment": env,
                    "release_id": release_id,
                    "release": short_id(release_id),
                    "recomputed": check,
                    "registered": registered,
                    "match": None if registered is None else registered == check,
                }
            )
    return {"prune_csv_rows": out, "prune_csv_sha256": hashes}, checks


# ---------------------------------------------------------------------- 3 timeline
def history_gap_bound(prod: list[dict], preview: list[dict]) -> pd.Timestamp | None:
    """Earliest time a Production activation not in retained history could have happened.

    A Production activation needs a verified Preview activation of the same checks
    (`_preview_proof`), so a new Production release cannot precede its Preview activation.
    """
    last = max(prod, key=lambda e: e["ts"])
    later = [
        e["ts"]
        for e in preview
        if e["ts"] > last["ts"]
        and e["action"] == "activate"
        and short_id(e["release_id"]) != short_id(last["release_id"])
    ]
    return min(later) if later else None


def resolve_at(events: list[dict], t: pd.Timestamp, bound: pd.Timestamp | None) -> dict:
    """Production release active at `t` from the retained history."""
    if bound is not None and t >= bound:
        return {"status": "unresolved"}
    current = None
    for event in sorted(events, key=lambda e: e["ts"]):
        if event["ts"] <= t:
            current = event
    if current is None:
        return {"status": "pre_activation"}
    return {
        "status": "resolved",
        "release": short_id(current["release_id"]),
        "activation_id": current["activation_id"],
        "action": current["action"],
        "since": iso(current["ts"]),
    }


def label(resolution: dict) -> str:
    return (
        resolution["release"]
        if resolution["status"] == "resolved"
        else resolution["status"]
    )


def rollback_windows(events: list[dict]) -> list[dict]:
    ordered = sorted(events, key=lambda e: e["ts"])
    windows = []
    for i, event in enumerate(ordered):
        if event["action"] != "rollback":
            continue
        end = ordered[i + 1]["ts"] if i + 1 < len(ordered) else None
        windows.append(
            {
                "activation_id": event["activation_id"],
                "release": short_id(event["release_id"]),
                "start": event["ts"],
                "end": end,
            }
        )
    return windows


def week_timeline(
    games: pd.DataFrame,
    cutoff: pd.Timestamp,
    events: list[dict],
    bound: pd.Timestamp | None,
) -> dict:
    first, last = games["kickoff_utc"].min(), games["kickoff_utc"].max()
    resolution = {
        g: resolve_at(events, t, bound)
        for g, t in zip(games["game_id"], games["kickoff_utc"])
    }
    first_res = resolve_at(events, first, bound)
    own = {}
    for game, res in resolution.items():
        own.setdefault(label(res), []).append(int(game))
    counts = {k: len(v) for k, v in sorted(own.items())}
    first_label = label(first_res)
    windows = []
    for window in rollback_windows(events):
        inside = [
            int(g)
            for g, t in zip(games["game_id"], games["kickoff_utc"])
            if t >= window["start"] and (window["end"] is None or t < window["end"])
        ]
        if inside:
            windows.append(
                {
                    "rollback_activation_id": window["activation_id"],
                    "rolled_back_to": window["release"],
                    "start": iso(window["start"]),
                    "end": iso(window["end"]),
                    "kickoffs_inside": len(inside),
                }
            )
    return {
        "games": len(games),
        "kickoff_first": iso(first),
        "kickoff_last": iso(last),
        "registered_cutoff": iso(cutoff),
        "release_at_cutoff": resolve_at(events, cutoff, bound),
        "release_at_first_kickoff": first_res,
        "release_at_last_kickoff": resolve_at(events, last, bound),
        "own_kickoff_release_counts": counts,
        "games_differing_from_first_kickoff_release": (
            sum(n for k, n in counts.items() if k != first_label)
            if first_res["status"] == "resolved"
            else None
        ),
        "games_preceding_first_retained_activation": sorted(
            own.get("pre_activation", [])
        ),
        "games_unresolved_history_gap": sorted(own.get("unresolved", [])),
        "rollback_windows_with_kickoffs": windows,
        "any_kickoff_inside_rollback_window": bool(windows),
        "_game_labels": {int(g): label(r) for g, r in resolution.items()},
    }


def load_week_games(inputs_dir: Path) -> dict[int, pd.DataFrame]:
    out = {}
    for week in WEEKS:
        table = pq.read_table(
            inputs_dir / f"inputs_week{week:02d}.parquet",
            columns=["game_id", "week", "kickoff_utc"],
        ).to_pandas()
        table["kickoff_utc"] = pd.to_datetime(table["kickoff_utc"], utc=True)
        out[week] = (
            table.drop_duplicates("game_id")
            .sort_values("game_id")
            .reset_index(drop=True)
        )
    return out


def production_timeline(
    registered: dict, games: dict, cutoffs: dict[int, pd.Timestamp]
) -> dict:
    events = sorted(registered["history"]["production"].values(), key=lambda e: e["ts"])
    preview = list(registered["history"]["preview"].values())
    bound = history_gap_bound(events, preview)
    last = events[-1]
    weeks = {str(w): week_timeline(games[w], cutoffs[w], events, bound) for w in WEEKS}
    candidates = sorted(
        {
            short_id(e["release_id"])
            for e in preview
            if bound is not None and e["ts"] >= bound
        }
        | {short_id(last["release_id"])}
    )
    return {
        "events": [
            {
                "activation_id": e["activation_id"],
                "action": e["action"],
                "release": short_id(e["release_id"]),
                "since": iso(e["ts"]),
                "source": e["source"],
            }
            for e in events
        ],
        "history_gap": {
            "last_retained_activation_id": last["activation_id"],
            "last_retained_release": short_id(last["release_id"]),
            "last_retained_since": iso(last["ts"]),
            "statement": (
                "Production history after the last retained activation is not retained "
                "in any local file."
            ),
            "lower_bound_for_a_new_production_release": iso(bound),
            "lower_bound_basis": (
                "season/release.py _preview_proof: a Production activation requires a "
                "verified Preview activation of the same checks, so a new Production "
                "release cannot precede its Preview activation."
            ),
            "candidates_after_bound": candidates,
            "residual_risk": (
                "A rollback to an earlier release needs no Preview proof and cannot be "
                "excluded between the last retained activation and the bound."
            ),
        },
        "weeks": weeks,
    }


# -------------------------------------------------------------------- 4 tiers
def release_evidence(
    registered_rows: list[dict],
    local_checks: dict[str, dict],
    prune_checks: dict[tuple[str, str], dict],
    history: dict,
) -> dict[str, dict]:
    """Per Production release: which evidence tier its served predictions reach."""
    reg = {(r["environment"], r["release"]): r for r in registered_rows}
    out = {}
    served = {
        r["release"] for r in registered_rows if r["environment"] == "production"
    } | {short_id(h["release_id"]) for h in history["production"].values()}
    for release in sorted(served):
        prod = reg.get(("production", release))
        prev = reg.get(("preview", release))
        prod_digest = prod["predictions"] if prod else None
        basis = []
        prod_rows = {
            rid: c
            for (env, rid), c in prune_checks.items()
            if env == "production" and short_id(rid) == release
        }
        direct = bool(prod_digest) and any(c == prod_digest for c in prod_rows.values())
        local = local_checks.get(release)
        if local and prod_digest and local == prod_digest:
            basis.append("local_candidate_digest_equals_production_registered")
        prev_rows = {
            rid: c
            for (env, rid), c in prune_checks.items()
            if env == "preview" and short_id(rid) == release
        }
        if prod_digest and any(c == prod_digest for c in prev_rows.values()):
            basis.append("retained_preview_rows_digest_equals_production_registered")
        prod_readbacks = {
            h["readback_sha256"]
            for h in history["production"].values()
            if short_id(h["release_id"]) == release and h["action"] == "activate"
        }
        prev_rows_ok = bool(prev and prev["predictions"]) and any(
            c == prev["predictions"] for c in prev_rows.values()
        )
        if prev and prev["checks_sha256"] in prod_readbacks and prev_rows_ok:
            basis.append(
                "preview_checks_hash_equals_production_readback_and_preview_rows_reproduce_digest"
            )
        if direct:
            tier = TIER1
        elif basis:
            tier = TIER2
        elif prod_digest is not None:
            tier = METADATA_ONLY
        else:
            tier = UNRESOLVED
        out[release] = {
            "tier": tier,
            "basis": sorted(basis),
            "production_digest_registered": prod_digest,
            "production_authenticated": prod["authenticated"] if prod else None,
            "production_rows_retained": sorted(prod_rows),
            "preview_twin_digest": prev["predictions"] if prev else None,
            "preview_twin_digest_equals_production": (
                None
                if not (prev and prod_digest)
                else prev["predictions"] == prod_digest
            ),
            "preview_twin_authenticated": prev["authenticated"] if prev else None,
            "production_activation_readbacks": sorted(prod_readbacks),
        }
    return out


def evidence_tiers(timeline: dict, release_ev: dict[str, dict]) -> dict:
    per_week, totals = {}, {}
    unresolved_games = {"pre_activation": {}, "unresolved_history_gap": {}}
    for week, info in timeline["weeks"].items():
        by_release, other = {}, {}
        for game, lab in info["_game_labels"].items():
            if lab in ("pre_activation", "unresolved"):
                other.setdefault(lab, []).append(game)
                continue
            by_release.setdefault(lab, []).append(game)
        week_out = {}
        for lab, ids in sorted(by_release.items()):
            ev = release_ev.get(lab, {"tier": UNRESOLVED})
            week_out[lab] = {"games": len(ids), "tier": ev["tier"]}
            totals[ev["tier"]] = totals.get(ev["tier"], 0) + len(ids)
        if "pre_activation" in other:
            unresolved_games["pre_activation"][week] = sorted(other["pre_activation"])
            totals["unresolved_pre_activation"] = totals.get(
                "unresolved_pre_activation", 0
            ) + len(other["pre_activation"])
        if "unresolved" in other:
            unresolved_games["unresolved_history_gap"][week] = sorted(
                other["unresolved"]
            )
            totals["unresolved_history_gap"] = totals.get(
                "unresolved_history_gap", 0
            ) + len(other["unresolved"])
        per_week[week] = week_out
    totals.setdefault(TIER3, 0)
    totals.setdefault(TIER4, 0)
    return {
        "definitions": {
            TIER1: "Retained Production prediction rows whose recomputed digest equals the registered Production digest.",
            TIER2: (
                "Digest-verified equivalent rows: a local candidate or retained Preview rows whose "
                "recomputed digest equals the Production registered digest, or retained Preview rows "
                "that reproduce the Preview registered digest while the Preview projection_checks "
                "hash equals the Production activation readback hash (that hash covers the predictions digest)."
            ),
            TIER3: "Reconstructed predictions verified against a historical Production prediction digest.",
            TIER4: "Reconstruction without independent verification.",
            METADATA_ONLY: (
                "No rows retained, but the Production predictions digest and its activation "
                "readback authentication are retained; not proof of served-forecast parity by itself."
            ),
        },
        "tier3": {
            "status": "not_available",
            "reason": "A rebuild would need the full projection rows to hash against the registered digest.",
        },
        "tier4_never_counts_as_proven_parity": True,
        "release_evidence": release_ev,
        "per_week": per_week,
        "games_per_category": dict(sorted(totals.items())),
        "total_games": sum(totals.values()),
        "unresolved_games": {
            k: {w: ids for w, ids in sorted(v.items())}
            for k, v in unresolved_games.items()
        },
    }


# ---------------------------------------------------------------------- 5 ledger
def verify_ledger_chain(directory: Path) -> dict:
    """Independent re-implementation of ratings_lab.ledger._read_chain over a directory."""
    entries, previous, look = [], None, 0
    while True:
        look += 1
        path = directory / f"{look:06d}.json"
        if not path.exists():
            break
        data = path.read_bytes()
        payload = json.loads(data)
        if (
            payload.get("schema_version") != LEDGER_SCHEMA
            or payload.get("protocol_id") != LEDGER_PROTOCOL
            or payload.get("look_count") != look
        ):
            raise ValueError(f"ledger entry malformed or misplaced: {path.name}")
        if payload.get("previous_entry_sha256") != previous:
            raise ValueError(f"ledger hash chain broken at look {look}")
        previous = hashlib.sha256(data).hexdigest()
        entries.append(
            {
                "look_count": look,
                "run_id": payload.get("run_id"),
                "family": payload.get("family"),
                "file_sha256": previous,
            }
        )
    stray = sorted(
        p.name
        for p in directory.glob("*.json")
        if not re.fullmatch(r"\d{6}\.json", p.name) or int(p.stem) > len(entries)
    )
    if stray:
        raise ValueError(f"ledger files outside the contiguous chain: {stray}")
    return {
        "entries": len(entries),
        "head_sha256": previous,
        "per_entry": entries,
    }


# ------------------------------------------------------------------------- main
def build_evidence(main: Path, lab_root: Path, worktree: Path) -> dict:
    registered = load_registered(worktree, main)
    table = registered_table(registered)
    cand_section, local_checks = recompute_candidates(main, table)
    prune_section, prune_checks = recompute_prune_rows(main, table)

    audit_path = worktree / PARITY_AUDIT
    audit = json.loads(audit_path.read_bytes())
    cutoffs = {
        w: utc(
            audit["served_provenance"]["weeks"][str(w)]["registered_cutoff"]["cutoff"]
        )
        for w in WEEKS
    }
    inputs_dir = lab_root / INPUTS_SUBDIR
    games = load_week_games(inputs_dir)
    timeline = production_timeline(registered, games, cutoffs)
    release_ev = release_evidence(
        table, local_checks, prune_checks, registered["history"]
    )
    tiers = evidence_tiers(timeline, release_ev)
    for info in timeline["weeks"].values():
        info.pop("_game_labels")

    ledger = verify_ledger_chain(lab_root / LEDGER_SUBDIR)
    ledger.update(
        expected_entries=LEDGER_EXPECTED_ENTRIES,
        expected_head_sha256=LEDGER_EXPECTED_HEAD,
        verified=ledger["entries"] == LEDGER_EXPECTED_ENTRIES
        and ledger["head_sha256"] == LEDGER_EXPECTED_HEAD,
    )

    files = {
        **{f"worktree:{k}": v for k, v in registered["source_hashes"].items()},
        f"worktree:{PARITY_AUDIT}": sha256_file(audit_path),
        **{
            f"repo_main:{k}": v
            for k, v in cand_section["serving_projections_sha256"].items()
        },
        **{f"repo_main:{k}": v for k, v in prune_section["prune_csv_sha256"].items()},
        **{
            f"lab_root:{INPUTS_SUBDIR}/inputs_week{w:02d}.parquet": sha256_file(
                inputs_dir / f"inputs_week{w:02d}.parquet"
            )
            for w in WEEKS
        },
        **{
            f"lab_root:{LEDGER_SUBDIR}/{e['look_count']:06d}.json": e["file_sha256"]
            for e in ledger["per_entry"]
        },
    }
    return {
        "schema": SCHEMA,
        "registered_digests": {
            "releases": table,
            "source_sha256": dict(sorted(registered["source_hashes"].items())),
        },
        "recomputed_digests": {**cand_section, **prune_section},
        "production_timeline": timeline,
        "evidence_tiers": tiers,
        "ledger_chain": ledger,
        "read_scope": {
            "files_read_sha256": dict(sorted(files.items())),
            "serving_projections": "Only the `predictions` array was decoded; no other key was parsed.",
            "prune_csv": "Only season_releases.csv, season_release_history.csv and season_release_predictions.csv were opened.",
            "inputs_parquet_columns": ["game_id", "week", "kickoff_utc"],
            "database_access": "none",
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--repo-main", type=Path, default=Path(os.environ.get("CFB_REPO_MAIN", "."))
    )
    parser.add_argument(
        "--lab-root",
        type=Path,
        default=Path(os.environ["CFB_LAB_ROOT"])
        if "CFB_LAB_ROOT" in os.environ
        else None,
        required="CFB_LAB_ROOT" not in os.environ,
    )
    parser.add_argument(
        "--worktree", type=Path, default=Path(__file__).resolve().parents[2]
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    evidence = build_evidence(args.repo_main, args.lab_root, args.worktree)
    digest = write_canonical(evidence, args.output)
    print(f"wrote {args.output} sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

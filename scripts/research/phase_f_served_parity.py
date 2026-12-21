"""Phase F served-forecast parity gate v2 (amendment 24), outcome-blind.

For each of the 445 Phase F games the comparator is fixed from activation times and
kickoff times alone: the Production release active at the first kickoff of the game's
week when one exists, else the release active at the game's own kickoff, else
`UNCOVERED`. Each game takes the evidence tier of its comparator release from the served
digest audit. The gate passes only when all 445 games are tiers 1 to 3. There is no
exception input of any kind.

Where a retained local candidate whose digest equals the Production registered digest
exists for a comparator release, the reconstructed V5 is also compared with those served
rows at 1e-9.

Reads only identity, kickoff and V5 columns of the pinned input parquet files plus the
`predictions` array of retained local candidate `serving-projections.json` files. Never
reads finals, scores, results or grades.

Usage:
    uv run python scripts/research/phase_f_served_parity.py \
        --audit-evidence docs/plans/2026-12-21/evidence/served-digest-audit-2026-12-21.json \
        --lab-root "$CFB_LAB_ROOT" --repo-main "$CFB_REPO_MAIN" --output gate_v2.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from cks_picks_cfb.season.release import projection_check
from scripts.research.phase_f_served_digest_audit import (
    INPUTS_SUBDIR,
    extract_predictions,
    iso,
    utc,
)
from scripts.research.phase_f_v5_parity import (
    TOLERANCE,
    compare_week,
    reconstruct_games,
    sha256_file,
    write_canonical,
)

SCHEMA = "phase_f_served_parity_gate_v2"
WEEKS = tuple(range(7, 16))
EXPECTED_GAMES = 445
UNCOVERED = "UNCOVERED"
UNRESOLVED_TIER = "unresolved"
PASSING_TIERS = frozenset(
    {
        "tier1_direct_production_rows",
        "tier2_digest_verified_equivalent",
        "tier3_reconstructed_verified",
    }
)
# Identity, kickoff and V5 columns only; no outcome column may ever be added here.
ALLOWED_COLUMNS = frozenset(
    {"game_id", "week", "is_home", "team", "kickoff_utc", "v5", "v5_sigma"}
)
SERVED_COLUMNS = (
    "game_id",
    "predicted_spread",
    "predicted_total",
    "predicted_spread_std_dev",
)
CANDIDATE_DIR = "artifacts/season/2026/preview"
DEFAULT_EVIDENCE = "docs/plans/2026-12-21/evidence/served-digest-audit-2026-12-21.json"


class ForbiddenReadError(RuntimeError):
    """A read asked for a non-allowlisted column."""


def read_allowed(path: Path, columns: list[str]) -> pd.DataFrame:
    bad = sorted(set(columns) - ALLOWED_COLUMNS)
    if bad:
        raise ForbiddenReadError(f"columns not allowlisted: {bad}")
    return pq.read_table(path, columns=columns).to_pandas()


def load_inputs(inputs_dir: Path) -> tuple[dict[int, pd.DataFrame], dict]:
    """Hash-checked per-week frames of the allowlisted columns."""
    manifest = json.loads((inputs_dir / "manifest.json").read_bytes())
    frames, hashes = {}, {}
    for week in WEEKS:
        name = f"inputs_week{week:02d}.parquet"
        path = inputs_dir / name
        digest = sha256_file(path)
        if digest != manifest["files"][name]:
            raise ValueError(f"{name} differs from its manifest hash")
        hashes[name] = digest
        frame = read_allowed(path, sorted(ALLOWED_COLUMNS))
        frame["kickoff_utc"] = pd.to_datetime(frame["kickoff_utc"], utc=True)
        frames[week] = frame
    return frames, {
        "manifest_sha256": sha256_file(inputs_dir / "manifest.json"),
        "files": hashes,
    }


def resolve_at(events: list[dict], t: pd.Timestamp, bound: pd.Timestamp | None):
    """(release, None) when covered, else (None, reason) from the Production events."""
    if bound is not None and t >= bound:
        return None, "history_gap"
    current = None
    for event in events:
        if event["ts"] <= t:
            current = event
    if current is None:
        return None, "pre_activation"
    return current["release"], None


def rollback_windows(events: list[dict]) -> list[dict]:
    windows = []
    for i, event in enumerate(events):
        if event["action"] == "rollback":
            end = events[i + 1]["ts"] if i + 1 < len(events) else None
            windows.append(
                {
                    "activation_id": event["activation_id"],
                    "start": event["ts"],
                    "end": end,
                }
            )
    return windows


def parse_events(evidence: dict) -> tuple[list[dict], pd.Timestamp | None]:
    timeline = evidence["production_timeline"]
    events = sorted(
        (
            {
                "activation_id": e["activation_id"],
                "action": e["action"],
                "release": e["release"],
                "ts": utc(e["since"]),
            }
            for e in timeline["events"]
        ),
        key=lambda e: e["ts"],
    )
    raw = timeline["history_gap"].get("lower_bound_for_a_new_production_release")
    return events, (utc(raw) if raw else None)


def assign_games(
    frames: dict[int, pd.DataFrame], evidence: dict
) -> tuple[list[dict], list[dict]]:
    """Per-game comparator rows and the rollback windows with their kickoff game ids."""
    events, bound = parse_events(evidence)
    release_tier = {
        r: v["tier"] for r, v in evidence["evidence_tiers"]["release_evidence"].items()
    }
    rows = []
    for week in WEEKS:
        games = (
            frames[week][["game_id", "week", "kickoff_utc"]]
            .drop_duplicates("game_id")
            .sort_values("game_id")
        )
        first_release, first_reason = resolve_at(
            events, games["kickoff_utc"].min(), bound
        )
        for game_id, kickoff in zip(games["game_id"], games["kickoff_utc"]):
            own_release, own_reason = resolve_at(events, kickoff, bound)
            comparator = first_release or own_release
            reason = None if comparator else own_reason
            tier = (
                release_tier.get(comparator, UNRESOLVED_TIER)
                if comparator
                else UNCOVERED
            )
            rows.append(
                {
                    "game_id": int(game_id),
                    "week": int(week),
                    "kickoff": iso(kickoff),
                    "first_kickoff_release": first_release or UNCOVERED,
                    "own_kickoff_release": own_release or UNCOVERED,
                    "comparator_release": comparator or UNCOVERED,
                    "uncovered_reason": reason,
                    "differs_first_vs_own": (first_release or UNCOVERED)
                    != (own_release or UNCOVERED),
                    "tier": tier,
                    "tier_ok": tier in PASSING_TIERS,
                    "_kickoff_ts": kickoff,
                }
            )
    windows = []
    for window in rollback_windows(events):
        ids = [
            r["game_id"]
            for r in rows
            if r["_kickoff_ts"] >= window["start"]
            and (window["end"] is None or r["_kickoff_ts"] < window["end"])
        ]
        windows.append(
            {
                "rollback_activation_id": window["activation_id"],
                "start": iso(window["start"]),
                "end": iso(window["end"]),
                "kickoff_game_ids": sorted(ids),
            }
        )
    return rows, windows


def row_parity(
    rows: list[dict],
    frames: dict[int, pd.DataFrame],
    evidence: dict,
    repo_main: Path,
) -> dict[str, dict]:
    """Per comparator release: reconstructed V5 vs retained served rows, where retained."""
    reconstructed = pd.concat(
        [
            reconstruct_games(frames[w][["game_id", "is_home", "v5", "v5_sigma"]])
            for w in WEEKS
        ]
    )
    candidates = {}
    for cand in evidence["recomputed_digests"]["local_candidates"]:
        if any(
            r["environment"] == "production" and r["match"] for r in cand["registered"]
        ):
            candidates[cand["release"]] = cand
    out = {}
    for release in sorted({r["comparator_release"] for r in rows} - {UNCOVERED}):
        ids = [r["game_id"] for r in rows if r["comparator_release"] == release]
        cand = candidates.get(release)
        path = (
            repo_main / CANDIDATE_DIR / cand["candidate"] / "serving-projections.json"
            if cand
            else None
        )
        if path is None or not path.exists():
            out[release] = {"status": "rows_not_retained", "games": len(ids)}
            continue
        served_rows = extract_predictions(path.read_text())
        if projection_check(served_rows) != cand["recomputed"]:
            out[release] = {"status": "digest_mismatch", "games": len(ids)}
            continue
        served = pd.DataFrame(
            [{c: r[c] for c in SERVED_COLUMNS} for r in served_rows]
        ).set_index("game_id")
        served = served.rename(
            columns={
                "predicted_spread": "margin",
                "predicted_total": "total",
                "predicted_spread_std_dev": "sigma",
            }
        )
        result = compare_week(reconstructed.loc[ids], served, TOLERANCE)
        out[release] = {
            "status": "compared",
            "games": len(ids),
            "source": f"{CANDIDATE_DIR}/{cand['candidate']}/serving-projections.json",
            "source_sha256": sha256_file(path),
            **result,
        }
    return out


def build_gate(inputs_dir: Path, evidence_path: Path, repo_main: Path | None) -> dict:
    evidence = json.loads(evidence_path.read_bytes())
    frames, input_hashes = load_inputs(inputs_dir)
    rows, windows = assign_games(frames, evidence)
    parity = row_parity(rows, frames, evidence, repo_main) if repo_main else {}
    failed_parity = {
        r
        for r, p in parity.items()
        if p["status"] == "digest_mismatch"
        or (p["status"] == "compared" and not p["passed"])
    }
    per_game = []
    for row in rows:
        passed = row["tier_ok"] and row["comparator_release"] not in failed_parity
        per_game.append(
            {k: v for k, v in row.items() if k not in ("_kickoff_ts", "tier_ok")}
            | {"pass": bool(passed)}
        )
    tier_counts: dict[str, int] = {}
    per_week: dict[str, dict[str, int]] = {}
    for g in per_game:
        tier_counts[g["tier"]] = tier_counts.get(g["tier"], 0) + 1
        week = per_week.setdefault(str(g["week"]), {})
        week[g["tier"]] = week.get(g["tier"], 0) + 1
    total = len(per_game)
    passed_all = total == EXPECTED_GAMES and all(g["pass"] for g in per_game)
    return {
        "schema": SCHEMA,
        "amendment": 24,
        "exceptions": "none",
        "tolerance": TOLERANCE,
        "inputs": input_hashes,
        "audit_evidence_sha256": sha256_file(evidence_path),
        "summary": {
            "total_games": total,
            "expected_games": EXPECTED_GAMES,
            "passing_games": sum(g["pass"] for g in per_game),
            "tier_counts": dict(sorted(tier_counts.items())),
            "per_week": {
                w: dict(sorted(c.items())) for w, c in sorted(per_week.items())
            },
            "uncovered_game_ids": sorted(
                g["game_id"] for g in per_game if g["comparator_release"] == UNCOVERED
            ),
            "rollback_windows": windows,
            "rollback_window_kickoff_game_ids": sorted(
                {i for w in windows for i in w["kickoff_game_ids"]}
            ),
            "gate_passed": bool(passed_all),
        },
        "row_parity": parity,
        "games": per_game,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--lab-root", default=os.environ.get("CFB_LAB_ROOT"))
    parser.add_argument("--repo-main", default=os.environ.get("CFB_REPO_MAIN"))
    parser.add_argument("--inputs-dir", default=None)
    parser.add_argument("--audit-evidence", default=DEFAULT_EVIDENCE)
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    if args.inputs_dir:
        inputs_dir = Path(args.inputs_dir)
    elif args.lab_root:
        inputs_dir = Path(args.lab_root) / INPUTS_SUBDIR
    else:
        parser.error("give --inputs-dir or --lab-root (or CFB_LAB_ROOT)")
    repo_main = Path(args.repo_main) if args.repo_main else None
    gate = build_gate(inputs_dir, Path(args.audit_evidence), repo_main)
    digest = write_canonical(gate, Path(args.output))
    summary = gate["summary"]
    print(f"sha256 {digest}")
    print(f"tiers {summary['tier_counts']} gate_passed={summary['gate_passed']}")
    return 0 if summary["gate_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())

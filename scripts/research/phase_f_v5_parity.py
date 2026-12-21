"""Phase F hard gate: reconstructed Operational V5 equals the V5 served in 2026 Weeks 7-15.

    uv run python -m scripts.research.phase_f_v5_parity \\
        --inputs-dir DIR --output EVIDENCE.json [--preview-db]

Per game and week the reconstructed V5 margin mean (home `v5` minus away `v5`), total mean
(home plus away) and margin sigma are compared with the served forecast at 1e-9.

Evidence tiers per week:
  A  the activated candidate's own retained `predictions.parquet` (local, read-only);
  B  a read-only SELECT of prediction columns from the Preview database's active release.
A week passes on tier A, or on tier B with the release-parity chain cited (tier B is
reported as needing owner or Codex acceptance, never accepted silently). A week with
neither tier is UNRESOLVED and the gate fails.

Outcome-blind: every read goes through `read_columns`, which enforces a column allowlist
and a file allowlist; finals, grades, scoring events and any score column are never read.

Exit codes: 0 gate passed on tier A for every week; 1 gate failed (mismatch or
unresolved week); 2 passed only with tier B weeks that need owner or Codex acceptance.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

SCHEMA = "phase_f_v5_served_parity_v1"
WEEKS = tuple(range(7, 16))
TOLERANCE = 1e-9
ALLOWED_COLUMNS = frozenset(
    {
        "game_id",
        "week",
        "season",
        "is_home",
        "team",
        "target",
        "mean",
        "variance",
        "v5",
        "v5_sigma",
        "predicted_spread",
        "predicted_total",
        "predicted_spread_std_dev",
        "predicted_total_std_dev",
    }
)
ALLOWED_FILES = frozenset(
    {"predictions.parquet"}
)  # candidate files; inputs read separately
PREVIEW_DIR = Path("artifacts/season/2026/preview")
PREVIEW_ACTIVE_RELEASE = "preview-season-2026-85c47f754f2351405181a679"

# Tier A: the candidate activated and served for each week (docs/status.md,
# session_logs/2026-10-16/02-charts-module-implementation.md for Week 7,
# session_logs/2026-10-20/02-week8-line-refresh.md for Week 8,
# session_logs/2026-10-25/02-incremental-close-week-rollover.md for Week 9).
TIER_A_CANDIDATES = {
    7: "season-2026-d0272a48d3a0252fd4196db3",
    8: "season-2026-125158328e025fb89c96ce0d",
    9: "season-2026-7a59b8a92d0f7a85ca0a377b",
}
TIER_A_CAVEATS = {
    9: (
        "Production served the later market-only refresh season-2026-ba909ab93515e133f5c85ecb, "
        "which is not retained locally; docs/status.md (Week 9 market refresh) records its "
        "predictions identical to this Preview candidate (maximum difference 0)."
    ),
    8: (
        "Week 8 was served first by b1e0ac13, ac3d6668 and 2cdf8916; session_logs/"
        "2026-10-20/02-week8-line-refresh.md records predictions identical within 1e-9 "
        "between 2cdf8916 and this candidate."
    ),
}
# The documented chain cited for tier B (weeks served in the Preview/Production releases
# that are not retained as local candidates).
PARITY_CHAIN = (
    "docs/decisions/decision_log.md 2026-10-26: automatic release gated on "
    "scripts/pipeline/check_release_parity.py (predictions compared on (game_id, target) "
    "against the active release before each activation)",
    "docs/plans/2026-12-09/cfbfastr-epa-adoption.md Parity proof: predictions unchanged "
    "within 1e-9 from the final-close release 82cd9df4 to the EPA releases 0b05a41b and "
    "85c47f75",
    "docs/status.md: Production and Preview 85c47f75 hold predictions, ratings and grades "
    "unchanged from the final close; the final close does not re-forecast Week 15",
)
PREVIEW_QUERY = (
    "select week, game_id, predicted_spread, predicted_total, predicted_spread_std_dev "
    "from season_release_games where release_id = '{release}' "
    "and week between 7 and 15 order by week, game_id"
)
PREVIEW_COLUMNS = (
    "week",
    "game_id",
    "predicted_spread",
    "predicted_total",
    "predicted_spread_std_dev",
)


class ForbiddenReadError(RuntimeError):
    """A read asked for a non-allowlisted column or file."""


def read_columns(
    path: Path, columns: list[str], allowed_files: frozenset[str]
) -> pd.DataFrame:
    """Parquet column projection restricted to the allowlisted columns and files."""
    bad = sorted(set(columns) - ALLOWED_COLUMNS)
    if bad:
        raise ForbiddenReadError(f"columns not allowlisted: {bad}")
    if path.name not in allowed_files:
        raise ForbiddenReadError(f"file not allowlisted: {path.name}")
    return pq.read_table(path, columns=columns).to_pandas()


def reconstruct_games(inputs: pd.DataFrame) -> pd.DataFrame:
    """Per game V5 margin/total/sigma from the two team rows (home minus away)."""
    home = inputs[inputs.is_home].set_index("game_id")
    away = inputs[~inputs.is_home].set_index("game_id")
    if not home.index.is_unique or not away.index.is_unique:
        raise ValueError("duplicate home or away rows for a game")
    if set(home.index) != set(away.index):
        raise ValueError("a game lacks its home or away row")
    away = away.loc[home.index]
    if not np.array_equal(home.v5_sigma.to_numpy(), away.v5_sigma.to_numpy()):
        raise ValueError("home and away v5_sigma differ")
    return pd.DataFrame(
        {
            "margin": home.v5 - away.v5,
            "total": home.v5 + away.v5,
            "sigma": home.v5_sigma,
        }
    )


def served_from_predictions(predictions: pd.DataFrame, week: int) -> pd.DataFrame:
    """Served margin/total/sigma per game from a long `predictions` table."""
    rows = predictions[predictions.week == week]
    wide = rows.pivot(index="game_id", columns="target", values="mean")
    sigma = rows[rows.target == "margin"].set_index("game_id").variance.pow(0.5)
    return pd.DataFrame(
        {"margin": wide["margin"], "total": wide["total"], "sigma": sigma}
    )


def served_from_release_rows(rows: pd.DataFrame, week: int) -> pd.DataFrame:
    """Served margin/total/sigma per game from release game rows."""
    rows = rows[rows.week == week].set_index("game_id")
    return pd.DataFrame(
        {
            "margin": rows.predicted_spread,
            "total": rows.predicted_total,
            "sigma": rows.predicted_spread_std_dev,
        }
    )


def compare_week(reconstructed: pd.DataFrame, served: pd.DataFrame, tol: float) -> dict:
    """Per-game comparison; every reconstructed game must be served and equal within tol."""
    missing = sorted(set(reconstructed.index) - set(served.index))
    common = reconstructed.index.intersection(served.index)
    gaps = {
        col: float(
            (reconstructed.loc[common, col] - served.loc[common, col]).abs().max()
        )
        if len(common)
        else float("nan")
        for col in ("margin", "total", "sigma")
    }
    finite = all(np.isfinite(g) for g in gaps.values())
    passed = (not missing) and finite and all(g <= tol for g in gaps.values())
    return {
        "games_reconstructed": int(len(reconstructed)),
        "games_compared": int(len(common)),
        "missing_in_served": [int(g) for g in missing],
        "served_only_games": int(len(set(served.index) - set(reconstructed.index))),
        "max_gap": {k: (v if np.isfinite(v) else None) for k, v in gaps.items()},
        "tolerance": tol,
        "passed": bool(passed),
    }


def week_status(entry: dict) -> tuple[str, str]:
    """Return (status, reason) for one week's evidence entry."""
    tier_a, tier_b = entry.get("tier_a"), entry.get("tier_b")
    if tier_a is not None:
        if tier_a["passed"]:
            return "A", "tier A candidate matches"
        return "FAILED", "tier A candidate differs beyond tolerance or lacks games"
    if tier_b is not None and tier_b["passed"]:
        if entry.get("chain"):
            return "B", "tier B matches; needs owner or Codex acceptance"
        return "UNRESOLVED", "tier B matches but no parity chain is cited"
    if tier_b is not None:
        return "FAILED", "tier B differs beyond tolerance or lacks games"
    return "UNRESOLVED", entry.get("missing_evidence") or "no tier A or tier B evidence"


def evaluate_gate(per_week: dict) -> dict:
    """Gate verdict over weeks 7-15; a week absent from `per_week` is UNRESOLVED."""
    statuses = {}
    for week in WEEKS:
        entry = per_week.get(week) or per_week.get(str(week))
        if entry is None:
            statuses[week] = ("UNRESOLVED", "week absent from evidence")
        else:
            statuses[week] = week_status(entry)
    labels = [s for s, _ in statuses.values()]
    failed = any(s in ("FAILED", "UNRESOLVED") for s in labels)
    needs_acceptance = [w for w, (s, _) in statuses.items() if s == "B"]
    if failed:
        verdict, code = "FAIL", 1
    elif needs_acceptance:
        verdict, code = "PASS_PENDING_ACCEPTANCE", 2
    else:
        verdict, code = "PASS", 0
    return {
        "verdict": verdict,
        "exit_code": code,
        "weeks": {str(w): {"status": s, "reason": r} for w, (s, r) in statuses.items()},
        "needs_owner_or_codex_acceptance": needs_acceptance,
        "unresolved_or_failed": [
            w for w, (s, _) in statuses.items() if s in ("FAILED", "UNRESOLVED")
        ],
    }


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_reconstructed(inputs_dir: Path) -> tuple[dict[int, pd.DataFrame], dict]:
    """Hash-checked per-week reconstructed games (projection of allowlisted columns)."""
    manifest = json.loads((inputs_dir / "manifest.json").read_bytes())
    out, hashes = {}, {}
    for week in WEEKS:
        name = f"inputs_week{week:02d}.parquet"
        path = inputs_dir / name
        digest = sha256_file(path)
        if digest != manifest["files"][name]:
            raise ValueError(f"{name} differs from its manifest hash")
        hashes[name] = digest
        frame = read_columns(
            path,
            ["game_id", "week", "is_home", "team", "v5", "v5_sigma"],
            frozenset({name}),
        )
        out[week] = reconstruct_games(frame)
    return out, {
        "manifest_sha256": sha256_file(inputs_dir / "manifest.json"),
        "files": hashes,
    }


def tier_a_week(week: int, reconstructed: pd.DataFrame, repo_main: Path) -> dict | None:
    cand = TIER_A_CANDIDATES.get(week)
    if cand is None:
        return None
    path = repo_main / PREVIEW_DIR / cand / "predictions.parquet"
    if not path.exists():
        return None
    preds = read_columns(
        path, ["game_id", "week", "target", "mean", "variance"], ALLOWED_FILES
    )
    result = compare_week(
        reconstructed, served_from_predictions(preds, week), TOLERANCE
    )
    result.update(
        candidate=cand,
        source=f"{PREVIEW_DIR}/{cand}/predictions.parquet",
        source_sha256=sha256_file(path),
    )
    if week in TIER_A_CAVEATS:
        result["caveat"] = TIER_A_CAVEATS[week]
    return result


def fetch_preview_rows() -> pd.DataFrame | None:
    """Read-only SELECT through the Preview wrapper; None when unavailable."""
    query = PREVIEW_QUERY.format(release=PREVIEW_ACTIVE_RELEASE)
    active = "select release_id from season_releases where status = 'active'"
    script = (
        "export PGOPTIONS='-c default_transaction_read_only=on'; "
        f'psql "$DATABASE_URL" -X -A -t -c "{active}" && '
        f'psql "$DATABASE_URL" -X --csv -c "{query}"'
    )
    try:
        proc = subprocess.run(
            ["zsh", "scripts/ops/with_preview_env.sh", "sh", "-c", script],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    head, _, body = proc.stdout.partition("\n")
    if head.strip() != PREVIEW_ACTIVE_RELEASE:
        return None
    frame = pd.read_csv(StringIO(body))
    if tuple(frame.columns) != PREVIEW_COLUMNS:
        return None
    return frame


def tier_b_week(
    week: int, reconstructed: pd.DataFrame, rows: pd.DataFrame | None
) -> dict | None:
    if rows is None or not (rows.week == week).any():
        return None
    result = compare_week(
        reconstructed, served_from_release_rows(rows, week), TOLERANCE
    )
    result.update(
        release_id=PREVIEW_ACTIVE_RELEASE,
        source="season_release_games (read-only SELECT, Preview active release)",
    )
    return result


def build_evidence(
    reconstructed: dict[int, pd.DataFrame],
    input_hashes: dict,
    repo_main: Path,
    preview_rows: pd.DataFrame | None,
) -> dict:
    per_week = {}
    for week in WEEKS:
        tier_a = tier_a_week(week, reconstructed[week], repo_main)
        tier_b = tier_b_week(week, reconstructed[week], preview_rows)
        entry = {
            "tier_a": tier_a,
            "tier_b": tier_b,
            "chain": list(PARITY_CHAIN) if tier_b else [],
        }
        if tier_a is None and tier_b is None:
            entry["missing_evidence"] = (
                "no retained local candidate predictions.parquet for this week and the "
                "Preview database read was unavailable"
            )
        per_week[week] = entry
    gate = evaluate_gate(per_week)
    return {
        "schema": SCHEMA,
        "tolerance": TOLERANCE,
        "inputs": input_hashes,
        "preview_database": {
            "release_id": PREVIEW_ACTIVE_RELEASE,
            "available": preview_rows is not None,
            "access": "scripts/ops/with_preview_env.sh, read-only SELECT of prediction columns",
        },
        "allowed_columns": sorted(ALLOWED_COLUMNS),
        "per_week": {str(w): per_week[w] for w in WEEKS},
        "gate": gate,
    }


def write_canonical(evidence: dict, output: Path) -> str:
    text = json.dumps(evidence, sort_keys=True, indent=2, allow_nan=False) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--inputs-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--repo-main",
        type=Path,
        default=Path(os.environ.get("CFB_REPO_MAIN", ".")),
        help="checkout holding artifacts/season/2026/preview (read-only)",
    )
    parser.add_argument("--no-preview-db", action="store_true", help="skip tier B")
    args = parser.parse_args(argv)
    reconstructed, input_hashes = load_reconstructed(args.inputs_dir)
    rows = None if args.no_preview_db else fetch_preview_rows()
    evidence = build_evidence(reconstructed, input_hashes, args.repo_main, rows)
    digest = write_canonical(evidence, args.output)
    gate = evidence["gate"]
    print(f"gate={gate['verdict']} evidence_sha256={digest}")
    for week, info in gate["weeks"].items():
        print(f"week {week}: {info['status']} ({info['reason']})")
    return gate["exit_code"]


if __name__ == "__main__":
    sys.exit(main())

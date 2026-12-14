"""Audit the pinned local v1 play mirror. No lake, scoring or model access."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd

from cks_picks_cfb.data.play_order import flag_unresolved_plays, missing_period
from scripts.research import repeatable_signals as screen

PLANS = Path(__file__).resolve().parents[3] / "docs/plans"
CENSUS = PLANS / "2026-10-08/repair-track-evidence/play-identity-census.json"
EVIDENCE = PLANS / "2026-12-08/cfbfastr-epa-evidence"
SEASONS = (2015, 2016, 2017, 2018, 2019, 2021)
TIMEOUTS = ["offense_timeouts", "defense_timeouts"]
FILLED = [
    "season",
    "week",
    "game_id",
    "quarter",
    "play_number",
    "down",
    "yards_to_first",
    "yards_to_goal",
    "yard_line",
    "yards_gained",
    "offense_score",
    "defense_score",
]
FIELDS = [*FILLED, *TIMEOUTS, "drive_number", "offense", "defense", "ppa"]
# E = features/byplay/enrichment.py, B = data/silver/builders.py.
TRACE = [
    (
        "Clock",
        "clock_minutes, clock_seconds",
        "absent",
        "absent",
        "B293–297 flattens clock. E678–755 drops it. Join before deriving seconds left in the half. Validate 0–15:00.",
    ),
    (
        "Period",
        "quarter or period",
        "quarter",
        "quarter",
        "E310–311 aliases period. E348–350 fills 0. E427–429 defaults half to 3 outside periods 1–4.",
    ),
    ("Down", "down", "down", "down", "E332–345 fills 0. Use nullable source."),
    (
        "Distance",
        "yards_to_first or distance",
        "yards_to_first",
        "yards_to_first",
        "E308–309 aliases distance. E332–345 fills 0. E513–528 treats zero as goal distance for success only.",
    ),
    (
        "Field position",
        "yards_to_goal, yard_line or yardline",
        "yards_to_goal, yard_line",
        "same as v1",
        "E312–313 aliases yardline. E332–345 fills both with 0.",
    ),
    (
        "Possession",
        "offense, defense",
        "offense, defense",
        "same as v1",
        "E678–684 retains both. E430–432 defaults missing home column to offense for home_away only.",
    ),
    (
        "Pre-play score",
        "offense_score, defense_score",
        "offense_score, defense_score",
        "same as v1",
        "E332–345 fills both with 0 before E426 subtracts. Verify score timing and possession changes before using as pre-play state.",
    ),
    (
        "Timeouts",
        "offense_timeouts, defense_timeouts",
        "offense_timeouts, defense_timeouts",
        "same as v1",
        "E692–693 passes through without fill. Model requirement pending.",
    ),
    (
        "Identity",
        "season, week, game_id, play_id",
        "game_id, drive_number, play_number",
        "season, game_id, source_play_id",
        "B291–299 and B308–325 use canonical week, id alias and game lookup. E348–350 fills season, week and game_id with 0. E278–305 splits provider and sequence paths. data/play_identity.py:124 preserves string IDs.",
    ),
    (
        "Order",
        "period, drive_number, play_number",
        "quarter, drive_number, play_number",
        "same plus order flags",
        "E348–350 fills play_number and quarter with 0. E466–469 recalculates drives if any drive number is missing. E475–481 resolves drive IDs. E768–770 flags v2 after filtering.",
    ),
    (
        "Play type",
        "play_type, yards_gained",
        "play_type, yards_gained",
        "same as v1",
        "E323–325 defaults to Uncategorized. E332–345 fills yards with 0. E434–464 sets unmatched flags to 0. E486–494 and E767 zero specific fumble yardage. E470–474 applies corrections.",
    ),
    (
        "PPA",
        "ppa",
        "ppa, ppa_missing_reason",
        "same as v1",
        "E326–345 records missingness before numeric fill. Rebuild with nullable_ppa=True to bypass the legacy zero fill.",
    ),
]


def coverage(frame: pd.DataFrame) -> dict:
    """Rates use every row in this group. A zero is observable, its origin is not."""

    def rate(mask: pd.Series) -> float:
        return round(int(mask.sum()) / len(frame), 8)

    invalid = {
        "down": frame.down.lt(1) | frame.down.gt(4),
        "yards_to_first": frame.yards_to_first.le(0),
        "yards_to_goal": frame.yards_to_goal.lt(1) | frame.yards_to_goal.gt(99),
        "missing_period": missing_period(frame),
        "overtime": frame.quarter.gt(4),
        "unresolved_order": frame.play_order_unresolved,
    }
    ranges = {}
    for field in TIMEOUTS:
        values = pd.to_numeric(frame[field], errors="raise").dropna()
        ranges[field] = (
            [float(values.min()), float(values.max())] if len(values) else None
        )
    reasons = frame.loc[frame.ppa.isna(), "ppa_missing_reason"].fillna("unspecified")
    return {
        "rows": len(frame),
        "null_rate": {name: rate(frame[name].isna()) for name in FIELDS},
        "zero_rate": {name: rate(frame[name].eq(0)) for name in FILLED},
        "flag_rate": {name: rate(mask) for name, mask in invalid.items()},
        "timeout_range": ranges,
        "ppa_missing_reason": reasons.value_counts().to_dict(),
    }


def profile(frame: pd.DataFrame) -> dict:
    if {"source_play_id", "clock", "clock_minutes", "clock_seconds"}.intersection(
        frame
    ):
        raise ValueError("Unexpected provider identity or clock in pinned byplay_v1")
    # Establish order on the full game stream before separating play types.
    rows = frame[[*FIELDS, "play_type", "ppa_missing_reason"]].join(
        flag_unresolved_plays(frame)
    )
    return {
        "columns": len(frame.columns),
        "has_source_play_id": False,
        "has_clock": False,
        "all": coverage(rows),
        "play_types": {
            kind: coverage(group)
            for kind, group in rows.groupby("play_type", observed=True, dropna=False)
        },
    }


def audit(root: Path) -> dict:
    if not root.is_dir():
        raise FileNotFoundError("CFB_LAB_LOCAL_ROOT must be a mounted local lab")
    refs = screen.silver_refs(root)
    if set(refs) != set(SEASONS):
        raise ValueError("Unexpected audit seasons")
    manifest = json.loads(
        screen._verified_file(root, screen.ROOT_MANIFEST).read_bytes()
    )
    census = {row["season"]: row for row in json.loads(CENSUS.read_text())["seasons"]}
    seasons = {}
    for year in SEASONS:
        ref = refs[year]["byplay"]
        # read_mirrored verifies the bytes, then the partition season, then the schema.
        stats = profile(screen.read_mirrored(root, ref, year))
        candidate = census[year]
        uri = candidate["ref_uri"]
        seasons[year] = {
            **stats,
            "byplay_v1": {"key": ref.uri, "sha256": ref.content_sha},
            "plays_pending": {
                "purpose": "audit, clock join and v2 rebuild"
                if year == 2021
                else "audit only",
                "rebuild_key": uri if uri in manifest["objects"] else None,
                "census_candidate": uri,
                "census_sha256": candidate["ref_sha256"],
            },
        }
    (collision,) = census[2021]["sequence_collisions"]
    if collision["game_id"] != 401310699:
        raise ValueError("Unexpected 2021 collision in census")
    return {
        "status": "partial",
        "source_manifest": screen.ROOT_MANIFEST,
        "silver_summary": screen.SILVER_SUMMARY,
        "trace": TRACE,
        "seasons": seasons,
        "collision_2021": collision,
    }


def report(data: dict) -> str:
    lines = [
        "# EPA input audit (partial)",
        "",
        "The local 6A mirror covers all retained byplay_v1 rows, including special teams. "
        "The [JSON evidence](input-audit.json) gives rates by season and play type, timeout ranges, PPA missing reasons and source hashes. "
        "Rates use all rows in each group. Zero counts include genuine zeros. Range flags overlap and do not establish model eligibility.",
        "",
        "## Input trace",
        "",
        "Paths relative to src/cks_picks_cfb. E refers to features/byplay/enrichment.py and B to data/silver/builders.py. "
        "Silver plays and v2 columns are traced from code, pending source verification.",
        "",
        "| Input | Silver plays | byplay_v1 | byplay_v2 | Processing |",
        "|---|---|---|---|---|",
        *["| " + " | ".join(row) + " |" for row in data["trace"]],
        "",
        "## Local coverage",
        "",
        "| Season | Plays | Null PPA | Down outside 1–4 | Distance ≤ 0 | Goal distance outside 1–99 | Missing period | Unresolved order | OT |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for year, entry in data["seasons"].items():
        group = entry["all"]
        flags = group["flag_rate"]
        rates = [
            flags[key]
            for key in (
                "down",
                "yards_to_first",
                "yards_to_goal",
                "missing_period",
                "unresolved_order",
                "overtime",
            )
        ]
        missing = sum(group["ppa_missing_reason"].values())
        lines.append(
            f"| {year} | {group['rows']:,} | {missing:,} ({group['null_rate']['ppa']:.3%}) | "
            + " | ".join(f"{v:.3%}" for v in rates)
            + " |"
        )
    c = data["collision_2021"]
    lines += [
        "",
        "## Identity and open source checks",
        "",
        f"The [October census](../../2026-10-08/repair-track-evidence/play-identity-census.json) records game {c['game_id']}, drive {c['drive_number']}, play {c['play_number']} with provider IDs {c['provider_play_ids']}. "
        "The v1 mirror lacks source_play_id and clock throughout. Its order flags cannot reveal discarded collisions. "
        'Rebuild v2 locally from verified 2021 Silver plays with build_preaggregation_pipeline(play_identity="byplay_v2", nullable_ppa=True). '
        "Check one-to-one clock matches on season, game_id and exact provider ID for retained plays. Compare v1 and v2 outside the collision and reconcile both IDs separately.",
        "",
        "No Preview objects were read. The census lists candidates only. Verify source lineage, payload hashes, clock coverage and join cardinality before advancing.",
        "",
        "| Season | Required for | 6A key | Unverified census candidate |",
        "|---|---|---|---|",
    ]
    for year, entry in data["seasons"].items():
        pin = entry["plays_pending"]
        key = (
            pin["rebuild_key"]
            or "Not in the rebuild manifest. Locate in the Preview lake."
        )
        lines.append(
            f"| {year} | {pin['purpose']} | {key} | `{pin['census_candidate']}` |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    data = audit(Path(os.environ["CFB_LAB_LOCAL_ROOT"]).expanduser())
    payload = json.dumps(data, allow_nan=False, indent=2) + "\n"
    markdown = report(data)
    EVIDENCE.mkdir(exist_ok=True)
    (EVIDENCE / "input-audit.json").write_text(payload)
    (EVIDENCE / "input-audit.md").write_text(markdown)


if __name__ == "__main__":
    main()

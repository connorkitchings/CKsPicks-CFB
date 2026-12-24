#!/usr/bin/env python3
"""Build ``conf/history/g4a_population_v1.json`` from the coverage inventory (offline).

Only each game's ``identity`` and whether ``forecasts`` is non-empty are accessed.
Partition bytes must match the committed inventory manifest.

    uv run python scripts/ops/build_g4a_population.py <inventory-dir>
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from cks_picks_cfb.season.history.outcomes.population import (
    CONFIG_PATH,
    OUTCOME_CUTOFF_UTC,
    parse_document,
)

MANIFEST = (
    Path(__file__).resolve().parents[2]
    / "docs/plans/2026-12-21/evidence/coverage-inventory-run-season-type"
    / "game-coverage-inventory.manifest.json"
)
SEASONS = (2025, 2026)


def build(inventory_dir: Path, manifest: Path = MANIFEST) -> dict[str, Any]:
    pinned = {
        p["name"]: p["sha256"] for p in json.loads(manifest.read_bytes())["partitions"]
    }
    cutoff = datetime.fromisoformat(OUTCOME_CUTOFF_UTC)
    doc: dict[str, Any] = {
        "schema_version": 1,
        "source": {},
        "games": [],
        "held": [],
        "cfp_excluded": [],
    }
    for season in SEASONS:
        name = f"game-coverage-inventory.season-{season}.json"
        data = (inventory_dir / name).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != pinned[name]:
            raise SystemExit(f"partition digest mismatch: {name}")
        doc["source"][name] = digest
        for game in json.loads(data)["games"]:
            identity = game["identity"]
            if identity["season"] != season:
                raise SystemExit(f"season mismatch in {name}")
            key = {"season": season, "game_id": int(identity["game_id"])}
            if identity["population"] == "cfp_2026":
                doc["cfp_excluded"].append(key)
                continue
            week = int(identity["week"])
            if season == 2026:
                if (identity["population"], identity["season_type"]) != (
                    "fbs_fbs",
                    "regular",
                ):
                    raise SystemExit("unexpected 2026 population")
                if 7 <= week <= 15:
                    doc["held"].append(key | {"week": week})
                    continue
                if not datetime.fromisoformat(identity["kickoff"]) < cutoff:
                    raise SystemExit("authorized 2026 game kicks off after the cutoff")
            doc["games"].append(
                key
                | {
                    "week": week,
                    "season_type": identity["season_type"],
                    "population": identity["population"],
                    "inventory_forecast": bool(game["forecasts"]),
                }
            )
    for part in ("games", "held", "cfp_excluded"):
        doc[part].sort(key=lambda g: (g["season"], g["game_id"]))
    parse_document(doc)  # counts and disjointness
    return doc


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory_dir", type=Path)
    parser.add_argument("--output", type=Path, default=CONFIG_PATH)
    args = parser.parse_args()
    data = (
        json.dumps(build(args.inventory_dir), sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(data)
    print(f"{args.output} sha256={hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    main()

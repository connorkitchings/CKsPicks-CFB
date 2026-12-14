"""Shared harness for the EPA aggregation fixtures.

``run_build_measurements`` runs ``build_measurements`` on the committed full-game fixture plays
and an explicit population and returns deterministic digests. The regression test and the
baseline capture both call it, so the baseline is produced by exactly the code path the test
runs. Capture the baseline from a checkout of the code under comparison by putting that
checkout's ``src`` first on the path::

    PYTHONPATH=<checkout>/src uv run python tests/fixtures/epa/aggregation/harness.py \\
        --out tests/fixtures/epa/aggregation/build_measurements_baseline.json

This module imports nothing from ``cks_picks_cfb.epa`` so it runs against older commits.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

FIXTURE_DIR = Path(__file__).resolve().parent
ID_COLUMNS = {
    "source_play_id": str,
    "drive_id": str,
    "drive_id_source": str,
}
FRAME_SORT = {
    "possessions": ["season", "game_id", "drive_id", "offense"],
    "scoring_events": ["season", "game_id", "source_event_id", "team"],
    "observations": ["season", "game_id", "team", "measurement_id", "unit_role"],
    "coverage": ["season", "slice", "measurement_id"],
}


def load_plays() -> pd.DataFrame:
    """The committed fixture plays (v2 columns, companion columns, Silver yards to goal)."""
    return pd.read_csv(FIXTURE_DIR / "plays.csv", dtype=ID_COLUMNS)


def load_population() -> pd.DataFrame:
    """Explicit population: every field ``build_measurements`` reads, nothing inferred.

    It has no ``outcome_valid`` or final points: the lab mirror holds no pinned 2021 games
    source (only byplay, drives and plays) and finals are never inferred from plays, so the
    final-score cap and the 94% reconciliation gate are not exercised. ``kickoff_utc`` is a
    fixed placeholder that is passed through to the observations.
    """
    return pd.read_csv(FIXTURE_DIR / "population.csv")


def frame_digest(name: str, frame: pd.DataFrame) -> dict:
    """Row-sorted canonical digest of one result frame."""
    from cks_picks_cfb.data.lake import canonical_frame_digest

    ordered = (
        frame.sort_values(FRAME_SORT[name], kind="mergesort")
        .reset_index(drop=True)
        # Float sums differ in the last bit between macOS arm64 and Linux x86.
        .round(9)
    )
    columns = list(ordered.columns)
    return {
        "rows": len(ordered),
        "columns": columns,
        "sha256": canonical_frame_digest(ordered, columns=columns),
    }


def run_build_measurements() -> dict:
    """Digests of the four frames and the canonical JSON of ``final_reconciliation``."""
    from cks_picks_cfb.ratings.possession_measurements import build_measurements

    result = build_measurements(
        byplay=load_plays(),
        population=load_population(),
        play_identity="byplay_v2",
    )
    return {
        "digests": {
            name: frame_digest(name, getattr(result, name)) for name in FRAME_SORT
        },
        "final_reconciliation_json": json.dumps(
            result.final_reconciliation, sort_keys=True, separators=(",", ":")
        ),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    import cks_picks_cfb

    print(f"measuring with {cks_picks_cfb.__file__}", file=sys.stderr)
    args.out.write_text(
        json.dumps(run_build_measurements(), indent=2, sort_keys=True) + "\n"
    )


if __name__ == "__main__":
    main()

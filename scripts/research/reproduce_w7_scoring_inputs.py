"""Reproduce the Week 7 `observations` and `scoring_events` pins from verified Silver pins.

R1 evidence (``docs/plans/2026-12-20/v6-path-to-confirmation.md``). The Week 7 manifest
(``w7_v1``) pins two objects written by rebuild ``6b-replay-w6-20261014-r1`` after the
cutoff. That rebuild is a deterministic function of three pinned Silver tables
(``byplay``, ``finals`` for the 329 completed Week 0-6 games, ``reconciliation``), the
committed Week 6 source lock and the rebuild code. This script reruns that function with
the rebuild's pinned code and reports whether the outputs match the pinned SHA-256
byte for byte. It reads Weeks 0-6 results only as inputs to that function (they are
Week 7 forecast inputs), writes nothing to any store and calls no provider.

The objects were written with pyarrow 20.0.0; byte identity needs that writer::

    git archive 57113245b40a9b74559180aa32a8b7d28791a35a src contracts | tar -x -C <dir>
    uv run --with pyarrow==20.0.0 python scripts/research/reproduce_w7_scoring_inputs.py \\
        --pinned-src <dir> --output <entries.json>
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd

REPOSITORY = Path(__file__).resolve().parents[2]
REVISION = REPOSITORY / "conf/season/2026/revision_manifest_w7_v1.json"
CODE_COMMIT = "57113245b40a9b74559180aa32a8b7d28791a35a"
PRE_CUTOFF_COMMIT = "26ab0b08e570d82750b467ab1caf94fff3eba917"
LOCK_COMMIT = "91072e42"
LOCK_PATH = "conf/rebuild/source_lock_2026_w6_v1.json"
OBSERVATION_KEY = ["season", "week", "game_id", "team", "measurement_id", "unit_role"]
DERIVED_FROM = ["byplay", "finals", "reconciliation"]


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPOSITORY, capture_output=True, text=True, check=True
    ).stdout.strip()


def reproduce(pinned_src: Path) -> dict:
    sys.path.insert(0, str(pinned_src / "src"))
    from dotenv import load_dotenv

    load_dotenv()
    import cks_picks_cfb

    imported = Path(cks_picks_cfb.__file__).resolve().parent
    if imported != (pinned_src / "src/cks_picks_cfb").resolve():
        raise RuntimeError(
            f"the pinned source tree is not the one imported: {imported}"
        )
    from cks_picks_cfb.data.data_first_possession_v1 import build_population
    from cks_picks_cfb.data.data_first_repair_v2 import reconcile_population
    from cks_picks_cfb.data.storage import get_storage
    from cks_picks_cfb.preseason_features import canonical_team
    from cks_picks_cfb.ratings import possession_measurements as pm
    from cks_picks_cfb.rebuild.recon_common import frame_digest, parquet_data

    revision = json.loads(REVISION.read_bytes())
    pins = revision["inputs"]
    storage = get_storage(environment="preview")

    def read(name: str) -> pd.DataFrame:
        raw = storage.read_bytes(pins[name]["uri"])
        if hashlib.sha256(raw).hexdigest() != pins[name]["sha256"]:
            raise RuntimeError(f"pinned {name} changed")
        return pd.read_parquet(io.BytesIO(raw))

    byplay, outcomes, reconciliation = (
        read("byplay"),
        read("finals"),
        read("reconciliation"),
    )
    lock = json.loads(git("show", f"{LOCK_COMMIT}:{LOCK_PATH}"))
    schedule = pd.DataFrame.from_records(
        [
            dict(zip(lock["games"]["columns"], row, strict=True))
            for row in lock["games"]["rows"]
        ]
    )
    schedule["game_id"] = schedule["game_id"].astype(int)
    schedule["week"] = schedule["week"].astype(int)
    schedule["season"] = 2026
    schedule["kickoff_utc"] = pd.to_datetime(schedule["start_date"], utc=True)
    for column in ("home_team", "away_team"):
        schedule[column] = schedule[column].map(canonical_team)
    schedule = schedule.sort_values(["week", "kickoff_utc", "game_id"]).reset_index(
        drop=True
    )
    completed = schedule[
        schedule.home_points.notna() & schedule.away_points.notna()
    ].copy()
    completed["completed"] = True
    expected = int(lock["research_2026_prediction_keys"]["completed_games"])
    if int(completed.week.max()) > 6 or len(completed) != expected:
        raise RuntimeError(
            "the lock does not hold exactly the completed Weeks 0-6 games"
        )
    raw_population, _ = reconcile_population(
        schedule=completed[
            [
                "season",
                "week",
                "game_id",
                "kickoff_utc",
                "home_team",
                "away_team",
                "completed",
            ]
        ],
        outcomes=outcomes[
            ["season", "game_id", "completed", "home_points", "away_points"]
        ],
        observed_games=completed[["season", "game_id"]],
        reconciliation=reconciliation,
        omissions={},
        scope="season_2026",
    )
    population = build_population(
        raw_population,
        scope="season_2026",
        expected_rows=expected,
        expected_eligible=expected,
    )
    built = pm.build_measurements(
        byplay=byplay, population=population, outcomes=outcomes, scope="season_2026"
    )
    observations = built.observations.sort_values(OBSERVATION_KEY).reset_index(
        drop=True
    )
    events = built.scoring_events.copy()
    events["admission"] = (
        events["admission"].fillna("baseline_unchanged")
        if "admission" in events.columns
        else "baseline_unchanged"
    )
    modules = sorted(
        str(Path(m.__file__).resolve().relative_to(pinned_src.resolve()))
        for name, m in sys.modules.items()
        if name.startswith("cks_picks_cfb") and getattr(m, "__file__", None)
    ) + ["contracts/teams.py"]
    lock_raw = subprocess.run(
        ["git", "show", f"{LOCK_COMMIT}:{LOCK_PATH}"],
        cwd=REPOSITORY,
        capture_output=True,
        check=True,
    ).stdout
    shared = {
        "code": {
            "commit": CODE_COMMIT,
            "files": modules,
            "pre_cutoff_commit": PRE_CUTOFF_COMMIT,
        },
        "derived_from": DERIVED_FROM,
        "git_inputs": [
            {
                "commit": git("rev-parse", LOCK_COMMIT),
                "path": LOCK_PATH,
                "sha256": hashlib.sha256(lock_raw).hexdigest(),
            }
        ],
        "method": "reproduction",
        "week": 7,
        "writer": "pyarrow 20.0.0",
    }
    return {
        "frame_digests": {
            "observations": frame_digest(observations),
            "scoring_events": frame_digest(events),
        },
        "entries": [
            {
                **shared,
                "input": "observations",
                "reproduced_sha256": hashlib.sha256(
                    parquet_data(observations)
                ).hexdigest(),
            },
            {
                **shared,
                "input": "scoring_events",
                "reproduced_sha256": hashlib.sha256(parquet_data(events)).hexdigest(),
            },
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pinned-src", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = reproduce(args.pinned_src)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result["frame_digests"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Build the overtime and regulation-margin fact table for the ten development seasons.

Read-only against the sealed Preview lake; writes only to `<lab-root>/output/`.

    zsh scripts/ops/with_preview_env.sh uv run python \
        scripts/research/build_overtime_facts.py --lab-root ~/cfb_ratings_lab_v6

Prints the stage hash and per-season counts as JSON.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import pandas as pd

from cks_picks_cfb.data.data_first_phase2d import DEVELOPMENT_SEASONS
from cks_picks_cfb.data.lake import read_dataset
from cks_picks_cfb.ratings.possession_rating_materializer import (
    _core_eligibility_refs,
)
from cks_picks_cfb.ratings_lab import game_facts
from cks_picks_cfb.ratings_lab.artifacts import (
    LocalLabStore,
    R2LabStore,
    ReadOnlySource,
    ResearchStorage,
    canonical_json,
    sha256,
)
from cks_picks_cfb.ratings_lab.corpus import _load_manifest, frame_bytes

STAGE = "overtime-facts"
OUTPUT_PREFIX = "ratings-lab/v1/v6-foundation/overtime-facts"
DATASETS = ("fbs_involved_games", "game_outcomes", "plays")


def _lake_source() -> ReadOnlySource:
    """Read-only Preview source; run through scripts/ops/with_preview_env.sh."""
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
    names = ("BUCKET", "ACCOUNT_ID", "ACCESS_KEY", "SECRET_KEY")
    config = {n: os.getenv(f"CFB_R2_PREVIEW_{n}", "") for n in names}
    if not all(config.values()):
        raise SystemExit(
            "CFB_R2_PREVIEW_{BUCKET,ACCOUNT_ID,ACCESS_KEY,SECRET_KEY} not set"
        )
    return ReadOnlySource(
        R2LabStore(
            bucket=config["BUCKET"],
            account=config["ACCOUNT_ID"],
            access=config["ACCESS_KEY"],
            secret=config["SECRET_KEY"],
            endpoint=os.getenv("CFB_R2_PREVIEW_ENDPOINT"),
        )
    )


def _code_sha256() -> str:
    parts = [Path(game_facts.__file__).read_bytes(), Path(__file__).read_bytes()]
    return sha256(b"\0".join(parts))


def _season_inputs(source, refs, season: int):
    games = read_dataset(source, refs[season]["fbs_involved_games"])
    games = games.loc[
        games["season_type"].astype(str).str.casefold().eq("regular")
        & games["completed"].astype(bool),
        list(game_facts.GAME_COLUMNS),
    ]
    ids = set(games["game_id"])
    outcomes = read_dataset(source, refs[season]["game_outcomes"])
    outcomes = outcomes.loc[
        outcomes["game_id"].isin(ids), list(game_facts.OUTCOME_COLUMNS)
    ]
    plays = read_dataset(source, refs[season]["plays"])
    plays = plays.loc[plays["game_id"].isin(ids), list(game_facts.PLAY_COLUMNS)]
    return games, outcomes, plays


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab-root", required=True)
    args = parser.parse_args()
    root = Path(args.lab_root).expanduser()

    source = _lake_source()
    storage = ResearchStorage(source, LocalLabStore(root / "output"))
    refs = _core_eligibility_refs(source, _load_manifest(storage, "repair"))
    if missing := [
        s
        for s in DEVELOPMENT_SEASONS
        if s not in refs or any(d not in refs[s] for d in DATASETS)
    ]:
        raise SystemExit(f"sealed Preview refs missing for seasons {missing}; stopping")

    frames = []
    for season in DEVELOPMENT_SEASONS:
        games, outcomes, plays = _season_inputs(source, refs, season)
        if games.empty or games["home_line_scores"].isna().all():
            raise SystemExit(f"line scores absent for season {season}; stopping")
        frames.append(game_facts.build_game_facts(games, outcomes, plays))
    facts = pd.concat(frames, ignore_index=True)

    input_refs = {
        str(season): {
            dataset: {
                "content_sha": refs[season][dataset].content_sha,
                "version_id": refs[season][dataset].version_id,
            }
            for dataset in DATASETS
        }
        for season in DEVELOPMENT_SEASONS
    }
    code_sha = _code_sha256()
    identity = sha256(canonical_json({"inputs": input_refs, "code_sha256": code_sha}))[
        :16
    ]

    counts = game_facts.summarize_facts(facts)
    quarantine = canonical_json(
        {
            "schema_version": "overtime_facts_quarantine_v1",
            "counts_by_season": counts,
            "games": game_facts.quarantine_games(facts),
        }
    )
    facts_ref = storage.write(
        key=f"{OUTPUT_PREFIX}/{identity}/facts.parquet", data=frame_bytes(facts)
    )
    quarantine_ref = storage.write(
        key=f"{OUTPUT_PREFIX}/{identity}/quarantine.json", data=quarantine
    )
    stage = storage.publish_stage(
        stage=STAGE,
        identity=identity,
        children=[facts_ref, quarantine_ref],
        metadata={
            "input_refs": input_refs,
            "code_sha256": code_sha,
            "facts_sha256": facts_ref.sha256,
            "quarantine_sha256": quarantine_ref.sha256,
            "counts_by_season": counts,
        },
    )
    print(
        json.dumps(
            {
                "identity": identity,
                "stage_key": stage.key,
                "stage_sha256": stage.sha256,
                "facts_sha256": facts_ref.sha256,
                "quarantine_sha256": quarantine_ref.sha256,
                "counts_by_season": counts,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()

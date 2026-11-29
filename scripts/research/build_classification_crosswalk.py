"""Build the season-specific team classification crosswalk and game populations.

Team pulls come from pinned CFBD `/teams` files under
`<lab-root>/source/cfbd-2026-11-15/`; games come from the sealed Preview lake
(read-only). Writes only to `<lab-root>/output/`.

    zsh scripts/ops/with_preview_env.sh uv run python \
        scripts/research/build_classification_crosswalk.py --lab-root ~/cfb_ratings_lab_v6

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

STAGE = "classification"
OUTPUT_PREFIX = "ratings-lab/v1/v6-foundation/classification"
TEAM_PULL_DIR = "cfbd-2026-11-15"
TEAM_PULL_SHA256 = {
    2015: "947359f00946ae40ebbacd75ce91e94eb676455bf0f596f4e398f665199990bf",
    2016: "3650be057492a4e1e6721acb410e4a4639964f68327eebdf19e4c72c846de9d1",
    2017: "803696fa0c78ecaaa1abced7f20e56af3f4a6a70104f6e274f2ba557f1fb42cf",
    2018: "23f7c74f369d1e63fdb43dbe7b2f14e71b4438524f67bd0f43aeb8f03ba064a7",
    2019: "719b72a5af0202b2ac93015c790a4f2e5b246cf52e6f89af963845ada55a160d",
    2021: "c7a9c031fa99cbb296232c577b6dbfe21ae80a2c363ea97609528e59e320f720",
    2022: "2272d7f19c38bf307478dda134e4621244e4a27ba382c22fc4dedcc379bd7439",
    2023: "7c5f1debf95de5fe7468c1aa0221bbe20b617ec83277bb66fd0a310884863571",
    2024: "889c37ab96b71c99240e113fbeff9c7b01436591059a2abcadf6d464b14598b0",
    2025: "78d129eb285cc28a449dd6ea0bed158198998960b7186e78436ad3c2573114ba",
}
TEAM_PULL_PINS = {
    season: (f"{TEAM_PULL_DIR}/teams_{season}.json", digest)
    for season, digest in TEAM_PULL_SHA256.items()
}
GAME_DATASET = "fbs_involved_games"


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab-root", required=True)
    args = parser.parse_args()
    root = Path(args.lab_root).expanduser()

    lake = _lake_source()
    output = LocalLabStore(root / "output")
    storage = ResearchStorage(lake, output)
    team_storage = ResearchStorage(
        ReadOnlySource(LocalLabStore(root / "source")), output
    )

    refs = _core_eligibility_refs(lake, _load_manifest(storage, "repair"))
    if missing := [
        s for s in DEVELOPMENT_SEASONS if GAME_DATASET not in refs.get(s, {})
    ]:
        raise SystemExit(f"sealed Preview refs missing for seasons {missing}; stopping")

    pulls = game_facts.load_team_pulls(team_storage, TEAM_PULL_PINS)
    teams = game_facts.build_team_crosswalk(pulls)

    columns = list(
        game_facts.CLASSIFICATION_GAME_COLUMNS
        + game_facts.CLASSIFICATION_OPTIONAL_COLUMNS
    )
    frames = []
    for season in DEVELOPMENT_SEASONS:
        games = read_dataset(lake, refs[season][GAME_DATASET])
        games = games.loc[
            games["season_type"].astype(str).str.casefold().eq("regular")
            & games["completed"].astype(bool)
        ]
        frames.append(games.loc[:, [c for c in columns if c in games.columns]])
    games = pd.concat(frames, ignore_index=True)
    population = game_facts.build_game_population(games, teams)

    input_refs = {
        str(season): {
            "content_sha": refs[season][GAME_DATASET].content_sha,
            "version_id": refs[season][GAME_DATASET].version_id,
        }
        for season in DEVELOPMENT_SEASONS
    }
    code_sha = _code_sha256()
    identity = sha256(
        canonical_json(
            {
                "inputs": input_refs,
                "team_pulls": TEAM_PULL_SHA256,
                "code_sha256": code_sha,
            }
        )
    )[:16]

    counts = game_facts.summarize_population(population)
    quarantined = population.loc[population["population"].eq("quarantined")]
    quarantine = canonical_json(
        {
            "schema_version": "classification_quarantine_v1",
            "counts_by_season": counts,
            "games": [
                {
                    "season": int(r.season),
                    "game_id": int(r.game_id),
                    "reason": str(r.quarantine_reason),
                }
                for r in quarantined.itertuples(index=False)
            ],
        }
    )
    prefix = f"{OUTPUT_PREFIX}/{identity}"
    teams_ref = storage.write(key=f"{prefix}/teams.parquet", data=frame_bytes(teams))
    population_ref = storage.write(
        key=f"{prefix}/game_population.parquet", data=frame_bytes(population)
    )
    quarantine_ref = storage.write(key=f"{prefix}/quarantine.json", data=quarantine)
    stage = storage.publish_stage(
        stage=STAGE,
        identity=identity,
        children=[teams_ref, population_ref, quarantine_ref],
        metadata={
            "input_refs": input_refs,
            "team_pull_sha256": {str(k): v for k, v in TEAM_PULL_SHA256.items()},
            "code_sha256": code_sha,
            "teams_sha256": teams_ref.sha256,
            "game_population_sha256": population_ref.sha256,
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
                "teams_sha256": teams_ref.sha256,
                "game_population_sha256": population_ref.sha256,
                "quarantine_sha256": quarantine_ref.sha256,
                "counts_by_season": counts,
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()

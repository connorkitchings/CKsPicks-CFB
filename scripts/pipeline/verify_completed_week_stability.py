#!/usr/bin/env python3
"""Stop gate: completed-week schedule and finals must not change during a rollover.

The incremental close/open path refreshes the season schedule and rebuilds
``games``/``game_outcomes`` Silver from the fresh capture. Before anything
derives from them, this gate compares every completed week below the just-
closed week against the previous certified revision. Any difference stops the
run and names the affected games; the affected history then needs an explicitly
approved repair, never a silent rewrite.

Two column groups cannot differ meaningfully between Silver versions and are
excluded from the comparison (a denylist: any other column, including ones
added later, is compared):

- Provenance (``__capture_id``, ``__captured_at``, ``__capture_provider``) is
  re-stamped on every Silver build.
- ``*_postgame_elo`` is recomputed by CFBD for the most recently completed week
  as the next week finishes (verified 2026-10-25: exactly the Week 7 games
  moved while pregame Elo and finals stayed identical, and no code outside the
  ingester reads any ``_elo`` column). ``*_pregame_elo`` stays gated.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import pandas as pd
from dotenv import load_dotenv
from pandas.api.types import is_numeric_dtype

from cks_picks_cfb.data.lake import DatasetRef, read_dataset
from cks_picks_cfb.data.silver import SILVER_CONTRACTS
from cks_picks_cfb.data.storage import get_storage


def _ref_from_key(storage, key: str) -> DatasetRef:
    """A controller ref JSON object in storage holding a full DatasetRef."""
    return DatasetRef(**json.loads(storage.read_bytes(key).decode()))


def _ref_from_input(dataset: str, entry: dict[str, Any]) -> DatasetRef:
    """A revision-manifest input (``uri`` plus ``sha256``)."""
    version = entry["uri"].split("version=", 1)[1].split("/", 1)[0]
    return DatasetRef(
        dataset=dataset,
        version_id=version,
        schema_version=SILVER_CONTRACTS[dataset].schema_version,
        content_sha=entry["sha256"],
        uri=entry["uri"],
    )


def _completed_week_ids(games: pd.DataFrame, through_week: int) -> set[Any]:
    return set(games.loc[games["week"] <= through_week, "game_id"])


#: Columns excluded from the row comparison; see the module docstring for the
#: evidence behind each exclusion.
COMPARISON_EXCLUSIONS = frozenset(
    {
        "__capture_id",
        "__captured_at",
        "__capture_provider",
        "home_postgame_elo",
        "away_postgame_elo",
    }
)

#: Extra ``games`` columns excluded only when a caller opts in with
#: ``--allow-metadata-corrections`` (the Monday ``refresh-schedule`` command).
#: They are display or kickoff metadata that CFBD legitimately corrects or fills
#: in after a week completes (``attendance`` and ``excitement_index`` arrive
#: late). Kickoff corrections stay guarded by the eligibility and cutoff check
#: in ``scripts/pipeline/build_market_revision.py``. Scores, teams, week,
#: ``neutral_site``, pregame Elo, the game set and ``game_outcomes`` stay strict.
METADATA_CORRECTION_EXCLUSIONS = frozenset(
    {
        "kickoff_utc",
        "start_time_tbd",
        "venue",
        "venue_id",
        "attendance",
        "excitement_index",
        "highlights",
        "notes",
    }
)


def _comparable(
    frame: pd.DataFrame, exclusions: frozenset[str] = COMPARISON_EXCLUSIONS
) -> pd.DataFrame:
    """Drop the excluded columns, keeping every other column in the comparison."""
    return frame.drop(columns=sorted(set(frame.columns) & exclusions))


def _value_differences(
    label: str,
    new: pd.DataFrame,
    previous: pd.DataFrame,
    game_ids: list[Any],
) -> list[str]:
    problems: list[str] = []
    new_index = new.set_index("game_id")
    previous_index = previous.set_index("game_id")
    only_new = [c for c in new_index.columns if c not in previous_index.columns]
    only_previous = [c for c in previous_index.columns if c not in new_index.columns]
    for column in sorted(only_new):
        problems.append(f"{label}: column {column} exists only in the new data")
    for column in sorted(only_previous):
        problems.append(f"{label}: column {column} exists only in the previous data")
    shared_columns = [c for c in new_index.columns if c in previous_index.columns]
    new_frame = new_index.loc[game_ids, shared_columns]
    previous_frame = previous_index.loc[game_ids, shared_columns]
    # A column holds floats while any game is unplayed and integers once none is
    # (the final close), so numeric columns compare by value, not by dtype.
    numeric = {
        column: "float64"
        for column in shared_columns
        if is_numeric_dtype(new_frame[column])
        and is_numeric_dtype(previous_frame[column])
    }
    differing = (
        new_frame.astype(numeric)
        .astype(str)
        .ne(previous_frame.astype(numeric).astype(str))
    )
    for game_id in differing.index[differing.any(axis=1)]:
        columns = sorted(differing.columns[differing.loc[game_id]])
        problems.append(f"{label}: game {game_id} changed columns {columns}")
    return problems


def compare_completed_weeks(
    new_games: pd.DataFrame,
    previous_games: pd.DataFrame,
    new_outcomes: pd.DataFrame,
    previous_outcomes: pd.DataFrame,
    *,
    through_week: int,
    allow_metadata_corrections: bool = False,
) -> list[str]:
    """Return one message per completed-week row that differs, in game order.

    ``allow_metadata_corrections`` additionally ignores
    ``METADATA_CORRECTION_EXCLUSIONS`` in ``games``; ``game_outcomes`` is
    always compared strictly.
    """
    games_exclusions = COMPARISON_EXCLUSIONS
    if allow_metadata_corrections:
        games_exclusions = games_exclusions | METADATA_CORRECTION_EXCLUSIONS
    problems: list[str] = []
    new_ids = _completed_week_ids(new_games, through_week)
    previous_ids = _completed_week_ids(previous_games, through_week)
    for game_id in sorted(previous_ids - new_ids, key=str):
        problems.append(
            f"games: game {game_id} is missing from the new completed-week scope"
        )
    for game_id in sorted(new_ids - previous_ids, key=str):
        problems.append(f"games: game {game_id} is new in the completed-week scope")
    shared_ids = sorted(new_ids & previous_ids, key=str)
    problems.extend(
        _value_differences(
            "games",
            _comparable(new_games[new_games["week"] <= through_week], games_exclusions),
            _comparable(
                previous_games[previous_games["week"] <= through_week],
                games_exclusions,
            ),
            shared_ids,
        )
    )
    outcomes = new_outcomes[new_outcomes["game_id"].isin(new_ids)]
    previous = previous_outcomes[previous_outcomes["game_id"].isin(previous_ids)]
    outcome_ids = sorted(set(outcomes["game_id"]) & set(previous["game_id"]), key=str)
    for game_id in sorted(set(outcomes["game_id"]) - set(previous["game_id"]), key=str):
        problems.append(
            f"game_outcomes: game {game_id} has a finals row that the certified "
            "previous outcomes lack"
        )
    for game_id in sorted(set(previous["game_id"]) - set(outcomes["game_id"]), key=str):
        problems.append(f"game_outcomes: game {game_id} lost its certified finals row")
    problems.extend(
        _value_differences(
            "game_outcomes", _comparable(outcomes), _comparable(previous), outcome_ids
        )
    )
    return problems


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--new-games-ref", required=True)
    parser.add_argument("--new-outcomes-ref", required=True)
    parser.add_argument("--previous-games", required=True)
    parser.add_argument("--previous-outcomes", required=True)
    parser.add_argument("--through-week", type=int, required=True)
    parser.add_argument(
        "--environment", choices=("preview", "production"), required=True
    )
    parser.add_argument(
        "--allow-metadata-corrections",
        action="store_true",
        help="Ignore display and kickoff metadata columns of games "
        "(Monday refresh-schedule only; the Sunday close stays strict).",
    )
    args = parser.parse_args()
    storage = get_storage(environment=args.environment)
    problems = compare_completed_weeks(
        read_dataset(storage, _ref_from_key(storage, args.new_games_ref)),
        read_dataset(
            storage, _ref_from_input("games", json.loads(args.previous_games))
        ),
        read_dataset(storage, _ref_from_key(storage, args.new_outcomes_ref)),
        read_dataset(
            storage,
            _ref_from_input("game_outcomes", json.loads(args.previous_outcomes)),
        ),
        through_week=args.through_week,
        allow_metadata_corrections=args.allow_metadata_corrections,
    )
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print(
            f"Completed-week history changed in {len(problems)} place(s); "
            "stop the rollover and route the affected games to an approved repair.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    print(
        f"Completed weeks 0..{args.through_week} match the previous certified revision."
    )


if __name__ == "__main__":
    main()

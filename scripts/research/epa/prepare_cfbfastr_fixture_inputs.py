"""Write the input CSVs for the cfbfastR EP/EPA reference fixtures.

Reads the pinned 2021 lab files read-only, verifies their SHA-256s and writes
three committed inputs that `generate_cfbfastr_fixtures.R` scores:

- `tests/fixtures/epa/ep_model_layer_input.csv`: a structured grid of edge
  states plus a seeded sample of eligible 2021 scrimmage states.
- `tests/fixtures/epa/epa_sequences_input.csv`: every byplay_v2 row of three
  hand-picked games joined one-to-one to Silver plays.
- `tests/fixtures/epa/epa_clock_recovered_input.csv`: the same rows of
  postseason game 401331241, whose Silver clocks are all null, with the clocks
  recovered from the raw capture (`cks_picks_cfb.epa.clock`) filled in.

With `--week N` or `--postseason` it instead writes `epa_sequences_input.csv`
for every byplay_v2 game of 2021 week N, or of the 2021 postseason with
recovered clocks, plus a `receipt.json` of its pins, to
`$CFB_LAB_LOCAL_ROOT/output/epa-r-reference/2021-weekN/` or `2021-postseason/`
(create-once: refuses if the input is already there). Nothing under `tests/`
is touched. Postseason games are the Silver plays rows of the 2021 postseason
capture named in the clock-recovery pin; they must equal the recovered table's
games.

With `--season 2026 --week N` it writes the same lab files to
`output/epa-r-reference/2026-weekN-fumble-rule/` from the certified final-close revision
manifest instead: the Preview R2 lake is opened read-only, every object is
checked against the manifest's SHA-256s (`plays` against the sealed parent of
the base `byplay`), and `byplay_v2` is built in memory with the reads, scope and
stop gates of `scripts/pipeline/build_epa_candidate.py`. Nothing is written to
the lake. The 2026 input has the fumble coverage rule applied
(`cks_picks_cfb.epa.fumble`: `Fumble` rows retyped from their text, no-play rows
dropped) and goes to `2026-weekN-fumble-rule/` only; `receipt.json` records the
rule counts. Score it with `generate_cfbfastr_fixtures.R --season 2026 --week N
--fumble-rule`.

The lab root comes from `CFB_LAB_LOCAL_ROOT`. Run from the repository root:
`uv run python scripts/research/epa/prepare_cfbfastr_fixture_inputs.py
[--week N | --postseason]` or `... --season 2026 --week N`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.epa.clock import (
    CLOCK_PIN_PATH,
    apply_recovered_clock,
    load_recovered_clock,
)
from cks_picks_cfb.epa.fumble import fumble_engine_types, fumble_rule_counts

REPO = Path(__file__).resolve().parents[3]
MANIFEST_2026 = "conf/season/2026/revision_manifest_w16_v1.json"
OUT = REPO / "tests/fixtures/epa"
SAMPLE_SIZE = 500
SAMPLE_SEED = 20261208
V2 = (
    "output/ratings-lab/v1/runs/epa-byplay-v2-2021-dee7d8891103/byplay_v2.parquet",
    "3a6944d04d907e44c307265a68569d171bc420debf80ed3097073a5c83a5a62d",
)
PLAYS_SHA = "3a3d34bd58138306ab5cdc64b3debe8c4108567017a1a588466467a5242f4d1d"
PLAYS = (f"source/silver-mirror/plays/{PLAYS_SHA}.parquet", PLAYS_SHA)
KEYS = ["season", "game_id", "source_play_id"]
# Why each game is in the EPA layer is recorded in generate_cfbfastr_fixtures.R.
SEQUENCE_GAMES = (401310699, 401331241, 401309648)
CLOCK_RECOVERED_GAME = 401331241
PLAY_COLUMNS = [
    "play_id",
    "game_id",
    "season",
    "week",
    "drive_id",
    "drive_number",
    "play_number",
    "offense",
    "offense_conference",
    "defense",
    "defense_conference",
    "home",
    "away",
    "offense_score",
    "defense_score",
    "period",
    "clock_minutes",
    "clock_seconds",
    "offense_timeouts",
    "defense_timeouts",
    "yardline",
    "yards_to_goal",
    "down",
    "distance",
    "scoring",
    "yards_gained",
    "play_type",
    "play_text",
    "ppa",
    "wallclock",
]
STATE_COLUMNS = [
    "seconds_left_in_half",
    "down",
    "distance",
    "yards_to_goal",
    "pos_score_diff",
]

DOWNS = (1, 2, 3, 4)
DISTANCES = (1, 2, 3, 5, 10, 15, 20, 30, 99)
YARDS_TO_GOAL = (1, 2, 5, 10, 20, 25, 50, 75, 80, 90, 98, 99)
SECONDS = (0, 1, 30, 119, 120, 121, 900, 1799, 1800)
SCORE_DIFFS = (-70, -35, -8, -7, -3, -1, 0, 1, 3, 7, 8, 35, 70)
# (seconds_left_in_half, down, distance, yards_to_goal, pos_score_diff)
ANCHORS = (
    (1800, 1, 10, 75, 0),
    (900, 3, 7, 45, -3),
    (119, 4, 2, 30, -7),
    (30, 2, 5, 10, 8),
)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_pinned(root: Path, pin: tuple[str, str]) -> pd.DataFrame:
    path = root / pin[0]
    digest = sha256_file(path)
    if digest != pin[1]:
        raise SystemExit(f"SHA-256 mismatch for {path}: {digest} != {pin[1]}")
    return pd.read_parquet(path)


def grid_states() -> pd.DataFrame:
    """Edge states: one- and two-dimension sweeps around anchors, never a full product."""
    rows: set[tuple[int, int, int, int, int]] = set()
    for ytg in YARDS_TO_GOAL:  # every down at each field-position edge
        for down in DOWNS:
            rows.add((900, down, min(10, ytg), ytg, 0))
    for ytg in (1, 2, 5, 10):  # goal to go: distance equals yards to goal
        for down in DOWNS:
            for secs in (1800, 120, 1):
                rows.add((secs, down, ytg, ytg, 0))
    for secs, down, dist, ytg, diff in ANCHORS:  # one dimension at a time
        rows.update((secs, d, dist, ytg, diff) for d in DOWNS)
        rows.update((secs, down, x, max(ytg, x), diff) for x in DISTANCES)
        rows.update((secs, down, min(dist, y), y, diff) for y in YARDS_TO_GOAL)
        rows.update((s, down, dist, ytg, diff) for s in SECONDS)
        rows.update((secs, down, dist, ytg, s) for s in SCORE_DIFFS)
    for down, dist, ytg in ((1, 10, 75), (4, 3, 35)):  # clock by score
        rows.update((s, down, dist, ytg, d) for s in SECONDS for d in SCORE_DIFFS)
    grid = pd.DataFrame(sorted(rows), columns=STATE_COLUMNS)
    grid.insert(0, "source", "grid")
    return grid


def sample_states(joined: pd.DataFrame) -> pd.DataFrame:
    eligible = joined[
        joined["clock_minutes"].notna()
        & joined["clock_seconds"].notna()
        & joined["down"].between(1, 4)
        & (joined["distance"] > 0)
        & joined["yards_to_goal"].between(1, 99)
        & joined["period"].between(1, 4)
    ].sort_values(KEYS)
    picked = eligible.sample(
        n=SAMPLE_SIZE, random_state=np.random.RandomState(SAMPLE_SEED)
    )
    picked = picked.sort_values(KEYS)
    half_bonus = np.where(picked["period"].isin([1, 3]), 900, 0)
    seconds = picked["clock_minutes"] * 60 + picked["clock_seconds"] + half_bonus
    return pd.DataFrame(
        {
            "source": "sample_2021",
            "season": picked["season"].to_numpy(),
            "game_id": picked["game_id"].astype(str).to_numpy(),
            "source_play_id": picked["source_play_id"].to_numpy(),
            "seconds_left_in_half": seconds.astype("int64").to_numpy(),
            "down": picked["down"].to_numpy(),
            "distance": picked["distance"].to_numpy(),
            "yards_to_goal": picked["yards_to_goal"].to_numpy(),
            "pos_score_diff": (
                picked["offense_score"] - picked["defense_score"]
            ).to_numpy(),
        }
    )


def sequence_rows(
    v2: pd.DataFrame, joined: pd.DataFrame, games: tuple[int, ...]
) -> pd.DataFrame:
    rows = joined[joined["game_id"].isin(games)]
    found = set(rows["game_id"])
    if found != set(games):
        raise SystemExit(f"Sequence games missing from v2: {set(games) - found}")
    if len(rows) != v2["game_id"].isin(games).sum():
        raise SystemExit("Sequence rows do not cover every v2 row of the chosen games")
    return (
        rows[["source_play_id", *PLAY_COLUMNS]]
        .sort_values(["game_id", "source_play_id"])
        .reset_index(drop=True)
    )


def apply_fumble_rule(rows: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Sequence rows with the fumble coverage rule applied, and its receipt entry."""
    types = fumble_engine_types(rows)
    keys = pd.MultiIndex.from_arrays(
        [rows["season"], rows["game_id"], rows["play_id"].astype(str)]
    )
    fumble = rows["play_type"].eq("Fumble").to_numpy()
    play_type = rows["play_type"].to_numpy(dtype=object, copy=True)
    play_type[fumble] = types.reindex(keys[fumble]).to_numpy(dtype=object)
    kept = ~(fumble & pd.isna(play_type))
    receipt = {
        "module": fumble_engine_types.__module__,
        **fumble_rule_counts(types),
    }
    return rows.assign(play_type=play_type)[kept].reset_index(drop=True), receipt


def write_csv(frame: pd.DataFrame, name: str) -> None:
    path = OUT / name
    frame.to_csv(path, index=False, lineterminator="\n")
    print(f"wrote {path.relative_to(REPO)}: {len(frame)} rows")


def with_recovered_clock(joined: pd.DataFrame, recovered: pd.DataFrame) -> pd.DataFrame:
    """`joined` with null Silver clocks filled from the recovered table."""
    return apply_recovered_clock(joined, recovered).drop(columns="clock_source")


def clock_recovery_pin() -> dict:
    return json.loads(CLOCK_PIN_PATH.read_text())["seasons"]["2021"]


def postseason_games(plays: pd.DataFrame, recovered: pd.DataFrame) -> tuple[int, ...]:
    """Games of the 2021 postseason capture; must equal the recovered table's."""
    capture_id = clock_recovery_pin()["capture"]["capture_id"]
    captured = plays.loc[plays["__capture_id"] == capture_id, "game_id"]
    if set(captured) != set(recovered["game_id"]):
        raise SystemExit("Postseason capture games differ from the recovered clocks")
    return tuple(sorted(captured.unique()))


def write_lab_inputs(
    root: Path,
    label: str,
    selection: dict,
    games: tuple[int, ...],
    v2: pd.DataFrame,
    joined: pd.DataFrame,
    extra_pins: dict | None = None,
    *,
    season: int = 2021,
    pins: dict | None = None,
    rule: Callable[[pd.DataFrame], tuple[pd.DataFrame, dict]] | None = None,
) -> None:
    """Write one selection's sequence input and receipt to the lab, create-once.

    ``pins`` records the inputs read; it defaults to the pinned 2021 lab files. ``rule``
    rewrites the sequence rows after their coverage check and is recorded in the receipt.
    """
    if not games:
        raise SystemExit(f"No byplay_v2 games in {season} {label}")
    if pins is None:
        pins = {
            "byplay_v2": {"path": V2[0], "sha256": V2[1]},
            "plays": {"path": PLAYS[0], "sha256": PLAYS[1]},
        }
    out_dir = root / f"output/epa-r-reference/{season}-{label}"
    target = out_dir / "epa_sequences_input.csv"
    receipt = out_dir / "receipt.json"
    if target.exists() or receipt.exists():
        raise SystemExit(f"Refusing to overwrite existing outputs in {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = sequence_rows(v2, joined, games)
    if rule is not None:
        rows, applied = rule(rows)
        extra_pins = {**(extra_pins or {}), "fumble_rule": applied}
    tmp = target.with_name(target.name + ".tmp")
    rows.to_csv(tmp, index=False, lineterminator="\n")
    tmp.rename(target)
    receipt.write_text(
        json.dumps(
            {
                "season": season,
                **selection,
                "games": len(games),
                **pins,
                **(extra_pins or {}),
                "epa_sequences_input.csv": {
                    "rows": len(rows),
                    "sha256": sha256_file(target),
                },
            },
            indent=2,
        )
        + "\n"
    )
    print(f"wrote {target}: {len(rows)} rows from {len(games)} games")


def join_plays(v2: pd.DataFrame, plays: pd.DataFrame) -> pd.DataFrame:
    """byplay_v2 keys joined one-to-one to Silver plays (`play_id` = source play)."""
    if (
        v2.duplicated(KEYS).any()
        or plays.duplicated(["season", "game_id", "play_id"]).any()
    ):
        raise SystemExit("Join keys are not unique")
    joined = v2[KEYS].merge(
        plays.rename(columns={"play_id": "source_play_id"}).assign(
            play_id=plays["play_id"]
        ),
        on=KEYS,
        how="inner",
        validate="1:1",
    )
    if len(joined) != len(v2):
        raise SystemExit(f"v2 to plays join matched {len(joined)} of {len(v2)} rows")
    return joined


def read_2026(reader) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """In-scope `byplay_v2`, its Silver plays and the input pins of the 2026 close.

    The reads, scope and stop gates are those of `build_epa_candidate.build_candidate`.
    """
    if str(REPO) not in sys.path:  # `scripts` is not an installed package
        sys.path.append(str(REPO))
    from cks_picks_cfb.data.lake import read_dataset
    from cks_picks_cfb.data.play_identity import BYPLAY_V2
    from cks_picks_cfb.epa.candidate import (
        THROUGH_WEEK,
        in_scope_game_ids,
        require_clocks_on_scope,
        require_v2_matches_v1,
    )
    from cks_picks_cfb.features.byplay.enrichment import allplays_to_byplay
    from scripts.pipeline.build_epa_candidate import _input_ref, plays_ref

    raw = (REPO / MANIFEST_2026).read_bytes()
    inputs = json.loads(raw)["inputs"]
    refs = {
        "games": _input_ref("games", inputs["schedule"]),
        "teams": _input_ref("teams", inputs["teams"]),
        "byplay": _input_ref("byplay", inputs["byplay"]),
    }
    refs["plays"] = plays_ref(
        reader, refs["byplay"], {k: refs[k] for k in ("games", "teams")}
    )
    frames = {name: read_dataset(reader, ref) for name, ref in refs.items()}
    scope = in_scope_game_ids(frames["games"], THROUGH_WEEK)
    plays = frames["plays"]
    plays = plays[plays["game_id"].astype("int64").isin(scope)].reset_index(drop=True)
    require_clocks_on_scope(plays)
    v2 = allplays_to_byplay(plays, nullable_ppa=True, play_identity=BYPLAY_V2)
    v1 = frames["byplay"]
    require_v2_matches_v1(
        v1[v1["game_id"].astype("int64").isin(scope)].reset_index(drop=True), v2
    )
    pins = {
        "base_manifest": {
            "path": MANIFEST_2026,
            "sha256": hashlib.sha256(raw).hexdigest(),
        },
        "input_refs": {
            name: {
                "uri": ref.uri,
                "sha256": ref.content_sha,
                "version_id": ref.version_id,
                "schema_version": ref.schema_version,
            }
            for name, ref in refs.items()
        },
        "byplay_v2": {"built_in_memory": True, "rows": len(v2)},
    }
    return v2, plays, pins


def preview_lake_reader():
    """The Preview R2 lake behind a wrapper that denies every write."""
    from dotenv import load_dotenv

    from cks_picks_cfb.data.storage import R2Storage, ReadOnlyStorage, get_storage

    load_dotenv()
    backend = get_storage(environment="preview")
    if not isinstance(backend, R2Storage):
        raise SystemExit("The 2026 inputs require CFB_STORAGE_BACKEND=r2")
    return ReadOnlyStorage(backend)


def week_games(v2: pd.DataFrame, week: int) -> tuple[int, ...]:
    return tuple(sorted(v2.loc[v2["week"] == week, "game_id"].unique()))


def write_2026_week(root: Path, week: int) -> None:
    v2, plays, pins = read_2026(preview_lake_reader())
    games = week_games(v2, week)
    joined = join_plays(v2, plays)
    selected = joined[joined["game_id"].isin(games)]
    clockless = int(
        selected[["clock_minutes", "clock_seconds"]].isna().any(axis=1).sum()
    )
    if clockless:
        raise SystemExit(f"2026 week {week}: {clockless} rows are missing a clock")
    write_lab_inputs(
        root,
        f"week{week}-fumble-rule",
        {"week": week},
        games,
        v2,
        joined,
        season=2026,
        pins=pins,
        rule=apply_fumble_rule,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--week", type=int, help="write one 2021 week to the lab")
    mode.add_argument(
        "--postseason",
        action="store_true",
        help="write the 2021 postseason, with recovered clocks, to the lab",
    )
    parser.add_argument("--season", type=int, choices=(2021, 2026), default=2021)
    args = parser.parse_args()
    if args.season == 2026 and args.week is None:
        parser.error("--season 2026 requires --week")
    if not (root := os.environ.get("CFB_LAB_LOCAL_ROOT")):
        raise SystemExit("Set CFB_LAB_LOCAL_ROOT to the local lab root")
    root = Path(root).expanduser()
    if args.season == 2026:
        write_2026_week(root, args.week)
        return
    v2 = read_pinned(root, V2)
    plays = read_pinned(root, PLAYS)
    joined = join_plays(v2, plays)
    if args.week is not None:
        games = week_games(v2, args.week)
        write_lab_inputs(
            root, f"week{args.week}", {"week": args.week}, games, v2, joined
        )
        return
    recovered = load_recovered_clock(2021, root)
    if args.postseason:
        games = postseason_games(plays, recovered)
        filled = with_recovered_clock(joined, recovered)
        if filled.loc[filled["game_id"].isin(games), "clock_minutes"].isna().any():
            raise SystemExit("Postseason rows remain without a clock after recovery")
        output = clock_recovery_pin()["output"]
        recovery = {k: output[k] for k in ("path", "sha256", "rows")}
        write_lab_inputs(
            root,
            "postseason",
            {"season_type": "postseason"},
            games,
            v2,
            filled,
            {"clock_recovery": recovery},
        )
        return

    OUT.mkdir(parents=True, exist_ok=True)
    states = pd.concat([grid_states(), sample_states(joined)], ignore_index=True)
    states.insert(0, "state_id", np.arange(1, len(states) + 1))
    columns = [
        "state_id",
        "source",
        "season",
        "game_id",
        "source_play_id",
        *STATE_COLUMNS,
    ]
    states["season"] = states["season"].astype("Int64")
    write_csv(states[columns], "ep_model_layer_input.csv")
    write_csv(sequence_rows(v2, joined, SEQUENCE_GAMES), "epa_sequences_input.csv")
    write_csv(
        sequence_rows(
            v2, with_recovered_clock(joined, recovered), (CLOCK_RECOVERED_GAME,)
        ),
        "epa_clock_recovered_input.csv",
    )


if __name__ == "__main__":
    main()

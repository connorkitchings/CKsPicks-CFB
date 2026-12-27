"""Declared team-identity frame for the Phase F population, built outcome-blind.

The frame is read from the nine pre-cutoff schedule pins (one `dataset=games` pin per week,
named by that week's revision manifest and hash-checked against it), projected to identity
columns only, and cross-checked game by game against the `inputs_weekNN.parquet` files of the
inputs run. No score, points, result, final or winner column is ever projected. The pins are
read only through the reader the caller supplies; there is no default.

Every check that needs only the inputs files runs before the first pin is read. The frame
holds canonical team names (`ALIASES` applied), so one team cannot appear as two.

`check_frame` re-checks an already built frame without reading any pin.
"""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Protocol

import pandas as pd
import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parents[2]
WEEKS = tuple(range(7, 16))
REVISION_DIR_PATH = "conf/season/2026"
REVISION_DIR = REPO / REVISION_DIR_PATH
PIN_PREFIX = "lake/silver/dataset=games/"

TEAM_FRAME_COLUMNS = (
    "game_id",
    "week",
    "home_id",
    "away_id",
    "home_team",
    "away_team",
    "neutral_site",
)
PIN_COLUMNS = (
    TEAM_FRAME_COLUMNS  # identity projection; the only columns ever read from a pin
)
INPUT_COLUMNS = ("game_id", "week", "is_home", "team", "opponent")

# Pinned schedule spelling -> inputs-file spelling, the nine found by the Week 14 parity audit.
ALIASES = {
    "UTSA": "UT San Antonio",
    "San José State": "San Jose State",
    "App State": "Appalachian State",
    "Southern Miss": "Southern Mississippi",
    "Sam Houston": "Sam Houston State",
    "UL Monroe": "Louisiana Monroe",
    "Hawai'i": "Hawai_i",
    "Massachusetts": "UMass",
    "UConn": "Connecticut",
}


class TeamsFrameError(ValueError):
    """The declared frame cannot be built without ambiguity."""


class PinReader(Protocol):
    def read_bytes(self, uri: str) -> bytes: ...


def _resolves(pin_name: str, inputs_name: str) -> bool:
    return ALIASES.get(pin_name, pin_name) == ALIASES.get(inputs_name, inputs_name)


def schedule_pin_refs(manifest: dict, revision_dir: str | Path) -> dict:
    """`{week: {uri, sha256}}` of the nine schedule pins, from the revision manifests the
    inputs manifest names. No pin is read."""
    refs = {}
    for week in WEEKS:
        entry = manifest["pins"][str(week)]
        path = Path(revision_dir) / f"revision_manifest_{entry['manifest']}.json"
        ref = json.loads(path.read_bytes())["inputs"]["schedule"]
        uri = ref["uri"]
        if not uri.startswith(PIN_PREFIX) or uri not in entry["pins_read"]:
            raise TeamsFrameError(
                f"Week {week} schedule pin is not a pin the inputs read"
            )
        refs[str(week)] = {"uri": uri, "sha256": ref["sha256"]}
    return refs


def _week_inputs(inputs_dir: Path, manifest: dict) -> dict[int, pd.DataFrame]:
    """The identity columns of every week's inputs file, hash-checked and structurally
    complete: one home and one away row per game, each game in one week, and the
    manifest's total number of games."""
    out = {}
    for week in WEEKS:
        name = f"inputs_week{week:02d}.parquet"
        raw = (inputs_dir / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest["files"][name]:
            raise TeamsFrameError(f"{name} differs from its manifest hash")
        table = pq.read_table(io.BytesIO(raw), columns=list(INPUT_COLUMNS)).to_pandas()
        if table.duplicated(["game_id", "is_home"]).any():
            raise TeamsFrameError(f"Week {week} inputs repeat a game side")
        if set(table.week) - {week}:
            raise TeamsFrameError(f"Week {week} inputs carry another week")
        sides = table.groupby("game_id").is_home.agg(["sum", "count"])
        if not ((sides["sum"] == 1) & (sides["count"] == 2)).all():
            raise TeamsFrameError(f"Week {week} inputs lack one home and one away row")
        out[week] = table
    ids = _game_ids(out)
    if len(set(ids)) != len(ids):
        raise TeamsFrameError("a game appears in more than one week")
    if len(ids) != manifest["total_games"]:
        raise TeamsFrameError(
            f"{len(ids)} inputs games, inputs manifest declares {manifest['total_games']}"
        )
    return out


def _game_ids(inputs: dict[int, pd.DataFrame]) -> list:
    """Every week's game ids, sorted; a game in two weeks appears twice."""
    return sorted(g for table in inputs.values() for g in table.game_id.unique())


def _read_pin(week: int, ref: dict, reader: PinReader) -> pd.DataFrame:
    raw = reader.read_bytes(ref["uri"])
    if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
        raise TeamsFrameError(
            f"Week {week} schedule pin differs from its manifest hash"
        )
    return pq.read_table(io.BytesIO(raw), columns=list(PIN_COLUMNS)).to_pandas()


def _check_one_to_one(frame: pd.DataFrame) -> None:
    """Every team name has one id and every id one name across the frame."""
    sides = [
        frame[[f"{side}_team", f"{side}_id"]].set_axis(["name", "id"], axis=1)
        for side in ("home", "away")
    ]
    pairs = pd.concat(sides, ignore_index=True).drop_duplicates()
    for column in ("name", "id"):
        if bad := sorted(set(pairs.loc[pairs[column].duplicated(), column])):
            raise TeamsFrameError(f"team {column} {bad[:5]} is not one-to-one")


def _check_week(week: int, pin: pd.DataFrame, inputs: pd.DataFrame) -> pd.DataFrame:
    if pin.game_id.duplicated().any():
        raise TeamsFrameError(f"Week {week} pin repeats a game id")
    ids = set(inputs.game_id)
    chosen = pin[pin.game_id.isin(ids)]
    if set(chosen.game_id) != ids:
        raise TeamsFrameError(f"Week {week} inputs games missing from the pin")
    if (chosen.week != week).any():
        raise TeamsFrameError(f"Week {week} pin places an inputs game in another week")
    if chosen[list(TEAM_FRAME_COLUMNS)].isna().any().any():
        raise TeamsFrameError(f"Week {week} pin identity has missing values")
    home = inputs[inputs.is_home].set_index("game_id")
    away = inputs[~inputs.is_home].set_index("game_id")
    for row in chosen.itertuples():
        g = row.game_id
        pairs = (
            (row.home_team, home.team[g]),
            (row.away_team, home.opponent[g]),
            (row.away_team, away.team[g]),
            (row.home_team, away.opponent[g]),
        )
        if not all(_resolves(a, b) for a, b in pairs):
            raise TeamsFrameError(
                f"game {g}: pin teams {row.home_team!r}/{row.away_team!r} do not match "
                f"inputs through the alias table"
            )
    return chosen


def build_teams_frame(
    inputs_dir: str | Path,
    *,
    reader: PinReader,
    revision_dir: str | Path = REVISION_DIR,
    game_ids: Iterable[int] | None = None,
) -> pd.DataFrame:
    """Identity frame (`TEAM_FRAME_COLUMNS`), one row per game, sorted by `game_id`.

    Every inputs file, pin reference and, when `game_ids` is given, the match between
    the inputs games and those games is checked before the first pin is read."""
    inputs_dir = Path(inputs_dir)
    manifest = json.loads((inputs_dir / "manifest.json").read_bytes())
    inputs = _week_inputs(inputs_dir, manifest)
    if game_ids is not None and _game_ids(inputs) != sorted(game_ids):
        raise TeamsFrameError("the inputs games differ from the forecast games")
    refs = schedule_pin_refs(manifest, revision_dir)
    parts = [
        _check_week(week, _read_pin(week, refs[str(week)], reader), inputs[week])
        for week in WEEKS
    ]
    frame = pd.concat(parts, ignore_index=True)
    for col in ("game_id", "week", "home_id", "away_id"):
        frame[col] = frame[col].astype("int64")
    frame["neutral_site"] = frame.neutral_site.astype(bool)
    for col in ("home_team", "away_team"):
        frame[col] = frame[col].replace(ALIASES)
    _check_one_to_one(frame)
    return frame[list(TEAM_FRAME_COLUMNS)].sort_values("game_id").reset_index(drop=True)


def check_frame(
    frame: pd.DataFrame, expected_sha256: str, inputs_dir: str | Path
) -> None:
    """Refuse unless a committed frame matches its hash, holds exactly the games, weeks,
    names and home/away sides of the hash-pinned inputs files, and maps names to ids one
    to one. The caller verifies the inputs manifest itself. No pin is read."""
    if frame_sha256(frame) != expected_sha256:
        raise TeamsFrameError("the teams frame differs from its hash")
    inputs_dir = Path(inputs_dir)
    manifest = json.loads((inputs_dir / "manifest.json").read_bytes())
    for week, inputs in _week_inputs(inputs_dir, manifest).items():
        _check_week(week, frame[frame.week == week], inputs)
    if len(frame) != manifest["total_games"] or set(frame.week) - set(WEEKS):
        raise TeamsFrameError("the teams frame holds games the inputs do not")
    _check_one_to_one(frame)


def frame_sha256(frame: pd.DataFrame) -> str:
    """SHA-256 of canonical JSON: rows ordered by `game_id`, sorted keys, integer ids."""
    rows: list[dict[str, Any]] = []
    for r in frame[list(TEAM_FRAME_COLUMNS)].sort_values("game_id").itertuples():
        rows.append(
            {
                "game_id": int(r.game_id),
                "week": int(r.week),
                "home_id": int(r.home_id),
                "away_id": int(r.away_id),
                "home_team": str(r.home_team),
                "away_team": str(r.away_team),
                "neutral_site": bool(r.neutral_site),
            }
        )
    text = json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode()).hexdigest()

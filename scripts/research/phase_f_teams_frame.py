"""Declared team-identity frame for the Phase F population, built outcome-blind.

The frame is read from the nine pre-cutoff schedule pins (one `dataset=games` pin per week,
named by that week's revision manifest and hash-checked against it), projected to identity
columns only, and cross-checked game by game against the `inputs_weekNN.parquet` files of the
inputs run. No score, points, result, final or winner column is ever projected.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
from typing import Any, Protocol

import pandas as pd
import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parents[2]
WEEKS = tuple(range(7, 16))
REVISION_DIR = REPO / "conf/season/2026"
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


def _default_reader() -> PinReader:
    from dotenv import load_dotenv

    from cks_picks_cfb.data.storage import get_storage

    main = os.environ.get("CFB_REPO_MAIN")
    load_dotenv(Path(main) / ".env" if main else None)
    return get_storage(environment="preview")


def _resolves(pin_name: str, inputs_name: str) -> bool:
    return pin_name == inputs_name or ALIASES.get(pin_name) == inputs_name


def _week_pin(
    week: int, entry: dict, revision_dir: Path, reader: PinReader
) -> pd.DataFrame:
    path = revision_dir / f"revision_manifest_{entry['manifest']}.json"
    ref = json.loads(path.read_bytes())["inputs"]["schedule"]
    uri = ref["uri"]
    if not uri.startswith(PIN_PREFIX) or uri not in entry["pins_read"]:
        raise TeamsFrameError(f"Week {week} schedule pin is not a pin the inputs read")
    raw = reader.read_bytes(uri)
    if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
        raise TeamsFrameError(
            f"Week {week} schedule pin differs from its manifest hash"
        )
    return pq.read_table(io.BytesIO(raw), columns=list(PIN_COLUMNS)).to_pandas()


def _check_week(week: int, pin: pd.DataFrame, inputs: pd.DataFrame) -> pd.DataFrame:
    if pin.game_id.duplicated().any():
        raise TeamsFrameError(f"Week {week} pin repeats a game id")
    if inputs.duplicated(["game_id", "is_home"]).any():
        raise TeamsFrameError(f"Week {week} inputs repeat a game side")
    if set(inputs.week) - {week}:
        raise TeamsFrameError(f"Week {week} inputs carry another week")
    ids = set(inputs.game_id)
    chosen = pin[pin.game_id.isin(ids)]
    if set(chosen.game_id) != ids:
        raise TeamsFrameError(f"Week {week} inputs games missing from the pin")
    if (chosen.week != week).any():
        raise TeamsFrameError(f"Week {week} pin places an inputs game in another week")
    if chosen[list(TEAM_FRAME_COLUMNS)].isna().any().any():
        raise TeamsFrameError(f"Week {week} pin identity has missing values")
    sides = inputs.groupby("game_id").is_home.agg(["sum", "count"])
    if not ((sides["sum"] == 1) & (sides["count"] == 2)).all():
        raise TeamsFrameError(f"Week {week} inputs lack one home and one away row")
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
    lab_root: str | Path,
    *,
    reader: PinReader | None = None,
    revision_dir: str | Path = REVISION_DIR,
) -> pd.DataFrame:
    """Identity frame (`TEAM_FRAME_COLUMNS`), one row per game, sorted by `game_id`."""
    inputs_dir = Path(inputs_dir)
    manifest = json.loads((inputs_dir / "manifest.json").read_bytes())
    os.environ.setdefault("CFB_LAB_LOCAL_ROOT", str(lab_root))
    reader = reader or _default_reader()
    parts = []
    for week in WEEKS:
        name = f"inputs_week{week:02d}.parquet"
        raw = (inputs_dir / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != manifest["files"][name]:
            raise TeamsFrameError(f"{name} differs from its manifest hash")
        inputs = pq.read_table(io.BytesIO(raw), columns=list(INPUT_COLUMNS)).to_pandas()
        pin = _week_pin(week, manifest["pins"][str(week)], Path(revision_dir), reader)
        parts.append(_check_week(week, pin, inputs))
    frame = pd.concat(parts, ignore_index=True)
    if frame.game_id.duplicated().any():
        raise TeamsFrameError("a game appears in more than one week")
    if len(frame) != manifest["total_games"]:
        raise TeamsFrameError(
            f"{len(frame)} games found, inputs manifest declares {manifest['total_games']}"
        )
    for col in ("game_id", "week", "home_id", "away_id"):
        frame[col] = frame[col].astype("int64")
    frame["neutral_site"] = frame.neutral_site.astype(bool)
    return frame[list(TEAM_FRAME_COLUMNS)].sort_values("game_id").reset_index(drop=True)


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

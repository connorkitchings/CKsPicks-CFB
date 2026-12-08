"""Postseason play clocks recovered from the raw provider capture.

Silver ``plays`` lost every clock of the postseason capture in 2015-2019 and
2021: those raw records stored ``clock`` as the text of a Python dict
(``"{'minutes': 7, 'seconds': 0}"``), which the Silver builder drops.
``scripts/research/epa/recover_postseason_clock.py`` parses that text from the
read-only Preview capture into one create-once table per season under the lab
root, pinned in ``conf/research/epa/postseason_clock_recovery.json``.

Reading the 2021 table through the pin, then filling Silver::

    from cks_picks_cfb.epa.clock import apply_recovered_clock, load_recovered_clock

    recovered = load_recovered_clock(2021)  # lab root from CFB_LAB_LOCAL_ROOT
    plays = apply_recovered_clock(plays, recovered)

``load_recovered_clock`` refuses bytes whose SHA-256 or row count differs from
the pin. The values are provider values, not imputations.
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from cks_picks_cfb.epa.model import LAB_ROOT_ENV, REPO_ROOT

CLOCK_PIN_PATH = REPO_ROOT / "conf/research/epa/postseason_clock_recovery.json"
KEYS = ["season", "game_id", "play_id"]
CLOCK = ["clock_minutes", "clock_seconds"]


def parse_clock_literal(text: str) -> tuple[int, int]:
    """``"{'minutes': 7, 'seconds': 0}"`` -> ``(7, 0)``.

    Raises ValueError unless ``text`` is a dict literal with exactly integer
    ``minutes`` and ``seconds`` keys (booleans are not integers here).
    """
    if not isinstance(text, str):
        raise ValueError(f"clock is {type(text).__name__}, not text")
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError) as exc:
        raise ValueError(f"clock is not a literal: {text!r}") from exc
    if not isinstance(value, dict) or set(value) != {"minutes", "seconds"}:
        raise ValueError(f"clock is not a minutes/seconds dict: {text!r}")
    if any(type(value[key]) is not int for key in ("minutes", "seconds")):
        raise ValueError(f"clock values are not integers: {text!r}")
    return value["minutes"], value["seconds"]


def load_recovered_clock(
    season: int, lab_root: Path | None = None, pin_path: Path = CLOCK_PIN_PATH
) -> pd.DataFrame:
    """The pinned recovered-clock table for ``season``, SHA-256 verified.

    ``lab_root`` defaults to ``$CFB_LAB_LOCAL_ROOT``. Columns are ``season``,
    ``game_id`` (int64), ``play_id`` (text), ``clock_minutes`` and
    ``clock_seconds`` (nullable Int64).
    """
    output = json.loads(Path(pin_path).read_text())["seasons"][str(season)]["output"]
    if lab_root is None:
        if not os.environ.get(LAB_ROOT_ENV):
            raise FileNotFoundError(f"{LAB_ROOT_ENV} is not set")
        lab_root = Path(os.environ[LAB_ROOT_ENV])
    raw = (Path(lab_root).expanduser() / output["path"]).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != output["sha256"]:
        raise ValueError(
            f"{output['path']} has sha256 {digest}, pin expects {output['sha256']}"
        )
    frame = pd.read_parquet(io.BytesIO(raw))
    if len(frame) != output["rows"]:
        raise ValueError(
            f"{output['path']} has {len(frame)} rows, pin expects {output['rows']}"
        )
    return frame


def _clock_state(frame: pd.DataFrame, name: str) -> tuple[np.ndarray, np.ndarray]:
    """Float clock values and a has-clock mask; a half-null clock raises."""
    missing = [c for c in [*KEYS, *CLOCK] if c not in frame]
    if missing:
        raise ValueError(f"{name} lacks columns {missing}")
    if frame.duplicated(KEYS).any():
        raise ValueError(f"{name} has duplicate (season, game_id, play_id) keys")
    values = frame[CLOCK].astype("float64").to_numpy()
    null = np.isnan(values)
    if (null[:, 0] != null[:, 1]).any():
        raise ValueError(f"{name} has rows with only one of minutes/seconds")
    return values, ~null[:, 0]


def _keys(frame: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "season": frame["season"].astype("int64").to_numpy(),
            "game_id": frame["game_id"].astype("int64").to_numpy(),
            "play_id": frame["play_id"].astype(str).to_numpy(),
        }
    )


def apply_recovered_clock(plays: pd.DataFrame, recovered: pd.DataFrame) -> pd.DataFrame:
    """Fill null Silver clocks from ``recovered``, one-to-one on (season, game_id, play_id).

    A clock is null when both minutes and seconds are null; a row with only one
    null in either frame raises ValueError rather than being half-filled. Raises
    ValueError on duplicate keys and when a non-null Silver clock differs from a
    non-null recovered one. Recovered rows matching no play are ignored; plays
    with no recovered value keep a null clock.

    Returns a copy with float64 clock columns (Silver's dtype) and
    ``clock_source``: ``"silver"``, ``"raw_capture"`` where filled, else null.
    Row order and index are preserved.
    """
    silver, has_silver = _clock_state(plays, "plays")
    rec_values, has_rec = _clock_state(recovered, "recovered")
    lookup = _keys(recovered).assign(_row=np.arange(len(recovered)))
    row = _keys(plays).merge(lookup, on=KEYS, how="left")["_row"].to_numpy()
    found = ~np.isnan(row)
    aligned = np.full_like(silver, np.nan)
    aligned[found] = rec_values[row[found].astype(int)]
    has_aligned = np.zeros(len(plays), dtype=bool)
    has_aligned[found] = has_rec[row[found].astype(int)]

    conflict = has_silver & has_aligned & (silver != aligned).any(axis=1)
    if conflict.any():
        raise ValueError(
            f"{int(conflict.sum())} plays have a Silver clock that differs from the recovered one"
        )
    fill = ~has_silver & has_aligned
    out = plays.copy()
    clock = np.where(fill[:, None], aligned, silver)
    for i, column in enumerate(CLOCK):
        out[column] = pd.Series(clock[:, i], index=plays.index)
    out["clock_source"] = pd.Series(
        np.where(has_silver, "silver", np.where(fill, "raw_capture", None)),
        index=plays.index,
        dtype=object,
    )
    return out

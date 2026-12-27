"""Phase F outcome loader: the declared games' official final scores, nothing else.

Reads the holdout export's final-close `finals` pin through an injected reader, verifies
the pinned sha256, projects only the allowlisted columns and selects exactly the declared
game ids. It never opens data at construction: `OutcomeSource.from_manifest` only reads a
manifest dict that is already parsed.

Every function takes bytes already in memory and performs no read. The caller retrieves
an object once, checks it with `verify_bytes`, then passes the same bytes to the schema
check and the loaders. Column limiting happens in `_read_columns`, which is the only place
a finals frame is built. The schema checks read the parquet footer's column names and
types, never statistics or values.

The finals and schedule URIs and hashes come from the final-close revision manifest
(`OutcomeSource.from_manifest`), never from typed input.

Selection rule: the declared ids are selected and every other game in the file is ignored.
Declared ids that are absent, duplicated, or carried under another season refuse.

Points must be non-null whole numbers. Whole-valued floats (a pandas artifact of nullable
parquet) are accepted and cast to int64; any fraction, null or non-numeric value refuses.

Exception handling: score-reconciliation exceptions are play-by-play feed defects. The
official finals are used as published. This module does not read the exceptions pin.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Iterable
from dataclasses import dataclass

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

OUTCOME_COLUMNS = ("season", "game_id", "home_points", "away_points")
KEY_COLUMNS = ("season", "game_id")
#: The only columns the loader may ever project out of the finals object.
ALLOWED_COLUMNS = frozenset(OUTCOME_COLUMNS)
POINT_COLUMNS = ("home_points", "away_points")
OUTCOMES_PIN = "finals"
SCHEDULE_PIN = "schedule"
#: The only columns the loader may project out of the same-revision schedule pin: team
#: identity and venue flag. No score, result, grade or postgame field is ever allowed.
IDENTITY_COLUMNS = ("game_id", "season", "home_id", "away_id", "neutral_site")
ALLOWED_IDENTITY_COLUMNS = frozenset(IDENTITY_COLUMNS)


class PhaseFOutcomeError(RuntimeError):
    """The finals object cannot be used as the declared outcomes."""


@dataclass(frozen=True)
class OutcomeSource:
    manifest_name: str
    finals_uri: str
    finals_sha256: str
    schedule_uri: str = ""
    schedule_sha256: str = ""

    def to_dict(self) -> dict:
        return {
            "manifest_name": self.manifest_name,
            "finals_uri": self.finals_uri,
            "finals_sha256": self.finals_sha256,
            "schedule_uri": self.schedule_uri,
            "schedule_sha256": self.schedule_sha256,
        }

    @classmethod
    def from_dict(cls, data: dict) -> OutcomeSource:
        try:
            return cls(
                str(data["manifest_name"]),
                str(data["finals_uri"]),
                str(data["finals_sha256"]),
                str(data["schedule_uri"]),
                str(data["schedule_sha256"]),
            )
        except (KeyError, TypeError) as error:
            raise PhaseFOutcomeError(f"malformed outcome source: {error!r}") from error

    @classmethod
    def from_manifest(cls, manifest: dict, name: str) -> OutcomeSource:
        """The finals and schedule pins of one already-parsed final-close manifest."""
        try:
            inputs = manifest["inputs"]
            finals, schedule = inputs[OUTCOMES_PIN], inputs[SCHEDULE_PIN]
            return cls(
                name,
                str(finals["uri"]),
                str(finals["sha256"]),
                str(schedule["uri"]),
                str(schedule["sha256"]),
            )
        except (KeyError, TypeError) as error:
            raise PhaseFOutcomeError(
                f"manifest {name} lacks a {OUTCOMES_PIN} or {SCHEDULE_PIN} pin: "
                f"{error!r}"
            ) from error


def _read_columns(raw: bytes, columns: tuple[str, ...]) -> pd.DataFrame:
    if not set(columns) <= ALLOWED_COLUMNS:
        raise PhaseFOutcomeError(
            f"columns outside the allowlist: {sorted(set(columns) - ALLOWED_COLUMNS)}"
        )
    try:
        return pd.read_parquet(io.BytesIO(raw), columns=list(columns))
    except Exception as error:
        raise PhaseFOutcomeError(
            f"finals lack columns {list(columns)}: {error}"
        ) from error


def verify_bytes(raw: bytes, expected_sha256: str, what: str) -> None:
    digest = hashlib.sha256(raw).hexdigest()
    if digest != expected_sha256:
        raise PhaseFOutcomeError(
            f"{what} hash {digest} differs from the pinned {expected_sha256}"
        )


def _check_schema(raw: bytes, what: str, types: dict) -> None:
    try:
        schema = pq.read_schema(io.BytesIO(raw))
    except Exception as error:
        raise PhaseFOutcomeError(f"{what} is not a parquet object") from error
    for column, allowed in types.items():
        if schema.names.count(column) != 1:
            raise PhaseFOutcomeError(f"{what} lacks one column {column}")
        found = schema.field(column).type
        if not any(check(found) for check in allowed):
            raise PhaseFOutcomeError(f"{what} column {column} has type {found}")


_INTEGER = (pa.types.is_integer,)
_NUMBER = (pa.types.is_integer, pa.types.is_floating)


def check_finals_schema(raw: bytes) -> None:
    """Column names and types from the footer only."""
    _check_schema(
        raw,
        "finals",
        {c: _INTEGER for c in KEY_COLUMNS} | {c: _NUMBER for c in POINT_COLUMNS},
    )


def check_schedule_schema(raw: bytes) -> None:
    """Column names and types from the footer only."""
    _check_schema(
        raw,
        "schedule",
        {
            "game_id": _INTEGER,
            "season": _INTEGER,
            "home_id": _NUMBER,
            "away_id": _NUMBER,
            "neutral_site": (pa.types.is_boolean,),
        },
    )


def _declared_rows(
    frame: pd.DataFrame, season: int, game_ids: Iterable[int]
) -> pd.DataFrame:
    declared = [int(g) for g in game_ids]
    if len(set(declared)) != len(declared):
        raise PhaseFOutcomeError("the declared game ids contain duplicates")
    rows = frame[frame["game_id"].isin(declared)]
    if (rows["season"] != season).any():
        raise PhaseFOutcomeError(f"a declared game is not season {season}")
    duplicated = sorted(rows.loc[rows["game_id"].duplicated(), "game_id"].astype(int))
    if duplicated:
        raise PhaseFOutcomeError(f"duplicate finals rows for games {duplicated}")
    missing = sorted(set(declared) - set(rows["game_id"].astype(int)))
    if missing:
        raise PhaseFOutcomeError(f"declared games absent from finals: {missing}")
    return rows


def preflight_keys(spec, raw: bytes, game_ids: Iterable[int]) -> None:
    """Refuse unless every declared game appears exactly once; reads no points."""
    _declared_rows(_read_columns(raw, KEY_COLUMNS), spec.season, game_ids)


def _whole_int(series: pd.Series, name: str) -> pd.Series:
    if series.isna().any():
        raise PhaseFOutcomeError(f"null {name} for a declared game")
    if not pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
        raise PhaseFOutcomeError(f"{name} is not numeric")
    if (series % 1 != 0).any():
        raise PhaseFOutcomeError(f"non-integer {name} for a declared game")
    return series.astype("int64")


def load_outcomes(spec, raw: bytes, game_ids: Iterable[int]) -> pd.DataFrame:
    """The declared games' final scores, sorted by game_id, int64 columns."""
    game_ids = list(game_ids)
    frame = _read_columns(raw, OUTCOME_COLUMNS)
    rows = _declared_rows(frame, spec.season, game_ids).copy()
    for column in POINT_COLUMNS:
        rows[column] = _whole_int(rows[column], column)
    rows["season"] = rows["season"].astype("int64")
    rows["game_id"] = rows["game_id"].astype("int64")
    out = rows[list(OUTCOME_COLUMNS)].sort_values("game_id").reset_index(drop=True)
    if len(out) != len(game_ids):
        raise PhaseFOutcomeError("selected row count differs from the declared games")
    return out


def load_schedule_identity(raw: bytes) -> pd.DataFrame:
    """The same-revision final-close schedule, identity columns only.

    Not narrowed to the declared games: `align_outcomes` projects first, so an unrelated
    extra game in a broader schedule cannot invalidate the declared population.
    """
    columns = list(IDENTITY_COLUMNS)
    if not set(columns) <= ALLOWED_IDENTITY_COLUMNS:
        raise PhaseFOutcomeError("identity columns outside the allowlist")
    try:
        return pd.read_parquet(io.BytesIO(raw), columns=columns)
    except Exception as error:
        raise PhaseFOutcomeError(
            f"schedule lacks columns {columns}: {error}"
        ) from error


@dataclass(frozen=True)
class AlignedOutcomes:
    points: (
        pd.DataFrame
    )  # game_id, home_points, away_points in the declared orientation
    swapped_game_ids: tuple[int, ...]  # games whose schedule orientation was reversed


def _unique_declared(frame: pd.DataFrame, what: str) -> pd.DataFrame:
    duplicated = sorted(frame.loc[frame["game_id"].duplicated(), "game_id"].astype(int))
    if duplicated:
        raise PhaseFOutcomeError(f"duplicate {what} rows for games {duplicated}")
    return frame.set_index("game_id")


def align_outcomes(
    points: pd.DataFrame, schedule_identity: pd.DataFrame, frame: pd.DataFrame
) -> AlignedOutcomes:
    """Orient final scores to the declared home/away teams via same-revision identity."""
    declared = _unique_declared(
        frame[["game_id", "home_id", "away_id", "neutral_site"]], "declared"
    )
    ids = set(declared.index)
    # Project the (possibly broader) schedule onto the declared games before any check.
    schedule = _unique_declared(
        schedule_identity[schedule_identity["game_id"].isin(ids)], "schedule"
    )
    scored = _unique_declared(points[["game_id", *POINT_COLUMNS]], "outcome")
    for name, got in (("schedule", schedule), ("outcomes", scored)):
        if missing := sorted(ids - set(got.index)):
            raise PhaseFOutcomeError(f"declared games absent from {name}: {missing}")
    if extra := sorted(set(scored.index) - ids):
        raise PhaseFOutcomeError(
            f"outcomes carry games outside the declared set: {extra}"
        )
    if schedule[["home_id", "away_id", "neutral_site"]].isna().any().any():
        raise PhaseFOutcomeError("null identity or neutral_site for a declared game")
    schedule = schedule.loc[declared.index]
    scored = scored.loc[declared.index]
    if (
        schedule["neutral_site"].astype(bool) != declared["neutral_site"].astype(bool)
    ).any():
        bad = sorted(
            declared.index[
                schedule["neutral_site"].astype(bool).to_numpy()
                != declared["neutral_site"].astype(bool).to_numpy()
            ].astype(int)
        )
        raise PhaseFOutcomeError(f"neutral_site differs for games {bad}")
    same = (schedule["home_id"] == declared["home_id"]) & (
        schedule["away_id"] == declared["away_id"]
    )
    swapped = (schedule["home_id"] == declared["away_id"]) & (
        schedule["away_id"] == declared["home_id"]
    )
    if bad := sorted(declared.index[~(same | swapped)].astype(int)):
        raise PhaseFOutcomeError(f"team identity differs for games {bad}")
    flip = swapped.to_numpy()
    out = pd.DataFrame(
        {
            "game_id": declared.index.astype("int64"),
            "home_points": scored["away_points"]
            .where(flip, scored["home_points"])
            .to_numpy(),
            "away_points": scored["home_points"]
            .where(flip, scored["away_points"])
            .to_numpy(),
        }
    )
    out = out.sort_values("game_id").reset_index(drop=True)
    return AlignedOutcomes(out, tuple(sorted(int(g) for g in declared.index[flip])))

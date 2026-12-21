"""Phase F outcome loader: the declared games' official final scores, nothing else.

Reads the holdout export's final-close `finals` pin through an injected reader, verifies
the pinned sha256, projects only the allowlisted columns and selects exactly the declared
game ids. It never opens data at construction: `OutcomeSource.from_manifest` only reads a
manifest dict that is already parsed.

Reader protocol: `reader(uri: str) -> bytes` returns the whole object. The hash can only
be verified over the whole object, so column limiting happens after verification, in
`_read_columns`, which is the only place a parquet frame is built.

Selection rule: the declared ids are selected and every other game in the file is ignored.
Declared ids that are absent, duplicated, or carried under another season refuse.

Points must be non-null whole numbers. Whole-valued floats (a pandas artifact of nullable
parquet) are accepted and cast to int64; any fraction, null or non-numeric value refuses.

Exception handling: score-reconciliation exceptions are play-by-play feed defects. The
official finals are used as published. This module does not read the exceptions pin and
the reader is only ever called with the finals uri.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable, Iterable
from dataclasses import dataclass

import pandas as pd

OUTCOME_COLUMNS = ("season", "game_id", "home_points", "away_points")
KEY_COLUMNS = ("season", "game_id")
#: The only columns the loader may ever project out of the finals object.
ALLOWED_COLUMNS = frozenset(OUTCOME_COLUMNS)
POINT_COLUMNS = ("home_points", "away_points")
OUTCOMES_PIN = "finals"

Reader = Callable[[str], bytes]


class PhaseFOutcomeError(RuntimeError):
    """The finals object cannot be used as the declared outcomes."""


@dataclass(frozen=True)
class OutcomeSource:
    manifest_name: str
    finals_uri: str
    finals_sha256: str

    def to_dict(self) -> dict:
        return {
            "manifest_name": self.manifest_name,
            "finals_uri": self.finals_uri,
            "finals_sha256": self.finals_sha256,
        }

    @classmethod
    def from_manifest(cls, manifest: dict, name: str) -> OutcomeSource:
        """The finals pin of an already-parsed final-close revision manifest."""
        try:
            ref = manifest["inputs"][OUTCOMES_PIN]
            return cls(name, str(ref["uri"]), str(ref["sha256"]))
        except (KeyError, TypeError) as error:
            raise PhaseFOutcomeError(
                f"manifest {name} has no {OUTCOMES_PIN} pin: {error!r}"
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


def _verified_bytes(source: OutcomeSource, reader: Reader) -> bytes:
    raw = reader(source.finals_uri)
    digest = hashlib.sha256(raw).hexdigest()
    if digest != source.finals_sha256:
        raise PhaseFOutcomeError(
            f"finals hash {digest} differs from the pinned {source.finals_sha256}"
        )
    return raw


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


def preflight_keys(
    spec, source: OutcomeSource, reader: Reader, game_ids: Iterable[int]
) -> None:
    """Refuse unless every declared game appears exactly once; reads no points."""
    frame = _read_columns(_verified_bytes(source, reader), KEY_COLUMNS)
    _declared_rows(frame, spec.season, game_ids)


def _whole_int(series: pd.Series, name: str) -> pd.Series:
    if series.isna().any():
        raise PhaseFOutcomeError(f"null {name} for a declared game")
    if not pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
        raise PhaseFOutcomeError(f"{name} is not numeric")
    if (series % 1 != 0).any():
        raise PhaseFOutcomeError(f"non-integer {name} for a declared game")
    return series.astype("int64")


def load_outcomes(
    spec, source: OutcomeSource, reader: Reader, game_ids: Iterable[int]
) -> pd.DataFrame:
    """The declared games' final scores, sorted by game_id, int64 columns."""
    game_ids = list(game_ids)
    frame = _read_columns(_verified_bytes(source, reader), OUTCOME_COLUMNS)
    rows = _declared_rows(frame, spec.season, game_ids).copy()
    for column in POINT_COLUMNS:
        rows[column] = _whole_int(rows[column], column)
    rows["season"] = rows["season"].astype("int64")
    rows["game_id"] = rows["game_id"].astype("int64")
    out = rows[list(OUTCOME_COLUMNS)].sort_values("game_id").reset_index(drop=True)
    if len(out) != len(game_ids):
        raise PhaseFOutcomeError("selected row count differs from the declared games")
    return out

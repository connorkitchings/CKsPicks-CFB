"""Pure checks and manifest derivation for the 2026 EPA candidate build.

``scripts/pipeline/build_epa_candidate.py`` owns IO; every stop gate and the derived
revision manifest live here as functions over DataFrames and dicts so they are testable
without a lake. A failed gate raises ``CandidateError``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import PurePosixPath

import numpy as np
import pandas as pd

SEQUENCE = ["season", "game_id", "drive_number", "play_number"]
CLOCK = ["clock_minutes", "clock_seconds"]
BASE_NAME = re.compile(r"revision_manifest_w(\d+)_v(\d+)\.json")
#: The pattern ``weekly_automation.manifest_versions`` uses for committed week manifests.
VERSIONED_NAME = r"revision_manifest_w{week}_v(\d+)\.json"
NEW_INPUTS = ("byplay_v2", "byplay_epa")
#: The EPA datasets cover the regular season through this week.
THROUGH_WEEK = 15


class CandidateError(RuntimeError):
    """A stop gate: the build must not write anything."""


def require_active_manifest(base_sha: str, active_sha: str | None) -> None:
    if active_sha is None:
        raise CandidateError(
            "no active Production release to compare the base manifest to"
        )
    if base_sha != active_sha:
        raise CandidateError(
            f"base manifest sha256 {base_sha} is not the active Production release's "
            f"revision_manifest_sha256 {active_sha}; build only from the certified final close"
        )


def derived_name(base_name: str, version: int = 1) -> str:
    """``revision_manifest_w16_v1.json`` -> ``revision_manifest_w16_epa_v<version>.json``.

    The result never matches ``VERSIONED_NAME``, so it is invisible to ``manifest_versions``.
    """
    match = BASE_NAME.fullmatch(base_name)
    if match is None:
        raise CandidateError(
            f"{base_name} is not a revision_manifest_w<N>_v<N>.json name"
        )
    return f"revision_manifest_w{match.group(1)}_epa_v{version}.json"


def in_scope_game_ids(games: pd.DataFrame, through_week: int) -> set[int]:
    """Regular-season games through ``through_week`` (canonical ``week``).

    ``season_type`` is honoured when the games frame carries it.
    """
    mask = games["week"].astype("int64") <= through_week
    if "season_type" in games:
        mask &= games["season_type"].astype(str).str.casefold().eq("regular")
    ids = set(games.loc[mask, "game_id"].astype("int64"))
    if not ids:
        raise CandidateError(f"no regular-season games through week {through_week}")
    return ids


def require_clocks_on_scope(plays: pd.DataFrame) -> None:
    """Every in-scope capture must carry some clock; an all-null capture is a stop gate.

    ``plays`` is already restricted to in-scope games, so out-of-scope captures (for example
    a postseason capture whose clocks Silver lost) are never examined.
    """
    capture = (
        plays["__capture_id"].astype(str)
        if "__capture_id" in plays
        else pd.Series("<no capture id>", index=plays.index)
    )
    has_clock = plays[CLOCK].notna().any(axis=1)
    covered = has_clock.groupby(capture).any()
    if empty := sorted(covered.index[~covered]):
        raise CandidateError(f"in-scope capture(s) with all-null clocks: {empty}")


def _same(left: pd.Series, right: pd.Series) -> np.ndarray:
    left_na, right_na = left.isna().to_numpy(), right.isna().to_numpy()
    a, b = left.to_numpy(dtype=object), right.to_numpy(dtype=object)
    same = left_na & right_na
    both = ~left_na & ~right_na
    same[both] = (a[both] == b[both]).astype(bool)
    return same


def require_v2_matches_v1(v1: pd.DataFrame, v2: pd.DataFrame) -> None:
    """``byplay_v2`` must equal the base ``byplay`` on every shared column and sequence.

    Rows are matched on the displayed sequence key. A row on only one side, a duplicate key
    or a differing cell is a stop gate; there is no tolerated difference in 2026.
    """
    problems = []
    for name, frame in (("byplay", v1), ("byplay_v2", v2)):
        if frame.duplicated(SEQUENCE).any():
            problems.append(f"{name} has duplicate sequence keys")
    if problems:
        raise CandidateError("; ".join(problems))
    shared = [c for c in v1.columns if c in v2.columns]
    norm = {k: "int64" for k in SEQUENCE}
    merged = (
        v1[shared]
        .astype(norm)
        .merge(
            v2[shared].astype(norm),
            on=SEQUENCE,
            how="outer",
            suffixes=("_v1", "_v2"),
            indicator=True,
        )
    )
    side = merged.pop("_merge")
    if only := int((side != "both").sum()):
        raise CandidateError(
            f"byplay_v2 and byplay differ in {only} row(s) by sequence key"
        )
    cells = {
        column: int((~_same(merged[f"{column}_v1"], merged[f"{column}_v2"])).sum())
        for column in shared
        if column not in SEQUENCE
    }
    if cells := {c: n for c, n in cells.items() if n}:
        raise CandidateError(f"byplay_v2 differs from byplay in cells: {cells}")


def derived_manifest(
    base: Mapping,
    *,
    base_path: str,
    base_sha: str,
    byplay_v2: Mapping[str, str],
    byplay_epa: Mapping[str, str],
    code_sha: str,
    version: int = 1,
) -> dict:
    """Base inputs verbatim, plus the two EPA refs, ``derived_from`` and the code SHA."""
    if clash := [n for n in NEW_INPUTS if n in base["inputs"]]:
        raise CandidateError(f"base manifest already has inputs {clash}")
    path = PurePosixPath(base_path)
    if path.is_absolute() or ".." in path.parts:
        raise CandidateError("derived_from.path must be repository-relative")
    return {
        **base,
        "revision_id": f"{base['revision_id']}-epa-v{version}",
        "inputs": {
            **base["inputs"],
            "byplay_v2": dict(byplay_v2),
            "byplay_epa": dict(byplay_epa),
        },
        "derived_from": {"path": str(path), "sha256": base_sha},
        "code_sha": code_sha,
    }


def manifest_bytes(manifest: Mapping) -> bytes:
    return (json.dumps(manifest, indent=2) + "\n").encode()

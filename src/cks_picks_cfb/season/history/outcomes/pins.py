"""Pinned 2025 lake outcome object and the provenance that admits it."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Final

from cks_picks_cfb.season.history.outcomes.population import OUTCOME_CUTOFF_UTC

LAKE_2025: Final = {
    "season": 2025,
    "dataset": "game_outcomes",
    "version_id": "ff6c0426a6dd9244559f9773",
    "key": (
        "lake/silver/dataset=game_outcomes/"
        "version=ff6c0426a6dd9244559f9773/data.parquet"
    ),
    "content_sha": "0dd4565e4f064ac2a0b2eb43aaa0ffd098eb46fdecc5c7c52e5f9ad948f1af93",
}

#: The pin must have been visible server-side before the cutoff. A local commit date is
#: author-controlled and is never accepted as provenance.
PROVENANCE: Final = {
    "pin_commit": "31cbc54545e66b60f72285ea4b14b3d94cd5e1f3",
    "pin_file": "conf/rebuild/phase2c_silver_parents_v1.json",
    "source": "github repository activity log (server-side push timestamps)",
    "pushed_ref": "refs/heads/dev",
    "pushed_head": "eca6871d727060adf8612bd7d8769c29d5243579",
    "pushed_at": "2026-10-06T15:08:32Z",
}


def provenance_established(provenance: Mapping[str, str]) -> bool:
    """True only for a timezone-aware push timestamp strictly before the cutoff."""
    try:
        pushed_at = datetime.fromisoformat(provenance["pushed_at"])
        return pushed_at < datetime.fromisoformat(OUTCOME_CUTOFF_UTC)
    except (KeyError, TypeError, ValueError):
        return False

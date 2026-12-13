"""Fumble coverage policy: what a provider ``Fumble`` row is to the EPA engine.

The provider's bare ``Fumble`` type is in none of the engine's play-type lists, so the row
would go unscored. It is retyped from its play text, for EPA only; ``byplay_v2`` and every
other consumer keep the label. Rule: "Fumble coverage policy" in
``docs/plans/2026-12-09/cfbfastr-epa-adoption.md``.
"""

from __future__ import annotations

import re

import pandas as pd

__all__ = ["fumble_engine_types", "fumble_rule_counts"]

#: First match wins: play text -> the provider play type the text describes (None: no play).
_ACTIONS = (
    (r"kickoff", "Kickoff"),
    (r"kick attempt", None),
    (r"pass intercepted", "Pass Interception Return"),
    (r"sacked", "Sack"),
    (r"pass incomplete", "Pass Incompletion"),
    (r"pass complete|pass to .+ for ", "Pass Reception"),
    (r"\brush", "Rush"),
)


def _type_from_text(text: object) -> str | None:
    for pattern, play_type in _ACTIONS:
        if re.search(pattern, str(text), re.IGNORECASE):
            return play_type
    return None


def fumble_engine_types(plays: pd.DataFrame) -> pd.Series:
    """Engine play type of each Silver ``Fumble`` row; ``None`` for a row that is no play.

    Indexed by ``(season, game_id, source_play_id)``, in the order of those rows in ``plays``.
    """
    rows = plays[plays["play_type"] == "Fumble"]
    index = pd.MultiIndex.from_arrays(
        [rows["season"], rows["game_id"], rows["play_id"].astype(str)],
        names=["season", "game_id", "source_play_id"],
    )
    return pd.Series(
        [_type_from_text(t) for t in rows["play_text"]], index=index, dtype=object
    )


def fumble_rule_counts(types: pd.Series) -> dict:
    """Retyped rows per new play type, and the number of no-play rows."""
    retyped = types.dropna().value_counts()
    return {
        "retyped": {play_type: int(n) for play_type, n in retyped.items()},
        "no_play": int(types.isna().sum()),
    }

"""Team-game EPA metrics of a revision's pinned ``byplay_v2`` and ``byplay_epa`` (pure).

The chain is the one of the Increment 6 and 7 lab stages: possession ledger over the
games, every play mapped to exactly one possession, the complete-possession policy,
then ``team_game_metrics``. Any key-set, mapping or reconciliation failure raises.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from cks_picks_cfb.data.play_identity import BYPLAY_V2
from cks_picks_cfb.epa.aggregate import (
    PLAY_KEY,
    check_mirror,
    play_components,
    possession_components,
    possession_play_map,
    team_game_components,
)
from cks_picks_cfb.epa.fields import validate_byplay_epa
from cks_picks_cfb.epa.team_metrics import COVERAGE_COUNTS, team_game_metrics
from cks_picks_cfb.ratings.possession_measurements import build_possession_ledger

_ROW = ["season", "game_id", "team", "role"]
_PLAY_COLUMNS = [
    *PLAY_KEY,
    "possession_id",
    "epa",
    "epa_eligible",
    "possession_status",
    "retained",
    "contribution",
]


class TeamInputError(ValueError):
    """The pinned play datasets cannot produce reconciled team-game EPA."""


def _in_games(frame: pd.DataFrame, season: int, ids: set[int]) -> pd.DataFrame:
    rows = frame[
        frame["season"].astype("int64").eq(season)
        & frame["game_id"].astype("int64").isin(ids)
    ]
    return rows.assign(
        season=rows["season"].astype("int64"),
        game_id=rows["game_id"].astype("int64"),
        source_play_id=rows["source_play_id"].astype(str),
    )


def _require_same_plays(v2: pd.DataFrame, companion: pd.DataFrame) -> None:
    keys = {}
    for name, frame in (("byplay_v2", v2), ("byplay_epa", companion)):
        if frame.duplicated(PLAY_KEY).any():
            raise TeamInputError(f"{name} holds duplicate play keys")
        keys[name] = set(frame[PLAY_KEY].itertuples(index=False, name=None))
    if differing := keys["byplay_v2"] ^ keys["byplay_epa"]:
        raise TeamInputError(
            f"byplay_v2 and byplay_epa differ in {len(differing)} play key(s): "
            f"{sorted(differing)[:3]}"
        )


def _reconcile(metrics: pd.DataFrame, team_games: pd.DataFrame) -> None:
    """Per-play metric rows must equal the possession-level team-game components."""
    check_mirror(team_games)
    per_play = metrics[metrics["metric"] == "cfbfastr_epa_per_play"]
    actual = per_play.set_index(_ROW).sort_index()
    expected = team_games.set_index(_ROW).sort_index()
    if not actual.index.equals(expected.index):
        raise TeamInputError("team-game metrics and possession components differ")
    wrong = [
        column
        for column in COVERAGE_COUNTS
        if not np.array_equal(actual[column].to_numpy(), expected[column].to_numpy())
    ]
    if not np.allclose(actual["numerator"], expected["epa_sum"], rtol=0, atol=1e-9):
        wrong.append("epa_sum")
    if wrong:
        raise TeamInputError(f"team-game metrics do not reconcile: {wrong}")


def build_epa_team_games(
    byplay_v2: pd.DataFrame, byplay_epa: pd.DataFrame, games: pd.DataFrame
) -> pd.DataFrame:
    """``team_game_metrics`` for exactly ``games``, under provider team names.

    ``games`` is the schedule slice in scope (one season), with canonical
    ``home_team``/``away_team`` and their ``*_provider`` names. The ledger keys
    teams canonically; the serving chart tables use provider names.
    """
    season = int(games["season"].iloc[0])
    ids = set(games["game_id"].astype("int64"))
    validate_byplay_epa(byplay_epa)
    v2 = _in_games(byplay_v2, season, ids)
    companion = _in_games(byplay_epa, season, ids)
    if absent := ids - set(v2["game_id"]):
        raise TeamInputError(f"byplay_v2 lacks games: {sorted(absent)[:20]}")
    _require_same_plays(v2, companion)
    possessions, _ = build_possession_ledger(
        byplay=v2,
        population=pd.DataFrame({"season": season, "game_id": sorted(ids)}),
        play_identity=BYPLAY_V2,
    )
    # Raises on any play that maps to zero or several possessions.
    plays = play_components(companion, possession_play_map(possessions))
    metrics = team_game_metrics(plays[_PLAY_COLUMNS], possession_components(plays), v2)
    _reconcile(metrics, team_game_components(plays, possessions))
    names = {
        (int(g.game_id), getattr(g, side)): getattr(g, f"{side}_provider")
        for g in games.itertuples(index=False)
        for side in ("home_team", "away_team")
    }
    for column in ("team", "opponent"):
        provider = [names.get(key) for key in zip(metrics["game_id"], metrics[column])]
        if None in provider:
            raise TeamInputError("play participant is absent from the schedule")
        metrics[column] = provider
    return metrics

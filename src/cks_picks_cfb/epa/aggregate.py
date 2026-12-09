"""Descriptive EPA aggregation under the complete-possession policy (pure functions, no I/O).

A possession is complete when it has at least one eligible play and every eligible play has
EPA. A play is retained when it is eligible and its possession is complete; its contribution is
its EPA if retained, else 0. Attribution (possession owner) and inclusion (``retained``) are
separate.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd

from cks_picks_cfb.metrics.contracts import possession_id_for_v2

PLAY_KEY = ["season", "game_id", "source_play_id"]
TEAM_GAME_COUNTS = [
    "eligible_plays",
    "valued_plays",
    "retained_plays",
    "epa_sum",
    "complete_possessions",
    "incomplete_possessions",
    "zero_eligible_possessions",
]


class PossessionMappingError(ValueError):
    """A companion play maps to zero or several possessions."""


def field_position_bin(yards_to_goal: pd.Series) -> pd.Series:
    """Offense-relative bin; 0, 100, out-of-range and non-integer values are ``invalid``."""
    y = pd.to_numeric(yards_to_goal, errors="coerce")
    valid = y.notna() & (y % 1 == 0) & (y >= 1) & (y <= 99)
    bins = np.select(
        [y <= 20, y <= 49, y <= 79],
        ["opponent_red_zone", "opponent_territory", "own_territory"],
        default="own_deep",
    )
    out = pd.Series(np.where(valid, bins, "invalid"), index=y.index, dtype="object")
    return out.mask(y.isna(), "unknown")


def silver_field_position(
    companion: pd.DataFrame, silver_plays: pd.DataFrame
) -> pd.DataFrame:
    """Companion keys with Silver ``yards_to_goal`` and ``epa_field_position_bin``.

    Joins on ``(season, game_id, source_play_id == str(play_id))``, exactly one-to-one. Silver
    rows duplicated on the key collapse only when identical; conflicting duplicates raise.
    """
    silver = silver_plays[["season", "game_id", "play_id", "yards_to_goal"]].rename(
        columns={"play_id": "source_play_id"}
    )
    silver = silver.assign(source_play_id=silver["source_play_id"].astype(str))
    silver = silver.drop_duplicates()
    if silver.duplicated(PLAY_KEY).any():
        raise ValueError("silver plays hold conflicting yards_to_goal for one play key")
    keys = companion[PLAY_KEY].assign(
        source_play_id=companion["source_play_id"].astype(str)
    )
    joined = keys.merge(silver, on=PLAY_KEY, how="left", validate="one_to_one")
    return joined.assign(
        epa_field_position_bin=field_position_bin(joined["yards_to_goal"])
    )


def possession_play_map(possessions: pd.DataFrame) -> pd.DataFrame:
    """One row per ledger play: its possession (v2 identity), drive, offense and defense."""
    rows = []
    for p in possessions.itertuples(index=False):
        pid = possession_id_for_v2(p.season, p.game_id, p.drive_id, p.offense)
        for entry in json.loads(p.source_play_ids):
            season, game_id, play_id = entry.split(":", 2)
            rows.append(
                (
                    int(season),
                    int(game_id),
                    play_id,
                    pid,
                    p.drive_id,
                    p.offense,
                    p.defense,
                )
            )
    return pd.DataFrame(
        rows,
        columns=[*PLAY_KEY, "possession_id", "drive_id", "offense", "defense"],
    )


def play_components(companion: pd.DataFrame, play_map: pd.DataFrame) -> pd.DataFrame:
    """Companion plays with their possession, ``possession_status``, ``retained``, ``contribution``."""
    keyed = companion.assign(source_play_id=companion["source_play_id"].astype(str))
    mapping = play_map.assign(source_play_id=play_map["source_play_id"].astype(str))
    counts = mapping.groupby(PLAY_KEY).size().rename("n_possessions")
    n = keyed.join(counts, on=PLAY_KEY)["n_possessions"].fillna(0).astype(int)
    bad = n != 1
    if bad.any():
        examples = keyed.loc[bad, PLAY_KEY].head(5).to_dict("records")
        raise PossessionMappingError(
            f"{int((n == 0).sum())} companion plays map to no possession and "
            f"{int((n > 1).sum())} map to several; examples: {examples}"
        )
    plays = keyed.merge(mapping, on=PLAY_KEY, how="left", validate="many_to_one")
    status = _status(plays).rename("possession_status")
    plays = plays.join(status, on="possession_id")
    plays["retained"] = plays["epa_eligible"] & (
        plays["possession_status"] == "complete"
    )
    plays["contribution"] = plays["epa"].where(plays["retained"], 0.0)
    return plays


def _status(plays: pd.DataFrame) -> pd.Series:
    """Possession status by possession_id."""
    eligible = plays[plays["epa_eligible"]]
    n_eligible = eligible.groupby("possession_id").size()
    n_valued = eligible.groupby("possession_id")["epa"].count()
    status = pd.Series("zero_eligible", index=plays["possession_id"].unique())
    status.index.name = "possession_id"
    full = n_valued == n_eligible
    status.loc[n_eligible.index] = np.where(full, "complete", "incomplete")
    return status


def possession_components(plays: pd.DataFrame) -> pd.DataFrame:
    """Per possession: ``epa_sum`` (all valued eligible plays), play counts and ``status``."""
    eligible = plays[plays["epa_eligible"]]
    out = plays.groupby("possession_id")[
        ["season", "game_id", "drive_id", "offense", "defense"]
    ].first()
    out["eligible_plays"] = eligible.groupby("possession_id").size()
    out["valued_plays"] = eligible.groupby("possession_id")["epa"].count()
    out["epa_sum"] = eligible.groupby("possession_id")["epa"].sum()
    out[["eligible_plays", "valued_plays", "epa_sum"]] = out[
        ["eligible_plays", "valued_plays", "epa_sum"]
    ].fillna(0)
    out["missing_plays"] = out["eligible_plays"] - out["valued_plays"]
    out["status"] = _status(plays)
    return out.reset_index()


def team_game_components(
    plays: pd.DataFrame, possessions: pd.DataFrame
) -> pd.DataFrame:
    """Offense rows plus defense rows that mirror the opponent's offense row.

    ``possessions`` is the ledger; it supplies each offense's opponent. Retained plays and EPA
    come from ``plays`` (output of :func:`play_components`).
    """
    poss = possession_components(plays)
    by_game = ["season", "game_id", "offense"]
    grouped = poss.groupby(by_game)
    offense = pd.DataFrame(
        {
            "eligible_plays": grouped["eligible_plays"].sum(),
            "valued_plays": grouped["valued_plays"].sum(),
            "retained_plays": plays.groupby(by_game)["retained"].sum(),
            "epa_sum": plays.groupby(by_game)["contribution"].sum(),
            **{
                f"{s}_possessions": grouped["status"].agg(lambda v, s=s: (v == s).sum())
                for s in ("complete", "incomplete", "zero_eligible")
            },
        }
    )
    opponents = possessions.groupby(by_game)["defense"].agg(
        lambda v: v.dropna().unique()
    )
    if (opponents.map(len) != 1).any():
        raise ValueError("team-game offense without exactly one opposing team")
    offense["opponent"] = opponents.map(lambda v: v[0])
    offense = offense.reset_index().rename(columns={"offense": "team"})
    defense = offense.assign(team=offense["opponent"], opponent=offense["team"])
    cols = ["season", "game_id", "team", "opponent", "role", *TEAM_GAME_COUNTS]
    return pd.concat(
        [offense.assign(role="offense"), defense.assign(role="defense")],
        ignore_index=True,
    )[cols]


def check_mirror(team_games: pd.DataFrame) -> None:
    """Raise unless each defense row equals its opponent's offense row on every count."""
    key = ["season", "game_id", "team"]
    offense = team_games[team_games["role"] == "offense"].set_index(key)[
        TEAM_GAME_COUNTS
    ]
    defense = team_games[team_games["role"] == "defense"]
    expected = offense.reindex(
        pd.MultiIndex.from_frame(
            defense[["season", "game_id", "opponent"]].set_axis(key, axis=1)
        )
    )
    actual = defense[TEAM_GAME_COUNTS].set_axis(expected.index)
    differs = ~np.isclose(actual.to_numpy(float), expected.to_numpy(float)).all(axis=1)
    if differs.any():
        raise ValueError(
            f"{int(differs.sum())} defense rows differ from the opponent's offense row: "
            f"{list(expected.index[differs][:5])}"
        )

"""Team-game and cumulative season EPA aggregation (pure functions, no I/O).

Numerators sum the retained ``contribution`` of Increment 6 plays; they never use
``possessions.epa_sum``. Subsets follow the ``data/team_stats.py`` role definitions
(dropback; rush and not dropback; downs 1-2) and are restricted to retained plays.
"""

from __future__ import annotations

import pandas as pd

from cks_picks_cfb.epa.aggregate import PLAY_KEY, TEAM_GAME_COUNTS
from cks_picks_cfb.metrics.contracts import possession_id_for_v2

COVERAGE_COUNTS = [c for c in TEAM_GAME_COUNTS if c != "epa_sum"]
FLAG_COLUMNS = ["week", "down", "dropback", "rush_attempt"]
METRIC_ORDER = (
    "cfbfastr_epa_per_play",
    "cfbfastr_epa_per_possession",
    "cfbfastr_epa_pass",
    "cfbfastr_epa_rush",
    "cfbfastr_early_down_epa",
)
SNAPSHOT_COLUMNS = [
    "season",
    "as_of_week",
    "team",
    "role",
    "metric",
    "numerator",
    "denominator",
    "value",
    "games",
]
GAME_COLUMNS = [
    "season",
    "game_id",
    "week",
    "team",
    "opponent",
    "role",
    "metric",
    "numerator",
    "denominator",
    "value",
    *COVERAGE_COUNTS,
]
_GAME = ["season", "game_id", "offense"]


def _keyed(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.assign(
        season=frame["season"].astype("int64"),
        game_id=frame["game_id"].astype("int64"),
        source_play_id=frame["source_play_id"].astype(str),
    )


def _flags(retained: pd.DataFrame, byplay_v2: pd.DataFrame) -> pd.DataFrame:
    """Join week, down, dropback and rush_attempt onto retained plays, exactly once each."""
    missing = [c for c in [*PLAY_KEY, *FLAG_COLUMNS] if c not in byplay_v2.columns]
    if missing:
        raise ValueError(f"byplay_v2 lacks required columns: {missing}")
    v2 = _keyed(byplay_v2)[[*PLAY_KEY, *FLAG_COLUMNS]]
    counts = v2.groupby(PLAY_KEY).size().rename("_n")
    n = retained[PLAY_KEY].join(counts, on=PLAY_KEY)["_n"].fillna(0).astype(int)
    if (n != 1).any():
        raise ValueError(
            f"{int((n == 0).sum())} retained plays missing and {int((n > 1).sum())} "
            "duplicated in byplay_v2"
        )
    return retained.merge(v2, on=PLAY_KEY, how="left", validate="many_to_one")


def _game_weeks(plays: pd.DataFrame, byplay_v2: pd.DataFrame) -> pd.Series:
    v2 = _keyed(byplay_v2)
    games = plays[["season", "game_id"]].drop_duplicates()
    weeks = games.merge(
        v2[["season", "game_id", "week"]].drop_duplicates(),
        on=["season", "game_id"],
        how="left",
    )
    if weeks["week"].isna().any() or weeks.duplicated(["season", "game_id"]).any():
        raise ValueError("each game needs exactly one week in byplay_v2")
    return weeks.set_index(["season", "game_id"])["week"].astype("int64")


def _possession_owners(plays: pd.DataFrame, possessions: pd.DataFrame) -> pd.DataFrame:
    owners = possessions
    if "possession_id" not in owners.columns:
        owners = owners.assign(
            possession_id=[
                possession_id_for_v2(p.season, p.game_id, p.drive_id, p.offense)
                for p in owners.itertuples(index=False)
            ]
        )
    owners = owners[["possession_id", "offense", "defense"]].drop_duplicates()
    if owners["possession_id"].duplicated().any():
        raise ValueError("a possession_id has several offense/defense owners")
    return owners


def team_game_metrics(
    plays: pd.DataFrame, possessions: pd.DataFrame, byplay_v2: pd.DataFrame
) -> pd.DataFrame:
    """One row per (game, team, role, metric); all five metrics always present.

    Defense rows mirror the opposing offense's numerators, denominators and counts.
    """
    plays = _keyed(plays).merge(
        _possession_owners(plays, possessions), on="possession_id", validate="m:1"
    )
    retained = _flags(plays[plays["retained"]], byplay_v2)
    dropback = retained["dropback"] == 1
    subsets = {
        "cfbfastr_epa_per_play": pd.Series(True, index=retained.index),
        "cfbfastr_epa_pass": dropback,
        "cfbfastr_epa_rush": (retained["rush_attempt"] == 1) & ~dropback,
        "cfbfastr_early_down_epa": retained["down"].isin([1, 2]),
    }
    poss = plays.groupby("possession_id")[[*_GAME, "possession_status"]].first()
    eligible = plays[plays["epa_eligible"]]
    base = pd.DataFrame(
        {
            "eligible_plays": eligible.groupby(_GAME).size(),
            "valued_plays": eligible.groupby(_GAME)["epa"].count(),
            "retained_plays": retained.groupby(_GAME).size(),
            **{
                f"{s}_possessions": poss.groupby(_GAME)["possession_status"].agg(
                    lambda v, s=s: int((v == s).sum())
                )
                for s in ("complete", "incomplete", "zero_eligible")
            },
        }
    )
    base = base.reindex(poss.groupby(_GAME).size().index).fillna(0).astype("int64")
    opponents = plays.groupby(_GAME)["defense"].agg(lambda v: v.dropna().unique())
    if (opponents.map(len) != 1).any():
        raise ValueError("team-game offense without exactly one opposing team")
    base["opponent"] = opponents.map(lambda v: v[0])
    weeks = _game_weeks(plays, byplay_v2)
    base = base.reset_index().rename(columns={"offense": "team"})
    base["week"] = weeks.reindex(
        pd.MultiIndex.from_frame(base[["season", "game_id"]])
    ).to_numpy()

    key = ["season", "game_id", "team"]
    by_team = retained.rename(columns={"offense": "team"})
    frames = []
    for metric in METRIC_ORDER:
        if metric == "cfbfastr_epa_per_possession":
            num = by_team.groupby(key)["contribution"].sum()
            den = base.set_index(key)["complete_possessions"]
        else:
            sub = by_team[subsets[metric]]
            num = sub.groupby(key)["contribution"].sum()
            den = sub.groupby(key).size()
        index = pd.MultiIndex.from_frame(base[key])
        frames.append(
            base.assign(
                metric=metric,
                numerator=num.reindex(index, fill_value=0.0).to_numpy(float),
                denominator=den.reindex(index, fill_value=0).to_numpy(float),
            )
        )
    offense = pd.concat(frames, ignore_index=True)
    defense = offense.assign(team=offense["opponent"], opponent=offense["team"])
    out = pd.concat(
        [offense.assign(role="offense"), defense.assign(role="defense")],
        ignore_index=True,
    )
    out["value"] = (out["numerator"] / out["denominator"]).where(out["denominator"] > 0)
    out["week"] = out["week"].astype("int64")
    return (
        out[GAME_COLUMNS]
        .sort_values(["season", "game_id", "role", "team", "metric"], kind="mergesort")
        .reset_index(drop=True)
    )


def season_snapshots(
    game_metrics: pd.DataFrame, *, as_of_weeks: list[int]
) -> pd.DataFrame:
    """Pool numerator and denominator over ``week < as_of_week`` per team, role and metric."""
    parts = []
    for as_of in as_of_weeks:
        window = game_metrics[game_metrics["week"] < as_of].sort_values(
            ["game_id", "team"], kind="mergesort"
        )
        pooled = (
            window.groupby(["season", "team", "role", "metric"])
            .agg(
                numerator=("numerator", "sum"),
                denominator=("denominator", "sum"),
                games=("game_id", "nunique"),
            )
            .reset_index()
        )
        parts.append(pooled.assign(as_of_week=as_of))
    out = (
        pd.concat(parts, ignore_index=True)
        if parts
        else pd.DataFrame(columns=SNAPSHOT_COLUMNS)
    )
    out["value"] = (out["numerator"] / out["denominator"]).where(out["denominator"] > 0)
    out["as_of_week"] = out["as_of_week"].astype("int64")
    out["games"] = out["games"].astype("int64")
    return (
        out[SNAPSHOT_COLUMNS]
        .sort_values(
            ["season", "as_of_week", "role", "team", "metric"], kind="mergesort"
        )
        .reset_index(drop=True)
    )

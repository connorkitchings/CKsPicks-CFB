"""cfbfastR EPA serving tables of a ``resume_v2`` release.

``team_game_epa`` is one row per team-game in the key set of ``team_game_stats``: the
Increment 7 team-game metrics (``epa.team_metrics.team_game_metrics``), widened to
offense and defense columns. ``team_epa_snapshots`` pools those rows over ``week <
as_of_week`` per (team, role, metric) and, for the two adjusted metrics from week 3,
attaches the Increment 8 opponent adjustment (``adjusted_epa_metric``). Snapshots are
a pure function of the ``team_game_epa`` rows, so verification recomputes them from
the payload through the same entry point.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd

from cks_picks_cfb.charts.adjusted_epa import (
    FIRST_ADJUSTED_WEEK,
    adjusted_epa_metric,
)
from cks_picks_cfb.metrics.registry import CFBFASTR_SERVING_NAMES

ROLE_PREFIX = {"offense": "off", "defense": "def"}
#: Value columns of one role, in column order.
ROLE_FIELDS = (
    "retained_plays",
    "epa_sum",
    "pass_retained_plays",
    "pass_epa_sum",
    "rush_retained_plays",
    "rush_epa_sum",
    "early_retained_plays",
    "early_epa_sum",
    "eligible_plays",
    "valued_plays",
    "complete_possessions",
    "incomplete_possessions",
    "zero_eligible_possessions",
)
SUM_FIELDS = frozenset(f for f in ROLE_FIELDS if f.endswith("epa_sum"))
TEAM_GAME_EPA_COLUMNS = (
    "season",
    "week",
    "game_id",
    "team",
    "opponent",
    "site",
    *(f"{prefix}_{field}" for prefix in ("off", "def") for field in ROLE_FIELDS),
)
#: serving metric -> (numerator field, denominator field) of a role's columns.
METRIC_FIELDS = {
    "epa_per_play": ("epa_sum", "retained_plays"),
    "epa_per_possession": ("epa_sum", "complete_possessions"),
    "epa_pass": ("pass_epa_sum", "pass_retained_plays"),
    "epa_rush": ("rush_epa_sum", "rush_retained_plays"),
    "early_down_epa": ("early_epa_sum", "early_retained_plays"),
}
ADJUSTED_METRICS = ("epa_per_play", "epa_per_possession")
COVERAGE_FIELDS = (
    "eligible_plays",
    "retained_plays",
    "complete_possessions",
    "incomplete_possessions",
    "zero_eligible_possessions",
)
ADJUSTMENT_COLUMNS = (
    "venue_correction",
    "neutral",
    "opponent_adjustment",
    "adjusted",
    "adjusted_rank",
    "cohort_size",
    "venue_coefficient",
    "venue_identified",
    "adjustment_method",
)
SNAPSHOT_COLUMNS = (
    "season",
    "as_of_week",
    "team",
    "role",
    "metric",
    "numerator",
    "denominator",
    "raw",
    *ADJUSTMENT_COLUMNS,
    "games",
    *COVERAGE_FIELDS,
)
SNAPSHOT_INTEGER_COLUMNS = (
    "season",
    "as_of_week",
    "denominator",
    "adjusted_rank",
    "cohort_size",
    "games",
    *COVERAGE_FIELDS,
)
TEAM_GAME_INTEGER_COLUMNS = (
    "season",
    "week",
    "game_id",
    *(
        f"{prefix}_{field}"
        for prefix in ("off", "def")
        for field in ROLE_FIELDS
        if field not in SUM_FIELDS
    ),
)
_TEAM_GAME_KEY = ["season", "game_id", "team"]


class TeamEpaError(ValueError):
    """The Increment 7 team-game metrics cannot produce the serving EPA tables."""


def build_team_game_epa(
    game_metrics: pd.DataFrame, game_stats: pd.DataFrame
) -> pd.DataFrame:
    """``team_game_epa`` rows for exactly the team-games of ``game_stats``.

    ``game_metrics`` is ``team_game_metrics`` output (one row per game, team, role
    and ``cfbfastr_*`` metric). ``game_stats`` supplies the key set, week, opponent
    and site, so FCS games and unplayed weeks never enter.
    """
    keys = game_stats[[*_TEAM_GAME_KEY, "week", "opponent", "site"]]
    frame = game_metrics.copy()
    frame["metric"] = frame["metric"].map(CFBFASTR_SERVING_NAMES.get)
    if frame["metric"].isna().any():
        raise TeamEpaError(
            "team-game metrics hold a metric outside the five cfbfastr ids"
        )
    out = keys.copy()
    for role, prefix in ROLE_PREFIX.items():
        part = frame[frame["role"] == role]
        if part.duplicated([*_TEAM_GAME_KEY, "metric"]).any():
            raise TeamEpaError(f"duplicate {role} team-game metric rows")
        wide = part.pivot(
            index=_TEAM_GAME_KEY, columns="metric", values=["numerator", "denominator"]
        )
        base = (
            part[part["metric"] == "epa_per_play"]
            .set_index(_TEAM_GAME_KEY)
            .loc[:, ["eligible_plays", "valued_plays", *COVERAGE_FIELDS[2:]]]
        )
        columns: dict[str, pd.Series] = {}
        for metric, (num_field, den_field) in METRIC_FIELDS.items():
            if metric == "epa_per_possession":
                continue
            columns[f"{prefix}_{num_field}"] = wide[("numerator", metric)]
            columns[f"{prefix}_{den_field}"] = wide[("denominator", metric)]
        for field in base.columns:
            columns[f"{prefix}_{field}"] = base[field]
        side = pd.DataFrame(columns).reindex(wide.index)
        possession = wide[("numerator", "epa_per_possession")]
        denominators = wide[("denominator", "epa_per_possession")]
        if (
            wide.isna().any().any()
            or side.isna().any().any()
            or (possession - side[f"{prefix}_epa_sum"]).abs().max() > 1e-9
            or (denominators - side[f"{prefix}_complete_possessions"]).abs().max() > 0
        ):
            raise TeamEpaError(
                f"{role} rows do not hold all five metrics with consistent "
                "numerators and denominators"
            )
        out = out.merge(
            side.reset_index(), on=_TEAM_GAME_KEY, how="left", validate="1:1"
        )
    absent = (
        out[[f"{p}_retained_plays" for p in ROLE_PREFIX.values()]].isna().any(axis=1)
    )
    if absent.any():
        raise TeamEpaError(f"{int(absent.sum())} team-games lack EPA metrics")
    for column in TEAM_GAME_INTEGER_COLUMNS:
        out[column] = out[column].round().astype("int64")
    return out[list(TEAM_GAME_EPA_COLUMNS)]


def _long(rows: pd.DataFrame) -> pd.DataFrame:
    """One row per (team-game, role, metric) with numerator, denominator and coverage."""
    parts = []
    for role, prefix in ROLE_PREFIX.items():
        coverage = {f: rows[f"{prefix}_{f}"] for f in COVERAGE_FIELDS}
        for metric, (num_field, den_field) in METRIC_FIELDS.items():
            parts.append(
                pd.DataFrame(
                    {
                        "season": rows["season"],
                        "game_id": rows["game_id"],
                        "week": rows["week"],
                        "team": rows["team"],
                        "opponent": rows["opponent"],
                        "site": rows["site"],
                        "role": role,
                        "metric": metric,
                        "numerator": rows[f"{prefix}_{num_field}"].astype(float),
                        "denominator": rows[f"{prefix}_{den_field}"].astype(float),
                        **coverage,
                    }
                )
            )
    long = pd.concat(parts, ignore_index=True)
    return long.sort_values(
        ["game_id", "team", "role", "metric"], kind="mergesort", ignore_index=True
    )


def build_team_epa_snapshots(
    game_epa: pd.DataFrame | Sequence[Mapping[str, Any]],
    *,
    season: int,
    active_week: int,
) -> pd.DataFrame:
    """Snapshot rows for ``as_of_week`` 1 through ``active_week``.

    Pools numerator, denominator and coverage counts over ``week < as_of_week``;
    ``epa_per_play`` and ``epa_per_possession`` carry the Increment 8 adjustment from
    week 3 (teams with a positive denominator in the window).
    """
    rows = pd.DataFrame(game_epa)
    long = _long(rows)
    pools = []
    for as_of in range(1, active_week + 1):
        window = long[long["week"] < as_of]
        pooled = (
            window.groupby(["team", "role", "metric"])
            .agg(
                numerator=("numerator", "sum"),
                denominator=("denominator", "sum"),
                games=("game_id", "nunique"),
                **{f: (f, "sum") for f in COVERAGE_FIELDS},
            )
            .reset_index()
        )
        pools.append(pooled.assign(season=season, as_of_week=as_of))
    if not pools:
        return pd.DataFrame(columns=list(SNAPSHOT_COLUMNS))
    snapshots = pd.concat(pools, ignore_index=True)
    snapshots["raw"] = (snapshots["numerator"] / snapshots["denominator"]).where(
        snapshots["denominator"] > 0
    )
    adjusted = []
    if active_week >= FIRST_ADJUSTED_WEEK and not long.empty:
        for metric in ADJUSTED_METRICS:
            lab = long[long["metric"] == metric].assign(metric=f"cfbfastr_{metric}")
            found = adjusted_epa_metric(
                lab,
                metric=f"cfbfastr_{metric}",
                season=season,
                active_week=active_week,
            )
            adjusted.append(pd.DataFrame(found).assign(metric=metric))
    key = ["as_of_week", "team", "role", "metric"]
    if adjusted:
        snapshots = snapshots.merge(
            pd.concat(adjusted, ignore_index=True)[[*key, *ADJUSTMENT_COLUMNS]],
            on=key,
            how="left",
            validate="1:1",
        )
    else:
        for column in ADJUSTMENT_COLUMNS:
            snapshots[column] = None
    snapshots = snapshots.sort_values(
        ["as_of_week", "team", "role", "metric"], kind="mergesort", ignore_index=True
    )
    for column in SNAPSHOT_INTEGER_COLUMNS:
        snapshots[column] = pd.to_numeric(snapshots[column]).astype("Int64")
    return snapshots[list(SNAPSHOT_COLUMNS)]

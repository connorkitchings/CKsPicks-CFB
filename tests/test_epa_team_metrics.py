"""Team-game and season EPA aggregation (Increment 7) on synthetic frames."""

from __future__ import annotations

import io

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.data.schema_contracts import schema_for, validate_frame
from cks_picks_cfb.epa.team_metrics import season_snapshots, team_game_metrics
from cks_picks_cfb.metrics.contracts import team_game_epa_problems
from cks_picks_cfb.metrics.registry import CFBFASTR_BY_NAME

TEAM_GAME_EPA_V1_SHA = (
    "c2ddf0c371da5954e8b335498b9f1b1fa021220e01c9325b1377dffb24e6f9f8"
)
NAN = np.nan

# (game, week, possession, offense, defense, play, down, dropback, rush, eligible, epa)
SPEC = [
    (1, 1, "P1", "A", "B", "1", 1, 1, 0, True, 1.0),
    (1, 1, "P1", "A", "B", "2", 2, 0, 1, True, 0.5),
    (1, 1, "P1", "A", "B", "3", 3, 1, 0, True, -0.5),
    (1, 1, "P2", "B", "A", "4", 1, 0, 1, True, 2.0),
    (1, 1, "P2", "B", "A", "5", 2, 1, 0, True, NAN),
    (1, 1, "P3", "A", "B", "6", 1, 0, 0, False, NAN),
    (2, 2, "P4", "A", "C", "1", 1, 0, 1, True, 1.0),
    (2, 2, "P5", "C", "A", "2", 3, 1, 0, True, 2.0),
    (3, 3, "P6", "A", "B", "1", 4, 1, 0, True, 4.0),
]


def _frames(spec=SPEC):
    rows = pd.DataFrame(
        spec,
        columns=[
            "game_id", "week", "possession_id", "offense", "defense",
            "source_play_id", "down", "dropback", "rush_attempt", "epa_eligible", "epa",
        ],
    )  # fmt: skip
    rows["season"] = 2021
    eligible = rows[rows["epa_eligible"]]
    unvalued = eligible.groupby("possession_id")["epa"].apply(lambda v: v.isna().any())
    status = pd.Series("zero_eligible", index=rows["possession_id"].unique())
    status.loc[unvalued.index] = np.where(unvalued, "incomplete", "complete")
    rows["possession_status"] = rows["possession_id"].map(status)
    rows["retained"] = rows["epa_eligible"] & (rows["possession_status"] == "complete")
    rows["contribution"] = rows["epa"].where(rows["retained"], 0.0)
    plays = rows[
        ["season", "game_id", "source_play_id", "possession_id", "epa",
         "epa_eligible", "possession_status", "retained", "contribution"]
    ]  # fmt: skip
    possessions = rows[["possession_id", "offense", "defense"]].drop_duplicates()
    v2 = rows[
        ["season", "game_id", "source_play_id", "week", "down", "dropback", "rush_attempt"]
    ]  # fmt: skip
    return plays.copy(), possessions, v2.copy()


@pytest.fixture
def games() -> pd.DataFrame:
    return team_game_metrics(*_frames())


def _row(frame, game, team, role, metric):
    sel = frame[
        (frame["game_id"] == game)
        & (frame["team"] == team)
        & (frame["role"] == role)
        & (frame["metric"] == metric)
    ]
    assert len(sel) == 1
    return sel.iloc[0]


def test_per_play_and_per_possession_use_retained_contributions(games):
    per_play = _row(games, 1, "A", "offense", "cfbfastr_epa_per_play")
    assert (per_play["numerator"], per_play["denominator"]) == (1.0, 3.0)
    per_poss = _row(games, 1, "A", "offense", "cfbfastr_epa_per_possession")
    assert (per_poss["numerator"], per_poss["denominator"]) == (1.0, 1.0)


def test_incomplete_possession_contributes_nothing(games):
    for metric in CFBFASTR_BY_NAME:
        row = _row(games, 1, "B", "offense", metric)
        assert (row["numerator"], row["denominator"]) == (0.0, 0.0)
        assert pd.isna(row["value"])
    b = _row(games, 1, "B", "offense", "cfbfastr_epa_per_play")
    assert (b["incomplete_possessions"], b["eligible_plays"], b["valued_plays"]) == (
        1, 2, 1,
    )  # fmt: skip
    assert b["retained_plays"] == 0


def test_subset_definitions(games):
    pass_row = _row(games, 1, "A", "offense", "cfbfastr_epa_pass")
    assert (pass_row["numerator"], pass_row["denominator"]) == (0.5, 2.0)
    rush = _row(games, 1, "A", "offense", "cfbfastr_epa_rush")
    assert (rush["numerator"], rush["denominator"]) == (0.5, 1.0)
    early = _row(games, 1, "A", "offense", "cfbfastr_early_down_epa")
    assert (early["numerator"], early["denominator"]) == (1.5, 2.0)


def test_rush_excludes_dropbacks():
    plays, poss, v2 = _frames()
    v2.loc[(v2["game_id"] == 1) & (v2["source_play_id"] == "2"), "dropback"] = 1
    rush = _row(
        team_game_metrics(plays, poss, v2), 1, "A", "offense", "cfbfastr_epa_rush"
    )
    assert rush["denominator"] == 0


def test_zero_denominator_subset_still_emits_null_value(games):
    row = _row(games, 2, "C", "offense", "cfbfastr_epa_rush")
    assert (row["numerator"], row["denominator"]) == (0.0, 0.0)
    assert pd.isna(row["value"])
    assert row["retained_plays"] == 1


def test_five_distinct_metrics_per_team_game_role(games):
    sizes = games.groupby(["game_id", "team", "role"])["metric"].agg(
        ["nunique", "size"]
    )
    assert (sizes == 5).all().all()
    assert set(games["metric"]) == set(CFBFASTR_BY_NAME)
    assert games["week"].tolist() == sorted(games["week"].tolist())


def test_defense_allowed_equals_opposing_offense(games):
    key = ["game_id", "metric"]
    cols = ["numerator", "denominator", "value", "retained_plays"]
    offense = games[games["role"] == "offense"].set_index([*key, "team"])
    defense = games[games["role"] == "defense"]
    for row in defense.itertuples():
        opp = offense.loc[(row.game_id, row.metric, row.opponent)]
        for col in cols:
            assert getattr(row, col) == opp[col] or (
                pd.isna(getattr(row, col)) and pd.isna(opp[col])
            )


def test_output_passes_contract_and_validator(games):
    validate_frame(games, schema_for("team_game_epa", "team_game_epa_v1"))
    assert team_game_epa_problems(games) == []


def _bytes(frame: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    return buffer.getvalue()


def test_future_games_leave_earlier_snapshots_byte_identical(games):
    early_only = games[games["week"] <= 2]
    first = season_snapshots(early_only, as_of_weeks=[1, 2, 3])
    both = season_snapshots(games, as_of_weeks=[1, 2, 3])
    assert _bytes(first) == _bytes(both[both["as_of_week"] <= 3])
    # week-3 game only enters the snapshot at as_of_week 4
    assert _bytes(first) == _bytes(season_snapshots(games, as_of_weeks=[1, 2, 3]))
    assert season_snapshots(games, as_of_weeks=[4])["games"].max() == 3


def test_snapshot_pools_equal_summed_game_components(games):
    snap = season_snapshots(games, as_of_weeks=[3])
    window = games[games["week"] < 3]
    sums = window.groupby(["team", "role", "metric"])[
        ["numerator", "denominator"]
    ].sum()
    merged = snap.set_index(["team", "role", "metric"]).join(
        sums, rsuffix="_sum", validate="1:1"
    )
    assert merged["numerator"].tolist() == merged["numerator_sum"].tolist()
    assert merged["denominator"].tolist() == merged["denominator_sum"].tolist()
    a = _row(
        snap.rename(columns={}).assign(game_id=0),
        0,
        "A",
        "offense",
        "cfbfastr_epa_per_play",
    )
    assert a["value"] == pytest.approx(2.0 / 4.0)
    assert a["games"] == 2
    zero = snap[
        (snap["team"] == "B")
        & (snap["role"] == "offense")
        & (snap["metric"] == "cfbfastr_epa_pass")
    ]
    assert zero["value"].isna().all()


def test_duplicate_flag_join_raises():
    plays, poss, v2 = _frames()
    with pytest.raises(ValueError, match="duplicated"):
        team_game_metrics(plays, poss, pd.concat([v2, v2.iloc[[0]]]))


def test_missing_flag_join_raises():
    plays, poss, v2 = _frames()
    with pytest.raises(ValueError, match="missing"):
        team_game_metrics(plays, poss, v2.iloc[1:])


@pytest.mark.parametrize("column", ["dropback", "rush_attempt"])
def test_missing_flag_column_raises(column):
    plays, poss, v2 = _frames()
    with pytest.raises(ValueError, match=column):
        team_game_metrics(plays, poss, v2.drop(columns=column))


def test_validator_rejects_legacy_metric_id(games):
    bad = games.assign(
        metric=games["metric"].replace("cfbfastr_epa_pass", "epa_per_play")
    )
    assert any("epa_per_play" in p for p in team_game_epa_problems(bad))


def test_validator_rejects_bad_value_role_and_missing_metric(games):
    bad = games.copy()
    bad.loc[bad.index[bad["denominator"] > 0][0], "value"] = 99.0
    assert any("numerator / denominator" in p for p in team_game_epa_problems(bad))
    assert team_game_epa_problems(games.assign(role="home"))
    assert team_game_epa_problems(games.iloc[1:])
    assert team_game_epa_problems(pd.concat([games, games.iloc[[0]]]))


def test_validator_requires_null_value_for_zero_denominator(games):
    zero = games["denominator"] == 0
    bad = games.copy()
    bad.loc[zero, "value"] = 0.0
    assert any("null iff" in p for p in team_game_epa_problems(bad))


def test_team_game_epa_schema_hash_is_pinned():
    schema = schema_for("team_game_epa", "team_game_epa_v1")
    assert schema.sha256 == TEAM_GAME_EPA_V1_SHA

"""Behavior tests for ``byplay_epa_v1`` (``cks_picks_cfb.epa.fields``)."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.data.play_filters import scrimmage_play_mask
from cks_picks_cfb.data.play_identity import REQUIRES_V2_PLAY_IDENTITY
from cks_picks_cfb.data.schema_contracts import (
    DatasetSchemaError,
    schema_for,
)
from cks_picks_cfb.data.silver.contracts import (
    SilverValidationError,
    silver_contract,
)
from cks_picks_cfb.epa import (
    EPA_MISSING_REASONS,
    EPModel,
    FGModel,
    attach_epa_fields,
    build_byplay_epa,
    validate_byplay_epa,
)
from cks_picks_cfb.epa.clock import CLOCK_PIN_PATH
from cks_picks_cfb.epa.fields import EPA_FIELDS
from cks_picks_cfb.epa.model import REPO_ROOT
from cks_picks_cfb.epa.state import PERIOD_MARKERS
from cks_picks_cfb.features.byplay.enrichment import allplays_to_byplay

FIXTURES = REPO_ROOT / "tests/fixtures/epa"
SEASON = 2021
POSTSEASON_GAME = 401331241
COLLISION_GAME = 401310699
OTHER_GAME = 401309648
REGULAR_CAPTURE = "0" * 32
KEYS = ["game_id", "source_play_id"]
#: Pinned identity of ``byplay_epa_v1``; changing the contract must change this on purpose.
BYPLAY_EPA_V1_SHA = "eaedd5b23fded6bba332e7e5057d55dfd8debe8b1cf1c9520af3d42354c6e5c1"
_TEXT = ("game_id", "source_play_id", "play_id", "drive_id", "play_type", "play_text")


def _read(name: str, **kwargs) -> pd.DataFrame:
    return pd.read_csv(
        FIXTURES / name,
        dtype={c: str for c in (*_TEXT, "wallclock")},
        keep_default_na=False,
        na_values=[""],
        **kwargs,
    )


def _pin_capture_id() -> str:
    pin = json.loads(CLOCK_PIN_PATH.read_text())["seasons"][str(SEASON)]
    return pin["capture"]["capture_id"]


@pytest.fixture(scope="module")
def ep() -> EPModel:
    return EPModel.load()


@pytest.fixture(scope="module")
def fg() -> FGModel:
    return FGModel.load()


@pytest.fixture(scope="module")
def raw() -> pd.DataFrame:
    return _read("epa_sequences_input.csv").astype({"game_id": "int64"})


@pytest.fixture(scope="module")
def v2(raw: pd.DataFrame) -> pd.DataFrame:
    return allplays_to_byplay(raw, nullable_ppa=True, play_identity="byplay_v2")


@pytest.fixture(scope="module")
def plays(raw: pd.DataFrame) -> pd.DataFrame:
    """Silver-shaped plays: no ``source_play_id``, with the capture each play came from."""
    capture = np.where(
        raw["game_id"] == POSTSEASON_GAME, _pin_capture_id(), REGULAR_CAPTURE
    )
    return raw.drop(columns="source_play_id").assign(__capture_id=capture)


@pytest.fixture(scope="module")
def recovered() -> pd.DataFrame:
    table = _read("epa_clock_recovered_input.csv")
    table = table.loc[
        table["game_id"].astype("int64") == POSTSEASON_GAME,
        ["season", "game_id", "play_id", "clock_minutes", "clock_seconds"],
    ]
    return table.astype(
        {"game_id": "int64", "clock_minutes": "Int64", "clock_seconds": "Int64"}
    ).reset_index(drop=True)


def _build(ep, fg, v2, plays, recovered, **kwargs) -> pd.DataFrame:
    return build_byplay_epa(
        v2, plays, season=SEASON, ep=ep, fg=fg, recovered_clock=recovered, **kwargs
    )


@pytest.fixture(scope="module")
def built(ep, fg, v2, plays, recovered) -> pd.DataFrame:
    return _build(ep, fg, v2, plays, recovered)


def _r_reference() -> pd.DataFrame:
    """R's EP and EPA: recovered-clock values for the postseason game, the rest unchanged."""
    cols = {"dtype": {"game_id": str, "source_play_id": str}}
    plain = pd.read_csv(FIXTURES / "epa_sequences_expected.csv", **cols)
    fixed = pd.read_csv(FIXTURES / "epa_clock_recovered_expected.csv", **cols)
    plain = plain[plain["game_id"] != str(POSTSEASON_GAME)]
    return pd.concat([plain, fixed], ignore_index=True)


# --- construction and parity ---------------------------------------------------------


def test_fixture_v2_has_485_plays_and_provider_ppa(v2: pd.DataFrame, raw) -> None:
    assert len(v2) == 485
    assert set(schema_for("byplay", "byplay_v2").required) <= set(v2.columns)
    provider = raw.set_index("play_id")["ppa"]
    expected = v2["source_play_id"].map(provider).astype("float64").to_numpy()
    actual = v2["ppa"].to_numpy()
    assert ((expected == actual) | (np.isnan(expected) & np.isnan(actual))).all()


def test_matches_cfbfastr_with_recovered_clocks(built: pd.DataFrame, v2) -> None:
    joined = _r_reference().merge(
        built.assign(game_id=built["game_id"].astype(str)),
        on=KEYS,
        how="outer",
        suffixes=("_r", ""),
        validate="one_to_one",
    )
    assert len(joined) == len(built) == 485
    for column in ("ep_before", "ep_after", "epa"):
        r = joined["EPA" if column == "epa" else f"{column}_r"]
        py = joined[column]
        assert (r.isna() == py.isna()).all(), column
        np.testing.assert_allclose(py[r.notna()], r[r.notna()], atol=1e-5, rtol=0)
    np.testing.assert_array_equal(built["ppa"], v2["ppa"].to_numpy())


def test_output_has_exact_columns_and_aligns_with_v2(built, v2) -> None:
    assert list(built.columns) == [
        "season",
        "game_id",
        "source_play_id",
        "ppa",
        *EPA_FIELDS,
    ]
    assert built["source_play_id"].tolist() == v2["source_play_id"].tolist()
    assert built["epa_model_version"].nunique() == 1


# --- reasons -------------------------------------------------------------------------


def test_reason_labels_for_overtime_and_period_markers(built: pd.DataFrame) -> None:
    joined = _r_reference().merge(
        built.assign(game_id=built["game_id"].astype(str)), on=KEYS, validate="1:1"
    )
    missing = joined["epa_missing"].astype(bool)
    overtime = missing & (joined["period"] > 4)
    markers = missing & ~overtime & joined["play_type"].isin(PERIOD_MARKERS)
    assert overtime.sum() == 4
    assert (joined.loc[overtime, "epa_missing_reason"] == "overtime").all()
    assert markers.sum() > 0
    assert (joined.loc[markers, "epa_missing_reason"] == "not_a_play").all()
    assert set(built["epa_missing_reason"].dropna()) <= set(EPA_MISSING_REASONS)


def _null_clock_on_other_capture(v2, plays):
    """A regular-season rush with its clock removed, and its source play id."""
    rush = v2[
        (v2["game_id"] == OTHER_GAME)
        & (v2["play_type"] == "Rush")
        & (v2["quarter"] == 1)
    ]
    play_id = rush["source_play_id"].iloc[3]
    mask = plays["play_id"] == play_id
    nulled = plays.copy()
    nulled.loc[mask, ["clock_minutes", "clock_seconds"]] = np.nan
    return nulled, play_id


def test_null_clock_on_other_capture_passes_as_missing_clock(
    ep, fg, v2, plays, recovered
) -> None:
    nulled, play_id = _null_clock_on_other_capture(v2, plays)

    out = _build(ep, fg, v2, nulled, recovered)

    row = out[out["source_play_id"] == play_id].iloc[0]
    assert row["epa_missing_reason"] == "missing_input:clock"
    assert np.isnan(row["epa"]) and not np.isnan(row["ppa"])


def test_missing_epa_is_never_replaced_by_ppa(built: pd.DataFrame) -> None:
    missing = built[built["epa_missing_reason"].notna()]
    assert missing["epa"].isna().all() and missing["ep_before"].isna().any()


# --- clock guards --------------------------------------------------------------------


def test_builder_raises_when_one_recovery_key_is_missing(ep, fg, v2, plays, recovered):
    with pytest.raises(ValueError, match="still lack a clock"):
        _build(ep, fg, v2, plays, recovered.drop(index=7))


def test_builder_raises_when_a_whole_postseason_game_is_omitted(
    ep, fg, v2, plays, recovered
) -> None:
    second = plays["game_id"] == OTHER_GAME
    both = plays.copy()
    both.loc[second, "__capture_id"] = _pin_capture_id()
    both.loc[second, ["clock_minutes", "clock_seconds"]] = np.nan
    assert not recovered.empty
    with pytest.raises(ValueError, match="still lack a clock"):
        _build(ep, fg, v2, both, recovered)


def test_builder_raises_without_a_table_for_postseason_plays(ep, fg, v2, plays):
    with pytest.raises(ValueError, match="still lack a clock"):
        _build(ep, fg, v2, plays, None)


def test_builder_raises_on_wrong_season_table(ep, fg, v2, plays, recovered):
    with pytest.raises(ValueError, match="outside season"):
        _build(ep, fg, v2, plays, recovered.assign(season=2020))


def test_builder_raises_without_capture_ids_for_a_pinned_season(
    ep, fg, v2, plays, recovered
) -> None:
    with pytest.raises(ValueError, match="__capture_id"):
        _build(ep, fg, v2, plays.drop(columns="__capture_id"), recovered)


def test_builder_refuses_other_season_rows_and_missing_plays(
    ep, fg, v2, plays, recovered
) -> None:
    with pytest.raises(ValueError, match="outside season"):
        _build(ep, fg, v2.assign(season=2020), plays, recovered)
    with pytest.raises(ValueError, match="join matched"):
        _build(ep, fg, v2, plays.iloc[1:], recovered)
    with pytest.raises(ValueError, match="duplicate"):
        _build(ep, fg, v2, pd.concat([plays, plays.iloc[:1]]), recovered)


# --- registration --------------------------------------------------------------------


def test_registries_agree_on_keys_and_required_columns() -> None:
    schema = schema_for("byplay_epa", "byplay_epa_v1")
    contract = silver_contract("byplay_epa", "byplay_epa_v1")
    assert (
        schema.keys == contract.key_columns == ("season", "game_id", "source_play_id")
    )
    assert set(schema.required) == set(contract.required_columns)
    assert "byplay_epa_v1" in REQUIRES_V2_PLAY_IDENTITY


def test_registries_reject_unknown_version() -> None:
    with pytest.raises(DatasetSchemaError):
        schema_for("byplay_epa", "byplay_epa_v2")
    with pytest.raises(SilverValidationError):
        silver_contract("byplay_epa", "byplay_epa_v2")


def test_byplay_epa_v1_schema_identity_is_pinned() -> None:
    assert schema_for("byplay_epa", "byplay_epa_v1").sha256 == BYPLAY_EPA_V1_SHA


# --- validation ----------------------------------------------------------------------


def test_built_frame_validates(built: pd.DataFrame) -> None:
    validate_byplay_epa(built)


@pytest.mark.parametrize(
    "change",
    [
        lambda f: f.assign(epa_eligible=f["epa_eligible"].astype(int)),
        lambda f: f.assign(ep_before="high"),
        lambda f: f.assign(epa_model_version="cfbfastr-ep-3.1.0-XYZ"),
        lambda f: f.assign(
            epa=np.nan, epa_missing_reason=["bogus"] + [None] * (len(f) - 1)
        ),
        lambda f: pd.concat([f, f.iloc[:1]], ignore_index=True),
    ],
    ids=["int_flag", "text_ep", "version", "unknown_reason", "duplicate_key"],
)
def test_validation_rejects_bad_frames(built: pd.DataFrame, change) -> None:
    with pytest.raises(DatasetSchemaError):
        validate_byplay_epa(change(built.copy()))


def test_validation_rejects_epa_reason_mismatch_in_both_directions(built) -> None:
    scored = built.index[built["epa"].notna()][0]
    unscored = built.index[built["epa"].isna()][0]
    reasonless = built.copy()
    reasonless.loc[scored, "epa"] = np.nan
    with pytest.raises(DatasetSchemaError, match="exactly when"):
        validate_byplay_epa(reasonless)
    explained = built.copy()
    explained.loc[scored, "epa_missing_reason"] = "overtime"
    with pytest.raises(DatasetSchemaError, match="exactly when"):
        validate_byplay_epa(explained)
    filled = built.copy()
    filled.loc[unscored, "epa"] = 0.0
    with pytest.raises(DatasetSchemaError, match="exactly when"):
        validate_byplay_epa(filled)


# --- eligibility ---------------------------------------------------------------------


def test_eligibility_follows_scrimmage_mask_independent_of_epa(built, v2) -> None:
    np.testing.assert_array_equal(
        built["epa_eligible"].to_numpy(), scrimmage_play_mask(v2).to_numpy()
    )
    field_goal = v2["play_type"].astype(str).str.contains("Field Goal").to_numpy()
    kicks = field_goal & built["epa"].notna().to_numpy()
    assert kicks.any()
    assert not built.loc[kicks, "epa_eligible"].any()


# --- attachment ----------------------------------------------------------------------


def test_attach_keeps_v2_and_adds_six_fields(built: pd.DataFrame, v2) -> None:
    indexed = v2.set_axis(range(900, 900 + len(v2)))
    assert indexed["ppa"].isna().any()
    shuffled = built.sample(frac=1, random_state=3)

    out = attach_epa_fields(indexed, shuffled)

    assert list(out.columns) == [*indexed.columns, *EPA_FIELDS]
    pd.testing.assert_frame_equal(out[list(indexed.columns)], indexed)
    aligned = built.set_index("source_play_id").loc[indexed["source_play_id"]]
    for column in EPA_FIELDS:
        pd.testing.assert_series_equal(
            out[column].reset_index(drop=True),
            aligned[column].reset_index(drop=True),
            check_names=False,
            check_dtype=False,
        )
    assert out["epa_eligible"].dtype == bool


def test_attach_raises_on_conflicting_ppa(built: pd.DataFrame, v2) -> None:
    row = built.index[built["ppa"].notna()][0]
    with pytest.raises(ValueError, match="ppa differs"):
        attach_epa_fields(
            v2, built.assign(ppa=built["ppa"].where(built.index != row, 9.0))
        )
    null_row = built.index[built["ppa"].isna()][0]
    conflicting = built.copy()
    conflicting.loc[null_row, "ppa"] = 0.0
    with pytest.raises(ValueError, match="ppa differs"):
        attach_epa_fields(v2, conflicting)


def test_attach_raises_on_mismatched_keys(built: pd.DataFrame, v2) -> None:
    with pytest.raises(ValueError, match="different play keys"):
        attach_epa_fields(v2, built.iloc[1:])


def test_attach_refuses_v2_that_already_has_an_epa_column(built, v2) -> None:
    with pytest.raises(ValueError, match="already has EPA columns"):
        attach_epa_fields(v2.assign(epa=0.0), built)

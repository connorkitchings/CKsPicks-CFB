"""Behavior tests for the pinned cfbfastR expected-points adapter."""

from __future__ import annotations

import json
import shutil
import socket
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cks_picks_cfb.epa import (
    CLASS_COLUMNS,
    STATE_COLUMNS,
    EPModel,
    FGModel,
    MissingStateError,
    ModelChecksumError,
)
from cks_picks_cfb.epa.model import PIN_PATH, REPO_ROOT

PARITY_FIXTURE = REPO_ROOT / "tests/fixtures/epa/ep_model_layer.csv"
PIN = json.loads(PIN_PATH.read_text())["ep_model"]
MODEL_FILE = REPO_ROOT / PIN["repo_path"]


@pytest.fixture(scope="module")
def model() -> EPModel:
    return EPModel.load()


def _states() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "seconds_left_in_half": [1800, 60, 900, 5],
            "down": [1, 4, 3, 2],
            "distance": [10, 1, 7, 15],
            "yards_to_goal": [75, 1, 98, 40],
            "pos_score_diff": [0, -3, 7, -21],
        },
        index=[10, 20, 30, 40],
    )


def _write_pin(tmp_path: Path, **overrides: str) -> Path:
    doc = json.loads(PIN_PATH.read_text())
    doc["ep_model"].update(overrides)
    pin_path = tmp_path / "pin.json"
    pin_path.write_text(json.dumps(doc))
    return pin_path


def assert_parity(model: EPModel, fixture_path: Path) -> None:
    expected = pd.read_csv(fixture_path, dtype={"game_id": str, "source_play_id": str})
    assert len(expected) > 0
    assert {"grid", "sample_2021"} <= set(expected["source"])
    actual = model.predict(expected[list(STATE_COLUMNS)])
    columns = [*CLASS_COLUMNS, "ep"]
    np.testing.assert_allclose(
        actual[columns].to_numpy(), expected[columns].to_numpy(), atol=1e-5, rtol=0
    )


def test_predict_hand_built_states_returns_valid_deterministic_probabilities(
    model: EPModel,
) -> None:
    states = _states()
    first = model.predict(states)
    second = model.predict(states)

    assert list(first.columns) == [*CLASS_COLUMNS, "ep"]
    assert first.index.equals(states.index)
    probs = first[list(CLASS_COLUMNS)].to_numpy()
    assert ((probs >= 0) & (probs <= 1)).all()
    np.testing.assert_allclose(probs.sum(axis=1), 1.0, atol=1e-6)
    assert first["ep"].between(-7, 7).all()
    pd.testing.assert_frame_equal(first, second)
    assert model.version == "cfbfastr-ep-3.1.0-44516f561836"


def test_predict_empty_states_returns_empty_frame(model: EPModel) -> None:
    result = model.predict(_states().iloc[:0])
    assert result.empty
    assert list(result.columns) == [*CLASS_COLUMNS, "ep"]


def test_load_and_predict_with_network_blocked_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*args, **kwargs):
        raise OSError("network disabled in test")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    assert len(EPModel.load().predict(_states())) == 4


def test_load_wrong_pinned_sha256_raises_checksum_error(tmp_path: Path) -> None:
    with pytest.raises(ModelChecksumError):
        EPModel.load(pin_path=_write_pin(tmp_path, sha256="0" * 64))


def test_load_modified_model_bytes_raises_checksum_error(tmp_path: Path) -> None:
    raw = bytearray(MODEL_FILE.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    tampered = tmp_path / "ep_model.ubj"
    tampered.write_bytes(bytes(raw))
    with pytest.raises(ModelChecksumError):
        EPModel.load(model_path=tampered)


@pytest.mark.parametrize("column", STATE_COLUMNS)
def test_feature_matrix_missing_column_raises_naming_it(
    model: EPModel, column: str
) -> None:
    with pytest.raises(MissingStateError, match=column):
        model.feature_matrix(_states().drop(columns=column))


def test_feature_matrix_nan_value_raises_missing_state(model: EPModel) -> None:
    states = _states().astype(float)
    states.loc[20, "distance"] = np.nan
    with pytest.raises(MissingStateError, match="distance"):
        model.feature_matrix(states)


@pytest.mark.parametrize("down", [0, 5])
def test_feature_matrix_down_outside_one_to_four_raises(
    model: EPModel, down: int
) -> None:
    states = _states()
    states.loc[10, "down"] = down
    with pytest.raises(ValueError, match="down"):
        model.predict(states)


def test_load_falls_back_to_lab_root_when_repo_copy_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin_path = _write_pin(tmp_path, repo_path="does/not/exist.ubj")
    lab_root = tmp_path / "lab"
    lab_copy = lab_root / PIN["lab_path"]
    lab_copy.parent.mkdir(parents=True)
    shutil.copyfile(MODEL_FILE, lab_copy)
    monkeypatch.setenv("CFB_LAB_LOCAL_ROOT", str(lab_root))

    assert len(EPModel.load(pin_path=pin_path).predict(_states())) == 4


def test_load_without_lab_root_and_repo_copy_raises_naming_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CFB_LAB_LOCAL_ROOT", raising=False)
    with pytest.raises(FileNotFoundError, match="CFB_LAB_LOCAL_ROOT"):
        EPModel.load(pin_path=_write_pin(tmp_path, repo_path="does/not/exist.ubj"))


def test_predict_matches_cfbfastr_r_reference(model: EPModel) -> None:
    assert_parity(model, PARITY_FIXTURE)


FG_PIN = json.loads(PIN_PATH.read_text())["fg_model"]
FG_MODEL_FILE = REPO_ROOT / FG_PIN["repo_path"]


@pytest.fixture(scope="module")
def fg_model() -> FGModel:
    return FGModel.load()


def test_fg_load_wrong_pinned_sha256_raises_checksum_error(tmp_path: Path) -> None:
    doc = json.loads(PIN_PATH.read_text())
    doc["fg_model"]["sha256"] = "0" * 64
    pin_path = tmp_path / "pin.json"
    pin_path.write_text(json.dumps(doc))
    with pytest.raises(ModelChecksumError):
        FGModel.load(pin_path=pin_path)


def test_fg_load_modified_model_bytes_raises_checksum_error(tmp_path: Path) -> None:
    raw = bytearray(FG_MODEL_FILE.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    tampered = tmp_path / "fg_model.ubj"
    tampered.write_bytes(bytes(raw))
    with pytest.raises(ModelChecksumError):
        FGModel.load(model_path=tampered)


@pytest.mark.parametrize(
    ("season", "era"),
    [
        (2006, [1, 0, 0, 0]),
        (2007, [0, 1, 0, 0]),
        (2013, [0, 1, 0, 0]),
        (2014, [0, 0, 1, 0]),
        (2020, [0, 0, 1, 0]),
        (2021, [0, 0, 0, 1]),
    ],
)
def test_fg_era_one_hot_boundaries(fg_model: FGModel, season: int, era: list) -> None:
    np.testing.assert_array_equal(fg_model.era_one_hot(season), era)


def test_fg_make_prob_falls_with_distance(fg_model: FGModel) -> None:
    probs = fg_model.make_prob([2, 15, 30, 45], 2021)
    assert ((probs > 0) & (probs < 1)).all()
    assert (np.diff(probs) < 0).all()


@pytest.mark.parametrize("bad", [np.nan, np.inf, None])
def test_fg_make_prob_refuses_missing_yards(fg_model: FGModel, bad) -> None:
    with pytest.raises(MissingStateError, match="yards_to_goal"):
        fg_model.make_prob([20, bad], 2021)


def test_fg_make_prob_matches_cfbfastr_r_reference(fg_model: FGModel) -> None:
    expected = pd.read_csv(REPO_ROOT / "tests/fixtures/epa/epa_sequences_expected.csv")
    kicks = expected[expected["fg_make_prob"].notna()]
    assert len(kicks) > 0
    np.testing.assert_allclose(
        fg_model.make_prob(kicks["yards_to_goal"], 2021),
        kicks["fg_make_prob"],
        atol=1e-5,
        rtol=0,
    )

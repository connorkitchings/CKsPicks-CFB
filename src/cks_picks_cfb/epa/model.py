"""Offline adapter for the pinned cfbfastR expected-points XGBoost booster.

The booster is a ``multi:softprob`` model over seven next-score classes.
Expected points (EP) is the probability-weighted sum of the pinned class
points. The model file is verified against the pinned SHA-256 before it is
parsed, and nothing here touches the network.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import xgboost as xgb

REPO_ROOT = Path(__file__).resolve().parents[3]
PIN_PATH = REPO_ROOT / "conf/research/epa/cfbfastr_ep_model.json"
LAB_ROOT_ENV = "CFB_LAB_LOCAL_ROOT"

STATE_COLUMNS = (
    "seconds_left_in_half",
    "down",
    "distance",
    "yards_to_goal",
    "pos_score_diff",
)
CLASS_COLUMNS = (
    "p_td",
    "p_opp_td",
    "p_fg",
    "p_opp_fg",
    "p_safety",
    "p_opp_safety",
    "p_no_score",
)
_PINNED_CLASS_ORDER = (
    "TD",
    "Opp_TD",
    "FG",
    "Opp_FG",
    "Safety",
    "Opp_Safety",
    "No_Score",
)
_VALID_DOWNS = (1, 2, 3, 4)
_FG_FEATURES = ("yards_to_goal", "era0", "era1", "era2", "era3")


class ModelChecksumError(ValueError):
    """The model file's SHA-256 does not match the pin."""


class MissingStateError(ValueError):
    """A required state column is absent or holds a missing/non-finite value."""


def _resolve_model_path(pin: dict, model_path: Path | None, label: str) -> Path:
    if model_path is not None:
        return Path(model_path)
    repo_copy = REPO_ROOT / pin["repo_path"]
    if repo_copy.is_file():
        return repo_copy
    lab_root = os.environ.get(LAB_ROOT_ENV)
    if not lab_root:
        raise FileNotFoundError(
            f"{label} model not found at {pin['repo_path']} and {LAB_ROOT_ENV} is not set"
        )
    lab_copy = Path(lab_root).expanduser() / pin["lab_path"]
    if not lab_copy.is_file():
        raise FileNotFoundError(
            f"{label} model not found at {pin['repo_path']} or at {pin['lab_path']} "
            f"under {LAB_ROOT_ENV}"
        )
    return lab_copy


def _load_verified_booster(
    pin: dict, model_path: Path | None, label: str
) -> xgb.Booster:
    """Read the pinned booster, refusing bytes or feature names that differ from the pin.

    The SHA-256 is checked before the bytes are parsed.
    """
    path = _resolve_model_path(pin, model_path, label)
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != pin["sha256"]:
        raise ModelChecksumError(
            f"{label} model {path.name} has sha256 {digest}, pin expects {pin['sha256']}"
        )
    booster = xgb.Booster(params={"nthread": 1})
    booster.load_model(bytearray(raw))
    if tuple(booster.feature_names or ()) != tuple(pin["features"]):
        raise ValueError(
            f"{label} booster features {booster.feature_names} do not match pin "
            f"{list(pin['features'])}"
        )
    return booster


@dataclass(frozen=True)
class EPModel:
    """Pinned cfbfastR EP booster with its feature and class contract."""

    booster: xgb.Booster
    version: str
    features: tuple[str, ...]
    class_points: np.ndarray

    @classmethod
    def load(cls, pin_path: Path = PIN_PATH, model_path: Path | None = None) -> EPModel:
        """Load the pinned booster, refusing a file whose bytes or shape differ from the pin."""
        pin_doc = json.loads(Path(pin_path).read_text())
        pin = pin_doc["ep_model"]
        if tuple(pin["class_order"]) != _PINNED_CLASS_ORDER:
            raise ValueError(
                f"Pin class_order {pin['class_order']} does not match {list(_PINNED_CLASS_ORDER)}"
            )
        if len(pin["class_points"]) != len(pin["class_order"]):
            raise ValueError("Pin class_points and class_order differ in length")

        booster = _load_verified_booster(pin, model_path, "EP")
        features = tuple(pin["features"])
        n_classes = int(
            json.loads(booster.save_config())["learner"]["learner_model_param"][
                "num_class"
            ]
        )
        if n_classes != len(pin["class_order"]):
            raise ValueError(
                f"Booster has {n_classes} classes, pin has {len(pin['class_order'])}"
            )

        return cls(
            booster=booster,
            version=pin_doc["model_version"],
            features=features,
            class_points=np.asarray(pin["class_points"], dtype=np.float64),
        )

    def feature_matrix(self, states: pd.DataFrame) -> np.ndarray:
        """Build the float64 feature matrix in pinned order from normalized states.

        Missing columns and null or non-finite values raise ``MissingStateError``;
        nothing is filled. ``down`` must be 1-4: cfbfastR's EPA path only scores
        those downs, and R's one-hot would silently give an all-zero down encoding
        for any other value, so this adapter refuses instead.
        """
        missing = [c for c in STATE_COLUMNS if c not in states.columns]
        if missing:
            raise MissingStateError(f"Missing state columns: {missing}")
        values = states.loc[:, list(STATE_COLUMNS)].apply(
            pd.to_numeric, errors="coerce"
        )
        values = values.to_numpy(dtype=np.float64)
        bad = [
            c for c, ok in zip(STATE_COLUMNS, np.isfinite(values).all(axis=0)) if not ok
        ]
        if bad:
            raise MissingStateError(
                f"State columns with null or non-finite values: {bad}"
            )

        seconds, down, distance, yards_to_goal, score_diff = values.T
        if not np.isin(down, _VALID_DOWNS).all():
            invalid = sorted(set(down[~np.isin(down, _VALID_DOWNS)].tolist()))
            raise ValueError(f"down must be one of {_VALID_DOWNS}; got {invalid}")

        one_hot = [(down == d).astype(np.float64) for d in _VALID_DOWNS]
        return np.column_stack([seconds, yards_to_goal, distance, *one_hot, score_diff])

    def predict(self, states: pd.DataFrame) -> pd.DataFrame:
        """Return class probabilities and EP for each state, indexed like ``states``."""
        columns = [*CLASS_COLUMNS, "ep"]
        matrix = self.feature_matrix(states)
        if len(matrix) == 0:
            return pd.DataFrame(columns=columns, index=states.index, dtype=np.float64)
        dmatrix = xgb.DMatrix(matrix, feature_names=list(self.features), nthread=1)
        probs = (
            self.booster.predict(dmatrix).astype(np.float64).reshape(len(matrix), -1)
        )
        result = pd.DataFrame(probs, columns=list(CLASS_COLUMNS), index=states.index)
        result["ep"] = (probs * self.class_points).sum(axis=1)
        return result


@dataclass(frozen=True)
class FGModel:
    """Pinned cfbfastR field-goal make-probability booster (``binary:logistic``).

    Ports ``.fg_make_prob()`` and ``.cfb_era_onehot()`` from cfbfastR
    ``R/pbp_model_artifacts.R``: features are ``yards_to_goal`` and a one-hot
    rule era cut at the pinned seasons (2006/2013/2020).
    """

    booster: xgb.Booster
    era_cuts: tuple[int, int, int]

    @classmethod
    def load(cls, pin_path: Path = PIN_PATH, model_path: Path | None = None) -> FGModel:
        """Load the pinned FG booster, refusing a file whose bytes or features differ from the pin."""
        pin = json.loads(Path(pin_path).read_text())["fg_model"]
        if tuple(pin["features"]) != _FG_FEATURES:
            raise ValueError(
                f"Pin FG features {pin['features']} do not match {list(_FG_FEATURES)}"
            )
        era_cuts = tuple(int(cut) for cut in pin["era_cuts"])
        if len(era_cuts) != 3:
            raise ValueError(f"Pin era_cuts must hold three seasons; got {era_cuts}")
        booster = _load_verified_booster(pin, model_path, "FG")
        return cls(booster=booster, era_cuts=era_cuts)

    def era_one_hot(self, season: int) -> np.ndarray:
        """Return ``era0..era3`` for a season: ``<= lo``, ``(lo, mid]``, ``(mid, hi]``, ``> hi``."""
        lo, mid, hi = self.era_cuts
        return np.array(
            [season <= lo, lo < season <= mid, mid < season <= hi, season > hi],
            dtype=np.float64,
        )

    def make_prob(self, yards_to_goal, season: int) -> np.ndarray:
        """Return the make probability of a kick from each ``yards_to_goal``.

        Null or non-finite yards raise ``MissingStateError``; nothing is filled.
        """
        yards = pd.to_numeric(pd.Series(yards_to_goal), errors="coerce").to_numpy(
            dtype=np.float64
        )
        if not np.isfinite(yards).all():
            raise MissingStateError("yards_to_goal holds null or non-finite values")
        if len(yards) == 0:
            return np.empty(0, dtype=np.float64)
        era = np.tile(self.era_one_hot(season), (len(yards), 1))
        matrix = np.column_stack([yards, era])
        dmatrix = xgb.DMatrix(matrix, feature_names=list(_FG_FEATURES), nthread=1)
        return self.booster.predict(dmatrix).astype(np.float64)

"""Descriptive expected points (EP) from the pinned cfbfastR XGBoost model.

The model is loaded lazily and offline through ``EPModel.load``; see
``conf/research/epa/cfbfastr_ep_model.json`` for the pin.
"""

from cks_picks_cfb.epa.model import (
    CLASS_COLUMNS,
    STATE_COLUMNS,
    EPModel,
    MissingStateError,
    ModelChecksumError,
)

__all__ = [
    "CLASS_COLUMNS",
    "STATE_COLUMNS",
    "EPModel",
    "MissingStateError",
    "ModelChecksumError",
]

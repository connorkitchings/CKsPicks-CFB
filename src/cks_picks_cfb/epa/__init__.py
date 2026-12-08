"""Descriptive expected points (EP) from the pinned cfbfastR XGBoost model.

The models are loaded lazily and offline through ``EPModel.load`` and
``FGModel.load``; see ``conf/research/epa/cfbfastr_ep_model.json`` for the pin.
``sequence_epa`` turns normalized play states into EP before/after and EPA.
"""

from cks_picks_cfb.epa.model import (
    CLASS_COLUMNS,
    STATE_COLUMNS,
    EPModel,
    FGModel,
    MissingStateError,
    ModelChecksumError,
)
from cks_picks_cfb.epa.sequence import sequence_epa

__all__ = [
    "CLASS_COLUMNS",
    "STATE_COLUMNS",
    "EPModel",
    "FGModel",
    "MissingStateError",
    "ModelChecksumError",
    "sequence_epa",
]

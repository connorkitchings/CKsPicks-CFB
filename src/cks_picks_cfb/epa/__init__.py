"""Descriptive expected points (EP) from the pinned cfbfastR XGBoost model.

The models are loaded lazily and offline through ``EPModel.load`` and
``FGModel.load``; see ``conf/research/epa/cfbfastr_ep_model.json`` for the pin.
``sequence_epa`` turns normalized play states into EP before/after and EPA, and
``build_byplay_epa`` packages them as the ``byplay_epa_v1`` companion to ``byplay_v2``.
"""

from cks_picks_cfb.epa.fields import (
    EPA_MISSING_REASONS,
    attach_epa_fields,
    build_byplay_epa,
    validate_byplay_epa,
)
from cks_picks_cfb.epa.model import (
    CLASS_COLUMNS,
    STATE_COLUMNS,
    EPModel,
    FGModel,
    MissingStateError,
    ModelChecksumError,
)
from cks_picks_cfb.epa.sequence import sequence_epa, sequence_epa_trace

__all__ = [
    "CLASS_COLUMNS",
    "EPA_MISSING_REASONS",
    "STATE_COLUMNS",
    "EPModel",
    "FGModel",
    "MissingStateError",
    "ModelChecksumError",
    "attach_epa_fields",
    "build_byplay_epa",
    "sequence_epa",
    "sequence_epa_trace",
    "validate_byplay_epa",
]

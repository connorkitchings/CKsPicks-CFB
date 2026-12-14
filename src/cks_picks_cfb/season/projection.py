"""Assemble the Step 2 serving-projection payload from the two builders.

The payload spec is :mod:`cks_picks_cfb.season.projection_common`. Lineage
identities are computed once here (:func:`verification.lineage_identities`) and
handed to both builders, so every table carries the same rating/measurement sha.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from cks_picks_cfb.season import (
    projection_charts,
    projection_football,
    projection_resume,
    projection_serving,
)
from cks_picks_cfb.season.projection_common import (
    PROJECTION_SETS,
    STAGING_PROJECTION_SET,
)
from cks_picks_cfb.season.verification import lineage_identities, run_id_for


def build_projections(
    frames: Mapping[str, Any],
    inputs: Any,
    revision: Mapping[str, Any],
    manifest_context: Mapping[str, Any],
    projection_set: str = STAGING_PROJECTION_SET,
) -> dict[str, list[dict]]:
    """Return the full payload: ``prediction_runs`` then the tables of ``projection_set``
    (default the staging set; any registered set is built when named explicitly).

    ``manifest_context`` holds the run ``identity`` and the prepared
    ``output_refs`` (the written frames, at least the rating, measurement and
    ``predictions`` outputs). ``inputs`` is the ``inputs.SeasonInputs`` whose
    ``schedule`` is the FULL season (``frames["schedule"]`` stops at the active
    week). The builders receive ``identity`` plus ``run_id`` / ``release_id`` (the
    run id they derive weekly run, snapshot and ``season-run:`` ids from) and
    ``predictions_sha256`` (the written predictions artifact).
    """
    identity = manifest_context["identity"]
    refs = manifest_context["output_refs"]
    lineage = lineage_identities(identity, refs)
    run_id = run_id_for(identity)
    arguments = {
        "frames": frames,
        "inputs": inputs,
        "revision": revision,
        "identity": {
            **identity,
            "run_id": run_id,
            "release_id": run_id,
            "predictions_sha256": refs["predictions"]["sha256"],
        },
        "ratings_id": lineage["rating"],
        "measurement_id": lineage["measurement"],
    }
    set_arguments = {**arguments, "projection_set": projection_set}
    parts = (
        (
            projection_serving.SERVING_KEYS,
            projection_serving.build_serving_core,
            arguments,
        ),
        (
            projection_football.FOOTBALL_KEYS,
            projection_football.build_football,
            set_arguments,
        ),
        (
            projection_charts.chart_keys(projection_set),
            projection_charts.build_charts,
            set_arguments,
        ),
    )
    tables: dict[str, list[dict]] = {}
    for keys, build, kwargs in parts:
        built = build(**kwargs)
        if set(built) != set(keys):
            raise ValueError(f"{build.__name__} returned tables {sorted(built)}")
        tables.update(built)
    order = PROJECTION_SETS[projection_set]
    if "team_resume" in order:
        resume = projection_resume.build_resume(
            frames=frames, inputs=inputs, ratings_id=lineage["rating"]
        )
        if set(resume) != {"team_resume"}:
            raise ValueError(f"build_resume returned tables {sorted(resume)}")
        tables.update(resume)
    unregistered = sorted(set(tables) - set(order) - {"prediction_runs"})
    if unregistered:
        raise ValueError(f"built tables missing from {projection_set}: {unregistered}")
    return {name: tables[name] for name in ("prediction_runs", *order)}

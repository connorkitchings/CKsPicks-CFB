"""Outcome-blind loading of archive release bundles (``archive-read`` scope).

Unlike ``coverage_sources.load_bundles`` this never touches the ``finals`` or ``grades``
artifacts, not even to derive a presence mask, and it does not run the whole-bundle
verifier (which decompresses every artifact). Each artifact it does read (``schedule``
and ``predictions``) is stream-verified against its manifest digests by
``_artifact_bytes``, and its columns are limited by ``IDENTITY_ALLOWLIST``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pandas as pd

from cks_picks_cfb.season.archive.coverage_sources import (
    CoverageSourceError,
    _artifact_bytes,
    read_identity_frame,
)
from cks_picks_cfb.season.archive.errors import SeasonArchiveError
from cks_picks_cfb.season.archive.verifier import inspect_archive_bundle
from cks_picks_cfb.season.history.read_policy import HistoryReadPolicy

SCHEDULE_REQUIRED = (
    "season",
    "week",
    "game_id",
    "home_team",
    "away_team",
    "kickoff_utc",
)
SCHEDULE_OPTIONAL = (
    "population",
    "neutral_site",
    "home_id",
    "away_id",
    "home_classification",
    "away_classification",
    "season_type",
    "provider_week",
)
PREDICTIONS_REQUIRED = ("season", "game_id", "target", "mean", "variance")
PREDICTIONS_OPTIONAL = ("week",)


@dataclass(frozen=True)
class BundleRef:
    """Manifest facts of one bundle (also the ``manifest`` view schedule helpers expect)."""

    bundle_id: str
    run_id: str
    season: int
    model_manifest_sha256: str
    predictions_sha256: str
    identity: Mapping[str, Any]


@dataclass(frozen=True)
class IdentityBundle:
    manifest: BundleRef
    schedule: pd.DataFrame
    predictions: pd.DataFrame


@dataclass(frozen=True)
class IdentityBundleSet:
    bundles: tuple[IdentityBundle, ...]
    failed: int


def _load_one(reader: Any, bundle_id: str, policy: HistoryReadPolicy) -> IdentityBundle:
    manifest = inspect_archive_bundle(reader, bundle_id).manifest

    def frame(
        artifact: str, required: Sequence[str], optional: Sequence[str]
    ) -> pd.DataFrame:
        policy.assert_key_allowed(f"bundles/{bundle_id}/{artifact}")
        payload = _artifact_bytes(reader, manifest, artifact)
        return read_identity_frame(
            payload,
            expected_sha256=manifest.artifacts[artifact].raw_sha256,
            dataset=artifact,
            columns=required,
            optional=optional,
        )

    return IdentityBundle(
        BundleRef(
            bundle_id=manifest.bundle_id,
            run_id=manifest.run_id,
            season=manifest.season,
            model_manifest_sha256=manifest.model_manifest_sha256,
            predictions_sha256=manifest.artifacts["predictions"].raw_sha256,
            identity=dict(manifest.identity),
        ),
        schedule=frame("schedule", SCHEDULE_REQUIRED, SCHEDULE_OPTIONAL),
        predictions=frame("predictions", PREDICTIONS_REQUIRED, PREDICTIONS_OPTIONAL),
    )


def load_identity_bundles(
    reader: Any, bundle_ids: Sequence[str], policy: HistoryReadPolicy
) -> IdentityBundleSet:
    """Read each bundle once; a bundle that cannot be verified is counted, never guessed."""
    loaded, failed = [], 0
    for bundle_id in bundle_ids:
        try:
            loaded.append(_load_one(reader, bundle_id, policy))
        except (SeasonArchiveError, CoverageSourceError):
            failed += 1
    loaded.sort(
        key=lambda b: (str(b.manifest.identity.get("as_of", "")), b.manifest.bundle_id)
    )
    return IdentityBundleSet(tuple(loaded), failed)

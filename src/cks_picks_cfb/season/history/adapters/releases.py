"""2026 release forecasts from archive bundles and the serving-row CSV export.

Credential scope: ``archive-read`` (bundles from R2; the CSV export directory is local or
restored from R2 by the caller). Outcome-blind: only the bundle ``schedule`` and
``predictions`` artifacts are read (never ``finals`` or ``grades``), and only
``season_release_predictions.csv`` of the export is opened, projected through
:class:`HistoryReadPolicy` so no outcome column is ever kept.

Canonical identity (A3): a run's forecast is ONE ``forecast_recorded`` however many
bundles or exports carry it; each locator adds one ``source_attestation``. The two
evidence axes are recorded separately and never merged:

* ``reproducibility``: ``VERIFIED_EQUIVALENT_COPY`` per archive bundle locator
  (``archive:<bundle_id>/predictions``, digest = verified raw digest), plus
  ``ORIGINAL_PUBLISHED`` for pins the caller supplies (``original_reproducibility``,
  from the Step 1.4 inventory freeze evidence). No pin means no attestation (not verified).
* ``publication``: one attestation per ``(export, environment, release)`` locator,
  ``ORIGINAL_PUBLISHED`` for ``production`` and ``RECONSTRUCTED`` otherwise (the
  inventory's ``_published_status`` rule).

Bundle targets map ``margin`` to ``spread`` and ``total`` to ``total``; values are the
parquet ``mean``/``variance`` as shortest round-trip text. CSV-only forecasts (no bundle
for that key) carry ``mean``/``std_dev`` from the serving row. Wall-clock times (bundle
``as_of``, export date) are returned in receipts only.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from cks_picks_cfb.season.archive.coverage_sources import (
    CoverageSourceError,
    read_local_file,
)
from cks_picks_cfb.season.archive.serving_exports import MANIFEST_SCHEMA
from cks_picks_cfb.season.history.adapters import AdapterResult
from cks_picks_cfb.season.history.adapters.bundles import IdentityBundleSet
from cks_picks_cfb.season.history.adapters.reads import project_csv
from cks_picks_cfb.season.history.errors import HistoryValidationError
from cks_picks_cfb.season.history.events import (
    HistoryEvent,
    build_forecast_recorded,
    build_source_attestation,
    forecast_key_of,
)
from cks_picks_cfb.season.history.read_policy import HistoryReadPolicy

PREDICTIONS_CSV_TABLE: Final = "season_release_predictions"
ENVIRONMENTS: Final = ("preview", "production")
_BUNDLE_TARGETS = {"margin": "spread", "total": "total"}
_CSV_COLUMNS = (
    "release_id",
    "run_id",
    "game_id",
    "predicted_spread",
    "predicted_total",
    "predicted_spread_std_dev",
    "predicted_total_std_dev",
    "market_snapshot_id",
)


@dataclass(frozen=True)
class ReleaseInfo:
    season: str
    model_manifest_sha256: str


def release_info_from_catalog_rows(
    rows: Iterable[Mapping[str, str | None]],
) -> dict[str, ReleaseInfo]:
    """``release_id -> ReleaseInfo`` from ``season_releases`` snapshot rows."""
    return {
        r["release_id"]: ReleaseInfo(r["season"], r["model_manifest_sha256"])  # type: ignore[arg-type]
        for r in rows
        if r.get("release_id") and r.get("season") and r.get("model_manifest_sha256")
    }


def model_id_for(model_manifest_sha256: str) -> str:
    """The inventory's model identity for a model manifest digest."""
    return f"manifest-{model_manifest_sha256[:12]}"


def source_text(value: Any) -> str | None:
    """Source-precision text: shortest round-trip for floats, ``None`` for missing."""
    if value is None:
        return None
    if isinstance(value, float):
        return None if math.isnan(value) else repr(value)
    if hasattr(value, "item"):  # numpy scalar
        return source_text(value.item())
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _bundle_forecasts(
    bundles: IdentityBundleSet,
) -> tuple[
    dict[str, HistoryEvent], list[HistoryEvent], dict[str, set[str]], Counter[str]
]:
    forecasts: dict[str, HistoryEvent] = {}
    attestations: list[HistoryEvent] = []
    key_ids: dict[str, set[str]] = defaultdict(set)
    seen_in: dict[str, set[str]] = defaultdict(set)
    stats: Counter[str] = Counter()
    for b in bundles.bundles:
        m = b.manifest
        model = model_id_for(m.model_manifest_sha256)
        has_week = "week" in b.predictions
        for row in b.predictions.to_dict("records"):
            target = _BUNDLE_TARGETS.get(str(row["target"]))
            if target is None:
                stats["unknown_bundle_target_skipped"] += 1
                continue
            values = {
                "mean": source_text(row["mean"]),
                "variance": source_text(row["variance"]),
                "week": source_text(row["week"]) if has_week else None,
            }
            event = build_forecast_recorded(
                season=str(int(row["season"])),
                game_id=str(int(row["game_id"])),
                target=target,
                model_id=model,
                model_version=None,
                run_ref=m.run_id,
                values=values,
            )
            fid = event.payload["forecast_id"]
            forecasts[event.event_id] = event
            key_ids[event.payload["forecast_key"]].add(fid)
            seen_in[fid].add(m.bundle_id)
            attestations.append(
                build_source_attestation(
                    forecast_id=fid,
                    axis="reproducibility",
                    status="VERIFIED_EQUIVALENT_COPY",
                    locator=f"archive:{m.bundle_id}/predictions",
                    digest=m.predictions_sha256,
                    details={"bundle_id": m.bundle_id},
                )
            )
    stats["bundle_forecasts"] = len(forecasts)
    stats["forecasts_in_several_bundles"] = sum(
        1 for v in seen_in.values() if len(v) > 1
    )
    return forecasts, attestations, key_ids, stats


def _load_export_manifest(export_dir: Path) -> dict[str, Any]:
    try:
        doc = json.loads(read_local_file(export_dir / "manifest.json"))
        if doc["schema"] != MANIFEST_SCHEMA:
            raise ValueError
        return {
            "export_id": doc["export_id"],
            "export_date": doc.get("export_date"),
            "pins": {f["relative_path"]: f["sha256"] for f in doc["files"]},
        }
    except (CoverageSourceError, ValueError, KeyError, TypeError) as err:
        raise HistoryValidationError("serving export manifest is unreadable") from err


def _csv_forecasts(
    export_dir: Path,
    policy: HistoryReadPolicy,
    release_info: Mapping[str, ReleaseInfo],
    key_ids: dict[str, set[str]],
    forecasts: dict[str, HistoryEvent],
    attestations: list[HistoryEvent],
    stats: Counter[str],
) -> dict[str, Any]:
    export = _load_export_manifest(export_dir)
    unreadable: list[str] = []
    for env in ENVIRONMENTS:
        rel = f"{env}/{PREDICTIONS_CSV_TABLE}.csv"
        policy.assert_key_allowed(rel)
        try:
            data = read_local_file(export_dir / rel)
        except CoverageSourceError:
            unreadable.append(env)
            continue
        digest = hashlib.sha256(data).hexdigest()
        if export["pins"].get(rel) != digest:
            raise HistoryValidationError(f"serving export digest mismatch for {env}")
        status = "ORIGINAL_PUBLISHED" if env == "production" else "RECONSTRUCTED"
        for row in project_csv(policy, PREDICTIONS_CSV_TABLE, data, _CSV_COLUMNS):
            stats["csv_rows"] += 1
            info = release_info.get(row["release_id"])
            if info is None:
                stats["csv_rows_without_release_info"] += 1
                continue
            for target, mean_col in (
                ("spread", "predicted_spread"),
                ("total", "predicted_total"),
            ):
                if not row[mean_col]:
                    stats["csv_targets_without_point_forecast"] += 1
                    continue
                fields = {
                    "season": info.season,
                    "game_id": row["game_id"],
                    "target": target,
                    "model_id": model_id_for(info.model_manifest_sha256),
                    "model_version": None,
                    "run_ref": row["run_id"],
                }
                key = forecast_key_of(fields)
                if key not in key_ids:
                    event = build_forecast_recorded(
                        **fields,
                        values={
                            "mean": row[mean_col],
                            "std_dev": row[f"{mean_col}_std_dev"] or None,
                            "market_snapshot_id": row["market_snapshot_id"] or None,
                        },
                    )
                    forecasts[event.event_id] = event
                    key_ids[key].add(event.payload["forecast_id"])
                    stats["csv_only_forecasts"] += 1
                for fid in sorted(key_ids[key]):
                    attestations.append(
                        build_source_attestation(
                            forecast_id=fid,
                            axis="publication",
                            status=status,
                            locator=(
                                f"serving-export:{export['export_id']}/{env}/"
                                f"{PREDICTIONS_CSV_TABLE}#{row['release_id']}"
                            ),
                            digest=digest,
                            details={"environment": env},
                        )
                    )
    return {
        "export_id": export["export_id"],
        "export_date": export["export_date"],
        "unreadable_environments": unreadable,
    }


def release_events(
    bundles: IdentityBundleSet,
    policy: HistoryReadPolicy,
    *,
    serving_export_dir: Path | None = None,
    release_info: Mapping[str, ReleaseInfo] | None = None,
    original_reproducibility: Mapping[tuple[str, str], tuple[str, str | None]]
    | None = None,
) -> AdapterResult:
    """Forecasts and axis attestations of verified bundles plus the serving export.

    ``original_reproducibility`` maps ``(run_ref, game_id)`` to ``(locator, digest)`` of
    freeze evidence; each match adds an ``ORIGINAL_PUBLISHED`` reproducibility attestation.
    """
    forecasts, attestations, key_ids, stats = _bundle_forecasts(bundles)
    export_receipt: dict[str, Any] | None = None
    if serving_export_dir is not None:
        export_receipt = _csv_forecasts(
            serving_export_dir,
            policy,
            release_info or {},
            key_ids,
            forecasts,
            attestations,
            stats,
        )
    pins = original_reproducibility or {}
    for e in list(forecasts.values()):
        pin = pins.get((e.payload["run_ref"], e.payload["game_id"]))
        if pin is not None:
            attestations.append(
                build_source_attestation(
                    forecast_id=e.payload["forecast_id"],
                    axis="reproducibility",
                    status="ORIGINAL_PUBLISHED",
                    locator=pin[0],
                    digest=pin[1],
                )
            )
    events = [*forecasts.values(), *attestations]
    axis_counts = Counter(
        f"{a.payload['axis']}/{a.payload['status']}"
        for a in {a.event_id: a for a in attestations}.values()
    )
    receipts = {
        "adapter": "releases",
        "scope": "archive-read",
        "bundles_loaded": len(bundles.bundles),
        "bundles_failed": bundles.failed,
        "bundle_as_of": {
            b.manifest.bundle_id: str(b.manifest.identity.get("as_of"))
            for b in bundles.bundles
        },
        "forecast_events": len(forecasts),
        "attestations_by_axis_status": dict(sorted(axis_counts.items())),
        "stats": dict(sorted(stats.items())),
        "serving_export": export_receipt,
    }
    return AdapterResult(tuple({e.event_id: e for e in events}.values()), receipts)

"""Legacy 2025/2026 Neon forecasts from the verified Track P export.

Credential scope: ``archive-read`` when restoring from R2 (:func:`restore_export`); the
local-copy path needs no credentials. Source: export ``legacy-neon-forecasts-<id>`` with
four blobs (``prediction_runs``, ``games``, ``predictions`` COPY text and a metadata
blob). The export directory comes from the caller or ``CKS_LEGACY_FORECAST_DIR``.

Mapping: one ``forecast_recorded`` per prediction row and target (``spread``, ``total``)
that has a point forecast, with ``run_ref`` = ``run_id``; nothing is deduplicated. A
missing standard deviation stays ``None`` (the point forecast is not missing). Every
forecast gets one ``publication`` attestation with status ``RECONSTRUCTED`` and
``displayable`` false; the source ``evidence_class`` is recorded as a detail and never
becomes a reproducibility attestation (that evidence comes from the freeze adapter).
``games`` supplies the game season; its flat forecast columns
duplicate ``predictions`` values and are never turned into events.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from cks_picks_cfb.season.archive.coverage_sources import (
    CoverageSourceError,
    read_local_file,
)
from cks_picks_cfb.season.archive.legacy_forecasts import (
    ALLOWED_COLUMNS,
    MANIFEST_NAME,
    SOURCE_PREFIX,
    TABLES,
    LegacyForecastError,
    blob_rel,
    copy_rows,
    preflight_legacy_forecasts,
    restore_legacy_forecasts_from_r2,
)
from cks_picks_cfb.season.history.adapters import AdapterResult
from cks_picks_cfb.season.history.errors import HistoryValidationError
from cks_picks_cfb.season.history.events import (
    HistoryEvent,
    build_forecast_recorded,
    build_source_attestation,
)
from cks_picks_cfb.season.history.read_policy import HistoryReadPolicy

LEGACY_EXPORT_ID: Final = "legacy-neon-forecasts-d7f291aa5816be0a"
LOCAL_COPY_ENV: Final = "CKS_LEGACY_FORECAST_DIR"
EVIDENCE_STATUS: Final = "RECONSTRUCTED"

_RUN_COLUMNS = (
    "run_id season week state model_id system_name evidence_class frozen_at".split()
)
_GAME_COLUMNS = ["game_id", "season"]
_PRED_COLUMNS = (
    "run_id game_id home_team_spread_line total_line predicted_spread predicted_total "
    "predicted_spread_std_dev predicted_total_std_dev spread_lean total_lean edge_spread "
    "edge_total high_confidence high_confidence_eligible home_completed_games "
    "away_completed_games regime spread_model_version total_model_version "
    "market_snapshot_id".split()
)
_SHARED_VALUES = (
    "high_confidence high_confidence_eligible home_completed_games "
    "away_completed_games regime market_snapshot_id".split()
)
_TARGETS = {
    "spread": {
        "mean": "predicted_spread",
        "std_dev": "predicted_spread_std_dev",
        "line": "home_team_spread_line",
        "lean": "spread_lean",
        "edge": "edge_spread",
        "version": "spread_model_version",
    },
    "total": {
        "mean": "predicted_total",
        "std_dev": "predicted_total_std_dev",
        "line": "total_line",
        "lean": "total_lean",
        "edge": "edge_total",
        "version": "total_model_version",
    },
}


def default_export_dir(environ: Mapping[str, str] | None = None) -> Path | None:
    """The preserved local copy named by ``CKS_LEGACY_FORECAST_DIR`` (never hardcoded)."""
    value = (os.environ if environ is None else environ).get(LOCAL_COPY_ENV)
    return Path(value) if value else None


def restore_export(export_id: str, reader: Any, out_dir: Path) -> Path:
    """Rebuild the export from R2 into an empty ``out_dir`` (``archive-read``) and verify."""
    restore_legacy_forecasts_from_r2(export_id, reader, out_dir)
    return out_dir


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _table_rows(
    export_dir: Path,
    table: str,
    digest: str,
    wanted: list[str],
    policy: HistoryReadPolicy,
) -> list[dict[str, str | None]]:
    policy.assert_table_columns(table, wanted)
    policy.assert_key_allowed(f"{SOURCE_PREFIX}/{blob_rel(digest)}")
    blob = read_local_file(export_dir / blob_rel(digest))
    if _sha(blob) != digest:
        raise HistoryValidationError(f"legacy blob for {table} differs from manifest")
    columns = ALLOWED_COLUMNS[table]
    index = {c: columns.index(c) for c in wanted}
    return [
        {
            c: None if row[i] is None else row[i].decode("utf-8")  # type: ignore[union-attr]
            for c, i in index.items()
        }
        for row in copy_rows(blob, len(columns))
    ]


def legacy_snapshot_links(
    export_dir: Path, policy: HistoryReadPolicy
) -> tuple[list[dict[str, str | None]], str]:
    """``(run_id, game_id, market_snapshot_id)`` rows and the digest of ``predictions``.

    Read from the verified export so lineage can name the legacy snapshot of a forecast
    without reading the live ``predictions`` table.
    """
    try:
        preflight_legacy_forecasts(export_dir)
        manifest = json.loads(read_local_file(export_dir / MANIFEST_NAME))
        digest = manifest["tables"]["predictions"]["sha256"]
    except (LegacyForecastError, CoverageSourceError, ValueError, KeyError) as err:
        raise HistoryValidationError("legacy export failed verification") from err
    rows = _table_rows(
        export_dir,
        "predictions",
        digest,
        ["run_id", "game_id", "market_snapshot_id"],
        policy,
    )
    return rows, digest


def legacy_events(export_dir: Path, policy: HistoryReadPolicy) -> AdapterResult:
    """Forecast and attestation events of a verified legacy export directory."""
    try:
        plan = preflight_legacy_forecasts(export_dir)
        manifest = json.loads(read_local_file(export_dir / MANIFEST_NAME))
    except (LegacyForecastError, CoverageSourceError, ValueError) as err:
        raise HistoryValidationError("legacy export failed verification") from err
    entries = {t: manifest["tables"][t] for t in TABLES}
    digest = {t: e["sha256"] for t, e in entries.items()}
    runs = {
        r["run_id"]: r
        for r in _table_rows(
            export_dir,
            "prediction_runs",
            digest["prediction_runs"],
            _RUN_COLUMNS,
            policy,
        )
    }
    games = {
        g["game_id"]: g
        for g in _table_rows(
            export_dir, "games", digest["games"], _GAME_COLUMNS, policy
        )
    }
    rows = _table_rows(
        export_dir, "predictions", digest["predictions"], _PRED_COLUMNS, policy
    )

    events: list[HistoryEvent] = []
    counts: Counter[str] = Counter()
    by_group: Counter[str] = Counter()
    for row in rows:
        run, game = runs.get(row["run_id"] or ""), games.get(row["game_id"] or "")
        if run is None or game is None or not run["model_id"]:
            raise HistoryValidationError("legacy prediction row lacks its run or game")
        if game["season"] != run["season"]:
            counts["season_mismatch_run_vs_game"] += 1
        for target, cols in _TARGETS.items():
            if row[cols["mean"]] is None:
                counts[f"skipped_{target}_without_point_forecast"] += 1
                continue
            if row[cols["std_dev"]] is None:
                counts[f"{target}_without_std_dev"] += 1
            values = {
                "mean": row[cols["mean"]],
                "std_dev": row[cols["std_dev"]],
                "line": row[cols["line"]],
                "lean": row[cols["lean"]],
                "edge": row[cols["edge"]],
                "frozen_at": run["frozen_at"],
                **{c: row[c] for c in _SHARED_VALUES},
            }
            forecast = build_forecast_recorded(
                season=game["season"] or "",
                game_id=row["game_id"] or "",
                target=target,
                model_id=run["model_id"],
                model_version=row[cols["version"]],
                run_ref=row["run_id"] or "",
                values=values,
            )
            events.append(forecast)
            events.append(
                build_source_attestation(
                    forecast_id=forecast.payload["forecast_id"],
                    axis="publication",
                    status=EVIDENCE_STATUS,
                    locator=(
                        f"legacy-forecasts:{plan.export_id}/predictions"
                        f"#{row['run_id']}/{row['game_id']}/{target}"
                    ),
                    digest=digest["predictions"],
                    details={
                        "displayable": "false",
                        "publication_evidence": "none",
                        "source_evidence_class": run["evidence_class"],
                        "run_state": run["state"],
                    },
                )
            )
            counts[f"forecasts_{target}"] += 1
            by_group[f"{run['model_id']}/{game['season']}/{target}"] += 1
    unique_games = {r["game_id"] for r in rows}
    observed = {
        "prediction_runs": len(runs),
        "predictions": len(rows),
        "games": len(games),
        "unique_prediction_games": len(unique_games),
    }
    recorded = {t: entries[t]["row_count"] for t in TABLES}
    receipts = {
        "adapter": "legacy",
        "scope": "archive-read",
        "export_id": plan.export_id,
        "recorded_row_counts": recorded,
        "observed_counts": observed,
        "counts_reconcile": all(
            observed[k] == recorded[t]
            for k, t in (
                ("prediction_runs", "prediction_runs"),
                ("predictions", "predictions"),
                ("games", "games"),
            )
        ),
        "forecast_event_counts": dict(sorted(counts.items())),
        "forecasts_by_model_season_target": dict(sorted(by_group.items())),
        "forecast_events": sum(counts[f"forecasts_{t}"] for t in _TARGETS),
    }
    return AdapterResult(tuple(events), receipts)

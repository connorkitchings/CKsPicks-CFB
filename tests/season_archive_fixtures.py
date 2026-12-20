"""Synthetic prepared-release directory builders across core_v1..resume_v2 for N1a tests.

Builds complete, checksum-chained prepared run directories on disk inside temporary test
paths without accessing Neon, Cloudflare R2, research lab files, or 2026 datasets.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from cks_picks_cfb.forecast.live import DEVELOPMENT_SEASONS
from cks_picks_cfb.season import verification as v
from cks_picks_cfb.season.archive.contracts import PREPARED_FRAME_NAMES
from cks_picks_cfb.season.manifest import (
    GRADING_POLICY,
    WORKFLOW_VERSION,
    canonical,
    sha,
)
from cks_picks_cfb.season.projection_common import (
    PROJECTION_SETS,
    STAGING_PROJECTION_SET,
    epa_source,
)
from tests.season_candidates import as_resume_v2
from tests.test_season_verification import passing_prepare, synthetic_payload

SYNTHETIC_BYPLAY_URI = "lake/silver/byplay/season=2026/fixture.parquet"
SYNTHETIC_BYPLAY_SHA256 = "9" * 64
SCORE_EXCEPTIONS_REL_URI = "conf/season/2026/score-reconciliation-exceptions.json"


@dataclass(frozen=True, slots=True)
class PreparedRunFixture:
    """Materialized synthetic prepared run directory and its ground-truth metadata."""

    run_dir: Path
    pinned_root: Path | None
    pinned_exceptions_path: Path | None
    season: int
    run_id: str
    projection_set: str
    identity: dict[str, Any]
    identities: dict[str, str]
    original_bytes: dict[str, bytes]


def build_synthetic_model_manifest() -> dict[str, Any]:
    """Valid season_model_v1 document passing manifest.validate_model()."""
    return {
        "schema_version": "season_model_v1",
        "model_id": "v5-intended-update-2026-v1",
        "design": "ppp__rho_0_60__exposure",
        "development_seasons": list(DEVELOPMENT_SEASONS),
        "inputs": {
            "bridge": {
                "uri": "lake/models/v5/b2_bridge.json",
                "sha256": v.PINNED_BRIDGE_SHA256,
            },
            "priors": {
                "uri": "lake/models/v5/priors.parquet",
                "sha256": sha(b"synthetic-priors"),
            },
            "terminal": {
                "uri": "lake/models/v5/terminal.parquet",
                "sha256": sha(b"synthetic-terminal"),
            },
            "historical_population": {
                "uri": "lake/models/v5/historical_population.parquet",
                "sha256": sha(b"synthetic-historical-population"),
            },
            "historical_events": {
                "uri": "lake/models/v5/historical_events.parquet",
                "sha256": sha(b"synthetic-historical-events"),
            },
        },
    }


def build_synthetic_revision_manifest(
    *,
    revision_id: str = "rev-2026-synthetic-01",
    score_exceptions_sha256: str | None = None,
    score_exceptions_uri: str = SCORE_EXCEPTIONS_REL_URI,
) -> dict[str, Any]:
    """Valid season_revision_v1 document passing manifest.validate_revision()."""
    doc: dict[str, Any] = {
        "schema_version": "season_revision_v1",
        "season": 2026,
        "revision_id": revision_id,
        "captured_at": "2026-09-13T11:30:00Z",
        "inputs": {
            "schedule": {
                "uri": "lake/silver/schedule/season=2026/fixture.parquet",
                "sha256": sha(b"synthetic-schedule"),
            },
            "finals": {
                "uri": "lake/silver/finals/season=2026/fixture.parquet",
                "sha256": sha(b"synthetic-finals"),
            },
            "byplay": {
                "uri": SYNTHETIC_BYPLAY_URI,
                "sha256": SYNTHETIC_BYPLAY_SHA256,
            },
            "drives": {
                "uri": "lake/silver/drives/season=2026/fixture.parquet",
                "sha256": sha(b"synthetic-drives"),
            },
            "reconciliation": {
                "uri": "lake/silver/reconciliation/season=2026/fixture.json",
                "sha256": sha(b"synthetic-reconciliation"),
            },
        },
        "pre_week_cutoffs": {
            "0": "2026-09-05T10:00:00Z",
            "1": "2026-09-12T10:00:00Z",
            "2": "2026-09-19T10:00:00Z",
        },
    }
    if score_exceptions_sha256 is not None:
        doc["score_reconciliation_exceptions"] = {
            "uri": score_exceptions_uri,
            "sha256": score_exceptions_sha256,
        }
    return doc


def build_synthetic_parquet_frames(
    *,
    scale_rows: int = 1,
    seed_offset: int = 0,
) -> dict[str, pd.DataFrame]:
    """Deterministic DataFrames for all 12 prepared Parquet outputs.

    When ``scale_rows > 1``, generates varied numerical and string columns so large-fixture
    Parquet artifacts carry realistic compression ratios well under the zip-bomb threshold.
    """
    rng = np.random.default_rng(20261219 + seed_offset)
    n = max(1, int(scale_rows))

    def _varied_frame(base_cols: dict[str, list[Any]], tag: str) -> pd.DataFrame:
        base_df = pd.DataFrame(base_cols)
        if n == 1:
            return base_df
        tiled = pd.concat([base_df] * n, ignore_index=True)
        total = len(tiled)
        tiled["synthetic_seq"] = np.arange(total, dtype=np.int64)
        tiled["synthetic_metric"] = rng.normal(loc=0.0, scale=1.5, size=total)
        tiled["synthetic_digest"] = [
            sha(f"{tag}:{seed_offset}:{i}".encode())[:24] for i in range(total)
        ]
        return tiled

    frames: dict[str, pd.DataFrame] = {
        "schedule": _varied_frame(
            {
                "season": [2026, 2026, 2026, 2026],
                "week": [0, 1, 1, 2],
                "game_id": [1, 2, 3, 4],
                "home_team": ["A", "C", "A", "B"],
                "away_team": ["B", "D", "C", "D"],
                "kickoff_utc": [
                    "2026-09-05T16:00:00Z",
                    "2026-09-12T16:00:00Z",
                    "2026-09-12T19:00:00Z",
                    "2026-09-19T16:00:00Z",
                ],
            },
            "schedule",
        ),
        "finals": _varied_frame(
            {
                "season": [2026, 2026, 2026],
                "game_id": [1, 2, 3],
                "home_points": [24, 27, 10],
                "away_points": [17, 24, 31],
            },
            "finals",
        ),
        "predictions": _varied_frame(
            {
                "season": [2026, 2026],
                "week": [0, 0],
                "game_id": [1, 1],
                "target": ["margin", "total"],
                "mean": [7.0, 48.0],
                "variance": [316.84, 302.76],
            },
            "predictions",
        ),
        "grades": _varied_frame(
            {
                "season": [2026, 2026],
                "week": [0, 0],
                "game_id": [1, 1],
                "target": ["spread", "total"],
                "point": [-3.0, 45.5],
                "side": ["home", "over"],
                "result": ["win", "loss"],
                "benchmark_type": ["retained_prekickoff", "cfbd_retrospective"],
            },
            "grades",
        ),
        "ratings": _varied_frame(
            {
                "season": [2026, 2026, 2026, 2026],
                "target_week": [0, 0, 0, 0],
                "team": ["A", "B", "C", "D"],
                "offense_rating": [0.0, 0.5, 1.0, 1.5],
                "defense_rating": [0.0, -0.5, -1.0, -1.5],
            },
            "ratings",
        ),
        "rating_roles": _varied_frame(
            {
                "season": [2026, 2026],
                "target_week": [1, 1],
                "team": ["A", "B"],
                "unit_role": ["offense", "defense"],
                "rating_mean": [0.1, -0.1],
            },
            "rating_roles",
        ),
        "current_ratings": _varied_frame(
            {
                "season": [2026, 2026, 2026, 2026],
                "post_week": [1, 1, 1, 1],
                "team": ["A", "B", "C", "D"],
                "offense_rating": [0.1, 0.4, 1.1, 1.4],
                "defense_rating": [-0.1, -0.4, -1.1, -1.4],
            },
            "current_ratings",
        ),
        "current_rating_roles": _varied_frame(
            {
                "season": [2026, 2026],
                "post_week": [1, 1],
                "team": ["A", "B"],
                "unit_role": ["offense", "defense"],
                "rating_mean": [0.15, -0.15],
            },
            "current_rating_roles",
        ),
        "features": _varied_frame(
            {
                "season": [2026, 2026, 2026, 2026],
                "week": [0, 1, 1, 2],
                "game_id": [1, 2, 3, 4],
                "home_offense": [0.0, 1.0, 0.0, 0.5],
                "away_defense": [-0.5, -1.5, -1.0, -1.5],
            },
            "features",
        ),
        "offsets": _varied_frame(
            {
                "season": [2026, 2026, 2026, 2026],
                "week": [0, 1, 1, 2],
                "game_id": [1, 2, 3, 4],
                "home_usable_games": [0, 0, 1, 1],
                "away_usable_games": [0, 0, 0, 1],
            },
            "offsets",
        ),
        "measurements": _varied_frame(
            {
                "season": [2026, 2026],
                "game_id": [1, 1],
                "team": ["A", "B"],
                "unit_role": ["offense", "offense"],
                "measurement_id": ["ppp", "ppp"],
                "raw_value": [1.2, 1.0],
            },
            "measurements",
        ),
        "scoring_events": _varied_frame(
            {
                "season": [2026, 2026],
                "game_id": [1, 1],
                "team": ["A", "B"],
                "score_increment": [24.0, 17.0],
            },
            "scoring_events",
        ),
    }
    assert set(frames) == set(PREPARED_FRAME_NAMES)
    return frames


def build_payload_for_projection_set(
    *,
    run_id: str,
    rating_sha: str,
    measurement_sha: str,
    projection_set: str = STAGING_PROJECTION_SET,
    pre_0029_team_game_stats: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    """Build a synthetic serving-projections payload valid for any projection_set."""
    base = synthetic_payload(run_id, rating_sha, measurement_sha)
    if epa_source(projection_set) == "cfbfastr":
        full = as_resume_v2(base)
    else:
        full = copy.deepcopy(base)

    tables = PROJECTION_SETS[projection_set]
    sliced: dict[str, list[dict[str, Any]]] = {
        name: copy.deepcopy(full[name]) for name in ("prediction_runs", *tables)
    }
    if pre_0029_team_game_stats and "team_game_stats" in sliced:
        sliced["team_game_stats"] = [
            {
                k: val
                for k, val in row.items()
                if k not in {"off_success_ot_n", "off_success_ot_sum"}
            }
            for row in sliced["team_game_stats"]
        ]
    return sliced


def write_synthetic_prepared_run(
    base_dir: Path,
    *,
    label: str = "r1",
    projection_set: str = STAGING_PROJECTION_SET,
    pre_0029_team_game_stats: bool = False,
    include_score_exceptions: bool = False,
    pinned_root: Path | None = None,
    score_exceptions_entries: list[dict[str, Any]] | None = None,
    uri_prefix: str | None = None,
    previous_revision_sha256: str | None = None,
    mutate_payload: Callable[[dict[str, list[dict[str, Any]]]], None] | None = None,
    mutate_run_manifest: Callable[[dict[str, Any]], None] | None = None,
    mutate_verification: Callable[[dict[str, Any]], None] | None = None,
    scale_rows: int = 1,
    seed_offset: int = 0,
) -> PreparedRunFixture:
    """Materialize a complete synthetic prepared directory passing season_verification_v2."""
    base_dir = Path(base_dir)
    base_dir.mkdir(parents=True, exist_ok=True)

    pinned_exc_path: Path | None = None
    pinned_exc_raw: bytes | None = None
    pinned_exc_sha: str | None = None
    effective_pinned_root: Path | None = None

    if include_score_exceptions:
        effective_pinned_root = (
            Path(pinned_root) if pinned_root is not None else (base_dir / "pinned_repo")
        )
        entries = score_exceptions_entries or [
            {
                "game_id": 1,
                "team": "Alabama",
                "reason": "Synthetic provider play-feed discrepancy",
            }
        ]
        pinned_exc_raw = canonical(entries)
        pinned_exc_sha = sha(pinned_exc_raw)
        pinned_exc_path = effective_pinned_root / SCORE_EXCEPTIONS_REL_URI
        pinned_exc_path.parent.mkdir(parents=True, exist_ok=True)
        pinned_exc_path.write_bytes(pinned_exc_raw)

    model_doc = build_synthetic_model_manifest()
    model_raw = canonical(model_doc)

    revision_doc = build_synthetic_revision_manifest(
        score_exceptions_sha256=pinned_exc_sha,
    )
    revision_raw = canonical(revision_doc)

    identity: dict[str, Any] = {
        "model_manifest_sha256": sha(model_raw),
        "revision_manifest_sha256": sha(revision_raw),
        "workflow_version": WORKFLOW_VERSION,
        "grading_policy_sha256": sha(canonical(GRADING_POLICY)),
        "code_sha": "a" * 40,
        "config_sha": sha(label.encode("utf-8")),
        "season": 2026,
        "through_week": 1,
        "active_week": 2,
        "as_of": "2026-09-13T12:00:00Z",
        "next_week_mode": "live",
    }
    run_id = v.run_id_for(identity)
    run_dir = base_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    effective_uri_prefix = (
        uri_prefix.rstrip("/") if uri_prefix is not None else str(run_dir)
    )

    frames = build_synthetic_parquet_frames(
        scale_rows=scale_rows,
        seed_offset=seed_offset,
    )
    refs: dict[str, dict[str, Any]] = {}
    original_bytes: dict[str, bytes] = {}

    for name in PREPARED_FRAME_NAMES:
        filename = f"{name}.parquet"
        file_path = run_dir / filename
        frames[name].to_parquet(file_path, index=False)
        raw = file_path.read_bytes()
        original_bytes[filename] = raw
        refs[name] = {
            "uri": f"{effective_uri_prefix}/{filename}",
            "logical_uri": f"season-run:{run_id}/{filename}",
            "sha256": sha(raw),
            "rows": len(frames[name]),
        }

    for key, filename, raw_bytes in (
        ("model_manifest", "model-manifest.json", model_raw),
        ("revision_manifest", "revision-manifest.json", revision_raw),
    ):
        (run_dir / filename).write_bytes(raw_bytes)
        original_bytes[filename] = raw_bytes
        refs[key] = {
            "uri": f"{effective_uri_prefix}/{filename}",
            "logical_uri": f"season-run:{run_id}/{filename}",
            "sha256": sha(raw_bytes),
            "rows": 1,
        }

    correction_doc = {
        "schema_version": "season_correction_report_v1",
        "captured_at": revision_doc["captured_at"],
        "previous_revision_sha256": previous_revision_sha256,
        "revision_manifest_sha256": identity["revision_manifest_sha256"],
        "source_revision_changed": bool(
            previous_revision_sha256
            and previous_revision_sha256 != identity["revision_manifest_sha256"]
        ),
        "declared_provider_corrections": [],
        "output_changes": {},
    }
    correction_raw = canonical(correction_doc)
    (run_dir / "correction-report.json").write_bytes(correction_raw)
    original_bytes["correction-report.json"] = correction_raw
    refs["correction_report"] = {
        "uri": f"{effective_uri_prefix}/correction-report.json",
        "logical_uri": f"season-run:{run_id}/correction-report.json",
        "sha256": sha(correction_raw),
        "rows": 1,
    }

    identities = v.lineage_identities(identity, refs)
    payload = build_payload_for_projection_set(
        run_id=run_id,
        rating_sha=identities["rating"],
        measurement_sha=identities["measurement"],
        projection_set=projection_set,
        pre_0029_team_game_stats=pre_0029_team_game_stats,
    )
    if mutate_payload is not None:
        mutate_payload(payload)

    projections_raw = canonical(payload)
    (run_dir / "serving-projections.json").write_bytes(projections_raw)
    original_bytes["serving-projections.json"] = projections_raw
    refs["serving_projections"] = {
        "uri": f"{effective_uri_prefix}/serving-projections.json",
        "logical_uri": f"season-run:{run_id}/serving-projections.json",
        "sha256": sha(projections_raw),
        "rows": sum(len(rows) for rows in payload.values()),
    }

    _, required_prepare = v.REQUIRED_CHECK_SETS[projection_set]
    base_prepare = (
        passing_prepare(payload)
        if "team_game_yardage" in payload
        else {
            name: {"passed": True, "observed": {"violations": 0}, "source": "prepare"}
            for name in required_prepare
        }
    )
    prepare_for_set = {
        name: entry for name, entry in base_prepare.items() if name in required_prepare
    }
    report_doc = v.assemble_report(
        payload,
        {"identity": identity, "output_refs": refs},
        prepare_for_set,
    )
    if mutate_verification is not None:
        mutate_verification(report_doc)
    verification_raw = canonical(report_doc)
    (run_dir / "verification.json").write_bytes(verification_raw)
    original_bytes["verification.json"] = verification_raw

    run_manifest_doc: dict[str, Any] = {
        "schema_version": "season_run_v1",
        "release_id": run_id,
        **identity,
        "identity": identity,
        "identities": identities,
        "state": "prepared",
        "model_manifest_ref": copy.deepcopy(refs["model_manifest"]),
        "revision_manifest_ref": copy.deepcopy(refs["revision_manifest"]),
        "captured_at": revision_doc["captured_at"],
        "evidence_class": "reconstructed",
        "grading_policy": GRADING_POLICY,
        "verification_uri": f"{effective_uri_prefix}/verification.json",
        "verification_logical_uri": f"season-run:{run_id}/verification.json",
        "verification_sha256": sha(verification_raw),
        "run_manifest_logical_uri": f"season-run:{run_id}/run-manifest.json",
        "output_refs": refs,
    }
    if mutate_run_manifest is not None:
        mutate_run_manifest(run_manifest_doc)
    run_manifest_raw = canonical(run_manifest_doc)
    (run_dir / "run-manifest.json").write_bytes(run_manifest_raw)
    original_bytes["run-manifest.json"] = run_manifest_raw

    if pinned_exc_raw is not None:
        original_bytes[f"pinned/{SCORE_EXCEPTIONS_REL_URI}"] = pinned_exc_raw

    return PreparedRunFixture(
        run_dir=run_dir,
        pinned_root=effective_pinned_root,
        pinned_exceptions_path=pinned_exc_path,
        season=2026,
        run_id=run_id,
        projection_set=projection_set,
        identity=identity,
        identities=identities,
        original_bytes=original_bytes,
    )

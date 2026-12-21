"""Idempotent canonical R2 backfill engine with independent verification and PG equivalence (N1d Phase 3).

Safety invariants
-----------------
1. Inventory-pinned execution only: requires an owner-reviewed Phase 1
   ``season_2026_inventory_v1`` JSON report pinned by exact SHA-256.
2. Structurally refuses any non-eligible release class (``NEON_ONLY_MISSING_PREPARED``,
   ``PRUNED_WITH_CSV_ROW_EXPORT``, ``PRUNED_METADATA_ONLY_IRRECOVERABLE``,
   ``PARTIAL_OR_INVALID_LOCAL_PREPARED``, ``COMPLETE_PREPARED_UNRELEASED_LOCAL``).
   Never fabricates missing artifacts or weakens ``N1a``/``N1b``/``N1c`` checks.
3. Reuses unmodified ``create_prepared_archive(..., allow_uri_variant=False)``,
   ``bind_release_to_bundle()``, independent ``R2ArchiveStoreReader`` verification,
   ``restore_archive_bundle_to_disposable_pg()``, and ``audit_archive_orphans()``.
4. ``dry_run=True`` opens ZERO writers and performs ZERO R2 writes.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cks_picks_cfb.season.archive.builder import (
    bind_release_to_bundle,
    create_prepared_archive,
    inspect_local_prepared_candidate,
)
from cks_picks_cfb.season.archive.contracts import (
    INVENTORY_CONTRACT_VERSION,
    ArchiveResourceLimits,
)
from cks_picks_cfb.season.archive.errors import (
    ArchiveIntegrityError,
    ArchiveRestoreClusterError,
    ArchiveRestoreEquivalenceError,
    ArchiveValidationError,
)
from cks_picks_cfb.season.archive.fs_safety import validate_relative_posix_path
from cks_picks_cfb.season.archive.identity import compute_release_id, sha256_hex
from cks_picks_cfb.season.archive.inventory import (
    ELIGIBLE_BACKFILL_CLASSES,
    HISTORICAL_INVENTORY_SCHEMA_VERSION,
    ReleaseInventoryClass,
    resolve_pinned_root_for_candidate,
)
from cks_picks_cfb.season.archive.pg_disposable import DisposablePgCluster
from cks_picks_cfb.season.archive.r2_store import (
    CANONICAL_ARCHIVE_PREFIX,
    R2ArchiveConfig,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
    R2TransportMetrics,
    S3ArchiveClient,
    audit_archive_orphans,
    create_hermetic_r2_client,
    validate_reader_writer_pair,
)
from cks_picks_cfb.season.archive.rehearsal import build_local_candidate_anchor
from cks_picks_cfb.season.archive.restore import (
    N1C_CAPABILITIES,
    restore_archive_bundle_to_disposable_pg,
)
from cks_picks_cfb.season.archive.verifier import (
    resolve_release_binding,
    verify_archive_bundle,
)

CANONICAL_BACKFILL_RECEIPT_SCHEMA_VERSION = "season_canonical_backfill_receipt_v1"

_ELIGIBLE_CLASS_VALUES: frozenset[str] = frozenset(
    cls.value for cls in ELIGIBLE_BACKFILL_CLASSES
)


def load_and_verify_pinned_inventory(
    report_path: Path,
    *,
    expected_sha256: str,
) -> dict[str, Any]:
    """Load a Phase 1 inventory report and assert exact SHA-256 and schema version."""
    raw = Path(report_path).read_bytes()
    actual_sha = sha256_hex(raw)
    if actual_sha != expected_sha256:
        raise ArchiveIntegrityError(
            f"inventory report SHA-256 mismatch: actual={actual_sha}, expected={expected_sha256}"
        )
    doc = json.loads(raw.decode("utf-8"))
    if (
        not isinstance(doc, dict)
        or doc.get("schema_version") != HISTORICAL_INVENTORY_SCHEMA_VERSION
    ):
        raise ArchiveValidationError(
            f"unsupported inventory schema_version: {doc.get('schema_version')!r}"
        )
    return doc


def resolve_locator_to_path(
    locator: str,
    *,
    root_map: Mapping[str, Path],
) -> Path:
    """Resolve a sanitized ``label:rel/path`` inventory locator safely under ``root_map``."""
    if ":" in locator:
        label, rel = locator.split(":", 1)
    else:
        label, rel = locator, ""
    base = root_map.get(label)
    if base is None:
        raise ArchiveValidationError(
            f"unknown prepared-root label {label!r} in locator {locator!r}"
        )
    if not rel:
        return base.resolve()
    segments = validate_relative_posix_path(rel)
    resolved = (base / Path(*segments)).resolve()
    base_resolved = base.resolve()
    if resolved != base_resolved and base_resolved not in resolved.parents:
        raise ArchiveValidationError(
            f"locator {locator!r} escapes configured prepared root {label!r}"
        )
    return resolved


def select_eligible_backfill_entries(
    inventory_doc: Mapping[str, Any],
    *,
    run_ids: Sequence[str] | None = None,
) -> tuple[dict[str, Any], ...]:
    """Select eligible backfill runs and structurally refuse any non-eligible run_id."""
    runs = inventory_doc.get("runs")
    if not isinstance(runs, list):
        raise ArchiveValidationError("inventory report missing 'runs' list")
    by_run_id = {
        str(entry["run_id"]): entry
        for entry in runs
        if isinstance(entry, Mapping) and "run_id" in entry
    }

    if run_ids is not None:
        selected: list[dict[str, Any]] = []
        for rid in run_ids:
            entry = by_run_id.get(rid)
            if entry is None:
                raise ArchiveValidationError(
                    f"requested --run-id {rid!r} not found in pinned inventory report"
                )
            cls_val = str(entry.get("classification", ""))
            if cls_val not in _ELIGIBLE_CLASS_VALUES or not entry.get(
                "eligible_for_canonical_backfill"
            ):
                raise ArchiveValidationError(
                    f"refusing non-eligible run {rid!r} (classification={cls_val!r}); "
                    f"only {sorted(_ELIGIBLE_CLASS_VALUES)} may enter canonical backfill"
                )
            selected.append(dict(entry))
        return tuple(selected)

    return tuple(
        dict(entry)
        for entry in runs
        if isinstance(entry, Mapping)
        and str(entry.get("classification", "")) in _ELIGIBLE_CLASS_VALUES
        and entry.get("eligible_for_canonical_backfill") is True
    )


@dataclass(frozen=True, slots=True)
class CanonicalBackfillReceipt:
    """Sanitized, secret-free, local-path-free receipt for N1d Phase 3 canonical backfill."""

    schema_version: str
    dry_run: bool
    overall_passed: bool
    bucket: str
    prefix: str
    inventory_sha256: str
    started_at_utc: str
    completed_at_utc: str
    processed_runs: tuple[dict[str, Any], ...]
    reader_metrics: dict[str, Any]
    writer_metrics: dict[str, Any] | None
    orphan_report: dict[str, Any] | None
    cluster_cleaned_up: bool
    durations_ms: dict[str, float]
    peak_temp_staging_bytes: dict[str, int]
    capabilities_proven: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "dry_run": self.dry_run,
            "overall_passed": self.overall_passed,
            "bucket": self.bucket,
            "prefix": self.prefix,
            "inventory_sha256": self.inventory_sha256,
            "started_at_utc": self.started_at_utc,
            "completed_at_utc": self.completed_at_utc,
            "processed_runs_count": len(self.processed_runs),
            "processed_runs": list(self.processed_runs),
            "reader_metrics": dict(self.reader_metrics),
            "writer_metrics": (
                dict(self.writer_metrics) if self.writer_metrics is not None else None
            ),
            "orphan_report": (
                dict(self.orphan_report) if self.orphan_report is not None else None
            ),
            "cluster_cleaned_up": self.cluster_cleaned_up,
            "durations_ms": dict(self.durations_ms),
            "peak_temp_staging_bytes": dict(self.peak_temp_staging_bytes),
            "capabilities_proven": list(self.capabilities_proven),
        }


def run_canonical_backfill(
    *,
    inventory_doc: Mapping[str, Any],
    inventory_sha256: str,
    root_map: Mapping[str, Path],
    repo_root: Path,
    reader_config: R2ArchiveConfig,
    writer_config: R2ArchiveConfig | None = None,
    run_ids: Sequence[str] | None = None,
    dry_run: bool = False,
    verify_disposable_pg: bool = True,
    live_neon_readback_by_release: Mapping[str, str] | None = None,
    reader_client_factory: Callable[[R2ArchiveConfig], S3ArchiveClient] | None = None,
    writer_client_factory: Callable[[R2ArchiveConfig], S3ArchiveClient] | None = None,
    pg_bin_dir: Path | None = None,
    migrations_dir: Path | None = None,
    limits: ArchiveResourceLimits | None = None,
) -> CanonicalBackfillReceipt:
    """Execute dry-run validation or idempotent canonical R2 backfill + PG equivalence proof."""
    if (
        reader_config.mode != "canonical"
        or reader_config.prefix != CANONICAL_ARCHIVE_PREFIX
    ):
        raise ArchiveValidationError(
            "canonical backfill requires reader_config in mode='canonical' "
            f"with prefix={CANONICAL_ARCHIVE_PREFIX!r}"
        )
    if not dry_run:
        if writer_config is None:
            raise ArchiveValidationError(
                "canonical backfill requires writer_config unless dry_run=True"
            )
        if (
            writer_config.mode != "canonical"
            or writer_config.prefix != CANONICAL_ARCHIVE_PREFIX
        ):
            raise ArchiveValidationError(
                "canonical backfill requires writer_config in mode='canonical' "
                f"with prefix={CANONICAL_ARCHIVE_PREFIX!r}"
            )
        validate_reader_writer_pair(reader_config, writer_config)

    selected = select_eligible_backfill_entries(inventory_doc, run_ids=run_ids)
    eff_limits = limits or ArchiveResourceLimits()
    r_factory = reader_client_factory or create_hermetic_r2_client
    w_factory = writer_client_factory or create_hermetic_r2_client

    started_at = datetime.now(timezone.utc).isoformat()
    t_total_start = time.perf_counter()

    reader_metrics = R2TransportMetrics()
    writer_metrics = R2TransportMetrics() if not dry_run else None
    peak_reader_temp = 0
    peak_writer_temp = 0

    def _fresh_reader() -> R2ArchiveStoreReader:
        return R2ArchiveStoreReader(
            reader_config,
            client=r_factory(reader_config),
            limits=eff_limits,
            metrics=reader_metrics,
        )

    def _fresh_writer() -> R2ArchiveStoreWriter:
        assert writer_config is not None and writer_metrics is not None
        return R2ArchiveStoreWriter(
            writer_config,
            client=w_factory(writer_config),
            limits=eff_limits,
            metrics=writer_metrics,
        )

    processed_runs: list[dict[str, Any]] = []
    orphan_report_dict: dict[str, Any] | None = None
    cluster: DisposablePgCluster | None = None
    cluster_cleaned_up = True

    try:
        if not dry_run and verify_disposable_pg and selected:
            cluster = DisposablePgCluster(
                pg_bin_dir=pg_bin_dir,
                migrations_dir=migrations_dir,
            )
            cluster.start()
            cluster_cleaned_up = False

        for entry in selected:
            run_id = str(entry["run_id"])
            locator = entry.get("local_prepared_locator")
            if not isinstance(locator, str) or not locator:
                raise ArchiveValidationError(
                    f"eligible run {run_id!r} missing local_prepared_locator in inventory"
                )
            prep_dir = resolve_locator_to_path(locator, root_map=root_map)
            release_ids_by_env = dict(entry.get("release_ids_by_environment", {}))
            if not release_ids_by_env:
                raise ArchiveValidationError(
                    f"eligible run {run_id!r} has no verified environment release_ids to bind"
                )
            for env_name, rel_id in release_ids_by_env.items():
                expected_rel = compute_release_id(env_name, run_id)
                if rel_id != expected_rel:
                    raise ArchiveIntegrityError(
                        f"inventory release_id {rel_id!r} != {expected_rel!r}"
                    )

            with resolve_pinned_root_for_candidate(
                prep_dir, repo_root=repo_root, limits=eff_limits
            ) as (pinned_root, exc_source):
                summary, _descriptors = inspect_local_prepared_candidate(
                    prep_dir,
                    pinned_root=pinned_root,
                    inventory_contract_version=INVENTORY_CONTRACT_VERSION,
                    limits=eff_limits,
                )
                for field_name, actual_val in (
                    ("run_id", summary.run_id),
                    ("bundle_id", summary.bundle_id),
                    ("run_manifest_sha256", summary.run_manifest_sha256),
                    ("verification_sha256", summary.verification_sha256),
                    ("projection_payload_sha256", summary.projection_payload_sha256),
                    ("projection_checks_sha256", summary.projection_checks_sha256),
                ):
                    if entry.get(field_name) != actual_val:
                        raise ArchiveIntegrityError(
                            f"local prepared run {run_id!r} drifted from pinned inventory on "
                            f"{field_name}: local={actual_val!r}, inventory={entry.get(field_name)!r}"
                        )

                local_anchor = build_local_candidate_anchor(
                    prep_dir, pinned_root=pinned_root, limits=eff_limits
                )

                if dry_run:
                    with _fresh_reader() as reader:
                        already_archived = reader.has_archive_manifest(
                            summary.bundle_id
                        )
                        existing_bindings = {
                            env_name: reader.has_release_binding(env_name, rel_id)
                            for env_name, rel_id in sorted(release_ids_by_env.items())
                        }
                        peak_reader_temp = max(
                            peak_reader_temp, reader.temp_tracker.peak_bytes
                        )
                    processed_runs.append(
                        {
                            "run_id": run_id,
                            "classification": entry["classification"],
                            "bundle_id": summary.bundle_id,
                            "projection_set": summary.projection_set,
                            "pinned_exception_source": exc_source,
                            "already_archived": already_archived,
                            "existing_bindings": existing_bindings,
                            "dry_run_validated": True,
                        }
                    )
                    continue

                # 1. Idempotent canonical publish & verified environment bindings
                with _fresh_writer() as writer:
                    pub = create_prepared_archive(
                        prep_dir,
                        writer,
                        pinned_root=pinned_root,
                        allow_uri_variant=False,
                    )
                    for env_name in sorted(release_ids_by_env):
                        bind_release_to_bundle(
                            writer,
                            environment=env_name,
                            bundle_id=pub.bundle_id,
                            anchor=local_anchor,
                        )
                    peak_writer_temp = max(
                        peak_writer_temp, writer.temp_tracker.peak_bytes
                    )

                pinned_anchor = build_local_candidate_anchor(
                    prep_dir,
                    pinned_root=pinned_root,
                    limits=eff_limits,
                    archive_manifest_sha256=pub.archive_manifest_sha256,
                )

                # 2. Independent fresh reader verification & disposable PG equivalence
                env_results: dict[str, dict[str, Any]] = {}
                with _fresh_reader() as indep_reader:
                    ver = verify_archive_bundle(
                        indep_reader,
                        pub.bundle_id,
                        anchor=pinned_anchor,
                        require_registered=True,
                    )
                    for env_name, rel_id in sorted(release_ids_by_env.items()):
                        binding = resolve_release_binding(
                            indep_reader, env_name, rel_id, anchor=pinned_anchor
                        )
                        if binding.bundle_id != pub.bundle_id:
                            raise ArchiveIntegrityError(
                                f"binding {env_name}/{rel_id} points to {binding.bundle_id}, "
                                f"expected {pub.bundle_id}"
                            )
                        env_rec: dict[str, Any] = {
                            "release_id": rel_id,
                            "binding_verified": True,
                            "disposable_pg_verified": False,
                            "readback_sha256": ver.projection_checks_sha256,
                            "neon_live_readback_matched": None,
                        }
                        if verify_disposable_pg:
                            assert cluster is not None
                            rep = restore_archive_bundle_to_disposable_pg(
                                indep_reader,
                                environment=env_name,
                                release_id=rel_id,
                                anchor=pinned_anchor,
                                activate=True,
                                cluster=cluster,
                            )
                            if (
                                rep.equivalence.readback_sha256
                                != entry["projection_checks_sha256"]
                            ):
                                raise ArchiveRestoreEquivalenceError(
                                    f"disposable PG readback_sha256 mismatch for {rel_id}: "
                                    f"pg={rep.equivalence.readback_sha256}, "
                                    f"inventory={entry['projection_checks_sha256']}"
                                )
                            if (
                                live_neon_readback_by_release is not None
                                and rel_id in live_neon_readback_by_release
                            ):
                                live_sha = live_neon_readback_by_release[rel_id]
                                if rep.equivalence.readback_sha256 != live_sha:
                                    raise ArchiveRestoreEquivalenceError(
                                        f"disposable PG readback_sha256 {rep.equivalence.readback_sha256} "
                                        f"!= live Neon readback_sha256 {live_sha} for {rel_id}"
                                    )
                                env_rec["neon_live_readback_matched"] = True
                            env_rec["disposable_pg_verified"] = True
                            env_rec["resolved_chart_set"] = (
                                rep.equivalence.resolved_chart_set
                            )
                            env_rec["preview_proof_verified"] = (
                                rep.preview_proof_verified
                            )
                        env_results[env_name] = env_rec
                    peak_reader_temp = max(
                        peak_reader_temp, indep_reader.temp_tracker.peak_bytes
                    )

                processed_runs.append(
                    {
                        "run_id": run_id,
                        "classification": entry["classification"],
                        "bundle_id": pub.bundle_id,
                        "archive_manifest_sha256": pub.archive_manifest_sha256,
                        "reused_existing_manifest": pub.reused_existing_manifest,
                        "projection_set": summary.projection_set,
                        "pinned_exception_source": exc_source,
                        "trust_status": ver.trust_status.value,
                        "manifest_representation_authenticated": ver.manifest_representation_authenticated,
                        "environments": env_results,
                    }
                )

        if not dry_run:
            with _fresh_reader() as audit_reader:
                orphan_report_dict = audit_archive_orphans(audit_reader).to_dict()
                peak_reader_temp = max(
                    peak_reader_temp, audit_reader.temp_tracker.peak_bytes
                )
    finally:
        if cluster is not None:
            cluster_cleaned_up = cluster.stop()

    if not cluster_cleaned_up:
        raise ArchiveRestoreClusterError(
            "disposable PostgreSQL cluster did not tear down cleanly after canonical backfill"
        )

    orphan_clean = True
    if not dry_run:
        orphan_clean = (
            orphan_report_dict is not None
            and orphan_report_dict.get("orphaned_blobs_count") == 0
            and not orphan_report_dict.get("uncommitted_manifest_bundle_ids")
            and not orphan_report_dict.get("uncommitted_run_ids")
            and not orphan_report_dict.get("unparseable_manifest_keys")
        )
        if not orphan_clean:
            raise ArchiveIntegrityError(
                f"canonical backfill orphan audit failed: {orphan_report_dict!r}"
            )

    total_ms = (time.perf_counter() - t_total_start) * 1000.0
    completed_at = datetime.now(timezone.utc).isoformat()
    capabilities_proven = (
        tuple(c.value for c in N1C_CAPABILITIES)
        if (not dry_run and verify_disposable_pg and processed_runs)
        else ()
    )

    return CanonicalBackfillReceipt(
        schema_version=CANONICAL_BACKFILL_RECEIPT_SCHEMA_VERSION,
        dry_run=dry_run,
        overall_passed=bool(orphan_clean and cluster_cleaned_up),
        bucket=reader_config.bucket,
        prefix=reader_config.prefix,
        inventory_sha256=inventory_sha256,
        started_at_utc=started_at,
        completed_at_utc=completed_at,
        processed_runs=tuple(processed_runs),
        reader_metrics=reader_metrics.snapshot(),
        writer_metrics=(
            writer_metrics.snapshot() if writer_metrics is not None else None
        ),
        orphan_report=orphan_report_dict,
        cluster_cleaned_up=cluster_cleaned_up,
        durations_ms={"total_ms": round(total_ms, 2)},
        peak_temp_staging_bytes={
            "reader": peak_reader_temp,
            "writer": peak_writer_temp,
        },
        capabilities_proven=capabilities_proven,
    )


__all__ = [
    "CANONICAL_BACKFILL_RECEIPT_SCHEMA_VERSION",
    "CanonicalBackfillReceipt",
    "ReleaseInventoryClass",
    "load_and_verify_pinned_inventory",
    "resolve_locator_to_path",
    "run_canonical_backfill",
    "select_eligible_backfill_entries",
]

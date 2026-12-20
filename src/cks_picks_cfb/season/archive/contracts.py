"""Immutable data contracts, inventory specs, capabilities, and resource budgets (N1a).

Storage controls separation (N1a -> N1b boundary)
-------------------------------------------------
1. Conditional write-once creation: every permanent store object is published exclusively
   via atomic hard-link creation (``os.link``) in N1a, corresponding directly to
   conditional object creation (``If-None-Match: *``) in N1b object storage. Existing
   objects are never overwritten via ``os.replace``.
2. Reader vs. writer interface separation: verification, inspection, lookup, and
   extraction accept read-only ``ArchiveStoreReader`` handles; only archive creation and
   release binding accept ``ArchiveStoreWriter``.
3. Retention policy separation: physical immutability and retention-lock enforcement on
   shared remote object storage are owned by N1b/N2 bucket policy, not assumed from local
   POSIX permissions alone.

Historical schema compatibility disclaimer
------------------------------------------
Passing synthetic compatibility tests for ``core_v1`` through ``resume_v2`` certifies
compatibility with those schema shapes only; certifying actual historical 2026 release
artifacts is deferred to ``N1d``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from cks_picks_cfb.season.archive.errors import (
    ArchiveInventoryError,
    ArchiveResourceLimitError,
    ArchiveSchemaError,
    UntrustedArchiveError,
)

ARCHIVE_SCHEMA_VERSION = "season_release_archive_v1"
INVENTORY_CONTRACT_VERSION = "prepared_season_inventory_v1"
SCIENTIFIC_IDENTITY_SCHEMA_VERSION = "season_scientific_identity_v1"
BUNDLE_REGISTRATION_SCHEMA_VERSION = "season_bundle_registration_v1"
RELEASE_BINDING_SCHEMA_VERSION = "season_release_binding_v1"

SUPPORTED_ENVIRONMENTS: frozenset[str] = frozenset({"preview", "production"})
SUPPORTED_RELEASE_ACTIONS: frozenset[str] = frozenset({"stage", "activate", "rollback"})


class ArchiveCapability(StrEnum):
    """Narrow capabilities certified by an N1a prepared-release archive.

    N1a archives NEVER claim database restoration, activation/rollback/pruning
    eligibility, or independent scientific recomputation from raw lake inputs.
    """

    EXACT_PREPARED_PRESERVATION = "EXACT_PREPARED_PRESERVATION"
    SERVING_PAYLOAD_VERIFIED = "SERVING_PAYLOAD_VERIFIED"


N1A_CAPABILITIES: tuple[ArchiveCapability, ...] = (
    ArchiveCapability.EXACT_PREPARED_PRESERVATION,
    ArchiveCapability.SERVING_PAYLOAD_VERIFIED,
)


class TrustStatus(StrEnum):
    """Two-tier verification outcome distinguishing self-consistency from anchored trust."""

    SELF_CONSISTENT_UNANCHORED = "SELF_CONSISTENT_UNANCHORED"
    AUTHENTICATED = "AUTHENTICATED"


class DifferenceClass(StrEnum):
    """Classification of a candidate against an existing run scientific-identity claim."""

    IDENTICAL = "IDENTICAL"
    CLASS_A_URI_ONLY = "CLASS_A_URI_ONLY"
    CLASS_B_PROVENANCE = "CLASS_B_PROVENANCE"
    CLASS_C_SCIENTIFIC = "CLASS_C_SCIENTIFIC"


class ArtifactRole(StrEnum):
    """Semantic role of an archived prepared-run artifact."""

    CONTROL_MANIFEST = "control_manifest"
    PREPARED_FRAME = "prepared_frame"
    MODEL_MANIFEST = "model_manifest"
    REVISION_MANIFEST = "revision_manifest"
    CORRECTION_REPORT = "correction_report"
    SERVING_PROJECTIONS = "serving_projections"
    PINNED_EXCEPTION_FILE = "pinned_exception_file"


class ArtifactFormat(StrEnum):
    """Wire format of an uncompressed prepared artifact."""

    JSON = "json"
    PARQUET = "parquet"


@dataclass(frozen=True, slots=True)
class InventoryItemSpec:
    """Specification of a single artifact slot in a prepared season release directory."""

    key: str
    filename: str
    role: ArtifactRole
    format: ArtifactFormat
    in_output_refs: bool
    scientific: bool


@dataclass(frozen=True, slots=True)
class ArchiveInventorySpec:
    """Versioned contract defining required and conditional artifacts of a prepared run."""

    version: str
    control_items: tuple[InventoryItemSpec, ...]
    output_ref_items: tuple[InventoryItemSpec, ...]
    supports_pinned_score_exceptions: bool = True

    @property
    def required_output_ref_keys(self) -> frozenset[str]:
        return frozenset(item.key for item in self.output_ref_items)

    @property
    def expected_output_filenames(self) -> dict[str, str]:
        return {item.key: item.filename for item in self.output_ref_items}

    @property
    def expected_prepared_dir_filenames(self) -> frozenset[str]:
        return frozenset(
            item.filename for item in (*self.control_items, *self.output_ref_items)
        )

    @property
    def scientific_keys(self) -> frozenset[str]:
        keys = {
            item.key
            for item in (*self.control_items, *self.output_ref_items)
            if item.scientific
        }
        if self.supports_pinned_score_exceptions:
            keys.add("score_reconciliation_exceptions")
        return frozenset(keys)


PREPARED_FRAME_NAMES: tuple[str, ...] = (
    "schedule",
    "finals",
    "predictions",
    "grades",
    "ratings",
    "rating_roles",
    "current_ratings",
    "current_rating_roles",
    "features",
    "offsets",
    "measurements",
    "scoring_events",
)

INVENTORY_SPEC_V1 = ArchiveInventorySpec(
    version=INVENTORY_CONTRACT_VERSION,
    control_items=(
        InventoryItemSpec(
            key="run_manifest",
            filename="run-manifest.json",
            role=ArtifactRole.CONTROL_MANIFEST,
            format=ArtifactFormat.JSON,
            in_output_refs=False,
            scientific=False,
        ),
        InventoryItemSpec(
            key="verification_report",
            filename="verification.json",
            role=ArtifactRole.CONTROL_MANIFEST,
            format=ArtifactFormat.JSON,
            in_output_refs=False,
            scientific=False,
        ),
    ),
    output_ref_items=(
        *(
            InventoryItemSpec(
                key=name,
                filename=f"{name}.parquet",
                role=ArtifactRole.PREPARED_FRAME,
                format=ArtifactFormat.PARQUET,
                in_output_refs=True,
                scientific=True,
            )
            for name in PREPARED_FRAME_NAMES
        ),
        InventoryItemSpec(
            key="model_manifest",
            filename="model-manifest.json",
            role=ArtifactRole.MODEL_MANIFEST,
            format=ArtifactFormat.JSON,
            in_output_refs=True,
            scientific=True,
        ),
        InventoryItemSpec(
            key="revision_manifest",
            filename="revision-manifest.json",
            role=ArtifactRole.REVISION_MANIFEST,
            format=ArtifactFormat.JSON,
            in_output_refs=True,
            scientific=True,
        ),
        InventoryItemSpec(
            key="correction_report",
            filename="correction-report.json",
            role=ArtifactRole.CORRECTION_REPORT,
            format=ArtifactFormat.JSON,
            in_output_refs=True,
            scientific=False,
        ),
        InventoryItemSpec(
            key="serving_projections",
            filename="serving-projections.json",
            role=ArtifactRole.SERVING_PROJECTIONS,
            format=ArtifactFormat.JSON,
            in_output_refs=True,
            scientific=True,
        ),
    ),
    supports_pinned_score_exceptions=True,
)

INVENTORY_SPECS: dict[str, ArchiveInventorySpec] = {
    INVENTORY_SPEC_V1.version: INVENTORY_SPEC_V1,
}


def get_inventory_spec(
    version: str = INVENTORY_CONTRACT_VERSION,
) -> ArchiveInventorySpec:
    """Resolve a known archive inventory specification or fail closed."""
    spec = INVENTORY_SPECS.get(version)
    if spec is None:
        raise ArchiveInventoryError(
            f"unsupported inventory_contract_version: {version!r}"
        )
    return spec


@dataclass(frozen=True, slots=True)
class ArchiveResourceLimits:
    """Bounded resource budgets enforced mid-stream during build, verify, and extract."""

    chunk_size_bytes: int = 1_048_576  # 1 MiB
    max_manifest_bytes: int = 4 * 1024 * 1024  # 4 MiB
    max_control_json_bytes: int = 16 * 1024 * 1024  # 16 MiB
    max_projection_json_bytes: int = 256 * 1024 * 1024  # 256 MiB
    max_parquet_footer_bytes: int = 16 * 1024 * 1024  # 16 MiB
    max_parquet_row_groups: int = 4096
    max_compressed_artifact_bytes: int = 256 * 1024 * 1024  # 256 MiB
    max_single_artifact_raw_bytes: int = 256 * 1024 * 1024  # 256 MiB
    max_total_bundle_raw_bytes: int = 1024 * 1024 * 1024  # 1 GiB
    max_total_bundle_stored_bytes: int = 512 * 1024 * 1024  # 512 MiB
    max_temp_staging_bytes: int = 1024 * 1024 * 1024  # 1 GiB
    max_compression_ratio: float = 50.0
    compression_ratio_floor_bytes: int = 65_536
    max_artifact_count: int = 64

    def __post_init__(self) -> None:
        int_fields = (
            "chunk_size_bytes",
            "max_manifest_bytes",
            "max_control_json_bytes",
            "max_projection_json_bytes",
            "max_parquet_footer_bytes",
            "max_parquet_row_groups",
            "max_compressed_artifact_bytes",
            "max_single_artifact_raw_bytes",
            "max_total_bundle_raw_bytes",
            "max_total_bundle_stored_bytes",
            "max_temp_staging_bytes",
            "compression_ratio_floor_bytes",
            "max_artifact_count",
        )
        for name in int_fields:
            val = getattr(self, name)
            if not isinstance(val, int) or isinstance(val, bool) or val <= 0:
                raise ArchiveResourceLimitError(
                    f"resource limit {name} must be a positive integer"
                )
        if (
            not isinstance(self.max_compression_ratio, (int, float))
            or isinstance(self.max_compression_ratio, bool)
            or self.max_compression_ratio <= 0
        ):
            raise ArchiveResourceLimitError(
                "max_compression_ratio must be a positive finite number"
            )


@dataclass(frozen=True, slots=True)
class CodecMetadata:
    """Storage encoding parameters and runtime implementation details for one blob."""

    encoding: str
    codec_params: dict[str, Any]
    codec_implementation: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "encoding": self.encoding,
            "codec_params": dict(self.codec_params),
            "codec_implementation": dict(self.codec_implementation),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CodecMetadata:
        if not isinstance(data, Mapping) or set(data) != {
            "encoding",
            "codec_params",
            "codec_implementation",
        }:
            raise ArchiveSchemaError("malformed codec metadata object")
        encoding = data["encoding"]
        params = data["codec_params"]
        impl = data["codec_implementation"]
        if (
            not isinstance(encoding, str)
            or not encoding
            or not isinstance(params, Mapping)
            or not isinstance(impl, Mapping)
            or any(
                not isinstance(k, str) or not isinstance(v, str)
                for k, v in impl.items()
            )
        ):
            raise ArchiveSchemaError("invalid codec metadata field types")
        return cls(
            encoding=encoding,
            codec_params=dict(params),
            codec_implementation=dict(impl),
        )


@dataclass(frozen=True, slots=True)
class ArtifactRecord:
    """Metadata binding one archived artifact's raw identity to its stored blob."""

    key: str
    role: str
    format: str
    logical_uri: str
    relative_restore_path: str
    raw_sha256: str
    raw_size_bytes: int
    rows: int | None
    stored_sha256: str
    stored_size_bytes: int
    codec: CodecMetadata

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "role": self.role,
            "format": self.format,
            "logical_uri": self.logical_uri,
            "relative_restore_path": self.relative_restore_path,
            "raw_sha256": self.raw_sha256,
            "raw_size_bytes": self.raw_size_bytes,
            "rows": self.rows,
            "stored_sha256": self.stored_sha256,
            "stored_size_bytes": self.stored_size_bytes,
            "codec": self.codec.to_dict(),
        }

    @classmethod
    def from_dict(cls, expected_key: str, data: Mapping[str, Any]) -> ArtifactRecord:
        required_keys = {
            "key",
            "role",
            "format",
            "logical_uri",
            "relative_restore_path",
            "raw_sha256",
            "raw_size_bytes",
            "rows",
            "stored_sha256",
            "stored_size_bytes",
            "codec",
        }
        if not isinstance(data, Mapping) or set(data) != required_keys:
            raise ArchiveSchemaError(f"malformed artifact record for {expected_key!r}")
        if data["key"] != expected_key:
            raise ArchiveSchemaError(
                f"artifact record key {data['key']!r} != map key {expected_key!r}"
            )
        for str_field in (
            "key",
            "role",
            "format",
            "logical_uri",
            "relative_restore_path",
            "raw_sha256",
            "stored_sha256",
        ):
            if not isinstance(data[str_field], str) or not data[str_field]:
                raise ArchiveSchemaError(
                    f"artifact {expected_key!r} has invalid {str_field}"
                )
        for int_field in ("raw_size_bytes", "stored_size_bytes"):
            val = data[int_field]
            if not isinstance(val, int) or isinstance(val, bool) or val < 0:
                raise ArchiveSchemaError(
                    f"artifact {expected_key!r} has invalid {int_field}"
                )
        rows = data["rows"]
        if rows is not None and (
            not isinstance(rows, int) or isinstance(rows, bool) or rows < 0
        ):
            raise ArchiveSchemaError(f"artifact {expected_key!r} has invalid rows")
        return cls(
            key=data["key"],
            role=data["role"],
            format=data["format"],
            logical_uri=data["logical_uri"],
            relative_restore_path=data["relative_restore_path"],
            raw_sha256=data["raw_sha256"],
            raw_size_bytes=data["raw_size_bytes"],
            rows=rows,
            stored_sha256=data["stored_sha256"],
            stored_size_bytes=data["stored_size_bytes"],
            codec=CodecMetadata.from_dict(data["codec"]),
        )


@dataclass(frozen=True, slots=True)
class ArchiveManifest:
    """Canonical representation of bundles/<bundle_id>/archive-manifest.json."""

    schema_version: str
    inventory_contract_version: str
    bundle_id: str
    bundle_sha256: str
    season: int
    run_id: str
    projection_set: str
    capabilities: tuple[str, ...]
    identity: dict[str, Any]
    identities: dict[str, str]
    run_manifest_sha256: str
    verification_sha256: str
    model_manifest_sha256: str
    revision_manifest_sha256: str
    correction_report_sha256: str
    projection_payload_sha256: str
    projection_checks_sha256: str
    scientific_content_sha256: str
    control_allowlist_invariant_sha256: str
    total_raw_size_bytes: int
    total_stored_size_bytes: int
    artifacts: dict[str, ArtifactRecord]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "inventory_contract_version": self.inventory_contract_version,
            "bundle_id": self.bundle_id,
            "bundle_sha256": self.bundle_sha256,
            "season": self.season,
            "run_id": self.run_id,
            "projection_set": self.projection_set,
            "capabilities": list(self.capabilities),
            "identity": dict(self.identity),
            "identities": dict(self.identities),
            "run_manifest_sha256": self.run_manifest_sha256,
            "verification_sha256": self.verification_sha256,
            "model_manifest_sha256": self.model_manifest_sha256,
            "revision_manifest_sha256": self.revision_manifest_sha256,
            "correction_report_sha256": self.correction_report_sha256,
            "projection_payload_sha256": self.projection_payload_sha256,
            "projection_checks_sha256": self.projection_checks_sha256,
            "scientific_content_sha256": self.scientific_content_sha256,
            "control_allowlist_invariant_sha256": self.control_allowlist_invariant_sha256,
            "total_raw_size_bytes": self.total_raw_size_bytes,
            "total_stored_size_bytes": self.total_stored_size_bytes,
            "artifacts": {
                key: rec.to_dict() for key, rec in sorted(self.artifacts.items())
            },
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ArchiveManifest:
        required_keys = {
            "schema_version",
            "inventory_contract_version",
            "bundle_id",
            "bundle_sha256",
            "season",
            "run_id",
            "projection_set",
            "capabilities",
            "identity",
            "identities",
            "run_manifest_sha256",
            "verification_sha256",
            "model_manifest_sha256",
            "revision_manifest_sha256",
            "correction_report_sha256",
            "projection_payload_sha256",
            "projection_checks_sha256",
            "scientific_content_sha256",
            "control_allowlist_invariant_sha256",
            "total_raw_size_bytes",
            "total_stored_size_bytes",
            "artifacts",
        }
        if not isinstance(data, Mapping):
            raise ArchiveSchemaError("archive manifest must be a JSON object")
        if data.get("schema_version") != ARCHIVE_SCHEMA_VERSION:
            raise ArchiveSchemaError(
                f"unsupported archive schema_version: {data.get('schema_version')!r}"
            )
        if set(data) != required_keys:
            raise ArchiveSchemaError(
                "archive manifest has missing or unexpected fields"
            )
        get_inventory_spec(str(data["inventory_contract_version"]))
        season = data["season"]
        if not isinstance(season, int) or isinstance(season, bool):
            raise ArchiveSchemaError("archive manifest season must be an integer")
        for count_key in ("total_raw_size_bytes", "total_stored_size_bytes"):
            val = data[count_key]
            if not isinstance(val, int) or isinstance(val, bool) or val < 0:
                raise ArchiveSchemaError(f"invalid {count_key} in archive manifest")
        capabilities_raw = data["capabilities"]
        if not isinstance(capabilities_raw, list) or any(
            not isinstance(c, str) for c in capabilities_raw
        ):
            raise ArchiveSchemaError("capabilities must be a list of strings")
        expected_caps = tuple(c.value for c in N1A_CAPABILITIES)
        if tuple(capabilities_raw) != expected_caps:
            raise ArchiveSchemaError(
                f"archive manifest claims unsupported capabilities: {capabilities_raw!r}"
            )
        if not isinstance(data["identity"], Mapping) or not isinstance(
            data["identities"], Mapping
        ):
            raise ArchiveSchemaError("identity and identities must be JSON objects")
        artifacts_raw = data["artifacts"]
        if not isinstance(artifacts_raw, Mapping) or not artifacts_raw:
            raise ArchiveSchemaError("artifacts must be a non-empty JSON object")
        artifacts = {
            str(k): ArtifactRecord.from_dict(str(k), v)
            for k, v in sorted(artifacts_raw.items())
        }
        return cls(
            schema_version=str(data["schema_version"]),
            inventory_contract_version=str(data["inventory_contract_version"]),
            bundle_id=str(data["bundle_id"]),
            bundle_sha256=str(data["bundle_sha256"]),
            season=season,
            run_id=str(data["run_id"]),
            projection_set=str(data["projection_set"]),
            capabilities=tuple(capabilities_raw),
            identity=dict(data["identity"]),
            identities={str(k): str(v) for k, v in data["identities"].items()},
            run_manifest_sha256=str(data["run_manifest_sha256"]),
            verification_sha256=str(data["verification_sha256"]),
            model_manifest_sha256=str(data["model_manifest_sha256"]),
            revision_manifest_sha256=str(data["revision_manifest_sha256"]),
            correction_report_sha256=str(data["correction_report_sha256"]),
            projection_payload_sha256=str(data["projection_payload_sha256"]),
            projection_checks_sha256=str(data["projection_checks_sha256"]),
            scientific_content_sha256=str(data["scientific_content_sha256"]),
            control_allowlist_invariant_sha256=str(
                data["control_allowlist_invariant_sha256"]
            ),
            total_raw_size_bytes=data["total_raw_size_bytes"],
            total_stored_size_bytes=data["total_stored_size_bytes"],
            artifacts=artifacts,
        )


@dataclass(frozen=True, slots=True)
class ScientificIdentityClaim:
    """Write-once atomic run claim at runs/<season>/<run_id>/scientific-identity.json."""

    schema_version: str
    season: int
    run_id: str
    projection_set: str
    identity: dict[str, Any]
    identities: dict[str, str]
    projection_payload_sha256: str
    projection_checks_sha256: str
    scientific_content_sha256: str
    scientific_artifacts: dict[str, dict[str, Any]]
    correction_report_sha256: str
    control_allowlist_invariant_sha256: str
    control_field_digests: dict[str, str]
    initial_bundle_id: str
    initial_run_manifest_sha256: str
    initial_verification_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "season": self.season,
            "run_id": self.run_id,
            "projection_set": self.projection_set,
            "identity": dict(self.identity),
            "identities": dict(self.identities),
            "projection_payload_sha256": self.projection_payload_sha256,
            "projection_checks_sha256": self.projection_checks_sha256,
            "scientific_content_sha256": self.scientific_content_sha256,
            "scientific_artifacts": {
                k: dict(v) for k, v in sorted(self.scientific_artifacts.items())
            },
            "correction_report_sha256": self.correction_report_sha256,
            "control_allowlist_invariant_sha256": self.control_allowlist_invariant_sha256,
            "control_field_digests": dict(sorted(self.control_field_digests.items())),
            "initial_bundle_id": self.initial_bundle_id,
            "initial_run_manifest_sha256": self.initial_run_manifest_sha256,
            "initial_verification_sha256": self.initial_verification_sha256,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ScientificIdentityClaim:
        required = {
            "schema_version",
            "season",
            "run_id",
            "projection_set",
            "identity",
            "identities",
            "projection_payload_sha256",
            "projection_checks_sha256",
            "scientific_content_sha256",
            "scientific_artifacts",
            "correction_report_sha256",
            "control_allowlist_invariant_sha256",
            "control_field_digests",
            "initial_bundle_id",
            "initial_run_manifest_sha256",
            "initial_verification_sha256",
        }
        if not isinstance(data, Mapping) or set(data) != required:
            raise ArchiveSchemaError("malformed scientific-identity.json record")
        if data["schema_version"] != SCIENTIFIC_IDENTITY_SCHEMA_VERSION:
            raise ArchiveSchemaError(
                f"unsupported scientific-identity schema: {data['schema_version']!r}"
            )
        season = data["season"]
        if not isinstance(season, int) or isinstance(season, bool):
            raise ArchiveSchemaError("scientific-identity season must be an integer")
        if (
            not isinstance(data["identity"], Mapping)
            or not isinstance(data["identities"], Mapping)
            or not isinstance(data["scientific_artifacts"], Mapping)
            or not isinstance(data["control_field_digests"], Mapping)
        ):
            raise ArchiveSchemaError("scientific-identity nested mappings malformed")
        return cls(
            schema_version=str(data["schema_version"]),
            season=season,
            run_id=str(data["run_id"]),
            projection_set=str(data["projection_set"]),
            identity=dict(data["identity"]),
            identities={str(k): str(v) for k, v in data["identities"].items()},
            projection_payload_sha256=str(data["projection_payload_sha256"]),
            projection_checks_sha256=str(data["projection_checks_sha256"]),
            scientific_content_sha256=str(data["scientific_content_sha256"]),
            scientific_artifacts={
                str(k): dict(v) for k, v in data["scientific_artifacts"].items()
            },
            correction_report_sha256=str(data["correction_report_sha256"]),
            control_allowlist_invariant_sha256=str(
                data["control_allowlist_invariant_sha256"]
            ),
            control_field_digests={
                str(k): str(v) for k, v in data["control_field_digests"].items()
            },
            initial_bundle_id=str(data["initial_bundle_id"]),
            initial_run_manifest_sha256=str(data["initial_run_manifest_sha256"]),
            initial_verification_sha256=str(data["initial_verification_sha256"]),
        )


@dataclass(frozen=True, slots=True)
class BundleRegistrationRecord:
    """Commit-point registration at runs/<season>/<run_id>/bundles/<bundle_id>.json."""

    schema_version: str
    season: int
    run_id: str
    bundle_id: str
    archive_manifest_sha256: str
    run_manifest_sha256: str
    verification_sha256: str
    projection_payload_sha256: str
    projection_checks_sha256: str
    scientific_content_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "season": self.season,
            "run_id": self.run_id,
            "bundle_id": self.bundle_id,
            "archive_manifest_sha256": self.archive_manifest_sha256,
            "run_manifest_sha256": self.run_manifest_sha256,
            "verification_sha256": self.verification_sha256,
            "projection_payload_sha256": self.projection_payload_sha256,
            "projection_checks_sha256": self.projection_checks_sha256,
            "scientific_content_sha256": self.scientific_content_sha256,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> BundleRegistrationRecord:
        required = {
            "schema_version",
            "season",
            "run_id",
            "bundle_id",
            "archive_manifest_sha256",
            "run_manifest_sha256",
            "verification_sha256",
            "projection_payload_sha256",
            "projection_checks_sha256",
            "scientific_content_sha256",
        }
        if not isinstance(data, Mapping) or set(data) != required:
            raise ArchiveSchemaError("malformed bundle registration record")
        if data["schema_version"] != BUNDLE_REGISTRATION_SCHEMA_VERSION:
            raise ArchiveSchemaError(
                f"unsupported bundle registration schema: {data['schema_version']!r}"
            )
        season = data["season"]
        if not isinstance(season, int) or isinstance(season, bool):
            raise ArchiveSchemaError("bundle registration season must be an integer")
        return cls(
            schema_version=str(data["schema_version"]),
            season=season,
            run_id=str(data["run_id"]),
            bundle_id=str(data["bundle_id"]),
            archive_manifest_sha256=str(data["archive_manifest_sha256"]),
            run_manifest_sha256=str(data["run_manifest_sha256"]),
            verification_sha256=str(data["verification_sha256"]),
            projection_payload_sha256=str(data["projection_payload_sha256"]),
            projection_checks_sha256=str(data["projection_checks_sha256"]),
            scientific_content_sha256=str(data["scientific_content_sha256"]),
        )


@dataclass(frozen=True, slots=True)
class ReleaseBindingRecord:
    """Write-once environment binding at releases/<environment>/<release_id>/binding.json."""

    schema_version: str
    environment: str
    season: int
    release_id: str
    run_id: str
    bundle_id: str
    archive_manifest_sha256: str
    run_manifest_sha256: str
    verification_sha256: str
    projection_payload_sha256: str
    projection_checks_sha256: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "environment": self.environment,
            "season": self.season,
            "release_id": self.release_id,
            "run_id": self.run_id,
            "bundle_id": self.bundle_id,
            "archive_manifest_sha256": self.archive_manifest_sha256,
            "run_manifest_sha256": self.run_manifest_sha256,
            "verification_sha256": self.verification_sha256,
            "projection_payload_sha256": self.projection_payload_sha256,
            "projection_checks_sha256": self.projection_checks_sha256,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ReleaseBindingRecord:
        required = {
            "schema_version",
            "environment",
            "season",
            "release_id",
            "run_id",
            "bundle_id",
            "archive_manifest_sha256",
            "run_manifest_sha256",
            "verification_sha256",
            "projection_payload_sha256",
            "projection_checks_sha256",
        }
        if not isinstance(data, Mapping) or set(data) != required:
            raise ArchiveSchemaError("malformed release binding record")
        if data["schema_version"] != RELEASE_BINDING_SCHEMA_VERSION:
            raise ArchiveSchemaError(
                f"unsupported release binding schema: {data['schema_version']!r}"
            )
        season = data["season"]
        if not isinstance(season, int) or isinstance(season, bool):
            raise ArchiveSchemaError("release binding season must be an integer")
        env = str(data["environment"])
        if env not in SUPPORTED_ENVIRONMENTS:
            raise ArchiveSchemaError(
                f"unsupported release binding environment: {env!r}"
            )
        return cls(
            schema_version=str(data["schema_version"]),
            environment=env,
            season=season,
            release_id=str(data["release_id"]),
            run_id=str(data["run_id"]),
            bundle_id=str(data["bundle_id"]),
            archive_manifest_sha256=str(data["archive_manifest_sha256"]),
            run_manifest_sha256=str(data["run_manifest_sha256"]),
            verification_sha256=str(data["verification_sha256"]),
            projection_payload_sha256=str(data["projection_payload_sha256"]),
            projection_checks_sha256=str(data["projection_checks_sha256"]),
        )


@dataclass(frozen=True, slots=True)
class TrustedArchiveAnchor:
    """External trust anchor authenticating an archive beyond mere self-consistency.

    Requires non-empty ``run_id``, ``season``, ``run_manifest_sha256``,
    ``verification_sha256``, and at least one serving digest
    (``projection_payload_sha256`` or ``expected_readback_sha256``).
    When ``archive_manifest_sha256`` is also supplied, exact manifest-representation
    bytes are authenticated in addition to decompressed content.
    """

    run_id: str
    season: int
    run_manifest_sha256: str
    verification_sha256: str
    projection_payload_sha256: str | None = None
    expected_readback_sha256: str | None = None
    bundle_id: str | None = None
    archive_manifest_sha256: str | None = None
    model_manifest_sha256: str | None = None
    revision_manifest_sha256: str | None = None
    scientific_content_sha256: str | None = None

    def validate_well_formed(self) -> None:
        if not isinstance(self.run_id, str) or not self.run_id.strip():
            raise UntrustedArchiveError(
                "TrustedArchiveAnchor requires non-empty run_id"
            )
        if not isinstance(self.season, int) or isinstance(self.season, bool):
            raise UntrustedArchiveError("TrustedArchiveAnchor requires integer season")
        for req_name in ("run_manifest_sha256", "verification_sha256"):
            val = getattr(self, req_name)
            if not isinstance(val, str) or not val.strip():
                raise UntrustedArchiveError(
                    f"TrustedArchiveAnchor requires non-empty {req_name}"
                )
        has_payload_sha = bool(
            isinstance(self.projection_payload_sha256, str)
            and self.projection_payload_sha256.strip()
        )
        has_readback_sha = bool(
            isinstance(self.expected_readback_sha256, str)
            and self.expected_readback_sha256.strip()
        )
        if not (has_payload_sha or has_readback_sha):
            raise UntrustedArchiveError(
                "TrustedArchiveAnchor requires projection_payload_sha256 or expected_readback_sha256"
            )
        for opt_name in (
            "projection_payload_sha256",
            "expected_readback_sha256",
            "bundle_id",
            "archive_manifest_sha256",
            "model_manifest_sha256",
            "revision_manifest_sha256",
            "scientific_content_sha256",
        ):
            val = getattr(self, opt_name)
            if val is not None and (not isinstance(val, str) or not val.strip()):
                raise UntrustedArchiveError(
                    f"TrustedArchiveAnchor {opt_name} cannot be empty when supplied"
                )


@dataclass(frozen=True, slots=True)
class ArchiveVerificationReport:
    """Result of streaming verification (and optional anchor authentication) of a bundle."""

    bundle_id: str
    bundle_sha256: str
    archive_manifest_sha256: str
    season: int
    run_id: str
    projection_set: str
    capabilities: tuple[ArchiveCapability, ...]
    trust_status: TrustStatus
    content_authenticated: bool
    manifest_representation_authenticated: bool
    registered: bool
    artifact_count: int
    total_raw_size_bytes: int
    total_stored_size_bytes: int
    run_manifest_sha256: str
    verification_sha256: str
    projection_payload_sha256: str
    projection_checks_sha256: str
    scientific_content_sha256: str


@dataclass(frozen=True, slots=True)
class ArchiveInspectionSummary:
    """Lightweight manifest-only summary of a stored archive bundle."""

    bundle_id: str
    bundle_sha256: str
    archive_manifest_sha256: str
    season: int
    run_id: str
    projection_set: str
    capabilities: tuple[ArchiveCapability, ...]
    registered: bool
    artifact_keys: tuple[str, ...]
    total_raw_size_bytes: int
    total_stored_size_bytes: int
    manifest: ArchiveManifest


@dataclass(frozen=True, slots=True)
class ArchivePublishResult:
    """Outcome of create_prepared_archive() after commit-point registration and readback."""

    bundle_id: str
    bundle_sha256: str
    archive_manifest_sha256: str
    season: int
    run_id: str
    projection_set: str
    reused_existing_manifest: bool
    verification_report: ArchiveVerificationReport


@dataclass(frozen=True, slots=True)
class ArchiveExtractionResult:
    """Outcome of verified byte-exact extraction of an archive bundle."""

    bundle_id: str
    target_dir: Path
    extracted_paths: tuple[Path, ...]
    verification_report: ArchiveVerificationReport

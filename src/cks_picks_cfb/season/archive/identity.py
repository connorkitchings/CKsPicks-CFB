"""Strict JSON parsing, five-level identity derivation, and 3-way run difference classification."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from cks_picks_cfb.season import verification as season_verification
from cks_picks_cfb.season.archive.contracts import (
    ARCHIVE_SCHEMA_VERSION,
    INVENTORY_SPEC_V1,
    SUPPORTED_ENVIRONMENTS,
    SUPPORTED_RELEASE_ACTIONS,
    ArchiveInventorySpec,
    ArtifactRecord,
    DifferenceClass,
    ScientificIdentityClaim,
)
from cks_picks_cfb.season.archive.errors import (
    ArchiveJsonError,
    ArchiveResourceLimitError,
    ArchiveSchemaError,
    ArchiveValidationError,
    ProvenanceVariantError,
    RunUriVariantError,
    ScientificPayloadDivergenceError,
)
from cks_picks_cfb.season.manifest import canonical as _manifest_canonical
from cks_picks_cfb.season.manifest import sha as sha256_hex

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_RUN_ID_RE = re.compile(r"^season-[0-9]{4}-[0-9a-f]{24}$")
_BUNDLE_ID_RE = re.compile(r"^bundle-[0-9]{4}-[0-9a-f]{32}$")


def is_hex64(value: Any) -> bool:
    """True iff value is a 64-character lowercase hexadecimal SHA-256 string."""
    return isinstance(value, str) and bool(_HEX64_RE.fullmatch(value))


def is_hex40(value: Any) -> bool:
    """True iff value is a 40-character lowercase hexadecimal Git commit SHA."""
    return isinstance(value, str) and bool(_HEX40_RE.fullmatch(value))


def is_valid_run_id(value: Any) -> bool:
    """True iff value matches season-<YYYY>-<24-hex>."""
    return isinstance(value, str) and bool(_RUN_ID_RE.fullmatch(value))


def is_valid_bundle_id(value: Any) -> bool:
    """True iff value matches bundle-<YYYY>-<32-hex>."""
    return isinstance(value, str) and bool(_BUNDLE_ID_RE.fullmatch(value))


def _no_duplicate_object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ArchiveJsonError(f"duplicate JSON object key: {key!r}")
        result[key] = value
    return result


def _reject_nonfinite_constant(token: str) -> Any:
    raise ArchiveJsonError(f"non-finite JSON constant is forbidden: {token!r}")


def strict_json_loads(raw: bytes, *, max_bytes: int, label: str = "JSON") -> Any:
    """Parse UTF-8 JSON enforcing byte budget, no BOM, no duplicate keys, and finite numbers."""
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise ArchiveJsonError(f"{label}: expected raw bytes")
    if len(raw) > max_bytes:
        raise ArchiveResourceLimitError(
            f"{label} size {len(raw)} exceeds limit {max_bytes} bytes"
        )
    raw_bytes = bytes(raw)
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        raise ArchiveJsonError(f"{label}: UTF-8 BOM is forbidden")
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ArchiveJsonError(f"{label}: invalid UTF-8 encoding") from error
    try:
        return json.loads(
            text,
            object_pairs_hook=_no_duplicate_object_pairs,
            parse_constant=_reject_nonfinite_constant,
        )
    except ArchiveJsonError:
        raise
    except (json.JSONDecodeError, TypeError, ValueError) as error:
        raise ArchiveJsonError(f"{label}: malformed JSON ({error})") from error


def strict_json_object_loads(
    raw: bytes, *, max_bytes: int, label: str = "JSON"
) -> dict[str, Any]:
    """Parse UTF-8 JSON strictly and assert the root value is a JSON object."""
    parsed = strict_json_loads(raw, max_bytes=max_bytes, label=label)
    if not isinstance(parsed, dict):
        raise ArchiveJsonError(f"{label}: root value must be a JSON object")
    return parsed


def canonical_json_bytes(value: Any) -> bytes:
    """Deterministic canonical UTF-8 JSON encoding rejecting NaN/Infinity."""
    try:
        return _manifest_canonical(value)
    except (TypeError, ValueError) as error:
        raise ArchiveJsonError(f"cannot encode canonical JSON: {error}") from error


@dataclass(frozen=True, slots=True)
class RawArtifactDescriptor:
    """Encoding-independent raw metadata for one artifact prior to blob compression."""

    key: str
    role: str
    format: str
    logical_uri: str
    relative_restore_path: str
    raw_sha256: str
    raw_size_bytes: int
    rows: int | None


def derive_run_id(identity: Mapping[str, Any]) -> str:
    """Level 1 identity: deterministic preparation run_id from run identity dict."""
    try:
        return season_verification.run_id_for(identity)
    except (KeyError, TypeError, ValueError) as error:
        raise ArchiveValidationError(
            f"cannot derive run_id from identity: {error}"
        ) from error


def compute_projection_checks_sha256(projection_checks: Mapping[str, Any]) -> str:
    """Level 2 serving digest: canonical SHA-256 of verification projection_checks."""
    return sha256_hex(canonical_json_bytes(dict(projection_checks)))


def build_scientific_artifacts_map(
    artifacts: Mapping[str, RawArtifactDescriptor | ArtifactRecord],
    spec: ArchiveInventorySpec = INVENTORY_SPEC_V1,
) -> dict[str, dict[str, Any]]:
    """Extract canonical scientific artifact descriptors (excluding local URIs & correction_report)."""
    scientific_keys = spec.scientific_keys
    return {
        key: {
            "logical_uri": rec.logical_uri,
            "raw_sha256": rec.raw_sha256,
            "raw_size_bytes": rec.raw_size_bytes,
            "rows": rec.rows,
        }
        for key, rec in sorted(artifacts.items())
        if key in scientific_keys
    }


def compute_scientific_content_sha256(
    *,
    identity: Mapping[str, Any],
    identities: Mapping[str, str],
    projection_set: str,
    projection_payload_sha256: str,
    projection_checks: Mapping[str, Any],
    scientific_artifacts: Mapping[str, Mapping[str, Any]],
) -> str:
    """Level 2 scientific digest binding all scientific inputs, frames, and serving outputs."""
    descriptor = {
        "identity": dict(identity),
        "identities": dict(identities),
        "projection_set": projection_set,
        "projection_payload_sha256": projection_payload_sha256,
        "projection_checks": dict(projection_checks),
        "scientific_artifacts": {
            k: dict(v) for k, v in sorted(scientific_artifacts.items())
        },
    }
    return sha256_hex(canonical_json_bytes(descriptor))


def compute_bundle_identity(
    *,
    inventory_contract_version: str,
    season: int,
    run_id: str,
    projection_set: str,
    artifacts: Mapping[str, RawArtifactDescriptor | ArtifactRecord],
) -> tuple[str, str]:
    """Level 3 identity: raw-content-only (bundle_id, bundle_sha256), independent of codec/zlib."""
    bundle_descriptor = {
        "schema_version": ARCHIVE_SCHEMA_VERSION,
        "inventory_contract_version": inventory_contract_version,
        "season": season,
        "run_id": run_id,
        "projection_set": projection_set,
        "artifacts": {
            key: {
                "role": rec.role,
                "logical_uri": rec.logical_uri,
                "relative_restore_path": rec.relative_restore_path,
                "raw_sha256": rec.raw_sha256,
                "raw_size_bytes": rec.raw_size_bytes,
                "rows": rec.rows,
            }
            for key, rec in sorted(artifacts.items())
        },
    }
    bundle_sha256 = sha256_hex(canonical_json_bytes(bundle_descriptor))
    bundle_id = f"bundle-{season}-{bundle_sha256[:32]}"
    return bundle_id, bundle_sha256


def compute_archive_manifest_sha256(manifest_bytes: bytes) -> str:
    """Level 4 identity: SHA-256 of exact canonical archive-manifest.json bytes."""
    return sha256_hex(manifest_bytes)


def compute_release_id(environment: str, run_id: str) -> str:
    """Level 5 identity: environment-qualified release_id = <environment>-<run_id>."""
    if environment not in SUPPORTED_ENVIRONMENTS:
        raise ArchiveValidationError(f"unsupported environment: {environment!r}")
    if not is_valid_run_id(run_id):
        raise ArchiveValidationError(f"invalid run_id: {run_id!r}")
    return f"{environment}-{run_id}"


def compute_event_id(
    *,
    environment: str,
    season: int,
    action: str,
    release_id: str,
    prior_release_id: str | None,
    decision_ref: str | None,
    readback_sha256: str,
    sequence_key: str | int,
) -> str:
    """Level 5 identity: deterministic release lifecycle event_id."""
    if environment not in SUPPORTED_ENVIRONMENTS:
        raise ArchiveValidationError(f"unsupported environment: {environment!r}")
    if not isinstance(season, int) or isinstance(season, bool):
        raise ArchiveValidationError("event season must be an integer")
    if action not in SUPPORTED_RELEASE_ACTIONS:
        raise ArchiveValidationError(f"unsupported release action: {action!r}")
    if not isinstance(release_id, str) or not release_id.startswith(f"{environment}-"):
        raise ArchiveValidationError(
            f"release_id {release_id!r} must be qualified by {environment!r}"
        )
    if not is_hex64(readback_sha256):
        raise ArchiveValidationError("readback_sha256 must be a 64-hex SHA-256 digest")
    if (
        isinstance(sequence_key, bool)
        or not isinstance(sequence_key, (str, int))
        or (isinstance(sequence_key, str) and not sequence_key.strip())
    ):
        raise ArchiveValidationError(
            "sequence_key must be a non-empty string or integer"
        )
    event_descriptor = {
        "environment": environment,
        "season": season,
        "action": action,
        "release_id": release_id,
        "prior_release_id": prior_release_id,
        "decision_ref": decision_ref,
        "readback_sha256": readback_sha256,
        "sequence_key": sequence_key,
    }
    event_sha256 = sha256_hex(canonical_json_bytes(event_descriptor))
    return f"event-{environment}-{season}-{event_sha256[:24]}"


def _require_uri_suffix(uri: Any, expected_filename: str, *, field_label: str) -> None:
    suffix = f"/{expected_filename}"
    if (
        not isinstance(uri, str)
        or not uri.strip()
        or len(uri) <= len(suffix)
        or not uri.endswith(suffix)
    ):
        raise ArchiveValidationError(
            f"{field_label} must be a non-empty URI path ending in {suffix!r}, got {uri!r}"
        )


def validate_allowlisted_uri_invariants(
    run_manifest_doc: Mapping[str, Any],
    verification_doc: Mapping[str, Any],
    *,
    verification_raw_sha256: str,
    spec: ArchiveInventorySpec = INVENTORY_SPEC_V1,
) -> None:
    """Enforce exact structural URI and cross-ref invariants on control documents."""
    _require_uri_suffix(
        run_manifest_doc.get("verification_uri"),
        "verification.json",
        field_label="run_manifest.verification_uri",
    )
    if run_manifest_doc.get("verification_sha256") != verification_raw_sha256:
        raise ArchiveValidationError(
            "run_manifest.verification_sha256 does not match verification.json bytes"
        )
    run_refs = run_manifest_doc.get("output_refs")
    ver_refs = verification_doc.get("output_refs")
    if not isinstance(run_refs, Mapping) or not isinstance(ver_refs, Mapping):
        raise ArchiveSchemaError(
            "output_refs missing in run-manifest.json or verification.json"
        )
    expected_filenames = spec.expected_output_filenames
    if set(run_refs) != set(expected_filenames):
        missing = sorted(set(expected_filenames) - set(run_refs))
        extra = sorted(set(run_refs) - set(expected_filenames))
        raise ArchiveValidationError(
            f"run_manifest.output_refs mismatch: missing={missing}, unexpected={extra}"
        )
    if set(ver_refs) != set(expected_filenames):
        missing = sorted(set(expected_filenames) - set(ver_refs))
        extra = sorted(set(ver_refs) - set(expected_filenames))
        raise ArchiveValidationError(
            f"verification.output_refs mismatch: missing={missing}, unexpected={extra}"
        )
    for key, filename in sorted(expected_filenames.items()):
        r_ref = run_refs[key]
        v_ref = ver_refs[key]
        if not isinstance(r_ref, Mapping) or not isinstance(v_ref, Mapping):
            raise ArchiveSchemaError(f"output_refs[{key!r}] must be an object")
        _require_uri_suffix(
            r_ref.get("uri"),
            filename,
            field_label=f"run_manifest.output_refs.{key}.uri",
        )
        if v_ref.get("uri") != r_ref.get("uri"):
            raise ArchiveValidationError(
                f"verification.output_refs.{key}.uri differs from run_manifest.output_refs.{key}.uri"
            )
    for top_key, ref_key in (
        ("model_manifest_ref", "model_manifest"),
        ("revision_manifest_ref", "revision_manifest"),
    ):
        top_ref = run_manifest_doc.get(top_key)
        if not isinstance(top_ref, Mapping):
            raise ArchiveSchemaError(f"run_manifest.{top_key} must be an object")
        if dict(top_ref) != dict(run_refs[ref_key]):
            raise ArchiveValidationError(
                f"run_manifest.{top_key} differs from run_manifest.output_refs.{ref_key}"
            )


def scrub_allowlisted_control_uris(
    run_manifest_doc: Mapping[str, Any],
    verification_doc: Mapping[str, Any],
    *,
    verification_raw_sha256: str,
    spec: ArchiveInventorySpec = INVENTORY_SPEC_V1,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Replace ONLY the exact Class A allowlisted local URI fields with canonical placeholders."""
    validate_allowlisted_uri_invariants(
        run_manifest_doc,
        verification_doc,
        verification_raw_sha256=verification_raw_sha256,
        spec=spec,
    )
    scrubbed_run: dict[str, Any] = copy.deepcopy(dict(run_manifest_doc))
    scrubbed_ver: dict[str, Any] = copy.deepcopy(dict(verification_doc))

    scrubbed_run["verification_uri"] = "<ALLOWLISTED_URI:verification.json>"
    scrubbed_run["verification_sha256"] = "<ALLOWLISTED_VERIFICATION_SHA256>"
    for key, filename in sorted(spec.expected_output_filenames.items()):
        placeholder = f"<ALLOWLISTED_URI:{filename}>"
        scrubbed_run["output_refs"][key]["uri"] = placeholder
        scrubbed_ver["output_refs"][key]["uri"] = placeholder
    scrubbed_run["model_manifest_ref"]["uri"] = "<ALLOWLISTED_URI:model-manifest.json>"
    scrubbed_run["revision_manifest_ref"]["uri"] = (
        "<ALLOWLISTED_URI:revision-manifest.json>"
    )
    return scrubbed_run, scrubbed_ver


def _build_control_field_digests(
    scrubbed_run: Mapping[str, Any],
    scrubbed_ver: Mapping[str, Any],
) -> dict[str, str]:
    digests: dict[str, str] = {}
    for key, val in sorted(scrubbed_run.items()):
        if key == "output_refs" and isinstance(val, Mapping):
            for ref_key, ref_val in sorted(val.items()):
                digests[f"run_manifest.output_refs.{ref_key}"] = sha256_hex(
                    canonical_json_bytes(ref_val)
                )
        else:
            digests[f"run_manifest.{key}"] = sha256_hex(canonical_json_bytes(val))
    for key, val in sorted(scrubbed_ver.items()):
        if key in {"output_refs", "checks", "projection_checks"} and isinstance(
            val, Mapping
        ):
            for sub_key, sub_val in sorted(val.items()):
                digests[f"verification.{key}.{sub_key}"] = sha256_hex(
                    canonical_json_bytes(sub_val)
                )
        else:
            digests[f"verification.{key}"] = sha256_hex(canonical_json_bytes(val))
    return digests


def compute_control_allowlist_digests(
    run_manifest_doc: Mapping[str, Any],
    verification_doc: Mapping[str, Any],
    *,
    verification_raw_sha256: str,
    spec: ArchiveInventorySpec = INVENTORY_SPEC_V1,
) -> tuple[str, dict[str, str]]:
    """Compute control_allowlist_invariant_sha256 and per-field provenance digests."""
    scrubbed_run, scrubbed_ver = scrub_allowlisted_control_uris(
        run_manifest_doc,
        verification_doc,
        verification_raw_sha256=verification_raw_sha256,
        spec=spec,
    )
    combined = {
        "run_manifest": scrubbed_run,
        "verification": scrubbed_ver,
    }
    invariant_sha = sha256_hex(canonical_json_bytes(combined))
    field_digests = _build_control_field_digests(scrubbed_run, scrubbed_ver)
    return invariant_sha, field_digests


def diff_scrubbed_control_documents(
    existing_obj: Any,
    candidate_obj: Any,
    *,
    prefix: str = "",
) -> list[str]:
    """Recursive structural diff returning exact leaf JSON paths that differ."""
    if type(existing_obj) is not type(candidate_obj):
        return [prefix or "<root>"]
    if isinstance(existing_obj, Mapping):
        diffs: list[str] = []
        all_keys = sorted(set(existing_obj) | set(candidate_obj))
        for key in all_keys:
            child_path = f"{prefix}.{key}" if prefix else str(key)
            if key not in existing_obj or key not in candidate_obj:
                diffs.append(child_path)
            else:
                diffs.extend(
                    diff_scrubbed_control_documents(
                        existing_obj[key], candidate_obj[key], prefix=child_path
                    )
                )
        return diffs
    if isinstance(existing_obj, list):
        if len(existing_obj) != len(candidate_obj):
            return [prefix or "<root>"]
        diffs = []
        for idx, (left, right) in enumerate(
            zip(existing_obj, candidate_obj, strict=True)
        ):
            child_path = f"{prefix}[{idx}]"
            diffs.extend(
                diff_scrubbed_control_documents(left, right, prefix=child_path)
            )
        return diffs
    if existing_obj != candidate_obj:
        return [prefix or "<root>"]
    return []


@dataclass(frozen=True, slots=True)
class CandidateIdentitySummary:
    """All identity and provenance digests of a validated candidate prepared run."""

    season: int
    run_id: str
    bundle_id: str
    bundle_sha256: str
    projection_set: str
    identity: dict[str, Any]
    identities: dict[str, str]
    run_manifest_sha256: str
    verification_sha256: str
    correction_report_sha256: str
    projection_payload_sha256: str
    projection_checks_sha256: str
    scientific_content_sha256: str
    scientific_artifacts: dict[str, dict[str, Any]]
    control_allowlist_invariant_sha256: str
    control_field_digests: dict[str, str]
    scrubbed_control_docs: dict[str, Any]


@dataclass(frozen=True, slots=True)
class DifferenceClassification:
    """Outcome of 3-way run difference classification."""

    difference_class: DifferenceClass
    differing_fields: tuple[str, ...]


def classify_run_difference(
    claim: ScientificIdentityClaim,
    candidate: CandidateIdentitySummary,
    *,
    existing_scrubbed_control_docs: Mapping[str, Any] | None = None,
) -> DifferenceClassification:
    """Classify a candidate against an existing run's ScientificIdentityClaim.

    Order of precedence:
    1. Class C (ScientificPayloadDivergenceError): any scientific or serving mismatch.
    2. Class B (ProvenanceVariantError): correction_report or non-URI control mismatch.
    3. IDENTICAL: exact same (bundle_id, run_manifest_sha256, verification_sha256).
    4. Class A (RunUriVariantError unless allow_uri_variant=True): allowlisted URI only.
    """
    class_c_diffs: list[str] = []
    if candidate.season != claim.season:
        class_c_diffs.append("season")
    if candidate.projection_set != claim.projection_set:
        class_c_diffs.append("projection_set")
    if candidate.identity != claim.identity:
        for k in sorted(set(candidate.identity) | set(claim.identity)):
            if candidate.identity.get(k) != claim.identity.get(k):
                class_c_diffs.append(f"identity.{k}")
    if candidate.identities != claim.identities:
        for k in sorted(set(candidate.identities) | set(claim.identities)):
            if candidate.identities.get(k) != claim.identities.get(k):
                class_c_diffs.append(f"identities.{k}")
    if candidate.projection_payload_sha256 != claim.projection_payload_sha256:
        class_c_diffs.append("projection_payload_sha256")
    if candidate.projection_checks_sha256 != claim.projection_checks_sha256:
        class_c_diffs.append("projection_checks_sha256")
    if candidate.scientific_artifacts != claim.scientific_artifacts:
        all_art_keys = sorted(
            set(candidate.scientific_artifacts) | set(claim.scientific_artifacts)
        )
        for k in all_art_keys:
            if candidate.scientific_artifacts.get(k) != claim.scientific_artifacts.get(
                k
            ):
                class_c_diffs.append(f"scientific_artifacts.{k}")
    if candidate.scientific_content_sha256 != claim.scientific_content_sha256:
        class_c_diffs.append("scientific_content_sha256")
    if class_c_diffs:
        return DifferenceClassification(
            difference_class=DifferenceClass.CLASS_C_SCIENTIFIC,
            differing_fields=tuple(sorted(set(class_c_diffs))),
        )

    class_b_diffs: list[str] = []
    if candidate.correction_report_sha256 != claim.correction_report_sha256:
        class_b_diffs.append("correction_report")
    if (
        candidate.control_allowlist_invariant_sha256
        != claim.control_allowlist_invariant_sha256
    ):
        for k in sorted(
            set(candidate.control_field_digests) | set(claim.control_field_digests)
        ):
            if candidate.control_field_digests.get(
                k
            ) != claim.control_field_digests.get(k):
                class_b_diffs.append(k)
        if not class_b_diffs:
            class_b_diffs.append("control_allowlist_invariant_sha256")
    if existing_scrubbed_control_docs is not None:
        structural_diffs = diff_scrubbed_control_documents(
            existing_scrubbed_control_docs, candidate.scrubbed_control_docs
        )
        class_b_diffs.extend(structural_diffs)
    if class_b_diffs:
        return DifferenceClassification(
            difference_class=DifferenceClass.CLASS_B_PROVENANCE,
            differing_fields=tuple(sorted(set(class_b_diffs))),
        )

    if (
        candidate.bundle_id == claim.initial_bundle_id
        and candidate.run_manifest_sha256 == claim.initial_run_manifest_sha256
        and candidate.verification_sha256 == claim.initial_verification_sha256
    ):
        return DifferenceClassification(
            difference_class=DifferenceClass.IDENTICAL,
            differing_fields=(),
        )

    return DifferenceClassification(
        difference_class=DifferenceClass.CLASS_A_URI_ONLY,
        differing_fields=("allowlisted_local_uris",),
    )


def enforce_run_difference_policy(
    claim: ScientificIdentityClaim,
    candidate: CandidateIdentitySummary,
    *,
    allow_uri_variant: bool,
    existing_scrubbed_control_docs: Mapping[str, Any] | None = None,
) -> DifferenceClassification:
    """Run 3-way classifier and raise the required typed conflict error when disallowed."""
    classification = classify_run_difference(
        claim,
        candidate,
        existing_scrubbed_control_docs=existing_scrubbed_control_docs,
    )
    if classification.difference_class == DifferenceClass.CLASS_C_SCIENTIFIC:
        joined = ", ".join(classification.differing_fields)
        raise ScientificPayloadDivergenceError(
            f"run {claim.run_id} scientific payload diverges on: {joined}",
            run_id=claim.run_id,
            differing_fields=classification.differing_fields,
        )
    if classification.difference_class == DifferenceClass.CLASS_B_PROVENANCE:
        joined = ", ".join(classification.differing_fields)
        raise ProvenanceVariantError(
            f"run {claim.run_id} provenance/control fields differ outside URI allowlist: {joined}",
            run_id=claim.run_id,
            differing_fields=classification.differing_fields,
        )
    if (
        classification.difference_class == DifferenceClass.CLASS_A_URI_ONLY
        and not allow_uri_variant
    ):
        raise RunUriVariantError(
            f"run {claim.run_id} local URI variant {candidate.bundle_id} refused "
            f"(existing initial bundle: {claim.initial_bundle_id}; allow_uri_variant=False)",
            run_id=claim.run_id,
            existing_bundle_id=claim.initial_bundle_id,
            candidate_bundle_id=candidate.bundle_id,
        )
    return classification

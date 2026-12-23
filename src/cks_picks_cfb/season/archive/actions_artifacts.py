"""Preservation of raw GitHub Actions artifact ZIPs (weekly-season-update workflow).

The ZIPs were downloaded verbatim from the GitHub API before their retention expires.
This module pins the exact file set (the ZIPs plus the local ``provenance.json``) to the
committed evidence file and the API digests, uploads it content-addressed (create-only,
single-part) under the dedicated ``archives/actions-artifacts/v1`` prefix, and proves it
by independent readback and restore. Local files are only ever read, never modified.

RESIDUAL RISK: ZIP contents are deliberately NOT opened, listed, or scanned. Only their
bytes are hashed and sized, so any secret or personal path inside an artifact is
unverified. This is why the bucket lock on this prefix must be FIXED-TERM, never
indefinite: an unexpected finding must remain remediable after the lock term ends.
``provenance.json`` is a JSON text file produced by us, so it alone is scanned for
sensitive content before upload.

Remote layout (relative to the configured prefix)::

    <export_id>/_lock_sentinel.json          created first; proves the bucket lock
    <export_id>/blobs/sha256/<digest>        one raw object per unique file digest
    <export_id>/manifest.json                canonical manifest (no timestamps)
    <export_id>/manifest.sha256              commit marker, written LAST
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cks_picks_cfb.season.archive.errors import (
    ArchiveIntegrityError,
    ArchiveNotFoundError,
    ArchivePathSafetyError,
    ArchiveResourceLimitError,
    ArchiveValidationError,
    SeasonArchiveError,
)
from cks_picks_cfb.season.archive.fs_safety import (
    TempStagingTracker,
    atomic_link_publish_bytes,
    ensure_root_dir_nofollow,
    read_regular_file_bytes_nofollow,
)
from cks_picks_cfb.season.archive.r2_store import (
    CANONICAL_MAX_SINGLE_PART_BLOB_BYTES,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
)
from cks_picks_cfb.season.archive.serving_exports import (
    COMMIT_MARKER_NAME,
    MANIFEST_NAME,
    MAX_MANIFEST_BYTES,
    SENTINEL_NAME,
    PreserveReceipt,
    _canonical_json,
    _enumerate_regular_files,
    _manifest_entries,
    _read_export_file,
    blob_key,
    commit_marker_bytes,
    scan_sensitive_content,
)

EXPORT_ID = "weekly-season-update-2026-12-23"
MANIFEST_SCHEMA = "actions_artifact_manifest_v1"
SENTINEL_SCHEMA = "actions_artifact_lock_sentinel_v1"
PROVENANCE_NAME = "provenance.json"
DEFAULT_EVIDENCE = "docs/plans/2026-12-21/evidence/actions-artifacts-preservation.json"

_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_API_DIGEST_RE = re.compile(r"sha256:([0-9a-f]{64})")


class ActionsArtifactError(SeasonArchiveError):
    """Actions-artifact preflight, readback, or restore violation."""


@dataclass(frozen=True, slots=True)
class ActionsArtifactSpec:
    """Identity of one preservation set. ``evidence`` is repo-relative."""

    source_dir: Path
    evidence: str = DEFAULT_EVIDENCE
    export_id: str = EXPORT_ID
    max_file_bytes: int = CANONICAL_MAX_SINGLE_PART_BLOB_BYTES

    def key(self, name: str) -> str:
        return f"{self.export_id}/{name}"


@dataclass(frozen=True, slots=True)
class ExpectedFile:
    rel_path: str
    sha256: str
    size_bytes: int
    role: str  # "actions_artifact_zip" | "provenance"
    artifact_id: int | None = None
    name: str | None = None
    run_id: int | None = None
    head_sha: str | None = None
    expires_at: str | None = None
    api_digest: str | None = None


@dataclass(frozen=True, slots=True)
class ActionsArtifactPlan:
    spec: ActionsArtifactSpec
    files: tuple[ExpectedFile, ...]
    evidence_sha256: str
    provenance_sha256: str

    @property
    def zip_files(self) -> tuple[ExpectedFile, ...]:
        return tuple(f for f in self.files if f.role == "actions_artifact_zip")

    @property
    def unique_digests(self) -> tuple[str, ...]:
        return tuple(sorted({f.sha256 for f in self.files}))

    def planned_keys(self) -> tuple[str, ...]:
        spec = self.spec
        keys = {
            spec.key(SENTINEL_NAME),
            spec.key(MANIFEST_NAME),
            spec.key(COMMIT_MARKER_NAME),
        }
        keys.update(spec.key(blob_key(d)) for d in self.unique_digests)
        return tuple(sorted(keys))


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise ActionsArtifactError(message)


def _json_object(raw: bytes, label: str) -> dict[str, Any]:
    try:
        doc = json.loads(raw)
    except ValueError as err:
        raise ActionsArtifactError(f"{label} is not valid JSON") from err
    _require(isinstance(doc, dict), f"{label} is not a JSON object")
    return doc


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _api_digest(value: object, label: str) -> str:
    match = _API_DIGEST_RE.fullmatch(value) if isinstance(value, str) else None
    _require(match is not None, f"{label}: API digest is malformed")
    assert match is not None
    return match.group(1)


# ---------------------------------------------------------------------------
# Preflight (offline)
# ---------------------------------------------------------------------------


def preflight_actions_artifacts(
    spec: ActionsArtifactSpec, repo_root: Path
) -> ActionsArtifactPlan:
    """Local-only whole-set validation. Raises on the first violation; no remote I/O.

    ZIP bytes are only hashed and sized here, never parsed or scanned.
    """
    try:
        evidence_raw = (repo_root / spec.evidence).read_bytes()
    except OSError as err:
        raise ActionsArtifactError("evidence file unreadable") from err
    evidence = _json_object(evidence_raw, "evidence file")
    try:
        evidence_items = list(evidence["artifacts"])
    except (KeyError, TypeError) as err:
        raise ActionsArtifactError("evidence file has no artifacts list") from err
    pinned: dict[int, dict[str, Any]] = {}
    for item in evidence_items:
        _require(
            isinstance(item, dict) and _is_int(item.get("id")),
            "evidence artifact entry is malformed",
        )
        _require(item["id"] not in pinned, f"evidence repeats artifact {item['id']}")
        _require(
            _is_int(item.get("size_in_bytes")) and item["size_in_bytes"] >= 0,
            f"evidence size for {item['id']} is malformed",
        )
        _require(
            isinstance(item.get("name"), str)
            and _is_int(item.get("run_id"))
            and isinstance(item.get("expires_at"), str),
            f"evidence entry for {item['id']} is malformed",
        )
        _api_digest(item.get("digest"), str(item["id"]))
        pinned[item["id"]] = item
    _require(bool(pinned), "evidence file lists no artifacts")

    expected_names = {f"{aid}.zip" for aid in pinned} | {PROVENANCE_NAME}
    actual = _enumerate_regular_files(spec.source_dir)
    extra, missing = sorted(actual - expected_names), sorted(expected_names - actual)
    if extra or missing:
        raise ActionsArtifactError(
            f"source file set differs from evidence: extra={extra} missing={missing}"
        )

    provenance_raw = _read_export_file(
        spec.source_dir, PROVENANCE_NAME, spec.max_file_bytes
    )
    findings = scan_sensitive_content(PROVENANCE_NAME, provenance_raw)
    if findings:
        raise ActionsArtifactError(
            f"sensitive content blocked upload: {findings[0].describe()}"
        )
    provenance = _json_object(provenance_raw, PROVENANCE_NAME)
    prov_items = provenance.get("artifacts")
    _require(isinstance(prov_items, list), "provenance.json has no artifacts list")
    prov_by_id: dict[int, dict[str, Any]] = {}
    for item in prov_items:
        _require(
            isinstance(item, dict) and _is_int(item.get("id")),
            "provenance artifact entry is malformed",
        )
        _require(item["id"] not in prov_by_id, f"provenance repeats {item['id']}")
        prov_by_id[item["id"]] = item
    _require(
        set(prov_by_id) == set(pinned),
        "provenance.json artifact set differs from evidence",
    )

    files: list[ExpectedFile] = []
    for aid in sorted(pinned):
        pin, prov = pinned[aid], prov_by_id[aid]
        label = f"{aid}.zip"
        api_digest = _api_digest(pin["digest"], label)
        for field in ("name", "run_id", "expires_at"):
            _require(
                prov.get(field) == pin[field],
                f"{label}: provenance {field} differs from evidence",
            )
        head_sha = prov.get("head_sha")
        _require(isinstance(head_sha, str) and bool(head_sha), f"{label}: no head_sha")
        _require(
            _api_digest(prov.get("digest"), label) == api_digest
            and prov.get("sha256") == f"sha256:{api_digest}"
            and prov.get("byte_length") == pin["size_in_bytes"]
            and prov.get("size_in_bytes") == pin["size_in_bytes"],
            f"{label}: provenance digest or size differs from evidence",
        )
        try:
            data = _read_export_file(spec.source_dir, label, spec.max_file_bytes)
        except ArchiveResourceLimitError as err:
            raise ArchiveResourceLimitError(
                f"{label}: exceeds the {spec.max_file_bytes}-byte single-part limit"
            ) from err
        if len(data) != pin["size_in_bytes"]:
            raise ActionsArtifactError(f"{label}: size differs from evidence")
        if hashlib.sha256(data).hexdigest() != api_digest:
            raise ActionsArtifactError(f"{label}: SHA-256 differs from API digest")
        files.append(
            ExpectedFile(
                rel_path=label,
                sha256=api_digest,
                size_bytes=len(data),
                role="actions_artifact_zip",
                artifact_id=aid,
                name=pin["name"],
                run_id=pin["run_id"],
                head_sha=head_sha,
                expires_at=pin["expires_at"],
                api_digest=pin["digest"],
            )
        )
    files.append(
        ExpectedFile(
            rel_path=PROVENANCE_NAME,
            sha256=hashlib.sha256(provenance_raw).hexdigest(),
            size_bytes=len(provenance_raw),
            role="provenance",
        )
    )
    return ActionsArtifactPlan(
        spec=spec,
        files=tuple(files),
        evidence_sha256=hashlib.sha256(evidence_raw).hexdigest(),
        provenance_sha256=hashlib.sha256(provenance_raw).hexdigest(),
    )


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------


def build_actions_artifact_manifest(plan: ActionsArtifactPlan) -> bytes:
    spec = plan.spec
    doc: dict[str, Any] = {
        "schema": MANIFEST_SCHEMA,
        "export_id": spec.export_id,
        "digest_provenance": {
            "evidence": spec.evidence,
            "evidence_sha256": plan.evidence_sha256,
            "provenance_json_sha256": plan.provenance_sha256,
        },
        "files": [
            {
                "relative_path": f.rel_path,
                "role": f.role,
                "artifact_id": f.artifact_id,
                "name": f.name,
                "run_id": f.run_id,
                "head_sha": f.head_sha,
                "expires_at": f.expires_at,
                "api_digest": f.api_digest,
                "sha256": f.sha256,
                "size_bytes": f.size_bytes,
                "blob_key": blob_key(f.sha256),
            }
            for f in plan.files
        ],
    }
    return _canonical_json(doc)


def sentinel_bytes(spec: ActionsArtifactSpec) -> bytes:
    return _canonical_json(
        {
            "schema": SENTINEL_SCHEMA,
            "export_id": spec.export_id,
            "purpose": "lock probe",
        }
    )


def _content_type(rel_path: str) -> str:
    return "application/json" if rel_path.endswith(".json") else "application/zip"


# ---------------------------------------------------------------------------
# Preserve
# ---------------------------------------------------------------------------


def preserve_actions_artifacts(
    plan: ActionsArtifactPlan,
    writer: R2ArchiveStoreWriter,
    reader: R2ArchiveStoreReader,
) -> PreserveReceipt:
    """Upload in the fixed order sentinel, lock probe, blobs, manifest, commit marker."""
    spec = plan.spec
    receipt = PreserveReceipt()
    planned = set(plan.planned_keys())

    unexpected = sorted(set(reader.list_raw_object_keys(spec.export_id)) - planned)
    if unexpected:
        raise ArchiveIntegrityError(
            f"unexpected objects already under {spec.export_id}/: {unexpected}"
        )

    sentinel = sentinel_bytes(spec)
    sentinel_key = spec.key(SENTINEL_NAME)
    receipt.sentinel = writer.put_raw_object_once(
        sentinel_key, sentinel, hashlib.sha256(sentinel).hexdigest(), "application/json"
    )
    receipt.lock_probe = writer.probe_raw_object_lock(sentinel_key, sentinel)
    if receipt.lock_probe != "locked":
        raise ArchiveValidationError(
            f"prefix is not bucket-locked; only {sentinel_key!r} was written. "
            "Apply the lock on the export prefix and rerun."
        )

    uploaded: set[str] = set()
    for item in plan.files:
        if item.sha256 in uploaded:
            continue
        # Read once, re-hash the exact buffer that is uploaded (no TOCTOU).
        data = _read_export_file(spec.source_dir, item.rel_path, spec.max_file_bytes)
        if (
            len(data) != item.size_bytes
            or hashlib.sha256(data).hexdigest() != item.sha256
        ):
            raise ArchiveIntegrityError(
                f"{item.rel_path}: source changed since preflight"
            )
        outcome = writer.put_raw_object_once(
            spec.key(blob_key(item.sha256)),
            data,
            item.sha256,
            _content_type(item.rel_path),
        )
        uploaded.add(item.sha256)
        if outcome == "created":
            receipt.blobs_created += 1
        else:
            receipt.blobs_verified_existing += 1

    manifest = build_actions_artifact_manifest(plan)
    manifest_digest = hashlib.sha256(manifest).hexdigest()
    receipt.manifest = writer.put_raw_object_once(
        spec.key(MANIFEST_NAME), manifest, manifest_digest, "application/json"
    )
    marker = commit_marker_bytes(manifest)
    receipt.commit_marker = writer.put_raw_object_once(
        spec.key(COMMIT_MARKER_NAME),
        marker,
        hashlib.sha256(marker).hexdigest(),
        "text/plain",
    )
    receipt.manifest_sha256 = manifest_digest
    receipt.keys = sorted(planned)
    return receipt


# ---------------------------------------------------------------------------
# Readback and restore
# ---------------------------------------------------------------------------


def _read_committed_manifest(
    spec: ActionsArtifactSpec, reader: R2ArchiveStoreReader
) -> tuple[bytes, dict[str, Any]]:
    """Read the commit marker first, then manifest.json, and check the digest."""
    try:
        marker = reader.read_raw_object(spec.key(COMMIT_MARKER_NAME), max_bytes=1024)
    except ArchiveNotFoundError as err:
        raise ActionsArtifactError(
            f"export {spec.export_id} is incomplete: commit marker is absent"
        ) from err
    marker_match = re.fullmatch(rb"([0-9a-f]{64})  manifest\.json\n", marker)
    if marker_match is None:
        raise ArchiveIntegrityError("commit marker is malformed")
    manifest = reader.read_raw_object(
        spec.key(MANIFEST_NAME), max_bytes=MAX_MANIFEST_BYTES
    )
    if hashlib.sha256(manifest).hexdigest() != marker_match.group(1).decode("ascii"):
        raise ArchiveIntegrityError("manifest.json does not match its commit marker")
    try:
        doc = json.loads(manifest)
    except ValueError as err:
        raise ArchiveIntegrityError("manifest.json is not valid JSON") from err
    if (
        not isinstance(doc, dict)
        or doc.get("schema") != MANIFEST_SCHEMA
        or doc.get("export_id") != spec.export_id
        or not isinstance(doc.get("files"), list)
    ):
        raise ArchiveIntegrityError("manifest.json has an unexpected schema")
    return manifest, doc


def _download_blob(
    spec: ActionsArtifactSpec, reader: R2ArchiveStoreReader, entry: Mapping[str, Any]
) -> bytes:
    data = reader.read_raw_object(
        spec.key(entry["blob_key"]), max_bytes=spec.max_file_bytes
    )
    if (
        len(data) != entry["size_bytes"]
        or hashlib.sha256(data).hexdigest() != entry["sha256"]
    ):
        raise ArchiveIntegrityError(
            f"remote blob for {entry['relative_path']!r} differs from the manifest"
        )
    return data


def verify_actions_artifacts_readback(
    spec: ActionsArtifactSpec, reader: R2ArchiveStoreReader, *, repo_root: Path
) -> dict[str, Any]:
    """Re-download and re-hash the whole set against the manifest and committed evidence."""
    manifest_bytes, doc = _read_committed_manifest(spec, reader)
    entries = _manifest_entries(doc)

    try:
        evidence = _json_object(
            (repo_root / spec.evidence).read_bytes(), "evidence file"
        )
        pins = {
            f"{a['id']}.zip": (
                _api_digest(a["digest"], str(a["id"])),
                a["size_in_bytes"],
            )
            for a in evidence["artifacts"]
        }
    except (OSError, KeyError, TypeError) as err:
        raise ActionsArtifactError("evidence file unreadable or malformed") from err
    zips = {e["relative_path"]: e for e in entries if e.get("role") != "provenance"}
    if set(zips) != set(pins) or len(entries) != len(pins) + 1:
        raise ArchiveIntegrityError("manifest file set differs from the evidence")
    for rel, (digest, size) in pins.items():
        if zips[rel]["sha256"] != digest or zips[rel]["size_bytes"] != size:
            raise ArchiveIntegrityError(
                f"manifest digest or size for {rel!r} differs from evidence"
            )

    verified: set[str] = set()
    for entry in entries:
        if entry["sha256"] in verified:
            continue
        _download_blob(spec, reader, entry)
        verified.add(entry["sha256"])

    expected_keys = {
        spec.key(SENTINEL_NAME),
        spec.key(MANIFEST_NAME),
        spec.key(COMMIT_MARKER_NAME),
        *(spec.key(blob_key(d)) for d in verified),
    }
    actual_keys = set(reader.list_raw_object_keys(spec.export_id))
    if actual_keys != expected_keys:
        raise ArchiveIntegrityError(
            f"remote key set differs: extra={sorted(actual_keys - expected_keys)} "
            f"missing={sorted(expected_keys - actual_keys)}"
        )
    return {
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "files_verified": len(entries),
        "blobs_verified": len(verified),
        "key_count": len(actual_keys),
    }


def restore_actions_artifacts(
    spec: ActionsArtifactSpec, reader: R2ArchiveStoreReader, dest_dir: Path
) -> dict[str, Any]:
    """Rebuild the original file set under an empty dest_dir, byte-for-byte."""
    dest = dest_dir.resolve()
    source = spec.source_dir.resolve()
    if dest == source or dest.is_relative_to(source) or source.is_relative_to(dest):
        raise ArchivePathSafetyError("restore destination overlaps the original source")
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise ArchivePathSafetyError("restore destination must not exist or be empty")

    _, doc = _read_committed_manifest(spec, reader)
    entries = _manifest_entries(doc)

    tracker = TempStagingTracker(spec.max_file_bytes * 2)
    root_fd = ensure_root_dir_nofollow(dest)
    try:
        for entry in entries:
            data = _download_blob(spec, reader, entry)
            if not atomic_link_publish_bytes(
                root_fd, entry["relative_path"], data, tracker=tracker
            ):
                raise ArchiveIntegrityError(
                    f"restore destination already has {entry['relative_path']!r}"
                )
        if _enumerate_regular_files(dest) != {e["relative_path"] for e in entries}:
            raise ArchiveIntegrityError("restored tree differs from the manifest")
        for entry in entries:
            data = read_regular_file_bytes_nofollow(
                root_fd, entry["relative_path"], max_bytes=spec.max_file_bytes
            )
            if hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise ArchiveIntegrityError(
                    f"restored {entry['relative_path']!r} failed re-hash"
                )
    finally:
        os.close(root_fd)
    return {"files_restored": len(entries)}

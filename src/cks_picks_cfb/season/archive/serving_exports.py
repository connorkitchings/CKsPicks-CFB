"""Preservation of the 2026-12-13 Neon prune row exports (serving-row CSV exports).

These exports are NOT release bundles. They are raw CSV rows (plus a few auxiliary
files) that were deleted from the Neon branches on 2026-12-13. This module pins the
exact 57-file export set to committed digests, scans it for secrets and local paths,
uploads it content-addressed (create-only, single-part) under the dedicated
``archives/serving-row-exports/v1`` prefix, and proves it by independent readback and
restore. Original files are only ever read, never modified.

Remote layout (relative to the configured prefix)::

    <export_id>/_lock_sentinel.json          created first; proves the bucket lock
    <export_id>/blobs/sha256/<digest>        one raw object per unique file digest
    <export_id>/manifest.json                canonical manifest (no timestamps)
    <export_id>/manifest.sha256              commit marker, written LAST
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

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
    inspect_directory_entries,
    open_nofollow_dir,
    read_regular_file_bytes_nofollow,
    traverse_dir_fd,
    validate_relative_posix_path,
)
from cks_picks_cfb.season.archive.r2_store import (
    CANONICAL_MAX_SINGLE_PART_BLOB_BYTES,
    R2ArchiveStoreReader,
    R2ArchiveStoreWriter,
)

EXPORT_ID = "prune-2026-12-13"
EXPORT_DATE = "2026-12-13"
MANIFEST_SCHEMA = "serving_row_export_manifest_v1"
SENTINEL_SCHEMA = "serving_row_export_lock_sentinel_v1"
SENTINEL_NAME = "_lock_sentinel.json"
MANIFEST_NAME = "manifest.json"
COMMIT_MARKER_NAME = "manifest.sha256"
MAX_MANIFEST_BYTES = 8 * 1024 * 1024

DEFAULT_INVENTORY_REPORT = "session_logs/2026-12-20/n1d-02-inventory-report.json"
DEFAULT_INVENTORY_SHA256 = (
    "d5ff01cbb983a397d12d41b015cd65d2ba36b8893e2aed5135d2fb40507aa00c"
)
DEFAULT_INTEGRITY_REPORT = "session_logs/2026-12-21/n1d-05-csv-export-integrity.json"
DEFAULT_INTEGRITY_SHA256 = (
    "ae0208d3cc4c0288a090c578f3feed3b153ed0f2fe43db2c11e659626b354b46"
)
DEFAULT_DISPOSITION_REGISTER = (
    "docs/plans/2026-12-20/evidence/n1d-release-disposition-register.json"
)
DEFAULT_SOURCE_SUBDIR = "artifacts/season/2026/prune-2026-12-13"
DEFAULT_SESSION_LOG = "session_logs/2026-12-13/04-neon-prune-and-fumble-approval.md"
DEFAULT_DECISION_LOG_TITLE = (
    "2026-12-13: Approve the EPA fumble rule and prune both Neon branches to 3 releases"
)

_SHA256_RE = re.compile(r"[0-9a-f]{64}")


class ServingExportError(SeasonArchiveError):
    """Serving-export preflight, readback, or restore violation."""


# ---------------------------------------------------------------------------
# Spec and plan
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ServingExportSpec:
    """Identity and pins of one export. Paths other than ``source_dir`` are repo-relative."""

    source_dir: Path
    inventory_report: str = DEFAULT_INVENTORY_REPORT
    inventory_sha256: str = DEFAULT_INVENTORY_SHA256
    integrity_report: str = DEFAULT_INTEGRITY_REPORT
    integrity_sha256: str = DEFAULT_INTEGRITY_SHA256
    disposition_register: str = DEFAULT_DISPOSITION_REGISTER
    export_id: str = EXPORT_ID
    export_date: str = EXPORT_DATE
    session_log: str = DEFAULT_SESSION_LOG
    decision_log_title: str = DEFAULT_DECISION_LOG_TITLE
    max_file_bytes: int = CANONICAL_MAX_SINGLE_PART_BLOB_BYTES

    def key(self, name: str) -> str:
        return f"{self.export_id}/{name}"


def default_serving_export_spec(
    repo_root: Path,
    *,
    source_dir: Path | None = None,
    inventory_sha256: str = DEFAULT_INVENTORY_SHA256,
    integrity_sha256: str = DEFAULT_INTEGRITY_SHA256,
    inventory_report: str = DEFAULT_INVENTORY_REPORT,
    integrity_report: str = DEFAULT_INTEGRITY_REPORT,
    disposition_register: str = DEFAULT_DISPOSITION_REGISTER,
) -> ServingExportSpec:
    return ServingExportSpec(
        source_dir=source_dir
        if source_dir is not None
        else repo_root / DEFAULT_SOURCE_SUBDIR,
        inventory_report=inventory_report,
        inventory_sha256=inventory_sha256,
        integrity_report=integrity_report,
        integrity_sha256=integrity_sha256,
        disposition_register=disposition_register,
    )


@dataclass(frozen=True, slots=True)
class ExpectedFile:
    rel_path: str
    sha256: str
    size_bytes: int
    data_rows: int | None
    environment: str | None
    role: Literal["serving_rows_csv", "auxiliary"]
    provenance_kind: Literal["committed", "baseline"]


@dataclass(frozen=True, slots=True)
class _PinnedExpectations:
    files: dict[str, ExpectedFile]
    environments: dict[str, dict[str, list[str]]]
    inventory_sha256: str
    integrity_sha256: str
    register_sha256: str


@dataclass(frozen=True, slots=True)
class ServingExportPlan:
    spec: ServingExportSpec
    files: tuple[ExpectedFile, ...]
    environments: dict[str, dict[str, list[str]]]
    register_sha256: str
    scan_clean: bool = True

    @property
    def csv_files(self) -> tuple[ExpectedFile, ...]:
        return tuple(f for f in self.files if f.role == "serving_rows_csv")

    @property
    def aux_files(self) -> tuple[ExpectedFile, ...]:
        return tuple(f for f in self.files if f.role == "auxiliary")

    @property
    def unique_digests(self) -> tuple[str, ...]:
        return tuple(sorted({f.sha256 for f in self.files}))

    def planned_keys(self) -> tuple[str, ...]:
        """Prefix-relative keys the export must contain once complete."""
        spec = self.spec
        keys = {spec.key(SENTINEL_NAME), spec.key(MANIFEST_NAME)}
        keys.add(spec.key(COMMIT_MARKER_NAME))
        keys.update(spec.key(blob_key(d)) for d in self.unique_digests)
        return tuple(sorted(keys))


def blob_key(digest: str) -> str:
    return f"blobs/sha256/{digest}"


# ---------------------------------------------------------------------------
# Pin loading
# ---------------------------------------------------------------------------


def _load_pin_file(path: Path, expected_sha256: str, label: str) -> dict[str, Any]:
    if not _SHA256_RE.fullmatch(expected_sha256):
        raise ServingExportError(f"{label} pin is not a lowercase SHA-256 hex digest")
    try:
        raw = path.read_bytes()
    except OSError as err:
        raise ServingExportError(f"{label} pin file unreadable: {path.name}") from err
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ServingExportError(f"{label} pin file does not match its SHA-256 pin")
    try:
        doc = json.loads(raw)
    except ValueError as err:
        raise ServingExportError(f"{label} pin file is not valid JSON") from err
    if not isinstance(doc, dict):
        raise ServingExportError(f"{label} pin file is not a JSON object")
    return doc


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise ServingExportError(message)


def _load_pins(spec: ServingExportSpec, repo_root: Path) -> _PinnedExpectations:
    inventory = _load_pin_file(
        repo_root / spec.inventory_report, spec.inventory_sha256, "inventory"
    )
    integrity = _load_pin_file(
        repo_root / spec.integrity_report, spec.integrity_sha256, "integrity"
    )
    register_path = repo_root / spec.disposition_register
    try:
        register_raw = register_path.read_bytes()
        register = json.loads(register_raw)
    except (OSError, ValueError) as err:
        raise ServingExportError("disposition register unreadable") from err

    try:
        csv_export = inventory["prune_exports"]["csv_export"]
        env_docs = csv_export["environments"]
        export_prefix = str(csv_export["path"]).rstrip("/")
    except (KeyError, TypeError) as err:
        raise ServingExportError("inventory has no prune_exports.csv_export") from err

    files: dict[str, ExpectedFile] = {}
    environments: dict[str, dict[str, list[str]]] = {}

    def add(item: ExpectedFile) -> None:
        validate_relative_posix_path(item.rel_path)
        _require(item.rel_path not in files, f"duplicate pinned file {item.rel_path}")
        _require(
            bool(_SHA256_RE.fullmatch(item.sha256)),
            f"pinned digest for {item.rel_path} is malformed",
        )
        _require(
            isinstance(item.size_bytes, int) and item.size_bytes >= 0,
            f"pinned size for {item.rel_path} is malformed",
        )
        files[item.rel_path] = item

    try:
        for env, env_doc in sorted(env_docs.items()):
            release_ids = sorted(str(r) for r in env_doc["release_ids"])
            environments[env] = {"release_ids": release_ids}
            for entry in env_doc["files"]:
                add(
                    ExpectedFile(
                        rel_path=f"{env}/{entry['filename']}",
                        sha256=entry["sha256"],
                        size_bytes=entry["size_bytes"],
                        data_rows=entry["data_rows"],
                        environment=env,
                        role="serving_rows_csv",
                        provenance_kind="committed",
                    )
                )
        for entry in integrity["auxiliary_files"]:
            path = str(entry["path"])
            _require(
                path.startswith(export_prefix + "/"),
                "auxiliary file pin is outside the export directory",
            )
            rel = path[len(export_prefix) + 1 :]
            segments = validate_relative_posix_path(rel)
            add(
                ExpectedFile(
                    rel_path=rel,
                    sha256=entry["sha256"],
                    size_bytes=entry["size_bytes"],
                    data_rows=None,
                    environment=segments[0] if len(segments) > 1 else None,
                    role="auxiliary",
                    provenance_kind="baseline",
                )
            )
    except (KeyError, TypeError) as err:
        raise ServingExportError("pin file has an unexpected schema") from err

    for item in files.values():
        if item.role == "serving_rows_csv":
            _require(
                isinstance(item.data_rows, int) and item.data_rows >= 0,
                f"pinned row count for {item.rel_path} is malformed",
            )

    # Served binding IDs from the disposition register must equal the inventory's.
    bound: dict[str, set[str]] = {}
    try:
        for run in register["runs"]:
            for binding in run["bindings"]:
                if binding["binding_disposition"] == "CSV_ROW_EXPORT_PRESERVED":
                    bound.setdefault(binding["environment"], set()).add(
                        binding["release_id"]
                    )
    except (KeyError, TypeError) as err:
        raise ServingExportError(
            "disposition register has an unexpected schema"
        ) from err
    for env, doc in environments.items():
        _require(
            bound.get(env, set()) == set(doc["release_ids"]),
            f"served binding IDs for {env} differ from the inventory release IDs",
        )
        doc["served_binding_ids"] = sorted(bound[env])

    return _PinnedExpectations(
        files=files,
        environments=environments,
        inventory_sha256=spec.inventory_sha256,
        integrity_sha256=spec.integrity_sha256,
        register_sha256=hashlib.sha256(register_raw).hexdigest(),
    )


# ---------------------------------------------------------------------------
# Sensitive-content scan
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Finding:
    """A sensitive-content hit. Deliberately carries no matched text."""

    file: str
    line: int
    pattern_class: str

    def describe(self) -> str:
        return f"{self.file}: line {self.line}: {self.pattern_class}"


_SCAN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "uri_userinfo_credentials",
        re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://[^\s/:@]+:[^\s/@]+@"),
    ),
    ("neon_password_token", re.compile(r"npg_[A-Za-z0-9]{6,}")),
    ("aws_access_key_id", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("github_token", re.compile(r"ghp_[A-Za-z0-9]{6,}")),
    ("github_fine_grained_token", re.compile(r"github_pat_[A-Za-z0-9_]{6,}")),
    ("anthropic_api_key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{6,}")),
    ("password_assignment", re.compile(r"(?i)password\s*=")),
    ("bearer_token", re.compile(r"\bBearer\s+\S")),
    ("absolute_local_path", re.compile(r"(?<![\w.~\-])/(?:Users|Volumes|home)/")),
)

_SECRET_ENV_NAME_RE = re.compile(
    r"^(DATABASE_URL.*|.*_SECRET_KEY|.*_ACCESS_KEY|.*_API_KEY|.*_TOKEN)$"
)
_MIN_SECRET_VALUE_LEN = 8


def _env_secret_values(env: Mapping[str, str]) -> list[str]:
    return sorted(
        {
            value
            for name, value in env.items()
            if _SECRET_ENV_NAME_RE.match(name)
            and len(value.strip()) >= _MIN_SECRET_VALUE_LEN
            and "\n" not in value
        }
    )


def scan_sensitive_content(
    name: str, data: bytes, *, env: Mapping[str, str] | None = None
) -> list[Finding]:
    """Scan one file for credentials, absolute local paths, and live env secret values."""
    text = data.decode("utf-8", errors="replace")
    findings: list[Finding] = []

    def line_of(offset: int) -> int:
        return text.count("\n", 0, offset) + 1

    for pattern_class, pattern in _SCAN_PATTERNS:
        match = pattern.search(text)
        if match is not None:
            findings.append(Finding(name, line_of(match.start()), pattern_class))
    source = os.environ if env is None else env
    for value in _env_secret_values(source):
        offset = text.find(value)
        if offset >= 0:
            findings.append(Finding(name, line_of(offset), "environment_secret_value"))
            break
    findings.sort(key=lambda f: (f.line, f.pattern_class))
    return findings


# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------


def _enumerate_regular_files(root: Path) -> set[str]:
    """Relative paths of every regular file below root; symlinks/special files refused."""
    try:
        root_fd = open_nofollow_dir(root)
    except FileNotFoundError as err:
        raise ServingExportError("export source directory does not exist") from err
    found: set[str] = set()
    try:
        stack: list[tuple[str, ...]] = [()]
        while stack:
            segments = stack.pop()
            dir_fd = traverse_dir_fd(root_fd, segments)
            try:
                regular, subdirs = inspect_directory_entries(dir_fd)
            finally:
                os.close(dir_fd)
            found.update("/".join((*segments, name)) for name in regular)
            stack.extend((*segments, name) for name in subdirs)
    finally:
        os.close(root_fd)
    return found


def _read_export_file(root: Path, rel_path: str, max_bytes: int) -> bytes:
    root_fd = open_nofollow_dir(root)
    try:
        return read_regular_file_bytes_nofollow(root_fd, rel_path, max_bytes=max_bytes)
    finally:
        os.close(root_fd)


def count_csv_data_rows(rel_path: str, data: bytes) -> int:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as err:
        raise ServingExportError(f"{rel_path}: CSV is not valid UTF-8") from err
    records = sum(1 for _ in csv.reader(io.StringIO(text, newline="")))
    return max(records - 1, 0)


def preflight_serving_export(
    spec: ServingExportSpec, repo_root: Path
) -> ServingExportPlan:
    """Local-only whole-export validation. Raises on the first violation; no remote I/O."""
    pins = _load_pins(spec, repo_root)

    actual = _enumerate_regular_files(spec.source_dir)
    expected = set(pins.files)
    extra = sorted(actual - expected)
    missing = sorted(expected - actual)
    if extra or missing:
        raise ServingExportError(
            f"export file set differs from pins: extra={extra} missing={missing}"
        )

    for rel_path in sorted(pins.files):
        item = pins.files[rel_path]
        try:
            data = _read_export_file(spec.source_dir, rel_path, spec.max_file_bytes)
        except ArchiveResourceLimitError as err:
            raise ArchiveResourceLimitError(
                f"{rel_path}: exceeds the {spec.max_file_bytes}-byte single-part limit"
            ) from err
        if len(data) != item.size_bytes:
            raise ServingExportError(f"{rel_path}: size differs from pin")
        if hashlib.sha256(data).hexdigest() != item.sha256:
            raise ServingExportError(f"{rel_path}: SHA-256 differs from pin")
        if item.role == "serving_rows_csv":
            if count_csv_data_rows(rel_path, data) != item.data_rows:
                raise ServingExportError(f"{rel_path}: data row count differs from pin")
        findings = scan_sensitive_content(rel_path, data)
        if findings:
            raise ServingExportError(
                f"sensitive content blocked export: {findings[0].describe()}"
            )

    return ServingExportPlan(
        spec=spec,
        files=tuple(pins.files[p] for p in sorted(pins.files)),
        environments=pins.environments,
        register_sha256=pins.register_sha256,
    )


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------


def _canonical_json(doc: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n"
    ).encode("ascii")


def build_serving_export_manifest(plan: ServingExportPlan) -> bytes:
    spec = plan.spec
    evidence = {
        "committed": {
            "kind": "committed",
            "evidence": spec.inventory_report,
            "evidence_sha256": spec.inventory_sha256,
        },
        "baseline": {
            "kind": "baseline",
            "established": "2026-12-21",
            "evidence": spec.integrity_report,
            "evidence_sha256": spec.integrity_sha256,
        },
    }
    doc: dict[str, Any] = {
        "schema": MANIFEST_SCHEMA,
        "export_id": spec.export_id,
        "export_date": spec.export_date,
        "is_release_bundle": False,
        "environments": plan.environments,
        "provenance": {
            "session_log": spec.session_log,
            "decision_log_entry": spec.decision_log_title,
            "disposition_register": spec.disposition_register,
            "disposition_register_sha256": plan.register_sha256,
        },
        "files": [
            {
                "relative_path": f.rel_path,
                "sha256": f.sha256,
                "size_bytes": f.size_bytes,
                "data_rows": f.data_rows,
                "environment": f.environment,
                "role": f.role,
                "blob_key": blob_key(f.sha256),
                "digest_provenance": evidence[f.provenance_kind],
            }
            for f in plan.files
        ],
    }
    return _canonical_json(doc)


def commit_marker_bytes(manifest_bytes: bytes) -> bytes:
    return f"{hashlib.sha256(manifest_bytes).hexdigest()}  {MANIFEST_NAME}\n".encode(
        "ascii"
    )


def sentinel_bytes(spec: ServingExportSpec) -> bytes:
    return _canonical_json(
        {
            "schema": SENTINEL_SCHEMA,
            "export_id": spec.export_id,
            "purpose": "lock probe",
        }
    )


# ---------------------------------------------------------------------------
# Preserve
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class PreserveReceipt:
    sentinel: str = ""
    lock_probe: str = ""
    blobs_created: int = 0
    blobs_verified_existing: int = 0
    manifest: str = ""
    commit_marker: str = ""
    manifest_sha256: str = ""
    keys: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "sentinel": self.sentinel,
            "lock_probe": self.lock_probe,
            "blobs_created": self.blobs_created,
            "blobs_verified_existing": self.blobs_verified_existing,
            "manifest": self.manifest,
            "commit_marker": self.commit_marker,
            "manifest_sha256": self.manifest_sha256,
            "keys": list(self.keys),
        }


def _content_type(rel_path: str) -> str:
    if rel_path.endswith(".csv"):
        return "text/csv"
    if rel_path.endswith(".json"):
        return "application/json"
    return "application/octet-stream"


def preserve_serving_export(
    plan: ServingExportPlan,
    writer: R2ArchiveStoreWriter,
    reader: R2ArchiveStoreReader,
) -> PreserveReceipt:
    """Upload the export in the fixed order sentinel, lock probe, blobs, manifest, marker."""
    spec = plan.spec
    receipt = PreserveReceipt()
    planned = set(plan.planned_keys())

    unexpected = sorted(set(reader.list_serving_export_keys(spec.export_id)) - planned)
    if unexpected:
        raise ArchiveIntegrityError(
            f"unexpected objects already under {spec.export_id}/: {unexpected}"
        )

    sentinel = sentinel_bytes(spec)
    sentinel_key = spec.key(SENTINEL_NAME)
    receipt.sentinel = writer.put_serving_export_object_once(
        sentinel_key,
        sentinel,
        hashlib.sha256(sentinel).hexdigest(),
        "application/json",
    )
    receipt.lock_probe = writer.probe_serving_export_lock(sentinel_key, sentinel)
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
        outcome = writer.put_serving_export_object_once(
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

    manifest = build_serving_export_manifest(plan)
    manifest_digest = hashlib.sha256(manifest).hexdigest()
    receipt.manifest = writer.put_serving_export_object_once(
        spec.key(MANIFEST_NAME), manifest, manifest_digest, "application/json"
    )
    marker = commit_marker_bytes(manifest)
    receipt.commit_marker = writer.put_serving_export_object_once(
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
    spec: ServingExportSpec, reader: R2ArchiveStoreReader
) -> tuple[bytes, dict[str, Any]]:
    """Read manifest.sha256 first (commit marker), then manifest.json, and check the digest."""
    try:
        marker = reader.read_serving_export_object(
            spec.key(COMMIT_MARKER_NAME), max_bytes=1024
        )
    except ArchiveNotFoundError as err:
        raise ServingExportError(
            f"export {spec.export_id} is incomplete: commit marker is absent"
        ) from err
    marker_match = re.fullmatch(rb"([0-9a-f]{64})  manifest\.json\n", marker)
    if marker_match is None:
        raise ArchiveIntegrityError("commit marker is malformed")
    manifest = reader.read_serving_export_object(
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


def _manifest_entries(doc: Mapping[str, Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in doc["files"]:
        if not isinstance(entry, dict):
            raise ArchiveIntegrityError("manifest file entry is not an object")
        rel = entry.get("relative_path")
        digest = entry.get("sha256")
        size = entry.get("size_bytes")
        if (
            not isinstance(rel, str)
            or not isinstance(digest, str)
            or not _SHA256_RE.fullmatch(digest)
            or not isinstance(size, int)
            or isinstance(size, bool)
            or entry.get("blob_key") != blob_key(digest)
        ):
            raise ArchiveIntegrityError("manifest file entry is malformed")
        validate_relative_posix_path(rel)  # rejects absolute paths and traversal
        if rel in seen:
            raise ArchiveIntegrityError(f"manifest repeats {rel!r}")
        seen.add(rel)
        entries.append(entry)
    return entries


def _download_blob(
    spec: ServingExportSpec, reader: R2ArchiveStoreReader, entry: Mapping[str, Any]
) -> bytes:
    data = reader.read_serving_export_object(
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


def verify_serving_export_readback(
    spec: ServingExportSpec, reader: R2ArchiveStoreReader, *, repo_root: Path
) -> dict[str, Any]:
    """Independently re-download and re-hash the whole export against manifest and pins."""
    manifest_bytes, doc = _read_committed_manifest(spec, reader)
    entries = _manifest_entries(doc)
    pins = _load_pins(spec, repo_root)

    by_path = {e["relative_path"]: e for e in entries}
    if set(by_path) != set(pins.files):
        raise ArchiveIntegrityError("manifest file set differs from the pin files")
    for rel, pin in pins.files.items():
        entry = by_path[rel]
        if entry["sha256"] != pin.sha256 or entry["size_bytes"] != pin.size_bytes:
            raise ArchiveIntegrityError(
                f"manifest digest or size for {rel!r} differs from pins"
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
    actual_keys = set(reader.list_serving_export_keys(spec.export_id))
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


def restore_serving_export(
    spec: ServingExportSpec, reader: R2ArchiveStoreReader, dest_dir: Path
) -> dict[str, Any]:
    """Rebuild the original tree under an empty dest_dir from remote blobs, byte-for-byte."""
    dest = dest_dir.resolve()
    source = spec.source_dir.resolve()
    if dest == source or dest.is_relative_to(source) or source.is_relative_to(dest):
        raise ArchivePathSafetyError("restore destination overlaps the original export")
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
        restored = _enumerate_regular_files(dest)
        if restored != {e["relative_path"] for e in entries}:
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

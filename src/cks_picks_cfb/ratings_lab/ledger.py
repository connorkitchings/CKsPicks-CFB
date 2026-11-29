"""Hash-chained, create-once experiment ledger for the offseason 2027 protocol."""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from botocore.exceptions import ClientError

from .artifacts import ROOT, ResearchArtifact, ResearchStorage, canonical_json, sha256

SCHEMA_VERSION = "research_ledger_entry_v1"
PROTOCOL_PATH = "conf/research/offseason_2027/protocol.yaml"
REPO_ROOT = Path(__file__).resolve().parents[3]
_COMMIT_RE = re.compile(r"[0-9a-f]{40}")
_MISSING_CODES = {"NoSuchKey", "404", "NotFound"}

ProtocolReader = Callable[[str], bytes]


@dataclass(frozen=True)
class LedgerEntry:
    run_id: str
    commit: str
    protocol_hash: str
    family: str
    arm: str
    look_count: int
    protocol_id: str
    metadata: dict[str, Any] | None = None


def git_protocol_reader(commit: str) -> bytes:
    """Return the raw protocol.yaml bytes at `commit` via `git show`."""
    return subprocess.run(
        ["git", "show", f"{commit}:{PROTOCOL_PATH}"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
    ).stdout


def required_fields() -> list[str]:
    """Ledger field names declared in protocol.yaml, read at call time."""
    protocol = yaml.safe_load((REPO_ROOT / PROTOCOL_PATH).read_bytes())
    return list(protocol["ledger"]["fields"])


def _key(protocol_id: str, look_count: int) -> str:
    return f"{ROOT}ledger/{protocol_id}/{look_count:06d}.json"


def _is_missing(exc: BaseException) -> bool:
    if isinstance(exc, FileNotFoundError):
        return True
    if isinstance(exc, ClientError):
        code = str(exc.response.get("Error", {}).get("Code", ""))
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        return code in _MISSING_CODES or status == 404
    return False


def _read_chain(
    storage: ResearchStorage, protocol_id: str
) -> list[tuple[dict[str, Any], str]]:
    """Read entries 1..n until the first missing key; verify schema and chain."""
    chain: list[tuple[dict[str, Any], str]] = []
    previous: str | None = None
    while True:
        look = len(chain) + 1
        key = _key(protocol_id, look)
        try:
            data = storage.output.read(key)
        except (FileNotFoundError, ClientError) as exc:
            if _is_missing(exc):
                return chain
            raise
        payload = json.loads(data)
        if (
            payload.get("schema_version") != SCHEMA_VERSION
            or payload.get("protocol_id") != protocol_id
            or payload.get("look_count") != look
        ):
            raise ValueError(f"ledger entry malformed or misplaced: {key}")
        if payload.get("previous_entry_sha256") != previous:
            raise ValueError(f"ledger hash chain broken at look {look}")
        previous = sha256(data)
        chain.append((payload, previous))


def _validate(entry: LedgerEntry, reader: ProtocolReader) -> None:
    for name in ("run_id", "family", "arm"):
        value = getattr(entry, name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"ledger {name} must be a non-empty string")
    if not isinstance(entry.commit, str) or not _COMMIT_RE.fullmatch(entry.commit):
        raise ValueError("ledger commit must be a 40-hex SHA")
    if isinstance(entry.look_count, bool) or not isinstance(entry.look_count, int):
        raise ValueError("ledger look_count must be an integer")
    if entry.metadata is not None and not isinstance(entry.metadata, dict):
        raise ValueError("ledger metadata must be an object")
    protocol_bytes = reader(entry.commit)
    if not entry.protocol_hash or entry.protocol_hash != sha256(protocol_bytes):
        raise ValueError("ledger protocol_hash does not match protocol.yaml at commit")
    protocol = yaml.safe_load(protocol_bytes)
    if not isinstance(protocol, dict) or (
        protocol.get("protocol_id") != entry.protocol_id
    ):
        raise ValueError("ledger protocol_id does not match protocol.yaml at commit")


def append(
    storage: ResearchStorage,
    entry: LedgerEntry,
    *,
    protocol_reader: ProtocolReader = git_protocol_reader,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> ResearchArtifact:
    """Verify the chain and write the next look; raises on any refusal."""
    _validate(entry, protocol_reader)
    chain = _read_chain(storage, entry.protocol_id)
    expected = len(chain) + 1
    if entry.look_count != expected:
        raise ValueError(
            f"ledger look_count {entry.look_count} must equal next look {expected}"
        )
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "run_id": entry.run_id,
        "commit": entry.commit,
        "protocol_hash": entry.protocol_hash,
        "family": entry.family,
        "arm": entry.arm,
        "look_count": entry.look_count,
        "protocol_id": entry.protocol_id,
        "recorded_at": now().astimezone(UTC).isoformat(),
        "previous_entry_sha256": chain[-1][1] if chain else None,
    }
    if entry.metadata is not None:
        payload["metadata"] = entry.metadata
    # create-once: a concurrent writer of the same look raises ValueError.
    return storage.write(
        key=_key(entry.protocol_id, entry.look_count), data=canonical_json(payload)
    )


def read_all(storage: ResearchStorage, protocol_id: str) -> list[dict[str, Any]]:
    """Return the verified chain of entry payloads, oldest first."""
    return [payload for payload, _ in _read_chain(storage, protocol_id)]


def export_jsonl(storage: ResearchStorage, protocol_id: str) -> str:
    """Derived JSONL view of the verified chain; never the source of truth."""
    return "".join(
        canonical_json(payload).decode() + "\n"
        for payload in read_all(storage, protocol_id)
    )

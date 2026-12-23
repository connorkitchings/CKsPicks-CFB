"""Read-only lake reader for the game coverage inventory (Amendment A1, items 2 and 12).

Guarantees
----------
* No write method exists anywhere in this module. The boto3 client is wrapped in
  ``_ReadOnlyClient``, which exposes only ``head_object``, ``list_objects_v2`` and
  ``get_object``.
* Every GET (bounded read, streamed hash, ``read_bytes``) goes through the single choke
  point ``LakeReader._guarded_get``: strict URI parse, authorized-bucket check, deny-set
  check, and only then ``get_object``. HEAD and List never GET, so they remain allowed on
  held objects (E2) but still require an authorized bucket.
* Deny set: loaded from the rebuild inventory JSON and re-hashed against a pinned SHA-256.
  A missing, unreadable, mismatched or unparseable file yields an *unavailable* deny set
  (``load_deny_set`` never raises); every GET then raises ``CoverageSourceError`` with the
  recorded reason (``lake_deny_set_unavailable`` or ``lake_deny_set_mismatch``).

Deny-set extraction rule (``rebuild-inventory-2026-12-21.json``)
----------------------------------------------------------------
For every release under ``releases``:

* ``revision_pins[*].uri`` and ``model_pins[*].uri`` (every status, outcome-bearing or not);
* for each of those pins whose ``source`` holds ``<label>:<key>``, the ``<key>`` part when it
  contains ``/`` (``git:<sha>`` sources are ignored);
* ``market.quote_version`` -> ``lake/silver/dataset=market_quotes/version=<v>/data.parquet``.

The inventory records keys without a bucket, so held keys are stored as bare keys and match
in *every* authorized bucket (conservative: a same-named key in another bucket is refused).
Matching is exact and case-sensitive on the strictly parsed key.

Snapshots (item 12)
-------------------
``snapshot_for_run`` covers prefixes plus every object touched so far. Keys in the after
snapshot that the before snapshot never covered (not listed by a complete before prefix and
not HEADed) are reported as ``not_in_before`` instead of being hidden or called "added".
Snapshot and diff output is JSON-serialisable, sorted, and carries no local paths or secrets.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cks_picks_cfb.season.archive.coverage_sources import CoverageSourceError

REBUILD_INVENTORY_SHA256 = (
    "a5b6d4828f11e6fcc32ed5bfab27af86019bc4df4663b8aba8bcda47d4405459"
)
REBUILD_INVENTORY_PATH = (
    Path(__file__).resolve().parents[4]
    / "docs/plans/2026-12-21/evidence/rebuild-inventory-2026-12-21.json"
)
DEFAULT_MAX_BYTES = 256 * 1024 * 1024
_CHUNK = 1024 * 1024
_SCHEMES = ("s3", "r2")
_BUCKET_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*)://")
_ENCODED_ESCAPE_RE = re.compile(r"%(2e|2f|5c)", re.IGNORECASE)
_MARKET_QUOTES_KEY = "lake/silver/dataset=market_quotes/version={}/data.parquet"
_NOT_FOUND_CODES = {"404", "NoSuchKey", "NotFound"}


def _fail(reason: str) -> CoverageSourceError:
    return CoverageSourceError(reason)


# ------------------------------------------------------------------------------ URI parsing


def parse_lake_uri(uri: str, *, prefix: bool = False) -> tuple[str, str]:
    """Strictly parse ``s3://bucket/key`` or ``r2://bucket/key`` into ``(bucket, key)``.

    With ``prefix=True`` (used by listing) the key may be empty or end with one ``/``.
    """
    if not isinstance(uri, str) or not uri or uri != uri.strip():
        raise _fail("lake_uri_malformed")
    if any(ord(c) < 32 or ord(c) == 127 for c in uri) or "\\" in uri:
        raise _fail("lake_uri_relative_escape")
    if _ENCODED_ESCAPE_RE.search(uri):
        raise _fail("lake_uri_relative_escape")
    match = _SCHEME_RE.match(uri)
    if match is None:
        raise _fail("lake_uri_malformed")
    if (
        match.group(1) not in _SCHEMES
    ):  # unknown scheme or uppercase / mixed-case tricks
        raise _fail("lake_uri_scheme_ambiguous")
    rest = uri[match.end() :]
    if "://" in rest or "?" in uri or "#" in uri:
        raise _fail("lake_uri_scheme_ambiguous")
    bucket, sep, key = rest.partition("/")
    if "@" in bucket or ":" in bucket:  # userinfo or port
        raise _fail("lake_uri_scheme_ambiguous")
    if not _BUCKET_RE.match(bucket):
        raise _fail("lake_uri_bucket_ambiguous")
    if not sep:
        if prefix:
            return bucket, ""
        raise _fail("lake_uri_malformed")
    if key == bucket or key.startswith(bucket + "/"):  # bucket in host and in path
        raise _fail("lake_uri_bucket_ambiguous")
    if prefix and key == "":
        return bucket, ""
    segments = key[:-1].split("/") if prefix and key.endswith("/") else key.split("/")
    if not key or any(seg in ("", ".", "..") for seg in segments):
        raise _fail("lake_uri_relative_escape" if key else "lake_uri_malformed")
    return bucket, key


def canonical_uri(bucket: str, key: str) -> str:
    return f"s3://{bucket}/{key}"


# ------------------------------------------------------------------------------ deny set


class DenySet:
    """Frozen set of held object keys (bare keys; matched in every authorized bucket)."""

    __slots__ = ("_keys", "_unavailable_reason")

    def __init__(
        self, keys: Iterable[str] = (), *, unavailable_reason: str | None = None
    ):
        self._keys = frozenset(keys)
        self._unavailable_reason = unavailable_reason

    @classmethod
    def unavailable(cls, reason: str) -> DenySet:
        return cls((), unavailable_reason=reason)

    @property
    def unavailable_reason(self) -> str | None:
        return self._unavailable_reason

    @property
    def keys(self) -> frozenset[str]:
        return self._keys

    def __len__(self) -> int:
        return len(self._keys)

    def __contains__(self, uri: object) -> bool:
        if not isinstance(uri, str):
            return False
        if "://" not in uri:
            return uri in self._keys
        try:
            _, key = parse_lake_uri(uri)
        except CoverageSourceError:
            return False
        return key in self._keys


class UnavailableDenySet(DenySet):
    """Returned by ``load_deny_set`` on any failure; every GET is refused with ``reason``."""

    def __init__(self, reason: str):
        super().__init__((), unavailable_reason=reason)


def _extract_held_keys(doc: Mapping[str, Any]) -> frozenset[str]:
    keys: set[str] = set()
    for release in doc["releases"].values():
        for pins_name in ("revision_pins", "model_pins"):
            for pin in release[pins_name]:
                if isinstance(pin.get("uri"), str):
                    keys.add(pin["uri"])
                source = pin.get("source")
                if isinstance(source, str) and ":" in source:
                    tail = source.split(":", 1)[1]
                    if "/" in tail:
                        keys.add(tail)
        version = (release.get("market") or {}).get("quote_version")
        if isinstance(version, str) and version:
            keys.add(_MARKET_QUOTES_KEY.format(version))
    return frozenset(keys)


def load_deny_set(
    path: Path | str = REBUILD_INVENTORY_PATH,
    pinned_sha256: str = REBUILD_INVENTORY_SHA256,
) -> DenySet:
    """Load held keys; never raises. Failure returns an ``UnavailableDenySet``."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return UnavailableDenySet("lake_deny_set_unavailable")
    if hashlib.sha256(data).hexdigest() != pinned_sha256:
        return UnavailableDenySet("lake_deny_set_mismatch")
    try:
        keys = _extract_held_keys(json.loads(data))
    except (ValueError, KeyError, TypeError, AttributeError):
        return UnavailableDenySet("lake_deny_set_unavailable")
    if not keys:
        return UnavailableDenySet("lake_deny_set_unavailable")
    return DenySet(keys)


# ------------------------------------------------------------------------------ data types


@dataclass(frozen=True)
class ObjectMeta:
    uri: str
    bucket: str
    key: str
    size: int
    etag: str | None
    last_modified: str | None

    def to_json(self) -> dict[str, Any]:
        return {
            "uri": self.uri,
            "size": self.size,
            "etag": self.etag,
            "last_modified": self.last_modified,
        }


@dataclass(frozen=True)
class AccessRecord:
    uri: str
    op: str  # head | list | get
    ok: bool
    reason: str = ""

    def to_json(self) -> dict[str, Any]:
        return {"uri": self.uri, "op": self.op, "ok": self.ok, "reason": self.reason}


class _ReadOnlyClient:
    """Exposes only the three read calls of an S3 client."""

    __slots__ = ("_c",)

    def __init__(self, client: Any) -> None:
        self._c = client

    def head_object(self, **kw: Any) -> Any:
        return self._c.head_object(**kw)

    def list_objects_v2(self, **kw: Any) -> Any:
        return self._c.list_objects_v2(**kw)

    def get_object(self, **kw: Any) -> Any:
        return self._c.get_object(**kw)


def _error_code(exc: BaseException) -> str:
    response = getattr(exc, "response", None)
    if isinstance(response, Mapping):
        err = response.get("Error") or {}
        code = str(err.get("Code", ""))
        status = (response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
        if code:
            return code
        if status is not None:
            return str(status)
    return ""


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _meta(bucket: str, key: str, size: Any, etag: Any, modified: Any) -> ObjectMeta:
    return ObjectMeta(
        uri=canonical_uri(bucket, key),
        bucket=bucket,
        key=key,
        size=int(size or 0),
        etag=str(etag) if etag is not None else None,
        last_modified=_iso(modified),
    )


# ------------------------------------------------------------------------------ reader


class LakeReader:
    """Read-only lake access: HEAD, List, bounded GET, streamed SHA-256."""

    def __init__(
        self,
        client: Any,
        buckets: Mapping[str, str],
        deny_set: DenySet,
        *,
        default_max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        allowed = set(buckets.values())
        if not allowed or any(
            not isinstance(b, str) or not _BUCKET_RE.match(b) for b in allowed
        ):
            raise _fail("lake_bucket_config_invalid")
        if default_max_bytes <= 0:
            raise _fail("lake_bucket_config_invalid")
        self._client = _ReadOnlyClient(client)
        self._branch_buckets = dict(buckets)
        self._allowed = frozenset(allowed)
        self._deny = deny_set
        self._default_max_bytes = default_max_bytes
        self._log: list[AccessRecord] = []
        self._suspended = False

    # -- bookkeeping
    @property
    def authorized_buckets(self) -> frozenset[str]:
        return self._allowed

    def accessed_objects(self) -> list[AccessRecord]:
        """Every touch (including refused ones) in call order."""
        return list(self._log)

    def accessed_object_uris(self) -> list[str]:
        """Sorted canonical URIs of objects successfully HEADed or read (not listings)."""
        return sorted(
            {
                r.uri
                for r in self._log
                if r.ok and r.op in ("head", "get") and "://" in r.uri
            }
        )

    @contextlib.contextmanager
    def untracked(self) -> Iterator[None]:
        """Do not log operations inside the block (used by snapshot helpers)."""
        previous, self._suspended = self._suspended, True
        try:
            yield
        finally:
            self._suspended = previous

    def _record(self, uri: str, op: str, ok: bool, reason: str = "") -> None:
        if not self._suspended:
            self._log.append(AccessRecord(uri, op, ok, reason))

    def _resolve(
        self, uri: str, op: str, *, prefix: bool = False
    ) -> tuple[str, str, str]:
        try:
            bucket, key = parse_lake_uri(uri, prefix=prefix)
            if bucket not in self._allowed:
                raise _fail("lake_bucket_not_allowed")
        except CoverageSourceError as err:
            self._record(
                uri if isinstance(uri, str) else "<non-string>", op, False, str(err)
            )
            raise
        return bucket, key, canonical_uri(bucket, key)

    # -- HEAD / List
    def head(self, uri: str) -> ObjectMeta | None:
        bucket, key, canon = self._resolve(uri, "head")
        try:
            resp = self._client.head_object(Bucket=bucket, Key=key)
        except Exception as exc:  # noqa: BLE001 - classified below
            if _error_code(exc) in _NOT_FOUND_CODES:
                self._record(canon, "head", True, "absent")
                return None
            self._record(canon, "head", False, "lake_head_failed")
            raise _fail("lake_head_failed") from None
        self._record(canon, "head", True)
        return _meta(
            bucket,
            key,
            resp.get("ContentLength"),
            resp.get("ETag"),
            resp.get("LastModified"),
        )

    def list(self, uri_prefix: str) -> tuple[list[ObjectMeta], bool]:
        """Paginated listing (metadata only); ``complete`` is False on error or truncation."""
        bucket, prefix, canon = self._resolve(uri_prefix, "list", prefix=True)
        canon = f"s3://{bucket}/{prefix}"
        found: list[ObjectMeta] = []
        token: str | None = None
        complete = True
        for _ in range(100_000):
            kwargs: dict[str, Any] = {"Bucket": bucket, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            try:
                resp = self._client.list_objects_v2(**kwargs)
            except Exception:  # noqa: BLE001
                complete = False
                break
            for item in resp.get("Contents") or []:
                found.append(
                    _meta(
                        bucket,
                        item["Key"],
                        item.get("Size"),
                        item.get("ETag"),
                        item.get("LastModified"),
                    )
                )
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
            if not token:
                complete = False
                break
        else:
            complete = False
        self._record(
            canon, "list", complete, "" if complete else "lake_list_incomplete"
        )
        found.sort(key=lambda m: m.uri)
        return found, complete

    # -- the single GET choke point
    def _guarded_get(self, uri: str) -> Any:
        bucket, key, canon = self._resolve(uri, "get")
        reason = self._deny.unavailable_reason
        if reason is not None:
            self._record(canon, "get", False, reason)
            raise _fail(reason)
        if key in self._deny.keys:
            self._record(canon, "get", False, "lake_object_held")
            raise _fail("lake_object_held")
        try:
            response = self._client.get_object(Bucket=bucket, Key=key)
        except Exception:  # noqa: BLE001
            self._record(canon, "get", False, "lake_get_failed")
            raise _fail("lake_get_failed") from None
        self._record(canon, "get", True)
        return response

    @staticmethod
    def _close(body: Any) -> None:
        close = getattr(body, "close", None)
        if callable(close):
            close()

    def get_bounded(self, uri: str, max_bytes: int) -> bytes:
        response = self._guarded_get(uri)
        body = response["Body"]
        try:
            length = response.get("ContentLength")
            if length is not None and int(length) > max_bytes:
                raise _fail("lake_get_too_large")
            data = body.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise _fail("lake_get_too_large")
            return bytes(data)
        finally:
            self._close(body)

    def read_bytes(self, uri: str) -> bytes:
        """Duck-typed adapter entry point (lake adapters call ``read_bytes(uri)``)."""
        return self.get_bounded(uri, self._default_max_bytes)

    def stream_sha256(self, uri: str) -> tuple[str, int]:
        """Chunked SHA-256 of the raw bytes (never decoded) and byte count."""
        response = self._guarded_get(uri)
        body = response["Body"]
        digest = hashlib.sha256()
        total = 0
        try:
            while chunk := body.read(_CHUNK):
                digest.update(chunk)
                total += len(chunk)
        finally:
            self._close(body)
        return digest.hexdigest(), total


# ------------------------------------------------------------------------------ snapshots


@dataclass(frozen=True)
class LakeSnapshot:
    objects: Mapping[str, ObjectMeta | None]  # uri -> meta; None = HEAD said absent
    prefixes_complete: Mapping[str, bool]  # prefix uri -> listing was complete

    def to_json(self) -> dict[str, Any]:
        return {
            "objects": {
                u: (m.to_json() if m else None) for u, m in sorted(self.objects.items())
            },
            "prefixes_complete": dict(sorted(self.prefixes_complete.items())),
        }


@dataclass(frozen=True)
class SnapshotDiff:
    added: tuple[str, ...]
    removed: tuple[str, ...]
    changed: tuple[tuple[str, tuple[str, ...]], ...]  # (uri, changed fields)
    not_in_before: tuple[str, ...]
    incomplete: tuple[str, ...]

    @property
    def clean(self) -> bool:
        return not (self.added or self.removed or self.changed or self.incomplete)

    def to_json(self) -> dict[str, Any]:
        return {
            "added": list(self.added),
            "removed": list(self.removed),
            "changed": [{"uri": u, "fields": list(f)} for u, f in self.changed],
            "not_in_before": list(self.not_in_before),
            "incomplete": list(self.incomplete),
            "clean": self.clean,
        }


def _canon(uri: str) -> str:
    bucket, key = parse_lake_uri(uri)
    return canonical_uri(bucket, key)


def _canon_prefix(uri: str) -> str:
    bucket, key = parse_lake_uri(uri, prefix=True)
    return canonical_uri(bucket, key)


def _build(
    reader: LakeReader, prefixes: Iterable[str], uris: Iterable[str]
) -> LakeSnapshot:
    objects: dict[str, ObjectMeta | None] = {}
    complete: dict[str, bool] = {}
    with reader.untracked():
        for prefix in sorted({_canon_prefix(p) for p in prefixes}):
            listed, ok = reader.list(prefix)
            complete[prefix] = ok
            objects.update({m.uri: m for m in listed})
        for uri in sorted({_canon(u) for u in uris}):
            if uri not in objects:
                objects[uri] = reader.head(uri)
    return LakeSnapshot(objects, complete)


def snapshot_prefixes(reader: LakeReader, prefixes: Iterable[str]) -> LakeSnapshot:
    return _build(reader, prefixes, ())


def snapshot_objects(reader: LakeReader, uris: Iterable[str]) -> LakeSnapshot:
    return _build(reader, (), uris)


def snapshot_for_run(
    reader: LakeReader, prefixes: Iterable[str], extra_uris: Iterable[str] = ()
) -> LakeSnapshot:
    """Prefixes + ``extra_uris`` + every object the reader has touched so far."""
    return _build(reader, prefixes, [*extra_uris, *reader.accessed_object_uris()])


def _covered(uri: str, snap: LakeSnapshot) -> bool:
    return any(ok and uri.startswith(p) for p, ok in snap.prefixes_complete.items())


def diff_snapshots(before: LakeSnapshot, after: LakeSnapshot) -> SnapshotDiff:
    added: list[str] = []
    removed: list[str] = []
    changed: list[tuple[str, tuple[str, ...]]] = []
    not_in_before: list[str] = []
    for uri, meta in sorted(after.objects.items()):
        if meta is None:
            continue
        if uri not in before.objects:
            (added if _covered(uri, before) else not_in_before).append(uri)
            continue
        prev = before.objects[uri]
        if prev is None:
            added.append(uri)
            continue
        fields = tuple(
            f
            for f in ("size", "etag", "last_modified")
            if getattr(prev, f) != getattr(meta, f)
        )
        if fields:
            changed.append((uri, fields))
    for uri, meta in sorted(before.objects.items()):
        if meta is None:
            continue
        if uri in after.objects:
            if after.objects[uri] is None:
                removed.append(uri)
        elif _covered(uri, after):
            removed.append(uri)
    incomplete = sorted(
        [f"before:{p}" for p, ok in before.prefixes_complete.items() if not ok]
        + [f"after:{p}" for p, ok in after.prefixes_complete.items() if not ok]
    )
    return SnapshotDiff(
        tuple(added),
        tuple(removed),
        tuple(changed),
        tuple(not_in_before),
        tuple(incomplete),
    )


# ------------------------------------------------------------------------------ client


def build_lake_client(env: Mapping[str, str]) -> Any:
    """Hermetic read-only boto3 client from ``CFB_R2_LAKE_READ_*`` only."""
    account = env.get("CFB_R2_LAKE_READ_ACCOUNT_ID", "")
    access = env.get("CFB_R2_LAKE_READ_ACCESS_KEY", "")
    secret = env.get("CFB_R2_LAKE_READ_SECRET_KEY", "")
    if not (account and access and secret):
        raise _fail("lake_credentials_missing")
    if not re.fullmatch(r"[A-Za-z0-9]+", account):
        raise _fail("lake_credentials_missing")
    import botocore.session  # lazy: keep import light
    from botocore.config import Config

    from cks_picks_cfb.season.archive.r2_store import _check_botocore_min_version

    _check_botocore_min_version()
    session = botocore.session.Session(
        session_vars={
            "profile": (None, None, None, None),
            "config_file": (None, None, "/dev/null", None),
            "credentials_file": (None, None, "/dev/null", None),
        }
    )
    cfg = Config(
        region_name="auto",
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
        connect_timeout=10,
        read_timeout=60,
        retries={"total_max_attempts": 1, "mode": "standard"},
    )
    client = session.create_client(
        "s3",
        endpoint_url=f"https://{account}.r2.cloudflarestorage.com",
        aws_access_key_id=access,
        aws_secret_access_key=secret,
        aws_session_token=None,
        verify=True,
        config=cfg,
    )
    return _ReadOnlyClient(client)

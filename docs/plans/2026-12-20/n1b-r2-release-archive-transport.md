# N1b: Cloudflare R2 Archive Transport and Immutable Publication Rehearsal

- **Status:** Implemented (Phase 1 offline Tasks 1–4 and Task 5 standard live synthetic R2 rehearsal complete; optional Bucket Lock 409 experiment deferred to a separate follow-up)
- **Created:** 2026-12-20
- **Planner:** Sol (with Carbon High independent architectural review)
- **Approval source:** Owner approved dedicated archive bucket `cks-picks-cfb-archive`, two-phase execution boundary (offline Tasks 1–4 authorized; live Task 5 separately gated), stacked branch `infra/n1b-r2-release-archive` off `9acaa719`, optional Bucket Lock rehearsal experiment design, pre-N1b N1a hardening fixes, and Refinements A–G in chat on 2026-12-20; owner authorized Task 5 standard unlocked live synthetic R2 rehearsal on 2026-12-20.
- **Implementation log:** `session_logs/2026-12-20/n1b-02-implement-r2-release-archive.md` (offline Phase 1) and `session_logs/2026-12-20/n1b-03-live-r2-rehearsal.md` (live Task 5 rehearsal + receipt `session_logs/2026-12-20/n1b-03-live-rehearsal-receipt.json`; planning log at `session_logs/2026-12-20/n1b-01-plan-r2-release-archive.md`)
- **Commit policy:** Separate plan commit on isolated branch `infra/n1b-r2-release-archive` (stacked off `9acaa719` inside `.worktrees/n1a-local-release-archive`, preserving `infra/n1a-local-release-archive` at `9acaa719`) before implementation; commit offline implementation locally on `infra/n1b-r2-release-archive` as tasks complete. Do not merge into `dev` while concurrent V6 research is active; do not push.

## Goal and acceptance

Build a dedicated, zero-cache, fail-closed Cloudflare R2 transport (`R2ArchiveStoreReader` and `R2ArchiveStoreWriter`) and synthetic immutable publication rehearsal harness on top of the `N1a` archive package (`src/cks_picks_cfb/season/archive/`), proving write-once conditional publication, strict reader/writer credential and prefix isolation, ambiguous-write and conflict recovery, orphan accounting, operational observability, and independent anchored byte-exact recovery—verified offline via a hermetic fault-injecting S3/R2 simulator (Tasks 1–4) and ready for a separately authorized live synthetic rehearsal (Task 5).

`N1b` is the second bounded increment of the infrastructure `N1`/`N2` roadmap:

- `N1a`: Local archive construction, identity, verification, and recovery ([contract](../2026-12-19/n1a-local-release-archive.md), Implemented at `9acaa719`).
- `N1b`: R2 transport and immutable publication rehearsal (this contract).
- `N1c`: Isolated disposable PostgreSQL restoration and serving-state equivalence.
- `N1d`: Historical release inventory and backfill.
- `N1e`: Weekly automation integration.
- `N2`: Storage residency, retention, and supported pruning.

**Capability and downstream recovery boundary (Refinement G):**

- `N1b` preserves exact `N1a` capabilities (`EXACT_PREPARED_PRESERVATION`, `SERVING_PAYLOAD_VERIFIED`) extended across durable Cloudflare R2 object storage. `N1b` proves immutable R2 publication and byte-exact artifact recovery **only**.
- `N1b` does **not** prove PostgreSQL restoration, Neon serving-state equivalence, activation/rollback eligibility, or safe Neon pruning eligibility. `N1c` must independently establish disposable PostgreSQL restoration and `season/release.py` readback equivalence before any archive-dependent Neon pruning (`N2`) is authorized.
- All `N1a` five-level identity, three-way provenance (Class A/B/C), bounded streaming verification, two-tier trust-anchor, and byte-exact recovery contracts remain strictly preserved.

**Offline implementation (Tasks 1–4) is complete only when every item below holds:**

1. **Zero cloud, database, or research mutations:** No live R2 calls, no Neon connections, no migrations, no backfills, no edits to `dev`, Claude's V6 research, `docs/status.md`, `docs/plans/index.md`, `mkdocs.yml`, `Makefile`, `pyproject.toml`, or existing production modules outside `src/cks_picks_cfb/season/archive/`, `scripts/ops/rehearse_r2_archive.py`, and `tests/`.
2. **N1a pre-R2 hardening complete (Task 1):**
   - `ArchiveStoreReader.open_scratch_file()` never mutates `<store_root>/blobs/.staging` and never leaks `/tmp` directories even when callers do not use context-manager/close patterns.
   - `create_prepared_archive()` performs a read-only `scientific-identity.json` pre-flight check before Step 1 blob uploads while retaining Step 2 atomic write-once claiming for simultaneous races.
   - `bind_release_to_bundle()` performs unconditional post-publish readback asserting both parsed `ReleaseBindingRecord` equality and exact canonical byte equality.
   - `codecs.py:decompress_stream()` deterministically closes generator/iterator `compressed_chunks` across its entire body in `finally:`.
3. **Hermetic R2 transport with strict conditional immutability (Task 2):**
   - Dedicated `r2_store.py` (never importing or wrapping `data/storage/r2.py:R2Storage`); zero local disk/memory caching; zero `DeleteObject`/`DeleteObjects` calls anywhere.
   - Hermetic `botocore.session.Session` (immune to ambient `AWS_PROFILE`/`~/.aws/config`), `s3={"addressing_style": "path"}`, `verify=True`, runtime check `botocore >= 1.36.0`, `request_checksum_calculation="when_required"`, `response_checksum_validation="when_required"`, `retries={"total_max_attempts": 1, "mode": "standard"}`.
   - Application-owned `R2RetryPolicy` with symbolic `Error.Code`-first classification, explicit `IncompleteReadError` retry + `SSLError` exclusion, stateless `os.pread` upload retries, whole-object restart on `read_*_bytes`, pre-first-yield retry only on `stream_blob`, and `ETag` presence verification.
   - Full 4-state ambiguous-write resolution, split `409` handling (`ObjectLockedByBucketPolicy` vs. retryable `ConditionalRequestConflict`/`OperationAborted`), and unconditional `AbortMultipartUpload` cleanup in `finally:` without masking primary exceptions.
4. **Strict credential, bucket, endpoint, and namespace isolation (Tasks 2 & 4):**
   - Separate `R2ArchiveStoreReader` (`CFB_R2_ARCHIVE_READ_*`) and `R2ArchiveStoreWriter` (`CFB_R2_ARCHIVE_WRITE_*`) with zero fallback to `CFB_R2_*`, `CFB_R2_PREVIEW_*`, or `CFB_R2_SOURCE_*`.
   - `validate_reader_writer_pair()` enforces identical `(account_id, endpoint_url, bucket, prefix, mode)` and strictly distinct credentials (plus non-overlap with active lake credentials and denylisted lake buckets).
   - `R2ArchiveConfig` redacts secrets via `field(repr=False)`, enforces exact `re.fullmatch` endpoint and namespace patterns, and defaults/pins bucket `cks-picks-cfb-archive`.
   - `scripts/ops/rehearse_r2_archive.py` is structurally hardcoded to `mode="rehearsal"` and incapable of targeting `archives/season-releases/v1`.
5. **Independent anchored verification, orphan diagnostics, and observability (Tasks 2–4):**
   - `build_local_candidate_anchor()` derives `TrustedArchiveAnchor` strictly from the original local candidate (never from remote archive metadata).
   - Independent reader verification uses a fresh reader client, separate credentials, zero writer cache, and clean scratch space, exercising `resolve_run_bundle`, `verify_archive_bundle`, `read_release_binding_bytes`, `extract_archive_bundle`, and byte-for-byte comparison.
   - `audit_archive_orphans(reader)` quantifies unreferenced blobs, uncommitted manifests, and uncommitted run claims using read-only `ListObjectsV2`/`GetObject` only (zero deletion/GC, zero `ListMultipartUploads`).
   - `R2TransportMetrics` and sanitized rehearsal JSON receipts record every required operational metric without emitting secrets.
6. **Full offline validation pass (Tasks 1–4):** All existing `N1a` tests (`tests/test_season_archive_local.py`), all new offline fake-R2/fault-injection/rehearsal tests (`tests/test_season_archive_r2.py`), related pure season tests, Ruff check/format, `contracts/validation.py`, quality registry, `mkdocs build --strict`, and `git diff --check` pass cleanly.
7. **Live rehearsal remains separately gated (Task 5):** No live R2 requests run until the owner provisions `cks-picks-cfb-archive` plus bucket-scoped reader/writer tokens and explicitly authorizes Task 5 execution.

## Baseline and constraints

- **Inspected baseline:** Commit `9acaa719` (`infra/n1a-local-release-archive`) in isolated worktree `.worktrees/n1a-local-release-archive`. New stacked branch `infra/n1b-r2-release-archive` created directly off `9acaa719`, preserving `infra/n1a-local-release-archive` untouched.
- **Parallel-agent isolation:** Main worktree (`dev` at `49b90d3e`) and `.worktrees/claude-e2-look13-headline-loader` hold active Claude V6 research. Do not touch the main worktree, any other worktree, `docs/status.md`, `docs/plans/index.md`, `mkdocs.yml`, `Makefile`, `pyproject.toml`, or any file outside `src/cks_picks_cfb/season/archive/`, `scripts/ops/rehearse_r2_archive.py`, `tests/`, `docs/plans/2026-12-20/`, and `session_logs/2026-12-20/`.
- **Runtime dependency baseline:** Locked workspace environment provides `boto3 1.42.48` / `botocore 1.42.48` (Python 3.12). Do not modify `pyproject.toml` or `uv.lock`; assert `botocore >= 1.36.0` at R2 client construction time.
- **No `R2Storage` coupling:** `src/cks_picks_cfb/data/storage/r2.py` (`R2Storage`) allows unconditional overwrites, `delete_object`, local/memory caching, unbounded `Body.read()`, and silent `head_object` error suppression. `N1b` must never import, subclass, or wrap `R2Storage`.
- **Two-phase authorization gate:**
  - **Phase 1 (Authorized for next Terra session):** Tasks 1–4 exclusively offline using synthetic fixtures (`tests/season_archive_fixtures.py`) and an in-memory fault-injecting S3/R2 simulator.
  - **Phase 2 (Requires separate explicit owner authorization):** Task 5 live synthetic rehearsal against `cks-picks-cfb-archive` under `rehearsal/n1b/<run_id>` (and optional short-lived `rehearsal-locked/n1b/<run_id>` Bucket Lock probe).

### Architectural specifications

#### 1. Task 1 — Pre-N1b N1a hardening (surgical, 100% N1a-compatible)

1. **New typed exceptions in `errors.py`:**
   - `ArchiveAuthError(SeasonArchiveError)`: R2/S3 authentication or authorization refusal (`401`, `403`, `AccessDenied`, `InvalidAccessKeyId`, `SignatureDoesNotMatch`, `ExpiredToken`, `AccountProblem`). Never retried and never translated to `False`.
   - `ArchiveTransportError(SeasonArchiveError)`: Remote transport/protocol failure carrying structured attributes `operation: str`, `key: str | None`, `attempts: int`, `status_code: int | None`, `error_code: str | None`, and `ambiguous_write: bool = False`.
   - `ArchiveAmbiguousWriteError(ArchiveTransportError)`: Subclass with `ambiguous_write=True`, raised when a write timed out / returned an empty-ETag 200 and subsequent remote probe/readback could not resolve committed state.
2. **Decoupled read-only scratch space (`store.py`):**
   - Keep `<store_root>/blobs/.staging` strictly for `LocalArchiveStore.store_gzip_blob_once()` (which needs same-device `os.link`).
   - Add optional `scratch_dir: Path | None = None` to `LocalArchiveStore.__init__` and `ReadOnlyArchiveStore.__init__`.
   - `open_scratch_file()` on `LocalArchiveStore`, `ReadOnlyArchiveStore`, and `R2ArchiveStoreReader`:
     - If `scratch_dir` is explicitly provided, open it via `open_nofollow_dir`, verify regular directory, and create a `tracked_temp_file` inside it.
     - Otherwise, create a **per-call** private `0o700` temp directory via `tempfile.mkdtemp(prefix="cfb-archive-scratch-")`, verify `open_nofollow_dir` + `st_mode & 0o777 == 0o700` + `st_uid == os.getuid()`, allocate `tracked_temp_file` inside it, and `os.rmdir()` the per-call directory in `finally:` after `tracked_temp_file` unlinks the file. This guarantees **zero store-root mutation** on read-only mounts and **zero `/tmp` leaks** even when callers do not call `.close()`.
   - `ReadOnlyArchiveStore.temp_tracker` continues delegating to `self._inner.temp_tracker` (or its own bounded `TempStagingTracker` only if needed; preserving delegation keeps `TempStagingTracker.peak_bytes` accurate).
3. **Pre-flight `scientific-identity.json` check & unconditional `bind_release_to_bundle` readback (`builder.py`):**
   - In `create_prepared_archive()`, immediately after `validate_candidate_documents()` and **before** `_try_reuse_existing_bundle_manifest()` and Step 1 blob uploads: if `store.has_scientific_identity(summary.season, summary.run_id)` is `True`, read and parse `scientific-identity.json` (plus `load_scrubbed_control_docs_from_bundle` if `initial_bundle_id`'s manifest exists) and call `enforce_run_difference_policy(...)`. This prevents rejected Class A/B/C runs from uploading orphaned blobs in non-racing cases while keeping Step 2's atomic write-once claim intact for simultaneous races.
   - In `bind_release_to_bundle()`, execute an **unconditional** post-publish readback regardless of whether `publish_release_binding_once()` returned `True` or `False`: read `readback_bytes = store.read_release_binding_bytes(environment, release_id)`, parse `ReleaseBindingRecord`, raise `ReleaseBundleConflictError` if `record != binding`, and raise `ArchiveIntegrityError` if `readback_bytes != binding_bytes`. Never infer binding success from HTTP 200 alone.
4. **Whole-body generator closure on abort (`codecs.py`):**
   - In `decompress_stream()`, obtain `it = iter(compressed_chunks)` at entry and wrap the **entire** function body (including `validate_supported_codec(codec)`) in `try: ... finally:` calling `close_fn = getattr(it, "close", None); if callable(close_fn): close_fn()`.

#### 2. Credential, bucket, endpoint, and namespace isolation (`r2_store.py`)

- **Dedicated bucket:** `CANONICAL_ARCHIVE_BUCKET = "cks-picks-cfb-archive"`.
- **Denylisted lake buckets (never permitted in any archive mode):** `{"cks-picks-cfb-preview", "cks-picks-cfb", "cks-picks-cfb-prod", "cks-picks-cfb-production", "cks-picks-cfb-source"}` **plus** any non-empty bucket value currently set in `CFB_R2_BUCKET`, `CFB_R2_PREVIEW_BUCKET`, or `CFB_R2_SOURCE_BUCKET`.
- **Allowed namespace patterns (validated with `re.fullmatch`, `validate_relative_posix_path`, and `".." not in prefix` — no silent stripping of multiple slashes):**
  - `mode == "canonical"`: exact `prefix == "archives/season-releases/v1"`.
  - `mode == "rehearsal"`: `re.fullmatch(r"rehearsal/n1b/[a-z0-9][a-z0-9._-]{2,63}", prefix)` (and when `allow_locked_rehearsal_prefix=True`, also `re.fullmatch(r"rehearsal-locked/n1b/[a-z0-9][a-z0-9._-]{2,63}", prefix)`). Any `archives/...` prefix is unconditionally rejected in rehearsal mode.
- **Strict account & endpoint validation (`re.fullmatch`):**
  - `account_id`: `^[0-9a-f]{32}$`.
  - `endpoint_url`: defaults to `f"https://{account_id}.r2.cloudflarestorage.com"`; if supplied, must match `rf"https://{account_id}(\.(eu|fedramp))?\.r2\.cloudflarestorage\.com"` (HTTPS only, exact account match, no path/query/userinfo/IP/arbitrary host).
- **Bucket enforcement:** Both `canonical` and `rehearsal` modes require `bucket == "cks-picks-cfb-archive"` by default (rejecting lake buckets and malformed bucket names).
- **Secret redaction:** `R2ArchiveConfig` is `@dataclass(frozen=True, slots=True)` with `access_key_id: str = field(repr=False)` and `secret_access_key: str = field(repr=False)`.
- **Environment variable namespaces (zero fallback to lake/preview/source):**
  - Reader (`R2ArchiveConfig.reader_from_env(...)`): `CFB_R2_ARCHIVE_READ_{BUCKET,ACCOUNT_ID,ACCESS_KEY,SECRET_KEY}` (+ optional `ENDPOINT`, `PREFIX`).
  - Writer (`R2ArchiveConfig.writer_from_env(...)`): `CFB_R2_ARCHIVE_WRITE_{BUCKET,ACCOUNT_ID,ACCESS_KEY,SECRET_KEY}` (+ optional `ENDPOINT`, `PREFIX`).
  - Both loaders fail closed if any required variable is missing/blank OR if `access_key_id` or `secret_access_key` matches any present `CFB_R2_*`, `CFB_R2_PREVIEW_*`, or `CFB_R2_SOURCE_*` credential in the environment.
- **Reader/writer pair validation (`validate_reader_writer_pair(reader_cfg, writer_cfg)`):**
  - Requires identical `(mode, account_id, endpoint_url, bucket, prefix)` AND distinct credentials (`reader_cfg.access_key_id != writer_cfg.access_key_id` and `reader_cfg.secret_access_key != writer_cfg.secret_access_key`).
- **Hermetic `botocore` client construction:**
  - Verify `tuple(int(p) for p in botocore.__version__.split(".")[:2]) >= (1, 36)` at client construction.
  - Create an isolated `botocore.session.Session(session_vars={"profile": (None, None, None, None), "config_file": (None, None, "/dev/null", None), "credentials_file": (None, None, "/dev/null", None)})` so ambient `AWS_PROFILE`, `~/.aws/config`, or `~/.aws/credentials` cannot hijack or break client initialization.
  - Instantiate S3 client with `aws_session_token=None`, `verify=True`, `endpoint_url=config.endpoint_url`, and:
    ```python
    Config(
        region_name="auto",
        signature_version="s3v4",
        s3={"addressing_style": "path"},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
        connect_timeout=config.connect_timeout_s,
        read_timeout=config.read_timeout_s,
        retries={"total_max_attempts": 1, "mode": "standard"},
    )
    ```
  - Narrow injectable `S3ArchiveClient` Protocol (`head_object`, `get_object`, `list_objects_v2`, `put_object`, `create_multipart_upload`, `upload_part`, `complete_multipart_upload`, `abort_multipart_upload`, `close`) — zero `delete_object` / `delete_objects` methods exist on the protocol or wrapper classes.

#### 3. SDK retry policy, error classification, and streaming read safety (Refinement A + Carbon High Findings 1–3)

- **`R2RetryPolicy`:**
  - `max_attempts: int = 3` (1 initial attempt + up to 2 retries; configurable for deterministic tests).
  - Exponential backoff with full jitter: `delay = rng() * min(max_delay_s, base_delay_s * (2 ** (attempt - 1)))` (`base_delay_s = 0.25`, `max_delay_s = 2.0`, injectable `sleep_fn` and `rng_fn`).
- **Symbolic `Error.Code`-first classification (`ClientError`):**
  *(Critical for `botocore 1.42.48`, where `CompleteMultipartUpload` `200 OK` + `<Error>` XML rewrites `HTTPStatusCode` to `500`.)*
  1. `PreconditionFailed` $\rightarrow$ **conflict (existing object, 0 retries)**.
  2. `ObjectLockedByBucketPolicy` $\rightarrow$ **locked conflict (0 retries; probe `HeadObject` $\rightarrow$ `200` resolves as existing object; `404` raises non-retryable `ArchiveTransportError`)**.
  3. `ConditionalRequestConflict` / `OperationAborted` $\rightarrow$ **in-flight conditional conflict (probe `HeadObject` $\rightarrow$ `200` resolves as existing object; `404` is retryable within `R2RetryPolicy` with backoff + jitter; for multipart, abort current `upload_id` before next attempt)**.
  4. `AccessDenied`, `InvalidAccessKeyId`, `SignatureDoesNotMatch`, `ExpiredToken`, `AccountProblem` $\rightarrow$ **`ArchiveAuthError` (terminal, 0 retries)**.
  5. `NoSuchKey`, `NotFound` $\rightarrow$ **not found (`False` on `has_*` ONLY; `ArchiveNotFoundError` on `read_*`/`stream_blob`; 0 retries)**.
  6. `NoSuchUpload` $\rightarrow$ **already aborted during `AbortMultipartUpload` cleanup (treated as clean cleanup)**.
  7. `NoSuchBucket`, `InvalidArgument`, `EntityTooLarge`, `BadDigest`, `InvalidDigest`, `InvalidPart`, `InvalidPartOrder`, `NotImplemented` $\rightarrow$ **non-retryable `ArchiveTransportError` (0 retries)**.
  8. `RequestTimeout`, `SlowDown`, `InternalError`, `ServiceUnavailable` $\rightarrow$ **retryable transient error**.
  9. Fallback on `HTTPStatusCode` ONLY when `Error.Code` is numeric (e.g., `HeadObject` `"401"`/`"403"`/`"404"`/`"412"`/`"503"`) or unrecognized: `401`/`403` $\rightarrow$ `ArchiveAuthError`; `404` $\rightarrow$ not found; `412` $\rightarrow$ precondition conflict; `429`/`500`/`502`/`503`/`504` $\rightarrow$ retryable; all other `4xx` $\rightarrow$ non-retryable `ArchiveTransportError`.
- **`BotoCoreError` classification:**
  - `botocore.exceptions.SSLError` $\rightarrow$ **terminal non-retryable `ArchiveTransportError` (0 retries; checked BEFORE `ConnectionError`!)**.
  - `EndpointConnectionError`, `ConnectTimeoutError`, `ReadTimeoutError`, `ConnectionClosedError`, `ResponseStreamingError`, `IncompleteReadError` $\rightarrow$ **retryable** at eligible boundaries only.
  - Any other `BotoCoreError` $\rightarrow$ **terminal non-retryable `ArchiveTransportError`**.
- **Read-retry and bounded-streaming contract:**
  - `has_*` (`HeadObject`): retries on transient errors up to `max_attempts`; returns `True` on `200`, `False` ONLY on `404`/`NoSuchKey`/`NotFound`; raises `ArchiveAuthError`/`ArchiveTransportError` otherwise.
  - `read_*_bytes` (`GetObject`, up to `max_manifest_bytes = 4 MiB`): requires integer `0 <= ContentLength <= max_manifest_bytes`, reads in chunks enforcing byte cap mid-stream, verifies `bytes_read == ContentLength` at EOF, closes `StreamingBody` in `finally:`. On retryable read error (including `IncompleteReadError`), discards partial buffer and **restarts whole-object `GetObject` from byte 0** up to `max_attempts`.
  - `stream_blob` (`GetObject`, up to `max_compressed_artifact_bytes = 256 MiB`): requires integer `0 <= ContentLength <= max_compressed_artifact_bytes`, retries `GetObject` + the **first chunk read** *before* the first `yield`; once `yielded_any = True`, any subsequent error closes `StreamingBody` in `finally:` and raises `ArchiveTransportError(ambiguous_write=False)` with **zero mid-stream splicing**. Always verifies `bytes_read == ContentLength` at EOF and closes `StreamingBody` in `finally:`.
  - `list_registered_bundle_ids`: paginates `ListObjectsV2` under `<prefix>/runs/<season>/<run_id>/bundles/` with `Delimiter="/"` (retrying page fetches on transient errors); fails closed on any `CommonPrefixes` or unexpected filenames (same validation as `LocalArchiveStore`).

#### 4. Immutable writes, ambiguous-write resolution, and multipart cleanup (Refinement B + Carbon High Findings 1–4)

- **Upload payload reads (stateless, retry-safe):**
  - `store_gzip_blob_once()` compresses `source_chunks` into a private tracked local temp file (`open_scratch_file`), recording `raw_sha256`, `raw_size_bytes`, `stored_sha256`, `stored_size_bytes`, and per-part / whole-file `ContentMD5`.
  - Single-part `PutObject` (`stored_size_bytes <= part_size_bytes`, default `16 MiB`, allowed range `5 MiB .. 64 MiB`) and multipart `UploadPart` (`stored_size_bytes > part_size_bytes`) read exact byte slices via stateless **`os.pread(tmp_fd, length, offset)`**, so retries never transmit truncated or shifted streams.
  - `CreateMultipartUpload` and individual `UploadPart(ContentMD5=part_md5)` retry in-place via `R2RetryPolicy` without discarding already-uploaded parts.
- **Pre-upload blob existence check:**
  - Before uploading a blob, issue `HeadObject` on `<prefix>/blobs/sha256/<first2>/<stored_sha256>`.
  - If `200 OK`: assert `ContentLength == stats.stored_size_bytes` (raising `ArchiveIntegrityError` on mismatch) and return `(stats, created=False)` so `builder.py` performs full streaming download + decompression verification.
- **ETag check on 200 OK writes:**
  - After both `PutObject(IfNoneMatch="*")` and `CompleteMultipartUpload(IfNoneMatch="*")` return without exception, assert `bool(response.get("ETag"))`. If `"ETag"` is missing/empty (e.g., empty-200 connection drop bypassed by `botocore`), enter the ambiguous-write resolution state machine rather than assuming success.
- **4-state ambiguous-write resolution (timeout, connection drop, `5xx`, or empty-ETag `200` on `PutObject` or `CompleteMultipartUpload`):**
  1. Increment `ambiguous_writes_probed` and probe remote key via `HeadObject` (using read retry policy):
  2. **State 1 — Absent (`404`):** Remote write did not commit. Safe to retry conditional `IfNoneMatch="*"` write within remaining `max_attempts` budget (for multipart, abort old `upload_id` before starting fresh multipart attempt).
  3. **State 2 — Present (`200 OK`), Identical committed content:**
     - *Blobs:* Verify `ContentLength == stats.stored_size_bytes` AND stream-read remote blob via `decompress_stream` verifying `stored_sha256`, `stored_size_bytes`, `raw_sha256`, `raw_size_bytes`. If identical $\rightarrow$ increment `ambiguous_writes_resolved_identical` and return `(stats, created=False)`.
     - *Control/metadata JSON (`publish_*_once`):* Read back remote bytes (`<= max_manifest_bytes`). If `remote_bytes == raw_bytes` $\rightarrow$ increment `ambiguous_writes_resolved_identical` and return `False` (so `builder.py` / `bind_release_to_bundle()` executes its full readback/classification path).
  4. **State 3 — Present (`200 OK`), Conflicting committed content:**
     - *Blobs:* Hash/size mismatch at content-addressed key $\rightarrow$ raise `ArchiveIntegrityError` immediately.
     - *Control/metadata JSON:* Increment `ambiguous_writes_resolved_conflict` and return `False`, so `builder.py` / `bind_release_to_bundle()` reads back and raises the exact domain error (`ScientificPayloadDivergenceError`, `ProvenanceVariantError`, `RunUriVariantError`, `ArchiveIntegrityError`, or `ReleaseBundleConflictError`).
  5. **State 4 — Unresolved publication state:** If the post-timeout probe or readback fails after exhausting retries $\rightarrow$ increment `ambiguous_writes_unresolved` and raise `ArchiveAmbiguousWriteError(ambiguous_write=True)`. Never infer or report success.
- **Unconditional multipart abort cleanup:**
  - Track `completed = False` after `CreateMultipartUpload` returns `upload_id`.
  - In `finally:`, if `not completed`, run best-effort `AbortMultipartUpload` (with bounded retries via `R2RetryPolicy`) inside `try / except` — **including** on `409 ObjectLockedByBucketPolicy`, `412 PreconditionFailed` (ignoring `NoSuchUpload`), `409 ConditionalRequestConflict`, `UploadPart` failure, resource-limit error, and timeout.
  - Record `multipart_aborts_attempted`, `multipart_aborts_succeeded`, or `multipart_aborts_unresolved` (with sanitized `{key, error_type}` diagnostic). **Cleanup errors must never obscure or replace the primary exception.**

#### 5. Orphaned object accounting, independent verification, and observability (Refinements C, E, F)

- **Orphan accounting (`audit_archive_orphans(reader: R2ArchiveStoreReader) -> ArchiveOrphanReport`):**
  - Why orphans occur: even with the `scientific-identity.json` pre-flight check, simultaneous writers (e.g., cross-zlib or conflicting races) or crashes mid-Step 1 can leave unreferenced blobs or uncommitted manifests.
  - Uses strictly read-only `ListObjectsV2` + bounded `GetObject` under `<prefix>/` (never calls `ListMultipartUploads`, which `Object Read Only` tokens reject with `403`, and performs **zero deletion or GC**).
  - Reports structured counts & byte totals:
    - `total_blobs_count`, `total_blobs_bytes`
    - `committed_bundles_count`, `referenced_blobs_count`, `referenced_blobs_bytes`
    - `orphaned_blobs_count`, `orphaned_blobs_bytes`, `orphaned_blob_keys` (capped/sorted list)
    - `uncommitted_manifest_bundle_ids` (in `bundles/` without a `runs/.../bundles/<bundle_id>.json` registration)
    - `uncommitted_run_ids` (`scientific-identity.json` claims with zero bundle registrations)
    - `unparseable_manifest_keys`
  - Uncommitted SIGKILL multipart staging parts are covered by Cloudflare R2's built-in 7-day `AbortIncompleteMultipartUpload` bucket lifecycle rule (verified/documented in `N1b` rehearsal and enforced as a gate in `N2`).
- **Independent local-derived trust anchor & reader verification (`rehearsal.py`):**
  - `build_local_candidate_anchor(prepared_dir: Path, *, pinned_root: Path | None = None, inventory_contract_version: str = INVENTORY_CONTRACT_VERSION, limits: ArchiveResourceLimits | None = None) -> TrustedArchiveAnchor`: computes all 10 raw/bundle/scientific anchor fields (`run_id`, `season`, `run_manifest_sha256`, `verification_sha256`, `projection_payload_sha256`, `expected_readback_sha256`, `bundle_id`, `model_manifest_sha256`, `revision_manifest_sha256`, `scientific_content_sha256`; leaving `archive_manifest_sha256=None` for content-tier authentication, or optionally pinning exact representation digest separately from a writer receipt) strictly from local disk — **never** from remote archive objects.
  - `verify_archive_independently(...)`: asserts `not isinstance(reader, R2ArchiveStoreWriter)`, requires a fresh `R2ArchiveStoreReader` constructed with separate read-only credentials, zero writer cache, and clean scratch space, and runs:
    1. `resolve_run_bundle(reader, season, run_id, anchor=local_anchor)` (exercises `ListObjectsV2` + claim + registration)
    2. `verify_archive_bundle(reader, bundle_id, anchor=local_anchor, require_registered=True)` (exercises streaming decompression + `season_verification_v2` + two-tier trust anchor)
    3. `read_release_binding_bytes(environment, release_id)` verification (when release binding is tested)
    4. `extract_archive_bundle(reader, bundle_id, clean_extract_dir, anchor=local_anchor, require_registered=True)` + exact byte-for-byte comparison against original local fixture bytes.
- **Observability metrics (`R2TransportMetrics` & rehearsal receipt):**
  - Thread-safe counters & timings emitted into a sanitized JSON receipt (IDs, digests, counts, timings — zero credentials/secrets):
    - `raw_bytes_total`, `compressed_bytes_total`
    - `objects_uploaded_new`, `objects_reused_existing` (blobs and metadata)
    - `requests_by_operation` (`HeadObject`, `GetObject`, `ListObjectsV2`, `PutObject`, `CreateMultipartUpload`, `UploadPart`, `CompleteMultipartUpload`, `AbortMultipartUpload`)
    - `retries_by_operation`, `conflicts_412_count`, `conflicts_409_lock_count`, `conflicts_409_conditional_count`
    - `ambiguous_writes_probed`, `ambiguous_writes_resolved_identical`, `ambiguous_writes_resolved_conflict`, `ambiguous_writes_unresolved`
    - `multipart_uploads_started`, `multipart_uploads_completed`, `multipart_aborts_attempted`, `multipart_aborts_succeeded`, `multipart_aborts_unresolved` (with sanitized diagnostics)
    - `durations_ms` (`publish_ms`, `independent_verify_ms`, `extract_ms`)
    - `peak_temp_staging_bytes` (writer and reader separately, via `TempStagingTracker.peak_bytes`)
    - `orphan_report` (`ArchiveOrphanReport`)
- **Storage growth & operating cost estimates (estimates only until measured in Task 5 / `N1d`):**
  - Estimated ~10–18 MiB compressed per full-season release (~4–6 MiB incremental on Monday market refreshes due to content-addressed dedup of 12/19 artifacts), ~0.4–0.8 GB/season (~35–40 releases), ~22 Class A + ~45 Class B requests per fresh publish.
  - Note: R2's 10 GB-month / 1M Class A / 10M Class B Free Tier is **shared across the entire Cloudflare account** (including lake and research buckets), and Cloudflare Standard Storage pay-as-you-go pricing is date-sensitive ($0.015 $\rightarrow$ $0.0185/GB-month effective 2027-01-01 new / 2027-03-15 existing; $0.00/GB egress). All figures remain estimates until measured during live rehearsal and `N1d` backfill.

## Ordered changes

### Task 1: Pre-N1b N1a hardening (`errors.py`, `store.py`, `builder.py`, `codecs.py`, `__init__.py`, `test_season_archive_local.py`)
- **Files:**
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/errors.py`
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/store.py`
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/builder.py`
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/codecs.py`
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/__init__.py`
  - `[MODIFY]` `tests/test_season_archive_local.py`
- **Intended change:** Add `ArchiveAuthError`, `ArchiveTransportError`, and `ArchiveAmbiguousWriteError`; decouple `open_scratch_file()` from `<store_root>/blobs/.staging` via optional `scratch_dir` or per-call private `0o700` `mkdtemp`+`rmdir`; add pre-flight `scientific-identity.json` check before Step 1 blob uploads in `create_prepared_archive()`; enforce unconditional byte+record readback in `bind_release_to_bundle()`; wrap entire `decompress_stream()` body in `try...finally: it.close()`.
- **Acceptance & focused validation:** All existing 30 `N1a` tests pass plus new regression tests proving: (a) `verify_archive_bundle(ReadOnlyArchiveStore(...))` succeeds against a `0o555` read-only store directory and leaves zero `/tmp` scratch dirs behind, (b) sequential Class A/B/C conflict leaves zero new blobs in `blobs/sha256/`, (c) tampered `binding.json` readback fails `bind_release_to_bundle()`, and (d) aborted `decompress_stream()` closes its source generator immediately.

### Task 2: Hermetic R2 archive transport (`r2_store.py`, `__init__.py`)
- **Files:**
  - `[NEW]` `src/cks_picks_cfb/season/archive/r2_store.py`
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/__init__.py`
- **Intended change:** Implement `CANONICAL_ARCHIVE_BUCKET`, `CANONICAL_ARCHIVE_PREFIX`, `R2RetryPolicy`, `R2TransportMetrics`, `R2ArchiveConfig` (strict `re.fullmatch` endpoint/account/prefix/bucket validation, `field(repr=False)` secrets, `reader_from_env`/`writer_from_env` with lake-bucket and lake-credential distinctness checks), `validate_reader_writer_pair()`, `S3ArchiveClient` Protocol, hermetic `botocore` session builder (`botocore >= 1.36.0`, `addressing_style="path"`, `total_max_attempts=1`, `request_checksum_calculation="when_required"`), `R2ArchiveStoreReader`, `R2ArchiveStoreWriter` (single-part + `os.pread` multipart with `IfNoneMatch="*"` on `PutObject`/`CompleteMultipartUpload`, symbolic `Error.Code`-first classification, split `409` handling, `ETag` verification, 4-state ambiguous-write resolution, unconditional `AbortMultipartUpload` cleanup without masking primary errors), and `audit_archive_orphans(reader)`.
- **Acceptance & focused validation:** Unit tests verifying config/prefix/endpoint/bucket/pair validation, `__repr__` redaction, symbolic error classification (including `botocore` 200-rewritten-to-500 `CompleteMultipartUpload` XML errors), `IncompleteReadError`/`SSLError` handling, and protocol compliance with `ArchiveStoreReader`/`ArchiveStoreWriter`.

### Task 3: Synthetic rehearsal library & strictly rehearsal-scoped CLI (`rehearsal.py`, `scripts/ops/rehearse_r2_archive.py`, `__init__.py`)
- **Files:**
  - `[NEW]` `src/cks_picks_cfb/season/archive/rehearsal.py`
  - `[NEW]` `scripts/ops/rehearse_r2_archive.py`
  - `[MODIFY]` `src/cks_picks_cfb/season/archive/__init__.py`
- **Intended change:** Implement `build_local_candidate_anchor()` (supporting `pinned_root` for 19-file score-exception fixtures), `verify_archive_independently()` (rejecting `R2ArchiveStoreWriter`, requiring fresh reader + clean scratch + local anchor + `resolve_run_bundle` + `verify_archive_bundle` + binding check + `extract_archive_bundle` byte equality), `run_r2_archive_rehearsal()` (cold-start non-empty prefix check, live read-only negative write `403` probe, full `resume_v2` 19-file + `core_v1` + `> 5 MiB` multipart `part_size_bytes=5 MiB` publish/verify/extract, idempotent reuse, cross-gzip-level reuse, Class A/B/C conflict suite, concurrent multi-thread publish race, optional `--locked-prefix` `409 ObjectLockedByBucketPolicy` + multipart-abort probe, `audit_archive_orphans`, and sanitized JSON receipt emission), and CLI `scripts/ops/rehearse_r2_archive.py` (structurally hardcoded to `mode="rehearsal"`, requiring `--confirm-rehearsal`, never accepting `archives/...`).
- **Acceptance & focused validation:** Full rehearsal suite executes cleanly against the offline fake-R2 simulator (both standard rehearsal and locked-prefix `409` rehearsal mode) and produces a validated, secret-free JSON receipt.

### Task 4: Comprehensive offline fake-R2 & failure-injection test suite (`tests/test_season_archive_r2.py`)
- **Files:**
  - `[NEW]` `tests/test_season_archive_r2.py`
- **Intended change:** Build a thread-safe, strongly consistent in-memory `FakeR2Client` supporting `IfNoneMatch="*"` on `PutObject` and `CompleteMultipartUpload`, Bucket Lock `409 ObjectLockedByBucketPolicy` mode, `409 ConditionalRequestConflict` in-flight simulation, `200`-rewritten-to-`500` error XML simulation, empty-`ETag` `200` simulation, multipart tracking, and programmable per-operation fault injection. Cover every positive, negative, concurrency, ambiguous-write, failure-injection, isolation, orphan-accounting, and independent-recovery scenario listed in Validation below.
- **Acceptance & focused validation:** All tests in `tests/test_season_archive_r2.py` and `tests/test_season_archive_local.py` pass with zero network calls and zero leftover temporary files.

### Task 5: Live synthetic R2 rehearsal (SEPARATELY GATED — NOT AUTHORIZED IN PHASE 1)
- **Prerequisite gate:** Tasks 1–4 implemented, reviewed, and passing offline validation; owner provisions `cks-picks-cfb-archive`, `CFB_R2_ARCHIVE_READ_*` (`Object Read` scoped to `cks-picks-cfb-archive`), and `CFB_R2_ARCHIVE_WRITE_*` (`Object Read and Write` scoped to `cks-picks-cfb-archive`), plus optional 1-day Bucket Lock on `rehearsal-locked/n1b/` if running the locked probe; owner issues explicit authorization for live execution.
- **Experimental provider guarantees verified in Task 5:**
  1. `botocore 1.42.48` `Config(request_checksum_calculation="when_required", ...)` + `ContentMD5` + `addressing_style="path"` on single-part `PutObject` and `> 5 MiB` multipart `UploadPart`/`CompleteMultipartUpload(IfNoneMatch="*")`.
  2. Live `412 PreconditionFailed` on concurrent/duplicate `PutObject(IfNoneMatch="*")` and `CompleteMultipartUpload(IfNoneMatch="*")`.
  3. Live `403` refusal when the read-only token attempts a write probe to `<rehearsal_prefix>/_auth_readonly_probe`.
  4. Immediate read-after-write strong consistency on `ListObjectsV2` (`resolve_run_bundle`) and independent `R2ArchiveStoreReader` readback.
  5. `AbortMultipartUpload` cleanup after injected mid-upload failure.
  6. Optional `--locked-prefix` verification of live `409 ObjectLockedByBucketPolicy` + explicit `AbortMultipartUpload` cleanup.
  7. Measured real transfer sizes, request counts, durations, and peak temp bytes recorded in a sanitized receipt under `session_logs/`.

## Validation

Required offline validation commands in `.worktrees/n1a-local-release-archive` (on branch `infra/n1b-r2-release-archive`) for Phase 1 (Tasks 1–4):

1. `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/pytest -q tests/test_season_archive_local.py tests/test_season_archive_r2.py`
2. `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/pytest -q tests/test_season_verification.py tests/test_season_projection_common.py tests/test_season_release.py`
3. `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/ruff check src/cks_picks_cfb/season/archive scripts/ops/rehearse_r2_archive.py tests/season_archive_fixtures.py tests/test_season_archive_local.py tests/test_season_archive_r2.py`
4. `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/ruff format --check src/cks_picks_cfb/season/archive scripts/ops/rehearse_r2_archive.py tests/season_archive_fixtures.py tests/test_season_archive_local.py tests/test_season_archive_r2.py`
5. `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/python contracts/validation.py`
6. `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/python -m cks_picks_cfb.quality --verify-registry`
7. `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/mkdocs build --strict -d /tmp/n1b-mkdocs-check`
8. `git diff --check` and `git status --short` (confirming zero edits outside authorized `N1b` files and zero untracked leftovers).

Mandatory offline test scenarios in `tests/test_season_archive_r2.py`:

- **Credential, bucket, endpoint & prefix isolation:** Reject missing env vars, zero fallback to `CFB_R2_*`/`CFB_R2_PREVIEW_*`/`CFB_R2_SOURCE_*`, reject shared reader/writer credentials, reject credentials matching active lake credentials, reject lake buckets (`cks-picks-cfb-preview`, etc.), reject HTTP/arbitrary/mismatched endpoints, reject `\n`/traversal/`//`/canonical prefix in rehearsal mode, reject rehearsal prefix in canonical mode, verify `repr(config)` never prints secrets, verify `rehearse_r2_archive.py` cannot target `archives/season-releases/v1`, verify ambient `AWS_PROFILE` does not break client creation.
- **Conditional immutability & conflict paths:** Single-part `PutObject(IfNoneMatch="*")` and multipart (`part_size_bytes=5 MiB` or small test threshold) `CompleteMultipartUpload(IfNoneMatch="*")` handling `412 PreconditionFailed`, `409 ObjectLockedByBucketPolicy` (with `HeadObject -> 200` resolving reuse and `HeadObject -> 404` failing closed), `409 ConditionalRequestConflict`/`OperationAborted` (with `HeadObject -> 404` retrying to convergence), and `botocore` `200`-rewritten-to-`500` error XML classification (`PreconditionFailed`, `ObjectLockedByBucketPolicy`, `AccessDenied`).
- **Ambiguous publication outcomes:** Timeout / connection reset / `5xx` / empty-`ETag` `200` on `PutObject` and `CompleteMultipartUpload` covering all 4 states: (1) absent (`404` $\rightarrow$ safe retry succeeds), (2) identical committed blob/JSON (`200` + readback match $\rightarrow$ clean reuse + metrics), (3) conflicting committed blob/JSON (`ArchiveIntegrityError` or Class A/B/C/`ReleaseBundleConflictError`), and (4) unresolved probe failure (`ArchiveAmbiguousWriteError(ambiguous_write=True)`).
- **Multipart failure & cleanup:** Injected failure during `UploadPart`, `CompleteMultipartUpload` `409` lock, `CompleteMultipartUpload` `412`, and `CompleteMultipartUpload` timeout all invoke `AbortMultipartUpload` in `finally:`; failing `AbortMultipartUpload` increments `multipart_aborts_unresolved` without obscuring the primary exception; `NoSuchUpload` on `AbortMultipartUpload` is treated as clean.
- **Streaming read safety & retry boundaries:** `IncompleteReadError` / `ReadTimeoutError` restarts whole-object `read_*_bytes` cleanly; `stream_blob` retries before first yield and fails closed without splicing after first yield; `SSLError` fails immediately with 0 retries; `403`/`500`/timeout on `has_*` NEVER returns `False`; `ContentLength` oversize or mismatch fails closed; aborted `decompress_stream` closes `StreamingBody` deterministically.
- **Concurrency & interrupted publication:** Concurrent identical writers, concurrent cross-gzip-level writers, concurrent Class A/B/C conflicting writers, concurrent conflicting release bindings, interrupted Step 1 / Step 2 / Step 3 recovery on retry, and non-racing Class A/B/C pre-flight rejection leaving zero orphaned blobs.
- **Orphan accounting & observability:** `audit_archive_orphans(reader)` accurately quantifies unreferenced blobs/bytes (e.g., after injected crash/race), uncommitted manifests, and uncommitted run claims using read-only calls only (zero `DeleteObject`, zero `ListMultipartUploads`). `R2TransportMetrics` accurately tracks all counters, durations, and `peak_temp_staging_bytes`.
- **Independent verification & rehearsal harness:** `build_local_candidate_anchor()` + `verify_archive_independently()` with fresh reader, clean scratch, cold-start non-empty prefix check, read-only negative write `403` probe, locked-prefix `409` simulation, and full byte-exact extraction verification + sanitized secret-free JSON receipt.

## Handoff/amendments

- **Approval state:** Phase 1 (Tasks 1–4, strictly offline and synthetic) implemented and validated on 2026-12-20 on branch `infra/n1b-r2-release-archive` inside `.worktrees/n1a-local-release-archive` (plan commit `c65939f2`, Task 1 commit `f48dbc31`, Task 2 commit `58b032fc`, Task 3 commit `c4f18932`, Task 4 commit `cc13176e`); Task 5 (live synthetic R2 rehearsal) remains separately gated pending owner provisioning of `cks-picks-cfb-archive` + bucket-scoped reader/writer credentials and explicit live execution authorization.
- **Mechanical implementation notes (zero material amendments):**
  - Factored `inspect_local_prepared_candidate()` in `src/cks_picks_cfb/season/archive/builder.py` so `build_local_candidate_anchor()` in `rehearsal.py` executes the exact same `dir_fd`/`O_NOFOLLOW`, Parquet footer, and `season_verification_v2` validation as `create_prepared_archive()` without duplicating validation logic.
  - Added `ArchiveCodecError` handling alongside `ArchiveIntegrityError` in `R2ArchiveStoreWriter._verify_ambiguous_blob_commit()` so corrupt non-gzip bytes at a content-addressed key during ambiguous-write recovery both increment `ambiguous_writes_resolved_conflict` and raise `ArchiveIntegrityError`.
  - **Owner review corrections (2026-12-20, applied prior to Task 5 gate):**
    1. Tightened `_probe_readonly_token_rejects_write()` to require prior positive read/list verification (`readonly_positive_read_list`) AND exact HTTP `403` + symbolic `Error.Code == "AccessDenied"` (explicitly rejecting `401 ExpiredToken`, `403 SignatureDoesNotMatch`, `403 InvalidAccessKeyId`, `403 AccountProblem`, missing/ambiguous error codes, and write-enabled reader tokens).
    2. Added deterministic unlocked-namespace conditional-write probes `_probe_conditional_put_412()` and `_probe_conditional_multipart_412()` proving HTTP `412 PreconditionFailed` and byte-identical preservation of original objects for both `PutObject(IfNoneMatch="*")` and `CompleteMultipartUpload(IfNoneMatch="*")`.
    3. Added deterministic unlocked-namespace `_probe_interrupted_multipart_abort()` interrupting a `> 5 MiB` upload at Part 2 after Part 1 succeeds, exercising the normal `AbortMultipartUpload` cleanup path, confirming `HeadObject -> 404` object absence, and distinguishing `cleanup_status="confirmed"` vs. `"unresolved"`.
    4. Added `MANDATORY_REHEARSAL_CHECKS` completeness gating (`overall_passed`, `mandatory_checks_complete`, `missing_mandatory_checks`) and removed `--skip-multipart` from `scripts/ops/rehearse_r2_archive.py` so a rehearsal cannot report overall success if any mandatory Task 5 check was skipped or inconclusive.
    5. Verified worktree execution commands against the shared repository `.venv` (`../../.venv/bin/python` or `UV_PROJECT_ENVIRONMENT=../../.venv uv run --no-sync python`) because `.worktrees/n1a-local-release-archive` intentionally does not carry a duplicate `.venv`.
  - **Task 5 live synthetic R2 rehearsal results (2026-12-20, owner-authorized, commit `475e8848`):**
    - Executed `scripts/ops/rehearse_r2_archive.py --confirm-rehearsal` against `cks-picks-cfb-archive` under cold-start prefix `rehearsal/n1b/20261220173425z-9e08cc5d` (`overall_passed=true`, `mandatory_checks_complete=true`, `13/13` mandatory checks passed in `109.8s`, zero retries, zero unresolved aborts, zero deletions).
    - Live provider guarantees empirically verified on Cloudflare R2 with `botocore 1.42.48` (`Config(request_checksum_calculation="when_required", response_checksum_validation="when_required", s3={"addressing_style": "path"}, retries={"total_max_attempts": 1, "mode": "standard"})`):
      1. Valid read-only token (`ckspicks-archive-reader`) succeeded on `ListObjectsV2` and returned exact HTTP `403 AccessDenied` on `PutObject(IfNoneMatch="*")`.
      2. Conditional `PutObject(IfNoneMatch="*")` and `> 5 MiB` `CompleteMultipartUpload(IfNoneMatch="*")` both returned exact HTTP `412 PreconditionFailed` while preserving original bytes identically.
      3. Deliberately interrupted `> 5 MiB` multipart upload (interrupted at Part 2 after Part 1 succeeded) confirmed `AbortMultipartUpload` cleanup (`cleanup_status="confirmed"`, `abort_unresolved=0`) and `HeadObject -> 404` object absence.
      4. Immediate post-publish `ListObjectsV2` (`resolve_run_bundle`) strong consistency, two-tier `TrustedArchiveAnchor` authentication (`AUTHENTICATED`), release binding verification, concurrent publish race convergence (`conflicts_412_count=10` total across probes and race), cross-encoder reuse, and byte-exact recovery passed end-to-end across 4 committed bundles (`19`-file `resume_v2`, `18`-file `core_v1`, URI variant, concurrent race) plus standalone `> 5 MiB` multipart round-trip.
    - Sanitized secret-free receipt saved at `session_logs/2026-12-20/n1b-03-live-rehearsal-receipt.json`; full evidence in `session_logs/2026-12-20/n1b-03-live-r2-rehearsal.md`.
    - Optional Bucket Lock `409 ObjectLockedByBucketPolicy` experiment (`--locked-rehearsal-id`) intentionally deferred to a separate follow-up before placing an indefinite Bucket Lock on `archives/season-releases/v1/` ahead of `N1d`/`N2`.
- **Carbon High review closure (2026-12-20):** All 6 review findings resolved directly in this contract before lock: (1) split `409 ObjectLockedByBucketPolicy` vs. retryable `409 ConditionalRequestConflict`/`OperationAborted`, (2) symbolic `Error.Code`-first classification for `botocore` `200`-rewritten-to-`500` responses + empty-`ETag` `200` ambiguous-write detection, (3) `IncompleteReadError` retry + `SSLError` exclusion + stateless `os.pread` upload slices + whole-body `decompress_stream` generator closure, (4) per-call `0o700` scratch dir + unconditional byte/record readback in `bind_release_to_bundle` + JSON ambiguous-write readback accounting, (5) hermetic `botocore.session.Session` + `addressing_style="path"` + `field(repr=False)` + `re.fullmatch` + `botocore >= 1.36.0` runtime check + lake-credential distinctness, (6) `> 5 MiB` multipart live rehearsal coverage + cold-start non-empty prefix check + live `403` read-only negative probe + read-only orphan taxonomy excluding `ListMultipartUploads`.
- **Isolation rule:** Execute in a fresh **Neon High** Terra implementation session exclusively inside `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.worktrees/n1a-local-release-archive` on branch `infra/n1b-r2-release-archive`. Do not touch `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb` (`dev`), `.worktrees/claude-e2-look13-headline-loader`, `infra/n1a-local-release-archive`, live R2, Neon, or 2026 data. Commit locally on `infra/n1b-r2-release-archive`; do not merge or push.
- **Amendment rule:** Mechanical implementation adjustments that preserve every interface, invariant, scope boundary, and acceptance criterion above must be recorded under this heading. Any material conflict or apparent need to modify an out-of-scope repository file requires an immediate stop and escalation back to planning.

### Copy-ready Terra handoff prompt (Neon High — Phase 1 Offline Implementation, Tasks 1–4)

```text
Use the repository-local implement-plan skill and implement Phase 1 (Tasks 1–4, strictly offline and synthetic) of the approved contract inside the isolated worktree `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.worktrees/n1a-local-release-archive` on branch `infra/n1b-r2-release-archive` at:

docs/plans/2026-12-20/n1b-r2-release-archive-transport.md

Treat it as authoritative. Preserve every architectural decision, N1a contract invariant, retry/conflict/ambiguous-write state machine, credential/prefix isolation guard, and observability requirement. Work exclusively inside `.worktrees/n1a-local-release-archive` on `infra/n1b-r2-release-archive`; do not touch the root worktree (`dev`), Claude's V6 research worktree, `infra/n1a-local-release-archive`, shared indexes/status/Makefile/pyproject.toml, live Cloudflare R2, Neon, or 2026 datasets. Do NOT run Task 5 (live R2 rehearsal requires separate explicit owner authorization). Run all required offline validation commands, record `session_logs/2026-12-20/n1b-02-implement-r2-release-archive.md`, commit locally on `infra/n1b-r2-release-archive`, and do not merge or push. This request explicitly authorizes offline Phase 1 (Tasks 1–4) implementation.
```

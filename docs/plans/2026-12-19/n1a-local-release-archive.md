# N1a: Local Prepared-Release Archive Construction, Identity, Verification, and Recovery Evidence

- **Status:** Implemented
- **Created:** 2026-12-19
- **Planner:** Sol
- **Approval source:** Owner approved N1a architectural direction, `allow_uri_variant=False` default, library-only scope, required contract corrections 1–10, persistence at this path, and fresh-session implementation in chat on 2026-12-19.
- **Implementation log:** `session_logs/2026-12-19/n1a-02-implement-local-release-archive.md` (planning log at `session_logs/2026-12-19/n1a-01-plan-local-release-archive.md`)
- **Commit policy:** Separate plan commit on isolated worktree branch `infra/n1a-local-release-archive` before implementation; commit implementation locally on `infra/n1a-local-release-archive` as tasks complete. Do not merge into `dev` while concurrent E2 research is active; do not push.

## Goal and acceptance

Implement a self-contained, library-only local archive package (`src/cks_picks_cfb/season/archive/`) for complete prepared season-release candidates, establishing deterministic content-derived bundle identity, atomic concurrent run-identity claiming, strict provenance vs. URI-variant classification, bounded streaming compression and verification, two-tier trust-anchor authentication, and byte-exact local artifact recovery—verified entirely with synthetic fixtures and temporary directories.

`N1a` is the first bounded increment of the infrastructure `N1`/`N2` roadmap:

- `N1a`: Local archive construction and verification (this contract).
- `N1b`: R2 transport and immutable publication rehearsal.
- `N1c`: Isolated disposable PostgreSQL restoration.
- `N1d`: Historical release inventory and backfill.
- `N1e`: Weekly automation integration.
- `N2`: Storage residency, retention, and supported pruning.

Implementation is complete only when every item below holds:

1. **Zero production or research mutations:** No existing repository file is modified. All changes are new files under `src/cks_picks_cfb/season/archive/`, `tests/season_archive_fixtures.py`, `tests/test_season_archive_local.py`, `docs/plans/2026-12-19/n1a-local-release-archive.md`, and `session_logs/2026-12-19/n1a-*.md`.
2. **Contract-driven complete prepared inventory:** Required and conditional artifacts are derived from a versioned inventory contract and the candidate's `run-manifest.json` + `revision-manifest.json` (16 `output_refs` + `run-manifest.json` + `verification.json` + pinned `score_reconciliation_exceptions` bytes when declared by the revision manifest, without hardcoding a permanent universal count of `19`). Missing required artifacts, unknown artifact keys, duplicate logical URIs, and malformed manifests fail closed.
3. **Original byte preservation:** `run-manifest.json`, `verification.json` (including their original local `uri` fields), all `output_refs`, and optional pinned `score_reconciliation_exceptions` bytes are preserved and recovered 100% byte-for-byte. Arbitrary `uri` values inside manifests are treated strictly as opaque metadata and are never opened or followed.
4. **Five-level identity & atomic concurrent publication:** Logical `run_id`, `bundle_id` (raw-content-derived, encoding-independent), serving digests, `release_id` bindings, and event identities are distinct. Multi-process concurrent writers claim `runs/<season>/<run_id>/scientific-identity.json` atomically without list-then-write races, enforce `allow_uri_variant=False` by default, classify local-URI vs. provenance (`correction_report`) vs. scientific differences accurately, and never overwrite existing identities, manifests, blobs, or release bindings.
5. **Narrow capability & two-tier trust claims:** Archives claim only `EXACT_PREPARED_PRESERVATION` and `SERVING_PAYLOAD_VERIFIED` (never database restoration, activation/rollback/pruning eligibility, or independent scientific recomputation). Verification distinguishes `SELF_CONSISTENT_UNANCHORED` from `AUTHENTICATED` (against an external `TrustedArchiveAnchor`, distinguishing content authentication from manifest-representation authentication).
6. **Codec independence & legitimate reuse:** Raw artifact hashes and `bundle_id` are independent of storage encoding. Deterministic `gzip` (`compresslevel=6`, `mtime=0`) records codec parameters and runtime `zlib` version metadata, and legitimately reuses an existing verified stored representation when raw bytes match across differing compression builds.
7. **Resource & filesystem safety:** Compressed-input, decompressed-output, aggregate archive, manifest-parsing, Parquet-footer, and temporary-staging byte limits are enforced mid-stream with duplicate-key/non-finite JSON rejection, `dir_fd`/`O_NOFOLLOW` race-resistant directory and file operations, and clean temp cleanup leaving zero partial archives or partial extractions.
8. **Full validation pass:** All positive, negative, multi-process concurrency, corruption, interruption, historical-shape (`core_v1` through `resume_v2`), large-fixture, resource-limit, and byte-exact recovery tests pass alongside Ruff, contracts, quality, `mkdocs build --strict`, and `git diff --check`.

## Baseline and constraints

- **Inspected baseline:** Commit `f885c677` (`2026-12-19 18:05:40 -0500`) in isolated worktree `.worktrees/n1a-local-release-archive` on branch `infra/n1a-local-release-archive`.
- **Parallel-agent isolation:** Another agent is working concurrently on V6 E2 research. Do not touch the main worktree, any other worktree, shared planning indexes (`docs/plans/index.md`), `docs/status.md`, roadmaps, `mkdocs.yml`, `Makefile`, or existing session logs. Do not merge into `dev` and do not push.
- **Strict resource isolation:** Do not connect to Neon (Preview or Production), do not access Cloudflare R2, do not access the research lab, do not inspect local `artifacts/season/` files, and do not access 2026 datasets. Use synthetic fixtures and `pytest` `tmp_path` exclusively.
- **Library-only N1a:** No standalone CLI and no subcommands added to `scripts/pipeline/run_season.py`. No emergency archive-bypass mechanism exists anywhere in the design.
- **Stop gate on existing modules:** Reuse pure functions from `cks_picks_cfb.season.manifest`, `cks_picks_cfb.season.projection_common`, `cks_picks_cfb.season.verification`, `cks_picks_cfb.season.release` (`projection_check` only), and `cks_picks_cfb.charts.reconciliation` (`ppa_problems` only) via read-only imports. If any existing repository module appears to require modification, **stop immediately and report** rather than editing it.

### Architectural specifications

#### 1. Five-level identity model and storage separation

1. **Logical preparation run identity (`run_id`):** `season-<season>-<24-hex>`, recomputed via `verification.run_id_for(identity)` and verified equal to `run_manifest["release_id"]`.
2. **Raw artifact & serving digests:**
   - `raw_sha256` / `raw_size_bytes`: SHA-256 and byte length of original uncompressed artifact bytes.
   - `stored_sha256` / `stored_size_bytes`: SHA-256 and byte length of stored representation in `blobs/sha256/<first2>/<stored_sha256>`.
   - `projection_payload_sha256`: `raw_sha256` of `serving-projections.json`.
   - `projection_checks_sha256`: SHA-256 of canonical `projection_checks` (`{table: {"rows": int, "sha256": str}}`).
   - `scientific_content_sha256`: SHA-256 of canonical `{ "identity": identity, "identities": identities, "projection_set": projection_set, "projection_payload_sha256": ..., "projection_checks": projection_checks, "scientific_artifacts": { key: {"logical_uri": ..., "raw_sha256": ..., "raw_size_bytes": ..., "rows": ...} } }` over all `prepared_frame` artifacts, `model_manifest`, `revision_manifest`, `serving_projections`, and optional `score_reconciliation_exceptions` (excluding local `uri` fields and `correction_report`).
3. **Exact raw bundle identity (`bundle_sha256` & `bundle_id`):**
   - Derived **solely from canonical raw content metadata**, independent of compression encoding or zlib build:
     ```python
     bundle_descriptor = {
         "schema_version": "season_release_archive_v1",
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
     bundle_sha256 = sha256(canonical_json_bytes(bundle_descriptor))
     bundle_id = f"bundle-{season}-{bundle_sha256[:32]}"
     ```
4. **Archive-manifest representation identity (`archive_manifest_sha256`):**
   - SHA-256 of the exact canonical UTF-8 bytes of `bundles/<bundle_id>/archive-manifest.json` (which contains no wall-clock timestamps, binding both raw identities and the stored `stored_sha256` / `stored_size_bytes` / `codec` fields of the published representation).
5. **Environment release binding (`release_id`) & event identity (`event_id`):**
   - `release_id = f"{environment}-{run_id}"` (`environment in {"preview", "production"}`), bound once at `releases/<environment>/<release_id>/binding.json` to `(bundle_id, archive_manifest_sha256, run_manifest_sha256, verification_sha256, projection_payload_sha256, projection_checks_sha256)`.
   - `event_id = f"event-{environment}-{season}-{event_sha256[:24]}"` computed deterministically from `(environment, season, action, release_id, prior_release_id, decision_ref, readback_sha256, sequence_key)`.

#### 2. Three-way difference classification (URI vs. provenance vs. scientific)

When comparing a candidate against an existing `runs/<season>/<run_id>/scientific-identity.json` claim:

1. **Class C — Scientific or serving payload difference (`ScientificPayloadDivergenceError`, always rejected):**
   Triggered if `projection_set`, `identity`, `identities`, `projection_payload_sha256`, `projection_checks_sha256`, `scientific_content_sha256`, or any entry in `scientific_artifacts` differs. Never overridable.
2. **Class B — Correction-report or predecessor-provenance difference (`ProvenanceVariantError`, always rejected in N1a):**
   Triggered when Class C hashes are identical, **either** `correction_report_sha256` differs **or** any non-URI field of `run-manifest.json` / `verification.json` outside the exact URI allowlist below differs (`control_allowlist_invariant_sha256` mismatch). Refused with an explicit diagnostic naming the differing provenance/control keys, even when `allow_uri_variant=True`.
3. **Class A — Local URI metadata only (`RunUriVariantError` by default; permitted only when `allow_uri_variant=True`):**
   Permitted **exclusively** when `allow_uri_variant=True`, Class C and `correction_report_sha256` match, and computing `scrub_allowlisted_control_uris(run_manifest_doc, verification_doc)` yields the exact `control_allowlist_invariant_sha256` recorded in `scientific-identity.json` (plus, if `initial_bundle_id`'s manifest is already published, direct structural diff against its decompressed `run-manifest.json` and `verification.json` confirms no other field changed).
   - **Exact allowlist of permissible field changes for Class A:**
     - `run_manifest["verification_uri"]` (must remain a non-empty string ending in `/verification.json`, while `run_manifest["verification_sha256"] == sha256(candidate_verification_raw)` holds mechanically).
     - `run_manifest["output_refs"][k]["uri"]` for each expected `output_ref` key `k` (must remain a non-empty string ending in `/<expected_filename>`).
     - `run_manifest["model_manifest_ref"]["uri"]` (must equal `run_manifest["output_refs"]["model_manifest"]["uri"]`).
     - `run_manifest["revision_manifest_ref"]["uri"]` (must equal `run_manifest["output_refs"]["revision_manifest"]["uri"]`).
     - `verification["output_refs"][k]["uri"]` for each expected `output_ref` key `k` (must equal `run_manifest["output_refs"][k]["uri"]`).
   - Every other key, value, type, check observation, logical URI, row count, and SHA-256 in both control documents must be 100% identical.

#### 3. Atomic concurrent run-identity claim and publication protocol

Store layout under `<archive_root>/`:

```text
blobs/sha256/<first2>/<stored_sha256>
bundles/<bundle_id>/archive-manifest.json
runs/<season>/<run_id>/scientific-identity.json
runs/<season>/<run_id>/bundles/<bundle_id>.json
releases/<environment>/<release_id>/binding.json
```

All permanent files are published **exclusively** via write-once atomic hard-link creation (`write temp in target dir` $\rightarrow$ `flush + os.fsync` $\rightarrow$ `os.link(temp, final)` $\rightarrow$ `unlink(temp)` in `finally` $\rightarrow$ `os.fsync(dir_fd)`), **never** `os.replace()` over an existing destination and **never** list-then-write existence races:

1. **Pre-check for legitimate cross-zlib reuse:** Check if `bundles/<bundle_id>/archive-manifest.json` already exists. If it does, stream-verify its JSON, recompute its `bundle_id`, verify all `raw_sha256` / `raw_size_bytes` / `digests` match the candidate, and stream-verify all referenced stored blobs decompress to exact `raw_sha256` / `raw_size_bytes`. If valid, reuse its exact `manifest_bytes` and `stored_sha256`s for Steps 2–4 so existing stored representations are never overwritten even if the current machine's `zlib` would emit different compressed bytes.
2. **Step 1 — Write content-addressed blobs:** Stream each artifact into `blobs/sha256/<first2>/<stored_sha256>`. On `FileExistsError` from `os.link`, stream-read the existing blob and verify both `stored_sha256` and decompressed `raw_sha256` / `raw_size_bytes`.
3. **Step 2 — Atomic `scientific-identity.json` claim:** Attempt `os.link` of `runs/<season>/<run_id>/scientific-identity.json` (recording `scientific_content_sha256`, `scientific_artifacts`, `projection_payload_sha256`, `projection_checks_sha256`, `correction_report_sha256`, `control_allowlist_invariant_sha256`, `initial_bundle_id`, `initial_run_manifest_sha256`, `initial_verification_sha256`).
   - If `os.link` raises `FileExistsError`: read and validate the existing `scientific-identity.json` and run the 3-way classifier:
     - Class C mismatch $\rightarrow$ raise `ScientificPayloadDivergenceError`.
     - Class B mismatch $\rightarrow$ raise `ProvenanceVariantError`.
     - Identical `(bundle_id, run_manifest_sha256, verification_sha256) == (initial_bundle_id, ...)` $\rightarrow$ same exact bundle (concurrent identical writer or post-crash retry); proceed to Step 3!
     - Class A URI-only variant $\rightarrow$ if `not allow_uri_variant`, raise `RunUriVariantError`; if `allow_uri_variant`, proceed to Step 3 under `bundle_id`!
4. **Step 3 — Atomic `archive-manifest.json` publication:** Attempt `os.link` of `bundles/<bundle_id>/archive-manifest.json`. If `FileExistsError`, verify existing manifest passes full raw-content equivalence and every referenced blob verifies cleanly (legitimate reuse across identical or cross-zlib concurrent writers; any raw-content or integrity mismatch raises `ArchiveIntegrityError`).
5. **Step 4 — Atomic bundle registration (Publication Commit Point):** Attempt `os.link` of `runs/<season>/<run_id>/bundles/<bundle_id>.json` (recording `{schema_version, season, run_id, bundle_id, archive_manifest_sha256, run_manifest_sha256, verification_sha256, projection_payload_sha256, projection_checks_sha256, scientific_content_sha256}`). If `FileExistsError`, verify exact canonical JSON equivalence (or cross-zlib `bundle_id` + `raw` equivalence matching `bundles/<bundle_id>/archive-manifest.json`).
6. **Step 5 — Mandatory post-publication readback:** Call `verify_archive_bundle(store, bundle_id, require_registered=True)` before returning `ArchivePublishResult`.

- **Incomplete-state & recovery semantics:**
  - Before Step 4 completes, the bundle is **uncommitted**: `verify_archive_bundle(..., require_registered=True)` raises `IncompleteBundleRegistrationError`, and `resolve_run_bundle(store, season, run_id)` raises `IncompleteRunPublicationError` if `scientific-identity.json` exists with zero registered bundles (or `AmbiguousRunArchiveError` if $>1$ URI-variant bundles were registered with `allow_uri_variant=True` and no `bundle_id` / `TrustedArchiveAnchor` is given).
  - Retrying `create_prepared_archive()` after an interruption at any point (mid-blob, post-claim Step 2, or post-manifest Step 3) re-verifies existing blobs/claim/manifest without overwriting them and completes Step 4 idempotently.

#### 4. Inherited vs. archive-specific validation boundary

- **Inherited directly from `cks_picks_cfb.season` & `charts` (read-only imports, zero duplication):**
  - `verification.run_id_for(identity)`
  - `verification.lineage_identities(identity, output_refs)`
  - `manifest.validate_model(model_doc)` & `manifest.validate_revision(revision_doc)`
  - `projection_common.recognized_projection_set(table_keys)` & `PROJECTION_SETS`
  - `verification.REQUIRED_CHECK_SETS[projection_set]` & `verification.validate_report(verification_doc, projections=payload, manifest=run_manifest_doc)`
  - `release.projection_check(rows)`
  - `charts.reconciliation.ppa_problems(payload)` (for `cfbfastR` sets `charts_v3`, `resume_v2`)
- **Archive-specific boundary checks (`season/archive/`):**
  - Strict JSON decoding (`object_pairs_hook` rejecting duplicate keys; `parse_constant` rejecting `NaN`/`±Infinity`), schema version checks, and size checks prior to materialization.
  - Top-level vs. nested `run_manifest["identity"]` equality, `run_manifest_logical_uri` / `verification_logical_uri` format (`season-run:<run_id>/...`), and `model_manifest_ref` / `revision_manifest_ref` consistency with `output_refs`.
  - Versioned inventory completeness (`16` `output_refs` + `2` control files + conditional `score_reconciliation_exceptions` iff pinned in `revision_manifest`), Parquet `PAR1` magic + bounded footer metadata `num_rows == ref["rows"]` check, and projection-set-scoped `chart_yardage_recomputed` binding (`charts_v2`, `charts_v3`, `resume_v1`, `resume_v2` only; skipped on `core_v1` and `charts_v1`) plus set-appropriate chart non-emptiness checks.
  - Storage controls Separation documentation in docstrings: conditional creation (`os.link` / future `IfNoneMatch`), restricted reader/writer interfaces (`ArchiveStoreReader` vs. `ArchiveStoreWriter`), and future `N1b` storage-retention policy enforcement.
  - *Historical disclaimer:* Passing synthetic fixtures for `core_v1` through `resume_v2` proves compatibility with those schema shapes only; certifying actual historical 2026 artifacts is deferred to `N1d`.

#### 5. Resource limits, filesystem hardening, and two-tier trust anchor

- **`ArchiveResourceLimits` defaults:**
  - `chunk_size_bytes = 1_048_576` (1 MiB)
  - `max_manifest_bytes = 4 * 1024 * 1024` (4 MiB)
  - `max_control_json_bytes = 16 * 1024 * 1024` (16 MiB)
  - `max_projection_json_bytes = 256 * 1024 * 1024` (256 MiB — checked before `serving-projections.json` in-memory JSON parse)
  - `max_parquet_footer_bytes = 16 * 1024 * 1024` (16 MiB — checked via 8-byte Parquet trailer before `pyarrow.parquet.ParquetFile` parses footer metadata; `max_parquet_row_groups = 4096`)
  - `max_compressed_artifact_bytes = 256 * 1024 * 1024` (256 MiB)
  - `max_single_artifact_raw_bytes = 256 * 1024 * 1024` (256 MiB)
  - `max_total_bundle_raw_bytes = 1024 * 1024 * 1024` (1 GiB)
  - `max_total_bundle_stored_bytes = 512 * 1024 * 1024` (512 MiB)
  - `max_temp_staging_bytes = 1024 * 1024 * 1024` (1 GiB — tracked across active temporary files during build and extraction)
  - `max_compression_ratio = 50.0` (enforced once decompressed output exceeds `compression_ratio_floor_bytes = 65_536`)
  - `max_artifact_count = 64`
- **Race-resistant filesystem operations (`fs_safety.py`):**
  - Validate relative paths strictly (no absolute paths, `..`, empty segments, backslashes, drive prefixes, or NUL bytes).
  - Traverse and create/open intermediate directories step-by-step using directory file descriptors (`os.open(..., os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)`) and `fstat` regular-directory assertions so no intermediate path component can follow a symlink.
  - Open regular files with `os.open(..., os.O_RDONLY | os.O_NOFOLLOW, dir_fd=...)` and assert `(st_dev, st_ino, st_size, st_mtime_ns)` stability before and after streaming.
  - Extraction writes into a clean staging subdirectory inside the target parent (or an empty newly created target directory) using `dir_fd`-scoped temp files + `os.link`, rolling back and unlinking all extracted files in `except` if any verification or resource limit fails mid-extraction.
- **Two-tier `TrustedArchiveAnchor` verification (`verifier.py`):**
  - Recomputes all artifact raw/stored hashes, sizes, row counts, `bundle_id`, `bundle_sha256`, `run_id`, `identities`, `capabilities`, and `season_verification_v2` checks directly from decompressed artifact streams.
  - Without an anchor (`anchor=None`): returns `TrustStatus.SELF_CONSISTENT_UNANCHORED`, `content_authenticated=False`, `manifest_representation_authenticated=False`.
  - With `TrustedArchiveAnchor`: requires non-empty `run_id`, `season`, `run_manifest_sha256`, `verification_sha256`, and at least one of `(projection_payload_sha256, expected_readback_sha256)`; checks all supplied anchor fields; sets `TrustStatus.AUTHENTICATED` and `content_authenticated=True`; sets `manifest_representation_authenticated=True` **iff** `anchor.archive_manifest_sha256` was supplied and matched `sha256(raw_archive_manifest_bytes)`. Any mismatch raises `UntrustedArchiveError`.

## Ordered changes

### Task 1: Core contracts, error hierarchy, strict JSON, and five-level identity (`errors.py`, `contracts.py`, `identity.py`)
- **Files:**
  - `[NEW]` `src/cks_picks_cfb/season/archive/errors.py`
  - `[NEW]` `src/cks_picks_cfb/season/archive/contracts.py`
  - `[NEW]` `src/cks_picks_cfb/season/archive/identity.py`
- **Intended change:** Define the typed exception hierarchy, `ArchiveCapability` (`EXACT_PREPARED_PRESERVATION`, `SERVING_PAYLOAD_VERIFIED`), `TrustStatus`, `TrustedArchiveAnchor`, `ArchiveResourceLimits`, `ArtifactRecord`, `CodecMetadata`, `ArchiveManifest`, `ScientificIdentityClaim`, `BundleRegistrationRecord`, `ReleaseBindingRecord`, versioned `ArchiveInventorySpec`, strict duplicate-key/non-finite-rejecting JSON parser (`strict_json_loads`) and canonical serializer, `bundle_id` / `scientific_content_sha256` derivation, and the exact URI-allowlist scrubber (`classify_run_difference`).
- **Focused validation:** Unit checks of strict JSON rejection, deterministic identity calculation, and 3-way difference classification (Class A URI-only vs. Class B `correction_report`/control provenance vs. Class C scientific divergence).

### Task 2: Race-resistant filesystem primitives, streaming codecs, and local store (`fs_safety.py`, `codecs.py`, `store.py`)
- **Files:**
  - `[NEW]` `src/cks_picks_cfb/season/archive/fs_safety.py`
  - `[NEW]` `src/cks_picks_cfb/season/archive/codecs.py`
  - `[NEW]` `src/cks_picks_cfb/season/archive/store.py`
- **Intended change:** Implement `dir_fd` + `O_NOFOLLOW` directory walking, symlink refusal, `fstat` stability checks, write-once `os.link` atomic publication with tracked temp-byte budgets and guaranteed cleanup, deterministic stdlib `gzip` (`compresslevel=6`, `mtime=0`) with runtime `zlib` metadata recording, bounded streaming decompression enforcing all input/output/ratio/EOF/trailing-byte checks, and `ArchiveStoreReader` / `ArchiveStoreWriter` protocols backed by `LocalArchiveStore`.
- **Focused validation:** Unit tests for symlink/traversal refusal, mid-stream zip-bomb abort, temp-budget cleanup, and write-once `os.link` contention.

### Task 3: Archive builder, atomic concurrent protocol, verifier, extractor, and public API (`builder.py`, `verifier.py`, `__init__.py`)
- **Files:**
  - `[NEW]` `src/cks_picks_cfb/season/archive/builder.py`
  - `[NEW]` `src/cks_picks_cfb/season/archive/verifier.py`
  - `[NEW]` `src/cks_picks_cfb/season/archive/__init__.py`
- **Intended change:** Implement `create_prepared_archive()` (contract-driven inventory check, bounded Parquet `PAR1` + footer row-count check, inherited + boundary `season_verification_v2` validation across `core_v1`..`resume_v2`, cross-zlib reuse pre-check, atomic `scientific-identity.json` claim, `archive-manifest.json` publication, `runs/.../bundles/<bundle_id>.json` commit point, and post-publish readback), `bind_release_to_bundle()`, `resolve_run_bundle()`, `inspect_archive_bundle()`, `verify_archive_bundle()`, and transactional `extract_archive_bundle()` (never following arbitrary manifest `uri` strings; rolling back extracted files on any error).
- **Focused validation:** End-to-end build $\rightarrow$ inspect $\rightarrow$ verify (unanchored & anchored) $\rightarrow$ extract byte-equality tests.

### Task 4: Synthetic historical/large fixtures and comprehensive test suite (`season_archive_fixtures.py`, `test_season_archive_local.py`)
- **Files:**
  - `[NEW]` `tests/season_archive_fixtures.py`
  - `[NEW]` `tests/test_season_archive_local.py`
- **Intended change:** Build synthetic prepared directories for `core_v1`, `charts_v1`, `charts_v2` (pre-`0029` and post-`0029`), `charts_v3`, `resume_v1`, and `resume_v2` (with and without `score_reconciliation_exceptions`), plus a realistic large-release synthetic fixture with repeated provenance/projection structures, and exercise every required positive, negative, independent-process concurrency (`multiprocessing` `spawn`), interruption, corruption, cross-zlib reuse, trust-anchor, resource-limit, and byte-recovery test.
- **Focused validation:** Full `pytest` run on `tests/test_season_archive_local.py` plus repository lint, contracts, quality, docs, and diff checks.

## Validation

Required validation commands in `.worktrees/n1a-local-release-archive`:

1. `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/pytest -q tests/test_season_archive_local.py`
2. `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/pytest -q tests/test_season_verification.py tests/test_season_projection_common.py tests/test_season_release.py` (confirming zero regressions in related pure season suites without touching restricted resources)
3. `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/ruff check src/cks_picks_cfb/season/archive tests/season_archive_fixtures.py tests/test_season_archive_local.py`
4. `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/ruff format --check src/cks_picks_cfb/season/archive tests/season_archive_fixtures.py tests/test_season_archive_local.py`
5. `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/python contracts/validation.py`
6. `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/python -m cks_picks_cfb.quality --verify-registry`
7. `PYTHONPATH=src:. /Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.venv/bin/mkdocs build --strict`
8. `git diff --check` and `git status --short` (confirming zero modified baseline files and zero untracked leftovers).

Mandatory test scenarios verified by `tests/test_season_archive_local.py`:
- Complete valid bundle across `core_v1`, `charts_v1`, `charts_v2` (pre/post-`0029`), `charts_v3`, `resume_v1`, `resume_v2` (18-file without score exceptions and 19-file with score exceptions).
- Repeated identical archive submission (idempotent reuse, zero overwrites) and cross-encoder/different-gzip-level representation reuse without overwriting existing blobs or manifest.
- Same `run_id` with changed local URI paths (`RunUriVariantError` by default; distinct `bundle_id` with `allow_uri_variant=True` under exact URI allowlist; `AmbiguousRunArchiveError` on unanchored run lookup; exact disambiguation via `TrustedArchiveAnchor`).
- Same `run_id` with changed `correction-report.json` or non-URI control field (`ProvenanceVariantError`, refused even when `allow_uri_variant=True`).
- Same `run_id` with changed scientific/serving content (`ScientificPayloadDivergenceError`, unconditionally refused).
- Independent OS-process concurrency (`multiprocessing.get_context("spawn")`):
  - Two simultaneous identical submissions.
  - Two simultaneous submissions with differing scientific content.
  - Two simultaneous URI variants with `allow_uri_variant=False`.
  - Simultaneous conflicting release bindings (`ReleaseBundleConflictError`).
- Interruption after claiming `scientific-identity.json` (fails closed on read; recovers cleanly on retry; still blocks conflicting scientific writers).
- Interruption after `bundles/<bundle_id>/archive-manifest.json` publication before `runs/.../bundles/<bundle_id>.json` registration (fails closed with `require_registered=True`; recovers cleanly on retry).
- Missing artifact, extra unexpected artifact, duplicate logical URI, duplicate JSON keys, non-finite JSON values, unsupported schema version, unsupported encoding, wrong row counts, corrupt Parquet magic/footer, incorrect checksum/size, corrupted compressed stream, and truncated stream.
- Symlink refusal (file, intermediate directory, pinned exceptions, extraction target) and path traversal (`..`, absolute paths, arbitrary poisoned `manifest["output_refs"][*]["uri"]` never opened).
- Untrusted archive-manifest replacement (`SELF_CONSISTENT_UNANCHORED` vs. `UntrustedArchiveError` under `TrustedArchiveAnchor`; content authentication vs. manifest-representation authentication).
- Realistic large-release synthetic fixture archival/recovery and clean rollback under compressed, decompressed, aggregate, manifest, Parquet-footer, and temporary-staging resource-limit violations (leaving zero partial published archives or partial extractions).
- Exact byte-for-byte recovery of all original files (including original local `uri` fields in `run-manifest.json` and `verification.json`).

## Handoff/amendments

- **Approval state:** Approved by owner on 2026-12-19; implemented and verified in `.worktrees/n1a-local-release-archive` on branch `infra/n1a-local-release-archive`.
- **Isolation rule:** Execute in a fresh Terra implementation session exclusively inside `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.worktrees/n1a-local-release-archive` on branch `infra/n1a-local-release-archive`. Do not touch `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb` (`dev`), any other worktree, Neon, R2, research directories, or 2026 data. Keep all commits local on `infra/n1a-local-release-archive` (no merge to `dev`, no push).
- **Amendment rule:** Mechanical implementation adjustments that preserve every interface, invariant, scope boundary, and acceptance criterion above must be recorded under this heading. Any material conflict or any apparent need to modify an existing repository file requires an immediate stop and escalation back to planning.
- **Mechanical implementation notes (zero material amendments):**
  - Conditional `score_reconciliation_exceptions` restores under `pinned/<validated_relative_uri>` (`logical_uri = "season-pinned:<validated_relative_uri>"`) so repository-relative pinned paths can never collide with top-level prepared directory filenames and extracted 19-file bundles re-archive round-trip to the exact same `bundle_id`.
  - On macOS/Darwin, `os.open(..., os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)` returns `ENOTDIR` on directory symlinks; `fs_safety.py` inspects `lstat` (`follow_symlinks=False`) on open errors so symlinked directories consistently raise `ArchivePathSafetyError` with explicit symlink-refusal diagnostics.

### Copy-ready Terra handoff prompt

```text
Use the repository-local implement-plan skill and implement the approved contract inside the isolated worktree `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.worktrees/n1a-local-release-archive` (branch `infra/n1a-local-release-archive`) at:

docs/plans/2026-12-19/n1a-local-release-archive.md

Treat it as authoritative. Work exclusively inside `.worktrees/n1a-local-release-archive`; do not touch the root worktree, any other agent's worktree, shared indexes/status/Makefile, existing production modules, Neon, R2, research files, or 2026 data. Run all required validation, record `session_logs/2026-12-19/n1a-02-implement-local-release-archive.md`, commit locally on `infra/n1a-local-release-archive`, and do not merge or push. This request explicitly authorizes implementation.
```

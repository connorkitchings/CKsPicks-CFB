# Session: Implement N1b Phase 1 (Offline R2 Archive Transport and Synthetic Rehearsal Harness)

## TL;DR

- **Worked On:** Offline Phase 1 implementation (Tasks 1–4) of the approved `N1b` contract: pre-`N1b` `N1a` hardening fixes, dedicated hermetic Cloudflare R2 archive reader/writer (`r2_store.py`), synthetic rehearsal harness & strictly rehearsal-scoped CLI (`rehearsal.py`, `scripts/ops/rehearse_r2_archive.py`), and comprehensive offline fake-R2/fault-injection test suite (`tests/test_season_archive_r2.py`).
- **Outcome:** Completed and validated Tasks 1–4 plus all owner pre-Task-5 rehearsal harness review corrections strictly offline on stacked branch `infra/n1b-r2-release-archive` inside `.worktrees/n1a-local-release-archive` (`49 passed` in archive suites, `251 passed` in related season suites, all 8 offline gates passing). Stopped at the Task 5 live rehearsal authorization gate with zero cloud calls, zero DB access, and zero edits to `dev` or `infra/n1a-local-release-archive`.
- **Plan Contract:** [`docs/plans/2026-12-20/n1b-r2-release-archive-transport.md`](../../docs/plans/2026-12-20/n1b-r2-release-archive-transport.md)
- **Approval / Status:** `In Progress` — Phase 1 (Tasks 1–4) complete and validated; Task 5 (live synthetic R2 rehearsal) gated on owner bucket/credential provisioning and separate explicit authorization.
- **Blockers:** Task 5 intentionally gated (awaiting `cks-picks-cfb-archive` bucket, bucket-scoped `CFB_R2_ARCHIVE_READ_*` / `CFB_R2_ARCHIVE_WRITE_*` tokens, optional 1-day `rehearsal-locked/n1b/` Bucket Lock, and explicit live execution approval).
- **Next:** Owner provisions Cloudflare R2 bucket and credentials per the Task 5 checklist and authorizes live synthetic rehearsal execution.

**tags:** ["implementation", "infrastructure", "archive", "r2", "n1b"]

## Context and Decisions

- Executed exclusively inside `/Users/connorkitchings/Desktop/Repositories/ckspicks-cfb/.worktrees/n1a-local-release-archive` on stacked branch `infra/n1b-r2-release-archive` starting at `c65939f2`, preserving `infra/n1a-local-release-archive` untouched at `9acaa719` and leaving `dev` and Claude's V6 research completely undisturbed.
- Preserved every `N1a` architectural invariant and implemented all `N1b` Refinements A–G plus all 6 Carbon High review remediations:
  - Zero coupling to `cks_picks_cfb.data.storage.r2.R2Storage`; zero read caching; zero `DeleteObject` / `DeleteObjects` calls anywhere.
  - Hermetic `botocore.session.Session` isolated from ambient `AWS_*` env/profiles, `s3={"addressing_style": "path"}`, `verify=True`, runtime `botocore >= 1.36.0` check, `request_checksum_calculation="when_required"`, `response_checksum_validation="when_required"`, and `retries={"total_max_attempts": 1, "mode": "standard"}`.
  - Application-owned `R2RetryPolicy`, symbolic `Error.Code`-first classification (protecting against `botocore` `CompleteMultipartUpload` `200`-to-`500` XML rewrites), split `409` handling (`ObjectLockedByBucketPolicy` vs. retryable `ConditionalRequestConflict`/`OperationAborted`), `ETag` presence assertion, 4-state ambiguous-write resolver, stateless `os.pread` upload retries, unconditional best-effort `AbortMultipartUpload` cleanup never obscuring primary errors, and whole-object vs. pre-first-yield read-retry boundaries.
  - Dedicated `cks-picks-cfb-archive` bucket enforcement, lake-bucket & lake-credential distinctness checks, `field(repr=False)` secret redaction, strict `re.fullmatch` endpoint/namespace guards, and CLI structural hardcoding to `mode="rehearsal"`.
  - Local-derived `TrustedArchiveAnchor` (`build_local_candidate_anchor()`), strict read-only `verify_archive_independently()`, read-only `audit_archive_orphans()`, and secret-free `R2TransportMetrics` / rehearsal JSON receipts.

## Work Completed

- **Task 1 (`f48dbc31`):** Added `ArchiveAuthError`, `ArchiveTransportError`, and `ArchiveAmbiguousWriteError`; decoupled `open_scratch_file()` from `<store_root>/blobs/.staging` via per-call private `0o700` `mkdtemp`+`rmdir` (or explicit `scratch_dir`); added read-only pre-flight `scientific-identity.json` check before Step 1 blob uploads in `create_prepared_archive()`; enforced unconditional canonical byte + record readback in `bind_release_to_bundle()`; wrapped `decompress_stream()` end-to-end in `try...finally: it.close()`; added 4 regression tests in `tests/test_season_archive_local.py` (`34 passed`).
- **Task 2 (`58b032fc`):** Implemented `src/cks_picks_cfb/season/archive/r2_store.py` (`R2ArchiveConfig`, `validate_reader_writer_pair`, `R2RetryPolicy`, `R2TransportMetrics`, `S3ArchiveClient`, `create_hermetic_r2_client`, `R2ArchiveStoreReader`, `R2ArchiveStoreWriter`, `ArchiveOrphanReport`, `audit_archive_orphans`) and exported public symbols in `__init__.py`.
- **Task 3 (`c4f18932`):** Factored `inspect_local_prepared_candidate()` in `builder.py`; implemented `src/cks_picks_cfb/season/archive/rehearsal.py` (`build_local_candidate_anchor`, `verify_archive_independently`, `run_r2_archive_rehearsal`, optional Bucket Lock `409` experiment) and `scripts/ops/rehearse_r2_archive.py` (structurally incapable of targeting canonical namespace).
- **Task 4 (`cc13176e`):** Implemented `tests/test_season_archive_r2.py` with a thread-safe strongly consistent `FakeR2Bucket`/`FakeR2Client` simulator and 12 comprehensive test groups covering credential/bucket/endpoint/prefix isolation, symbolic `200`-to-`500` classification, `412`/`409` conflicts, `> 5 MiB` multipart upload & abort cleanup, all 4 ambiguous-write states on both `PutObject` and `CompleteMultipartUpload`, streaming read retries & truncation, `SSLError` exclusion, concurrent cross-zlib writers & bindings, interrupted Step 1–4 recovery, orphan accounting, and full rehearsal + Bucket Lock `409` execution.
- **Pre-Task-5 Owner Review Corrections:**
  1. Tightened `_probe_readonly_token_rejects_write()` to require prior positive read/list verification (`readonly_positive_read_list`) AND exact HTTP `403` + `AccessDenied`, explicitly rejecting `401 ExpiredToken`, `403 SignatureDoesNotMatch`, `403 InvalidAccessKeyId`, `403 AccountProblem`, missing/numeric-only codes, and write-enabled reader tokens.
  2. Added deterministic unlocked-namespace conditional-write probes `_probe_conditional_put_412()` and `_probe_conditional_multipart_412()` verifying HTTP `412 PreconditionFailed` and byte-identical original object preservation on both `PutObject(IfNoneMatch="*")` and `CompleteMultipartUpload(IfNoneMatch="*")`.
  3. Added deterministic unlocked-namespace `_probe_interrupted_multipart_abort()` interrupting a `> 5 MiB` upload at Part 2 after Part 1 succeeds, exercising the real `AbortMultipartUpload` cleanup path, confirming `HeadObject -> 404`, and distinguishing `cleanup_status="confirmed"` vs. `"unresolved"`.
  4. Added `MANDATORY_REHEARSAL_CHECKS` fail-closed completeness enforcement (`overall_passed`, `mandatory_checks_complete`, `missing_mandatory_checks`), removed `--skip-multipart` from `scripts/ops/rehearse_r2_archive.py`, added 3 targeted regression test suites (`15 passed` in `tests/test_season_archive_r2.py`), and verified worktree execution using the shared repository `.venv` (`../../.venv/bin/python` and `UV_PROJECT_ENVIRONMENT=../../.venv uv run --no-sync python`).

## Files Modified

- `src/cks_picks_cfb/season/archive/errors.py` — Added `ArchiveAuthError`, `ArchiveTransportError`, and `ArchiveAmbiguousWriteError`.
- `src/cks_picks_cfb/season/archive/store.py` — Added `open_private_scratch_file()` and decoupled read-only scratch space from `<store_root>/blobs/.staging`.
- `src/cks_picks_cfb/season/archive/builder.py` — Added pre-flight `scientific-identity.json` check, unconditional canonical readback in `bind_release_to_bundle()`, and `inspect_local_prepared_candidate()`.
- `src/cks_picks_cfb/season/archive/codecs.py` — Wrapped full `decompress_stream()` body in `try...finally: it.close()`.
- `src/cks_picks_cfb/season/archive/r2_store.py` — New dedicated hermetic Cloudflare R2 reader/writer transport, retry/conflict/ambiguous-write state machine, metrics, and read-only orphan audit.
- `src/cks_picks_cfb/season/archive/rehearsal.py` — New synthetic rehearsal harness, local-derived trust anchor builder, independent reader verifier, and optional Bucket Lock `409` probe.
- `src/cks_picks_cfb/season/archive/__init__.py` — Exported new `N1b` public symbols.
- `scripts/ops/rehearse_r2_archive.py` — New strictly rehearsal-scoped CLI (`mode="rehearsal"`, `--confirm-rehearsal` required).
- `tests/test_season_archive_local.py` — Added 4 Task 1 hardening regression tests (`34 passed`).
- `tests/test_season_archive_r2.py` — New offline fake-R2 simulator and failure-injection suite (`12 passed`).
- `docs/plans/2026-12-20/n1b-r2-release-archive-transport.md` — Recorded Phase 1 completion status, commit lineage, mechanical notes, and remaining Task 5 live gate.
- `session_logs/2026-12-20/n1b-02-implement-r2-release-archive.md` — This implementation session log.

## Validation

- [x] `PYTHONPATH=src:. ../../.venv/bin/pytest -q tests/test_season_archive_local.py tests/test_season_archive_r2.py` (`49 passed` = `34` local + `15` R2/rehearsal)
- [x] `PYTHONPATH=src:. ../../.venv/bin/pytest -q tests/test_season_verification.py tests/test_season_projection_common.py tests/test_season_release.py` (`251 passed`)
- [x] `../../.venv/bin/ruff check src/cks_picks_cfb/season/archive scripts/ops/rehearse_r2_archive.py tests/season_archive_fixtures.py tests/test_season_archive_local.py tests/test_season_archive_r2.py` (`All checks passed!`)
- [x] `../../.venv/bin/ruff format --check src/cks_picks_cfb/season/archive scripts/ops/rehearse_r2_archive.py tests/season_archive_fixtures.py tests/test_season_archive_local.py tests/test_season_archive_r2.py` (`15 files already formatted`)
- [x] `PYTHONPATH=src:. ../../.venv/bin/python contracts/validation.py` (`Contracts validation passed.`)
- [x] `PYTHONPATH=src:. ../../.venv/bin/python -m cks_picks_cfb.quality --verify-registry` (`{"checks": 32, "problems": []}`)
- [x] `../../.venv/bin/mkdocs build --strict -d /tmp/n1b-mkdocs-check` (`Documentation built cleanly`)
- [x] `PYTHONPATH=src:. ../../.venv/bin/python scripts/ops/rehearse_r2_archive.py --help` and `UV_PROJECT_ENVIRONMENT=../../.venv PYTHONPATH=src:. uv run --no-sync python scripts/ops/rehearse_r2_archive.py --help` (verified in worktree without local `.venv`)
- [x] `git diff --check` and `git status --short` (clean tree, zero unauthorized edits)

## Amendments and Blockers

- **Mechanical notes (zero material amendments):** Factored `inspect_local_prepared_candidate()` in `builder.py` for DRY local anchor derivation; caught `ArchiveCodecError` alongside `ArchiveIntegrityError` inside `_verify_ambiguous_blob_commit()` to ensure corrupt non-gzip bytes during ambiguous recovery record `ambiguous_writes_resolved_conflict` and raise `ArchiveIntegrityError`.
- **Gate:** Stopped at Task 5 live synthetic R2 rehearsal pending owner provisioning of `cks-picks-cfb-archive` and credentials plus separate live authorization.

## Handoff Notes

- **Resume at:** Owner provisions dedicated R2 archive bucket `cks-picks-cfb-archive` and separate reader/writer API tokens (`CFB_R2_ARCHIVE_READ_*` / `CFB_R2_ARCHIVE_WRITE_*`), then explicitly authorizes Task 5 live synthetic rehearsal (`scripts/ops/rehearse_r2_archive.py --confirm-rehearsal ...`).
- **Watch out for:** Do not merge `infra/n1b-r2-release-archive` into `dev` while concurrent V6 research is active; do not push; do not provision an indefinite Bucket Lock on `rehearsal/n1b/` (only use a short 1-day lock on `rehearsal-locked/n1b/` if running the optional `409` experiment, and save the indefinite Bucket Lock for `archives/season-releases/v1/` before `N1d`).

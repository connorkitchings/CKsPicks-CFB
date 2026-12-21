# Session: Plan N1a Local Prepared-Release Archive Contract

## TL;DR

- **Worked On:** Architectural corrections and durable Sol-to-Terra implementation contract for `N1a` (local prepared-release archive construction, five-level identity, atomic concurrent publication, verification, and byte-exact recovery).
- **Outcome:** Persisted approved contract at [`docs/plans/2026-12-19/n1a-local-release-archive.md`](../../docs/plans/2026-12-19/n1a-local-release-archive.md) on isolated branch `infra/n1a-local-release-archive` from baseline `f885c677`.
- **Plan Contract:** [`docs/plans/2026-12-19/n1a-local-release-archive.md`](../../docs/plans/2026-12-19/n1a-local-release-archive.md)
- **Approval / Status:** `Approved` (owner approved direction, `allow_uri_variant=False` default, library-only scope, required contract corrections 1–10, persistence, and fresh-session implementation on 2026-12-19).
- **Blockers:** `None`
- **Next:** Execute implementation in a fresh Terra session on `infra/n1a-local-release-archive` inside `.worktrees/n1a-local-release-archive`.

**tags:** ["planning", "infrastructure", "archive", "n1a"]

## Context and Decisions

- Created isolated worktree `.worktrees/n1a-local-release-archive` on branch `infra/n1a-local-release-archive` from `f885c677` so concurrent V6 E2 research remains completely undisturbed; left shared indexes, `docs/status.md`, roadmaps, `Makefile`, and existing session logs untouched.
- Applied owner decisions and all required contract corrections:
  - Library-only `src/cks_picks_cfb/season/archive/` with zero standalone CLI, zero emergency bypass, and zero changes to existing production modules.
  - Five-level identity model separating `run_id`, raw-content-derived `bundle_id` (independent of compression encoding/zlib version), serving digests, `release_id` bindings, and event identities.
  - Atomic write-once `os.link` claim protocol on `runs/<season>/<run_id>/scientific-identity.json` and commit-point registration `runs/<season>/<run_id>/bundles/<bundle_id>.json`.
  - Three-way difference classifier separating Class A (exact allowlisted local-URI metadata only, `allow_uri_variant=False` default), Class B (`correction_report` or non-URI control provenance, rejected in `N1a`), and Class C (scientific/serving divergence, unconditionally rejected).
  - Narrow `N1a` capabilities (`EXACT_PREPARED_PRESERVATION`, `SERVING_PAYLOAD_VERIFIED`) and two-tier `TrustedArchiveAnchor` verification distinguishing content authentication from manifest-representation authentication.
  - Bounded streaming decompression/input/aggregate/manifest/Parquet-footer/temp-staging limits, duplicate-key/non-finite JSON rejection, and `dir_fd`/`O_NOFOLLOW` filesystem safety.

## Work Completed

- Authored [`docs/plans/2026-12-19/n1a-local-release-archive.md`](../../docs/plans/2026-12-19/n1a-local-release-archive.md) with complete architecture, file map, data contracts, concurrency protocol, validation matrix, and Terra handoff prompt.
- Authored this unique `N1a`-prefixed planning session log.

## Files Modified

- `docs/plans/2026-12-19/n1a-local-release-archive.md` — Approved `N1a` implementation contract.
- `session_logs/2026-12-19/n1a-01-plan-local-release-archive.md` — Planning session log.

## Validation

- [x] `git diff --check` (in `.worktrees/n1a-local-release-archive`)
- [x] `PYTHONPATH=src:. .venv/bin/mkdocs build --strict` (in `.worktrees/n1a-local-release-archive`)

## Amendments and Blockers

- `None`

## Handoff Notes

- **Resume at:** Fresh Terra implementation session executing [`docs/plans/2026-12-19/n1a-local-release-archive.md`](../../docs/plans/2026-12-19/n1a-local-release-archive.md) on branch `infra/n1a-local-release-archive`.
- **Watch out for:** Keep all edits strictly inside `.worktrees/n1a-local-release-archive`; do not touch existing repository files, R2, Neon, research modules, or 2026 data; do not merge into `dev` or push.

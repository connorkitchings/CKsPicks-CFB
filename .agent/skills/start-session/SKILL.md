---
name: start-session
description: Initialize a CFB Model work session, verify the relevant environment safely, review recent work, and route substantial changes to planning contracts or localized changes to the fast path.
---

# Start Session

Prepare a work session before editing implementation files.

## 1. Load context

1. Follow the read order in `AGENTS.md`. For V6 research, skip `docs/status.md` and any material that could expose held outcomes. Identify the selected roadmap deliverable, its acceptance criteria and the next concrete action.
2. Read `.agent/CONTEXT.md` when the work involves architecture, data, modeling, or features.
3. Check the latest eligible handoff and inspect the branch, worktree and recent commits.
4. Preserve all pre-existing worktree changes unless the user explicitly places them in scope.

## 2. Stay credential-free unless the task is authorized to use storage

Follow "Credentials and remote access" in `AGENTS.md`. Do not open or read `.env`.

- For documentation and offline research, load no credentials and verify none. Run project code through `uv run python scripts/ops/run_scoped.py --scope offline -- <command>`.
- Before any remote read, including one made indirectly by an existing utility, obtain explicit authorization. Inspect unfamiliar data-loading code first.
- For an authorized storage task, verify only what it needs, by variable name and never by value, using the narrowest `run_scoped.py` scope or environment wrapper that covers it. Local storage needs `CFB_MODEL_DATA_ROOT` set and accessible; never create a `./data/` fallback.

## 3. Choose the session path

Use `plan-session` when the request affects architecture, data/model lineage, schemas or migrations, production/deployment behavior, security, or multiple subsystems. Sol performs investigation in Plan Mode; after approval, Sol switches to Code mode solely to save the contract and planning log before the user opens a fresh Terra task.

Use `implement-plan` only when the user provides an exact contract path under `docs/plans/YYYY-MM-DD/` and the plan is Approved or explicitly authorized.

Use the fast path for a localized fix, test, or documentation edit with an established implementation pattern. Still state the intended change, validation, and worktree constraints before editing.

## Checklist

- [ ] Critical project context and recent logs reviewed.
- [ ] Git branch, status, and recent commits inspected.
- [ ] Credential-free execution confirmed, or the authorized storage checked by name only.
- [ ] Session routed to `plan-session`, `implement-plan`, or fast path.
- [ ] Validation and approval expectations stated before implementation.

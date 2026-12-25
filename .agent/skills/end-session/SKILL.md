---
name: end-session
description: Close a CFB Model planning, implementation, or fast-path session with scoped validation, complete session logs, safe worktree review, and a local commit on `dev`.
---

# End Session

Close the active session without altering unrelated worktree changes.

## 1. Select validation by session type

### Sol planning session

1. Confirm the implementation contract is saved under `docs/plans/YYYY-MM-DD/` and contains the required lifecycle metadata.
2. Run `git diff --check` and `uv run mkdocs build --quiet`.
3. Do not run data operations or broad formatters for documentation-only persistence.
4. Create a full planning session log that links the plan, approval source, commit policy, validation results, and copy-ready Terra handoff prompt.

### Terra implementation session

1. Run the validation required by the implementation contract plus `git diff --check`.
2. Update the contract to `Implemented` only when its definition of done passes; otherwise leave it `In Progress` and record the blocker.
3. Link the plan, amendments and test results in the session log. State which acceptance criteria passed. For unfinished work, name the unmet criterion, what blocks it and the shortest next action. Keep deferred improvements separate from blockers.

### Fast-path session

1. Run focused tests and checks for the affected components.
2. Use formatting only on files in scope; never run a broad formatter in a dirty worktree without explicit authorization.
3. Create a standard session log with completed work, validation, and handoff details.

## 2. Review and hand off

1. Inspect `git status`, `git diff`, and staged changes if any.
2. Separate intentional session changes from pre-existing user changes.
3. Update documentation when behavior or operational workflow changed. If the week state or selected run changed, update `docs/status.md` — never copy run IDs into other docs.
4. Commit the session work locally on `dev` with a conventional commit message. If the work was on a local branch or worktree, merge it back into local `dev` and delete the branch.
5. Push only when the owner says the work is ready: follow the AGENTS.md "Pushing `dev`" routine (`git fetch origin`, rebase onto `origin/dev`, re-run the checks, then one `git push origin dev`). Production database changes, Production releases and rollback still need the owner's explicit go-ahead.

## Session-log minimum

Every session log must include: worked-on outcome, decisions, files changed, validation results, blockers, precise next step, and links to any implementation contract or amendment.

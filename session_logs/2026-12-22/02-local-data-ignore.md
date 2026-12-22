# Session — Local data exclusions

## TL;DR

- **Worked on** local export, backup, research and restore exclusions.
- **Outcome** Raw files stay local during normal Git staging. Existing tracked evidence stays tracked.
- **Plan contract** N/A (fast path).
- **Approval** Owner requested Git exclusions and a Neon cost review.
- **Blockers** None.
- **Next** Pause after the parallel coverage work.

**tags** ["git", "storage"]

## Context and decisions

The season directory already excludes the 57-file serving export. The V6 lab is outside the repository. No database, billing or R2 changes.

## Work completed and files modified

- Extended `.gitignore` for future local output directories and the existing root scratch file. Preserved README visibility.
- Inspected the unpushed object list against the local origin/dev reference. No new raw artifacts were present.

## Validation

- [x] Checked all 57 serving-export paths and representative future paths with Git.
- [x] Checked that source, evidence and README paths remain visible.
- [x] Ran `git diff --check`.

## Handoff notes

Git ignore rules do not untrack existing evidence. Keep private raw exports under the excluded directories.

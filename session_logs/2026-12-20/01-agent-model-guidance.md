# Session — Model choice and subagent guidance

## TL;DR

Added the owner's model preferences and migration reminder using the documentation fast path. No workflow or permissions changed.

**tags:** ["documentation", "agents"]

## Context and Decisions

Use Gemini Neon High for routine implementation and Carbon High for complex migration design and review. Claude uses Sonnet for execution and Opus for judgment.

## Work Completed

Documented file ownership, worker briefs, isolation, validation and handoff responsibilities.

## Files Modified

- `.agent/CONTEXT.md` contains the task and model guide and links to the current Git workflow.
- `contracts/README.md` prompts the owner before the migration command.

## Validation

- [x] Contract sync, Markdown links and whitespace checks.

## Amendments and Blockers

None.

## Handoff Notes

The reminder is documentation only. It does not change the active model.

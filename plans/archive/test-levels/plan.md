---
gist: "Read me when: you declare the full level of a repository whose tests hosted CI does not run, or you read the shared facts of this child plan."
---

# Plan: declare the full level and record the hosted-CI gap

This file is the high-level plan. The detail is in `steps/`. Every step is self-contained. Read this file for the shared facts.

## Approach

Hosted CI is not the source of truth for this repository, so the declaration cannot copy a workflow. The `full` level has the commands that the repository documents for its own tests (`AGENTS.md`, `README`, scripts). The audit counts the tests that hosted CI does not run. The owner uses this number to decide about a CI job. This plan adds none.

## Facts

- The runner is in `RALPH_RUNNER`, or `$REPOS_ROOT/ralph-looper`. Check that `lib/levels.py`, `lib/checkpoint.py`, `lib/evidence.py`, `lib/suite_ids.py` and `plans/test-scheduling/pilot/audit.py` exist there. If one is missing, set the step `blocked`.
- Read `RALPH_RUNNER`, `REPOS_ROOT` and `RALPH_WORK` with `env`. Write the literal path in each later command. The agent allowlist can refuse a command that expands a variable, and `ls`, `mkdir` or `cd` outside this worktree. A refused command is not a refused Bash.
- The audit tool reads the committed state. If the repository has `scripts/build_indexes.py`, run it and commit before the audit.
- If the repository has a workflow that runs some tests, `ci_workflow` names it and the parity test compares it. If it has none, leave out `ci_workflow` and `ci_only`. The parity test then checks only the keys and the paths.
- The driver runs each command of a level with `bash -c`, one command at a time. The runner does not skip a `ci_only` command, so a command that runs only in hosted CI goes in `ci_only`.
- Use `<scratch>` and `<runner>` in a record, not a personal path.
- Take each command from the audit of this repository. Do not copy a command from another repository.

## Steps

| Step | Goal | Depends on |
| --- | --- | --- |
| [f01-audit](./steps/f01-audit.md) | Base commit, commands, three run times, equal IDs and the gap in numbers. | none |
| [f02-declare](./steps/f02-declare.md) | `test-levels.toml` with `full`, the parity test, the full check and the verdict `fresh`. | f01 |

## Parallelism

None. Use `jobs: 1`. Run `python3 scripts/plan_preflight.py plans/test-levels` before the first run. It must pass.

## Risks

- **The three ID lists differ.** Set `f01-audit` `blocked`. The owner decides.
- **No documented test command.** Set `f01-audit` `blocked`. Do not guess a command.

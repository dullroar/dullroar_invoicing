# Goal: declare the full level of a repository with tests that hosted CI does not run

## Ralph loop prompt

Use this prompt for each loop iteration. It has no chat history, so keep it complete.

> You work on plan `test-levels` in this repository. Read `AGENTS.md`, then `plans/test-levels/goal.md` and `plan.md`.
> Open the step file you were given. Work only in the worktree you were given, on its branch.
> Do only that step. Change only the files in `touches`.
> Run the `gate` command. If it fails, find the cause and fix it. Do not weaken or delete the gate.
> When the gate passes, commit. The driver checks the gate and the scope again.
> If you cannot finish, write what remains under "Resume notes" in the step file, and commit.
> If you are blocked, write the reason under "Resume notes". Do not guess.
> Never push, publish, change a remote or change a GitHub setting. Never run `ralph-pusher`.
> Never change a control, the pin, `controls.toml`, a workflow or the gate of an existing plan.
> Never write secrets or personal data in any file. Write in Simplified Technical English.

## Goal

The audit of the plan `test-scheduling` found tests in this repository that hosted CI does not run, or a repository with no hosted test workflow. This plan declares the `full` level from the commands that the repository documents for its own tests. It records the gap in numbers. It does not add a CI job: the owner decides that.

## Done when

- `plans/test-levels/records/audit.md` has the base commit, the commands, three run times, equal test IDs and a section `## Gap`.
- `test-levels.toml` has the `full` level. The validator and the full check pass. The IDs equal the audit.
- `plans/test-levels/records/declare.md` has the verdict `fresh` and the line `gap-tests: <number>`.
- Every step is `done` with evidence.

## Out of scope

- Any other repository. Pushing, publishing, changing a remote or a GitHub setting.
- A new CI job, a change to a workflow, a control, the pin, the gate of an existing plan or a test.

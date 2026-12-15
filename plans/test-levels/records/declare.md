---
gist: "Read me when: you check how the full level of this repository was declared, checked and proved fresh."
---

# Declare record

runner-commit: 866c80f162ca8697a345dbeb5933a33c8434e8ce
validator: ok
full-level: passed
ids-equal-to-audit: yes
verdict: fresh
gap-tests: 673

## Commands

All commands use `<runner>` for the runner and `<scratch>` for a scratch directory outside the repository.

- `python3 -I <runner>/lib/levels.py validate test-levels.toml` printed `levels: ok`.
- `python3 -I <runner>/lib/checkpoint.py check . test-levels <scratch>/rt/test-levels a243fc3 --level full` ended with `CHECK PASSED`. The one command, `uv run pytest -v`, took 20.9 s. The head commit was `a243fc3`.
- `python3 -I <runner>/lib/suite_ids.py compare <audit IDs> <check IDs>` exited 0 and printed `equal: 673 IDs before, 678 IDs after`. The five new IDs are the tests of `tests/test_levels_parity.py`.
- `python3 -I <runner>/lib/evidence.py status . test-levels <scratch>/rt/test-levels` printed `verdict fresh`.
- `python3 tests/test_levels_parity.py` passed: 5 tests, 1 skip (see below).

## Notes

- The audit did not keep its ID list. The check IDs without the five new parity IDs have 673 lines. Their hash is `19f2518bd01d52e7`. This equals the hash in the audit record, so the IDs are equal.
- `timeout_minutes` is 10. Three times the median of 20.5 s is about one minute. The rule sets a minimum of 10 minutes.
- The report split is `no`. The suite command is not changed.
- No `ci_workflow` is set. The one hosted workflow runs no test. The parity test skips the workflow comparison and checks the keys. It finds a changed copy in memory.

## Skipped checks

- Workflow parity: skipped by design, because the hosted workflow runs no test. Remaining risk: none now. If an owner adds a hosted test job, set `ci_workflow` so that the parity test compares it.

## CI

No CI job was added. The owner decides whether to add one. The gap is 673 tests that hosted CI does not run.

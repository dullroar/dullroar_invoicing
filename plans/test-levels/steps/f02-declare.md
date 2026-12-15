---
id: f02-declare
status: done
depends_on: [f01-audit]
touches:
  - test-levels.toml
  - plans/test-levels/records/audit.md
  - tests/test_levels_parity.py
  - plans/test-levels/records/declare.md
  - plans/test-levels/steps/f02-declare.md
lane: none
requirements: [R2]
gate: test -s test-levels.toml && python3 tests/test_levels_parity.py && grep -q '^validator: ok$' plans/test-levels/records/declare.md && grep -q '^full-level: passed$' plans/test-levels/records/declare.md && (grep -q '^ids-equal-to-audit: yes$' plans/test-levels/records/declare.md || (grep -q '^ids: none$' plans/test-levels/records/declare.md && grep -q '^ids-reason: .' plans/test-levels/records/declare.md)) && grep -q '^verdict: fresh$' plans/test-levels/records/declare.md && grep -Eq '^gap-tests: [0-9]+$' plans/test-levels/records/declare.md && grep -Eq '^runner-commit: [0-9a-f]{40}$' plans/test-levels/records/declare.md && (test ! -f scripts/build_indexes.py || python3 scripts/build_indexes.py --check) && python3 scripts/plan_preflight.py plans/test-levels && (test ! -f scripts/check_context.py || python3 scripts/check_context.py) && git diff --check
claimed_by: claude cli-default
claimed_at: "2026-12-15T16:47:18Z"
evidence: gate passed 2026-12-15 at tree ee93c292c073 (driver-verified)
---

# Declare the full level and check the head

## Change

- Bash works. `docker` is not on the allowlist, so a direct `docker ...` call is refused; that refusal is for that command only. Run the suite as `bash scripts/test_docker.sh`, or through the audit tool with `python3 -I <runner>/...`. A refused command is not a refused Bash: try the next command.
- This repository may lack `scripts/build_indexes.py`, `scripts/check_context.py` or `plans/AGENTS.md`. Run a script only if it exists; the gate does the same. Create no `plans/AGENTS.md`. A `python3 -I` call with a literal path outside this worktree is allowed. To list or read files there, use the Glob and Read tools, not `ls` or `cat`.
- Find the runner as in `f01-audit`. Check `lib/levels.py`, `lib/checkpoint.py`, `lib/evidence.py` and `lib/suite_ids.py`.
- `test-levels.toml` (new, at the root): `schema_version = 1` and `[levels.full]` with the documented test command and the checks of the audit. `ids` from the audit. `timeout_minutes`: three times the median, at least 10. If a workflow runs some tests, set `ci_workflow` and put each CI-only command in `ci_only`. No other level.
- `tests/test_levels_parity.py` (new). Standard library only. Do not import runner code. It checks the keys that it uses. If `ci_workflow` is set, it compares the workflow commands with the full level after the known differences (name each one), and a changed copy in memory must be found.
- Report split. If the audit says `report-split: yes`, logs of the suite break the runner report. Keep the same discovery and give the report a buffer that prints after the suite: `python3 -c "import io,sys,unittest; s=io.StringIO(); r=unittest.TextTestRunner(stream=s,verbosity=2).run(unittest.defaultTestLoader.discover('<start dir>', pattern='<pattern>')); sys.stdout.write(s.getvalue()); sys.exit(not r.wasSuccessful())"`, with the environment prefix of the documented command (for example `PYTHONPATH=src`). Do not drop a stream with `2>/dev/null`. Run the audit tool again with that command and replace `plans/test-levels/records/audit.md` with its record. The parity test names this as a known difference from the workflow command.
- pytest. Set `ids = "pytest-verbose"` and keep `-v` in the suite command. In a Docker script, add `-v` to its pytest call in `scripts/test_docker.sh` (only that flag) and run the audit again with `--ids pytest-verbose`; replace the audit record. If one run of the suite prints more than one pytest summary line (two pytest calls), the IDs cannot come from one log: set no `ids`, and write `ids: none` and `ids-reason: <one sentence>` in place of `ids-equal-to-audit: yes`.
- Write `plans/test-levels/records/declare.md` with a `gist` key in the front matter, then these lines. Write a line only after you proved it.
  - `runner-commit: <40-character commit of the runner>`
  - `validator: ok` after `python3 -I <runner>/lib/levels.py validate test-levels.toml` prints `levels: ok`.
  - `full-level: passed` after `python3 -I <runner>/lib/checkpoint.py check . test-levels <scratch>/rt/test-levels <head> --level full` ends with `CHECK PASSED`. Commit first.
  - `ids-equal-to-audit: yes` after `python3 -I <runner>/lib/suite_ids.py compare <audit IDs> <check IDs>` exits 0.
  - `verdict: fresh` after `python3 -I <runner>/lib/evidence.py status . test-levels <scratch>/rt/test-levels` prints `verdict fresh`.
  - `gap-tests: <the number of the audit>`
- Add the commands, their times and each skipped check. State that no CI job was added and that the owner decides.

## Do not change

- `.github/workflows/`, `controls.toml`, the pin, the gate and any existing plan. Any test. Any file outside `touches`.

## Done when

- The gate passes. Record the revision, the commands, the results and each skipped check in "Resume notes".

## Record

Set `status: done`. Fill `evidence` with the gate command, the result and the date.
If you cannot finish, write "Resume notes" below. Keep the status `in_progress`.

## Resume notes

- Runner commit: `866c80f162ca8697a345dbeb5933a33c8434e8ce`.
- Commands run: validator (`levels: ok`), full check (`CHECK PASSED`, 20.9 s), IDs compare (exit 0, 673 before, 678 after, five new parity IDs), evidence status (`verdict fresh`), `python3 tests/test_levels_parity.py` (5 tests, 1 skip), `python3 scripts/build_indexes.py --check`.
- Skipped: workflow parity comparison, because the one hosted workflow runs no test. No CI job was added. The owner decides.
- Details: `plans/test-levels/records/declare.md`.

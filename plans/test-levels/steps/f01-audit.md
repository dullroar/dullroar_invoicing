---
id: f01-audit
status: done
depends_on: []
touches:
  - plans/test-levels/records/audit.md
  - plans/AGENTS.md
  - plans/test-levels/steps/f01-audit.md
lane: none
requirements: [R1]
gate: test -s plans/test-levels/records/audit.md && grep -Eq '^base-commit: [0-9a-f]{40}$' plans/test-levels/records/audit.md && grep -Eq '^run-3-seconds: [0-9.]+$' plans/test-levels/records/audit.md && grep -q '^ids-equal: yes$' plans/test-levels/records/audit.md && grep -q '^## Gap$' plans/test-levels/records/audit.md && grep -Eq '^gap-tests: [0-9]+$' plans/test-levels/records/audit.md && (test ! -f scripts/build_indexes.py || python3 scripts/build_indexes.py --check) && python3 scripts/plan_preflight.py plans/test-levels && (test ! -f scripts/check_context.py || python3 scripts/check_context.py) && git diff --check
claimed_by: ""
claimed_at: ""
evidence: "2026-12-15: audit passed (673 IDs, ids-equal yes, median 20.5 s); record in plans/test-levels/records/audit.md; gap-tests 673; gate command passed."
---

# Audit the base state, the test IDs and the hosted-CI gap

## Change

- Bash works. `docker` is not on the allowlist, so a direct `docker ...` call is refused; that refusal is for that command only. Run the suite as `bash scripts/test_docker.sh`, or through the audit tool with `python3 -I <runner>/...`. A refused command is not a refused Bash: try the next command.
- This repository may lack `scripts/build_indexes.py`, `scripts/check_context.py` or `plans/AGENTS.md`. Run a script only if it exists; the gate does the same. Create no `plans/AGENTS.md`. A `python3 -I` call with a literal path outside this worktree is allowed. To list or read files there, use the Glob and Read tools, not `ls` or `cat`.
- If `scripts/build_indexes.py` exists, run it first. Commit.
- Find the runner (see `plan.md`). Check that `plans/test-scheduling/pilot/audit.py` exists there.
- Find the test command that the repository documents. Run the audit with it. It makes three runs:
  `python3 -I <runner>/plans/test-scheduling/pilot/audit.py --target . --suite-cmd "<the test command>" --out <scratch>/audit.md --scratch <new empty directory>`
- Copy the record to `plans/test-levels/records/audit.md`. Add a section `## Gap` at the end. First line of the section: `gap-tests: <number>`, the number of test IDs that no hosted workflow runs (all of them, if there is no workflow). Then name each test file or group and the reason. Write `gap-tests: 0` if hosted CI runs all.
- If the three ID lists differ (`ids-equal: no`), do not run again to get a pass. Set this step `blocked` and write the `id-differs` lines in "Resume notes".
- If the tool reports `report-split: yes` (exit 2), run it once more with the buffered form of the same command, which prints the runner report after the suite: `python3 -c "import io,sys,unittest; s=io.StringIO(); r=unittest.TextTestRunner(stream=s,verbosity=2).run(unittest.defaultTestLoader.discover('<start dir>', pattern='<pattern>')); sys.stdout.write(s.getvalue()); sys.exit(not r.wasSuccessful())"`, with the environment prefix of the documented command. Keep the record of that run and name both commands in the notes. Do not drop a stream with `2>/dev/null`.
- pytest. If the suite runs pytest, pass `--ids pytest-verbose` to the audit tool. pytest prints test IDs only with `-v`. On the host, add `-v` to the documented command for the audit and name both commands in the notes. In a Docker script without `-v` (for example `pytest -q`), the audit reports `result: fail (ids not read)`; `f02-declare` adds `-v` and runs the audit again.

## Do not change

- Any file except the record, the index and this step file. The gate. The code, the workflows or the tests.

## Done when

- The gate passes. Record the revision, the command and the result in "Resume notes".

## Record

Set `status: done`. Fill `evidence` with the gate command, the result and the date.
If you cannot finish, write "Resume notes" below. Keep the status `in_progress`.

## Resume notes

- Audit command: `python3 -I <runner>/plans/test-scheduling/pilot/audit.py --target . --suite-cmd "uv run pytest -v" --ids pytest-verbose --out <scratch>/audit.md`. The README documents `uv run pytest -q`; `-v` is added, because pytest prints IDs only with `-v`.
- First audit failed on all three runs: `test_template_smoke.py::FreshCopyTest` found a stale `plans/AGENTS.md`. `python3 scripts/build_indexes.py` fixed it (commit cf34025). The second audit passed: 673 IDs, equal hash in 3 runs, median 20.5 s.
- Gap: hosted `context.yml` runs no test, so `gap-tests: 673`.
- Skipped: direct `uv run pytest` calls in Bash were denied; the audit tool ran the suite. `mkdir` outside the worktree was denied; the audit used its default temporary scratch.

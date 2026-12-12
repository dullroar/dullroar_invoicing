---
id: 01-baseline
status: done
depends_on: []
touches:
  - "plans/test-ci-coverage/records/baseline.md"
lane: none
gate: "test -s plans/test-ci-coverage/records/baseline.md && python3 scripts/plan_preflight.py --all"
requirements: [R1]
evidence: "Exact 302fd9c: three full pytest runs preserved 673 IDs, 672 passes, one plan-history skip and 80 subtests. Separate unittest discovered 43 with one skip. Lint, context and preflight passed. Hosted context baseline and controls-report verified. Profile found 40 raw YAML fixture parses with an estimated 46 ms focused setup savings, while DuckDB views depend on private mutable test roots."
---

# Measure the complete current gate

Record the tested commit, runner/OS, runtime versions, tool and lock pins, working directories, commands and exact check names. Include test node IDs or unittest IDs, parameter cases, subtests, skips and reasons. If a runner has no collection mode, record stable cases from its runner output. List the current hosted jobs and the exact branch rules using an authenticated read-only query. Distinguish hosted required jobs from local and manual jobs.

Run the applicable full suite and representative entry points three times on identical input. Record cold setup and warm measurements separately. For Actions, record queue, checkout, dependency setup, test and artifact/deploy stages separately. Read existing logs for deploy evidence. Leave live publish and deploy events to their regular authorized workflow.

Time fixture assembly and config decoding in `tests/conftest.py`, `tests/test_config.py`, `tests/test_db.py` and `tests/test_store.py`. Trace repeat rate, period and customer fixture data through CLI and business logic. Seed one immutable database or data image when measurement warrants it and copy it before mutations.

Trace callers and measure reads, parses, validation, hashing, setup and subprocess starts. List candidate duplicate assertions by covered invariant, input, observable effect, layer and execution environment. Record the unchanged baseline paths and any commands that could not run. Use this inventory to narrow step 02 and amend any missing paths before starting it.

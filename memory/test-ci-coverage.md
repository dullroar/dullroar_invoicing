---
gist: "Read me when: you change tests, shared fixtures, or test gate evidence."
---

# Test maintenance and evidence

Use only committed synthetic `sample-data/` and isolated temporary data in tests. Keep settings isolated from the user's data and services. Read and parse common metadata once per fixed test snapshot or isolated worker when reuse is safe. Give each test a deep copy of mutable data. Do not cache product validation or file and database boundaries. Tests for changed, missing, invalid or replaced input must exercise the relevant I/O and validation again. The config fixture seed lasts for one test module in one process; a new process reads a new snapshot.

Before adding an assertion, find its existing owner and compare the invariant, input, observable result and layer. Keep distinct positive, negative and boundary cases. Before retiring an assertion, map it to an equivalent retained assertion and update links from every requirement and gate that consumes it. Verify the retained assertion can detect the regression. Do not remove an assertion merely because another test uses similar data.

For the local product gate, run `PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -ra` from the repository root with the project environment and an isolated temporary root. Run `python -m unittest discover -s tests` as an additional check; it mainly discovers control tests and does not replace pytest. Run `python -m ruff check .`, `python3 scripts/plan_preflight.py --all` and `python3 scripts/check_context.py`. Record the exact commit or the full local diff, including untracked files, the environment, commands, outcomes, test counts and skip reasons. A skipped test is not a pass for its behavior. Resolve or report the evidence gap.

The hosted workflow has one `context` job for pull requests, pushes to main and manual dispatch. It runs the tracked secret guard, all-plan preflight and pinned controls, and uploads `controls-report`. Its range secret guard runs only for pull requests. It has no hosted product test job. Check the exact candidate and current branch rules; do not infer product coverage from a successful `context` job. See [baseline](../plans/archive/test-ci-coverage/records/baseline.md) for the measured contract and the [archived verification](../plans/archive/test-ci-coverage/records/verification.md) for the results and evidence gaps at that revision.

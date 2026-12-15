# Audit record

base-commit: cf34025b036a5980a4feee78fe45fd13892a9332
python-version: 3.12.3
suite-command: uv run pytest -v
id-format: pytest-verbose
runs: 3
ci-command: context.yml: python3 scripts/secret_guard.py --tracked
ci-command: context.yml: python3 scripts/secret_guard.py --range "$BASE_SHA..$HEAD_SHA"
ci-command: context.yml: python3 scripts/plan_preflight.py --all
ci-command: context.yml: python3 -m venv "$RUNNER_TEMP/controls-venv"
ci-command: context.yml: . "$RUNNER_TEMP/controls-venv/bin/activate"
ci-command: context.yml: sh scripts/controls-requirements.txt
ci-command: context.yml: echo "$RUNNER_TEMP/controls-venv/bin" >> "$GITHUB_PATH"
ci-command: context.yml: python3 -m deterministic_controls check --root . --profile ci --format json --report "$RUNNER_TEMP/controls.json"
run-1-seconds: 21.2
run-1-exit: 0
run-1-ids: 673
run-1-id-hash: 19f2518bd01d52e7
run-2-seconds: 19.2
run-2-exit: 0
run-2-ids: 673
run-2-id-hash: 19f2518bd01d52e7
run-3-seconds: 20.5
run-3-exit: 0
run-3-ids: 673
run-3-id-hash: 19f2518bd01d52e7
report-split: no
median-seconds: 20.5
ids-equal: yes
result: pass

## Gap

gap-tests: 673

The one hosted workflow, `.github/workflows/context.yml`, runs no test. It runs the secret guard, the plan preflight and the controls (`ci` profile). It never calls `pytest` or `unittest`. So hosted CI runs none of the 673 test IDs.

- `tests/` (all files, 673 IDs, 672 pass and 1 skip): no hosted job runs them. The documented command is `uv run pytest -q` (README, "Checks"). The audit used `uv run pytest -v`, because pytest prints test IDs only with `-v`.
- `tests/test_template_smoke.py` fails if the committed generated indexes are stale. Before the index rebuild commit, all three runs failed on it.
- `tests/test_plan_preflight.py`, `tests/test_secret_guard.py` and `tests/test_workflow.py` overlap with hosted steps only in part. The hosted steps run the scripts, not these tests.

The owner decides whether to add a hosted test job. This plan adds none.

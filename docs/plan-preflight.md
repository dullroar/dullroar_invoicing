# Plan preflight

The plan preflight checker reads a plan before an agent runs it. It finds faults in the step files, such as bad front matter, overlapping `touches` and unsafe lanes.

## Check one plan

```
python3 scripts/plan_preflight.py plans/<plan>
```

Replace `<plan>` with the name of the plan folder. The command exits with 0 when the plan is clean. It exits with a non-zero code when it finds a fault.

## Check all plans

```
python3 scripts/plan_preflight.py --all
```

CI runs this command in the `context` workflow. A fault in any plan fails the workflow.

## Tests

```
python3 -m unittest discover -s tests -p test_plan_preflight.py
```

## Rules

- Do not edit `scripts/plan_preflight.py` or `tests/test_plan_preflight.py`. They are exact copies of the pinned template.
- The linter does not read these two files. They are in the exclude list of `pyproject.toml`.

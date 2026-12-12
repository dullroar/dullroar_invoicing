# Fixture reuse

## Change and boundary

At step 02 starting commit `2ba41b464d13c9dc14f1876b50b8fc9cd3486c46`, `tests/test_config.py` read and parsed the committed synthetic sample in each `raw` fixture. The module-scoped `_raw_seed` now reads and parses it once. The function-scoped `raw` still returns a deep copy. Each test may mutate its copy. Existing tests still serialize their changed data to their own temporary file and call the product `load_config` for validation. The fixture does not cache product configuration, validation results, files or database state.

The seed is a snapshot for the lifetime of this test module in one pytest process. It is not a cache for inputs that change during a run. A new process reads the sample again. Parser tests that exercise invalid or changed input still use their own files. Tests of the sample itself still call `load_config` directly. No application, workflow, or dependency changed.

## Measurements and checks

The step 01 full baseline measured commit `302fd9c9139b2be59ad565326fd9a3a09f8e6147`. Step 01 did not change test content. On the same environment and synthetic data, an instrumented focused run counted calls from the fixture separately from calls through product `load_config`. Before: 40 source reads and 40 fixture YAML parses. After: one source read and one fixture parse. Both runs counted 47 product configuration YAML parses. Each run passed all 53 focused tests. Instrumentation used a scratch pytest plugin and was not part of the timing runs.

Three alternating before and after focused runs, with no overlapping test processes, took 0.36, 0.35, 0.35 seconds before and 0.33, 0.30, 0.30 seconds after, including process startup. Median changed from 0.35 to 0.30 seconds. This is a small focused measurement, not a full-gate result. Full-gate comparison belongs to step 04. All runs used the existing project environment, `PYTHONPATH=$PWD/src`, `PYTHONDONTWRITEBYTECODE=1`, an external temporary root and pytest with `-p no:cacheprovider`.

A scratch two-test probe imported the actual fixtures. Its first test changed a nested client name to an invalid value and confirmed that `load_config` rejected the generated file. Its second test confirmed the original nested value in a fresh fixture, changed it to another valid name and confirmed that `load_config` returned the new value. Both passed. This proves the tested nested isolation and fresh validation path; it does not claim a general cache refresh mechanism. No scratch probe or output is tracked.

The larger database setup cost identified in the baseline remains unchanged. Views bind to each mutable data root, and setup also creates the current-year file. No equivalent reusable database image was demonstrated. Keep the existing isolation and application boundaries.

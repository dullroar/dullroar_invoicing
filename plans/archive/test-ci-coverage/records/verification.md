# Verification

## Scope and review

The original baseline is `302fd9c9139b2be59ad565326fd9a3a09f8e6147`. Paired measurements compare that commit with fixed implementation and guidance head `da416227187e788f5b22c2c72dc7f57ba5301278`. The later step 03 head is `0952f7bbc8d10b687a0c50ae269a68e0da9362c0`; it records the independent review decision. See [review](review.md). The review found no material implementation finding, and its reviewer did not rerun checks.

No test body or assertion was removed. The fixture change preserves separate mutable copies and keeps each product validation call. The existing suite and assertion owners are inventoried in [baseline](baseline.md) and [assertions](assertions.md). The scratch two-test isolation probe and the source-read and product-parse counts are recorded in [reuse](reuse.md). No retained assertion replaced another assertion, so no removal-specific regression mutation was applicable. The scratch probe checks invalid and valid generated inputs and nested-copy isolation; it is not a substitute for the full suite.

No production code, dependency, workflow, action pin, permissions, job condition, matrix, artifact or release behavior changed. The existing hosted workflow runs only `context`: tracked secret guard, PR-only range secret guard, all-plan preflight and pinned controls with a `controls-report` artifact. It does not run the product suite. The baseline branch query reported no required check contexts. This observation does not establish current rules for a later candidate. There are no tag, schedule, release or deployment triggers in the workflow. The hosted implementation candidate and branch rules are verified below.

## Paired local gates

The paired runner exited zero. It used Python 3.14.4 on the baseline WSL2 Linux environment, the same installed locked dependencies and synthetic inputs for both Git-rooted snapshots, isolated external temporary directories, `PYTHONPATH` set to each snapshot's `src`, and no pytest cache. It ran baseline then candidate in pairs one and three, and candidate then baseline in pair two. Collection lists matched exactly: 673 node IDs in each. The baseline inventory lists the IDs and subtest inputs.

Each of the six pytest runs reported 672 passed, one skipped and 80 passing subtests. The skipped `OldCopyTest` / `test_old_copy_matches_after_adopt_apply` requires plan history that was not available. It is an evidence gap, not a passed behavior. Each unittest discovery run reported 43 tests including the same one skip. Unittest discovery is an additional control-oriented check, not the full product suite. Ruff, context, preflight and `git diff --check` passed in each snapshot. No separate coverage instrumentation was used. Unchanged test bodies and equal collected IDs do not prove that every execution path ran.

Wall seconds for the four individually timed commands follow. Context is the pinned `check_context.py` command. The sum omits preflight, diff checking and shell overhead; it is not an end-to-end gate duration.

| Pair | Snapshot | Pytest | Unittest | Ruff | Context | Timed sum |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | Baseline | 18.827 | 7.686 | 0.013 | 0.298 | 26.824 |
| 1 | Candidate | 18.136 | 7.169 | 0.012 | 0.307 | 25.624 |
| 2 | Baseline | 17.022 | 6.724 | 0.012 | 0.286 | 24.044 |
| 2 | Candidate | 17.706 | 6.934 | 0.012 | 0.308 | 24.960 |
| 3 | Baseline | 16.703 | 6.750 | 0.014 | 0.287 | 23.754 |
| 3 | Candidate | 17.956 | 7.420 | 0.013 | 0.306 | 25.695 |

The median pytest time was 17.022 seconds baseline and 17.956 seconds candidate. The ranges were 2.124 and 0.430 seconds. The median timed sum was 24.044 and 25.624 seconds, with ranges of 3.070 and 0.735 seconds. These three pairs do not show a full-gate speedup. Runtime variation and order effects limit inference; the smaller focused fixture improvement in [reuse](reuse.md) does not establish an overall improvement. Do not extrapolate these local times to hosted runners.

## Outstanding evidence

The step 04 evidence marker records the local closing gate. The final archived head requires the full local suite and a fresh hosted context result before merge.

## Hosted implementation candidate

[PR #3](https://github.com/dullroar/dullroar_invoicing/pull/3) had base `302fd9c9139b2be59ad565326fd9a3a09f8e6147`, implementation head `0952f7bbc8d10b687a0c50ae269a68e0da9362c0` and synthetic candidate `ad94c5c2e0c289a9058703fd3d787ac30248216c`. The candidate had the recorded base and head parents and its tree matched the head tree.

- `.github/workflows/context.yml` attempt 1 completed with `context` (success). [Actions run](https://github.com/dullroar/dullroar_invoicing/actions/runs/49020667644)

The archive update requires an independent exact-head run before merge. The PR keeps that final hosted result and merge record.

The context runner checkout log matched `ad94c5c2e0c289a9058703fd3d787ac30248216c`. Both existing secret-guard steps ran and passed, and `controls-report` was present and nonempty. A current branch-rules query matched the empty baseline rules response.

# Assertion ownership

No test or assertion was removed, moved or consolidated. There is no duplicate assertion group with established equivalence at the same input, layer and observable boundary. The full node inventory and gate consumers remain in `baseline.md`. Existing positive and negative configuration tests retain their original assertions and product validation calls. Therefore there is no old-to-new assertion mapping or retained-assertion mutation test to perform for a removal.

The only shared work is construction of a plain-data fixture seed. Each test receives a deep copy and still validates its own generated input. The scratch probe in `reuse.md` checked a rejected invalid nested value, a fresh independent copy and a successful changed value. It supports fixture isolation; it does not replace the existing assertions. The full pytest gate and the additional unittest, lint, preflight and controls checks remain applicable. Hosted `context` remains unchanged.

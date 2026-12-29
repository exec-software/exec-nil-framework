# NIL-0247: Bound the longer array route checks separately

**Status:** Implemented.

## Problem

Three functional tests intermittently timed out on a shared Linux builder.
The two checked-array programs compile full array modules. The Matrix
record-array program exercises repeated updates in the VM. A separate
run with timing records showed a native compile taking 10.66 seconds and
a bundled program taking 10.60 seconds. The default 10-second deadline
stopped those steps before the harness could compare their results.

## Decision

Use the existing 30-second per-step allowance used by the managed fault
fixture for these three programs. Retain the default elsewhere. Keep
all routes, inputs, exit statuses, output comparisons and artifact checks.

## Tradeoffs

A hung step in these tests takes longer to report. All steps are still
bounded. Performance tests keep their existing deadlines.

## Verification

Run the following after a Djinn build and inspect the JSON route reports.
Each program must complete every requested route with the expected output.

```sh
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R 'ny[.]routes[.](checked-array(-matrix)?-runtime|record-array-references-matrix)$'
```

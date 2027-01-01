# NIL-0298: Replay the same generated case across NIL languages and routes

**Status** Implemented in the framework development checkout.

## Problem

A failing random test used to leave each project to capture the inputs,
reconstruct compiler options and check whether the native executable and
VM agreed. Two runs could read different wall times or take different
paths. The [language review](../../notebook/2026-12-31-blood-and-nil.md)
describes a file-reading example that motivated this work.

## Decision

Keep discovery, test-only declarations and the existing process runner.
Pair the following source decisions in the framework's Djinn inventory.

- NIL-0301 checks one exclusive integer bound per parameter. The harness
  validates the complete tuple before user initialization.
- NIL-0296 fixes test wall time at compilation, when requested. Process
  deadlines and monotonic clocks keep advancing.
- NIL-0297 draws a tuple once, compares completed routes and records
  a replay token. Failed assertions keep their location and operator.
  A changing output difference stops reduction. Suppress repeated VM
  crash files unless the caller requests them explicitly. Suppress repeated VM
  crash files unless the caller requests them explicitly.
- NIL-0299 passes controls through the project driver. The runner owns
  the token format and chooses the routes on replay.

See the [design index](README.md) for the component records and the
[testing guide](../tools/testing.md#generate-and-replay-inputs) for Ny,
Matrix and Hivemind examples.

## Tradeoffs

One process per tuple costs time but restores globals. Tests remain
responsible for files, services and other external state. The clock
substitution covers compiled wall-time reads only. It grants no new
authority. This first domain covers bounded nonnegative integers.
A passing sample gives evidence about the tested tuples. Logical
contracts continue to use the existing proof checker.

## Verification

After building the framework with tests enabled, run

```sh
ctest --test-dir .execute/djinn-void/cmake --output-on-failure --no-tests=error \
  -R '^(niltest[.]|nilbuild[.]project-replay|hive[.]test-graphs)'
```

The same failing assertion in three frontends must reduce from
`[44, 3]` to `[10, 0]` with bounds `[100, 7]` and seed zero. Replay
must preserve the routes and clock, accept a repaired body and reject a
changed bound. Verify malformed direct inputs against text NIL, binary NIL,
the bundled interpreter and native code when LLVM is enabled. Simultaneous
test builds with different clocks must observe their own values.

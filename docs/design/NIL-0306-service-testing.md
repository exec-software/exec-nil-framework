# NIL-0306: Trace and replay selected services across the framework

**Status** Implemented in the development SDK.

## Problem

When a test fails under a substitute service, saving the generated inputs
alone can lose the failure. The program and test entry points may also
reach different services. Developers and agents need to see the active
call paths and reproduce the same choices in a project build.

## Decision

Keep provider selection explicit and local to one test build. Pin the
compiler, runner and project driver together in the Djinn inventory.
See the [component records](README.md) for details.

- NIL-0303 binds a checked source body before lowering and reports the
  services reachable from the program or each test.
- NIL-0304 forwards the same providers to discovery and every route.
  Replay tokens with providers use `np2`. Other tokens keep `np1`.
- NIL-0305 forwards project selections and lets the runner restore the
  recorded selections on replay.

The runner reports the selected IDs in sorted order, including services
unreachable from a particular test. The optional per-test report shows
which of those services the checked code might actually call.

## Tradeoffs

A selection affects the entire test invocation. Separate invocations can
use different providers concurrently. Preserve the source revision to
reconstruct the body associated with a recorded ID. Replay cannot restore
external state. The reachability report names unknown calls explicitly.
Even a complete report covers only named services and the built-in wall
clock. Host access rules remain unchanged.

## Verification

Use the [testing guide](../tools/testing.md#select-test-providers-and-trace-services)
to compare the default price of 52 with a replacement price of 43. From
a recursive checkout with the pinned units available, run the following.

```sh
./djinn check --offline
cmake --build .execute/djinn-void/cmake --target nilcompiler niltest nilbuild nilassembler nilinterpreter nillinker
ctest --test-dir .execute/djinn-void/cmake --output-on-failure --no-tests=error -R '^(niltest[.](services|provider-controls|properties|clock)|nilbuild[.]project-replay|nil[.]proof-contract)$'
```

The generated invoice test changes one execution from 45 to 51 by
replacing the price calculation and fixing the clock. Replay must reproduce
the assertion on both routes. A second build must keep the original value.
Other checks cover startup, workers, indirect calls, graph limits,
production artifacts and replacements that would break a proof or effect limit.

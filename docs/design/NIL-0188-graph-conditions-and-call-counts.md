# NIL-0188: Short-circuit graph conditions and call counts

**Status:** Implemented in the development SDK. Tested on Linux x86-64.

## Problem

Stillwater's terrain graph used a strict selection to combine two tests.
The graph called Matrix to measure a point's distance from the path even
when its depth placed it outside every row containing steps. The cost of
unnecessary calls was visible in the profiler. Determining how often they
ran required reading the emitted NIL and counting instructions per call.
Regenerating the terrain also reassigned local graph IDs, so matching the
two graphs by ID could pair unrelated instructions.

## Decision

Add `all_of` and `any_of` to the graph builder and Hivemind authoring API.
The first condition is a value. Each subsequent condition is a deferred
builder. Trace every builder once, and perform all NIL type checks.
At runtime evaluate conditions left to right, stopping on the first false
value for `all_of` or the first true value for `any_of`.

Lower a sequence of N terms to N−1 existing graph v1 choices. Split each
range in half. Evaluate the left half, then enter the right half only if
its result is needed. This preserves ordered effects and uses logarithmic
region depth. A right-nested chain of 64 terms exceeded the binary reader's
128-level limit in the test fixture. A new binary operator with two
already-computed inputs could never skip either input.

Count `CALL`, `CALL_METHOD` and `INTEROP_CALL` at dispatch in both VM
profilers. A call that fails still counts. These counters measure call
instructions executed at the caller, including compiler-generated work.
They exclude dedicated intrinsics and worker launches. The live transport
keeps each existing row intact and sends a parallel count array per chunk
plus a total for the retained rows. Check length, range and total on receipt.
Earlier v1 profiles remain usable for their recorded metrics. A missing
call count cannot be interpreted as zero.

Use `nilprofile --sort calls` to rank individual sites. For regenerated
graphs use `--by-target` to sum calls by the normalized name written at
each Hivemind call site. This view can compare two runs without relying on
matching IDs. It omits unnamed operations and lines without graph metadata.
Methods with the same name can share a bucket. Use the function filter
or inspect individual nodes when the distinction matters.

## Consequences and verification

Cheap comparisons may still benefit from strict evaluation. Constructing
choices adds branches and extra instructions. Defer work that must be
guarded or that measurements show is often unnecessary.

On Stillwater's seed 37, camera 0, scale 1, a warm VM applied the new
terrain graph without restarting. Calls to `erosion::path_distance` fell
from 17,799 to 3,124. Total VM instructions fell from 119,534,140 to
117,952,014. Both frames allocated 90 logical bytes and produced identical
images. Elapsed times varied across repeated runs.

The [Revision 1 workflow](NIL-0187-hivemind-revision-1.md) still applies
when a checked edit preserves IDs. The Stillwater sample demonstrates
both comparison methods. Run the following checks from a configured build.

```sh
ctest --test-dir build -R '^hive\.(short-circuit|graph-operators|profile|live-profile|live-wire)$' --output-on-failure
```

The tests exercise effect ordering, guarded division, skipped ill-typed
terms, a 129-term expression, graph round trips, captured call counts,
reruns, a live threshold edit, and earlier profile formats.

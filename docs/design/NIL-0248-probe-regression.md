# NIL-0248: Replay executed Hivemind sites across SDK builds

**Status** Implemented December 28, 2026.

## Problem

An SDK change can leave a program's output intact while changing the
inputs its debugger reports. Stillwater already checks these values
across a live edit. Other applications need a way to perform the same
check without copying its terrain model or writing a debugger driver.

## Decision

Ship [Hivemind's implementation](https://github.com/exec-software/exec-nilf-hive/blob/d10e3490967e11164618db87dfb4fd7963159d4d/docs/adr/0025-probe-regression.md)
in `hive.zip`. Add `nilprofile --regress` to the existing SDK command.
The installed launcher uses its own live tools. Accept a direct entry
or a Djinn project in any frontend that executes Hivemind graph sites.
Expose the same capture and comparison primitives to live SDK clients.

Discover executed graph operations in one full run and bind their
locations relative to the entry resolved by the host. Capture the
first hit at each selected site on a separate replay. Compare source
identity, graph structure, typed inputs, guest output and exit code.
Allow timing, instruction costs and physical addresses to change.
Report the first differing field and site where available. Keep the
VM protocol and ordinary profiler reports unchanged.

## Tradeoffs

Repeated execution costs one warmup, one discovery run and one run
per selected site. Limit the number of sites or select one function.
Only named checkpoint inputs are restored. External effects repeat.
Use a deterministic test workload. The summary contains counts, while
private references contain guest output and debugger data. Keep
application invariants such as expected coordinates in each project.

## Verification

Run `./djinn package --offline` and the `hive.probe-regression` and
`hive.sdk` tests. From `hive/samples/host` with the SDK
environment set, run `python3 check_inputs.py`. The two versions
print 12. The checker detects a change at `accumulator.hvb/advance/4`
and matches after restoring the caller. Run the
[reference example](https://github.com/exec-software/exec-nilf-hive/blob/d10e3490967e11164618db87dfb4fd7963159d4d/README.md#compare-graph-probes)
from two locations. A clipped slice or a partial report must fail.

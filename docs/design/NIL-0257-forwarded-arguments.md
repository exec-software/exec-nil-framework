# NIL-0257: Follow changed arguments through forwarding functions

**Status** Implemented December 28, 2026.

## Problem

Forty drawing sites in Stillwater can use the same helper. At
the measured drawing operation the [direct caller](NIL-0255-visit-causes.md)
then looks identical on every visit, even when one of the outer
calls supplies a different row. A second probe run can advance the
application and lose that particular call.

## Decision

Ship the [interpreter protocol](https://github.com/exec-software/exec-nilf-interpreter/blob/4d3a6001c50c0663c1d47ac0e05c94c9e73b3718/docs/design/NIL-0256-nested-probe-callers.md)
and [Hivemind comparison](https://github.com/exec-software/exec-nilf-hive/blob/d96213d6b49e634a450fca9570d054591adef295/docs/adr/0030-forwarded-arguments.md)
together. Request two to eight observed sites with `--caller-depth N`
on both `nilprofile --regress --all-visits --explain --probe` commands.
Use `caller_depth=N` for the equivalent SDK request. Both ends
confirm the requested depth before the first measurement.

Each retained difference can follow a parameter through a shared chain
of positional calls. Only follow a slot when both revisions forward
the same parameter. Report the earliest observed producer, stop at a
Ny or Matrix line, or preserve a partial result if evidence ends.
The verdict still compares the measured inputs, outputs and state.

## Tradeoffs

The VM examines the stack once per observed visit and sends extra
locations. The watcher caches sites per run. A private v3 reference
stores each path once and uses a two-byte column entry for each hit
before Base64 encoding. Saved names and producer fingerprints can
disclose information about the program. No earlier reference can
recover these paths. Depth one retains v2 and ordinary visits retain
v1. No extra guest runs or caller-local dumps are required.
Computed values and mutations can require separate investigation.

## Verification

Run `./djinn package --offline`, then `hive.live-wire`,
`hive.live-rerun`, `hive.visit-diff`, `hive.visit-causes`,
`hive.visit-paths` and `hive.sdk`. Follow the
[installed SDK example](../../readme.md#follow-a-forwarded-argument).
Test a three-level call with permuted slots, multiple outer sites,
relocated Ny and Matrix callers, recursion, absent evidence, a
changed argument count and a missing depth acknowledgement. Check
that a malformed path fails before the guest runs. After restoration
the same process must match every visit.

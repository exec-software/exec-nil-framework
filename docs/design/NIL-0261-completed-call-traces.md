# NIL-0261: Explain values supplied by completed graph calls

**Status** Implemented December 28, 2026.

## Problem

A drawing function can receive a computed row and a computed column
from two calls to the same helper. Both calls finish before a live
probe can see the drawing arguments. A [suspended arithmetic trace](NIL-0259-arithmetic-traces.md)
ends at the call instruction. Choosing the last return or matching a
number alone can identify the wrong call.

## Decision

Ship [per-activation interpreter evidence](https://github.com/exec-software/exec-nilf-interpreter/blob/5e50f40079a208aa3165925648b858ab74fed9d7/docs/design/NIL-0260-completed-probe-calls.md)
and [Hivemind's comparison](https://github.com/exec-software/exec-nilf-hive/blob/31287b1b637ee8a29bfae1928de632ea32160107/docs/adr/0032-completed-calls.md)
in the same Djinn SDK. Add `--returns` on both sides of a nested
`nilprofile --regress --all-visits --explain --probe` comparison. It
includes arithmetic and requires a caller depth of 2 through 8. The
Python session requires both `probe_arithmetic` and `probe_returns`.
Confirm support at startup before advancing the guest.

Resolve each completed call against the current accepted graph image,
the owning activation and the stored result. Compare only consistent
observations of the same return path. Follow changed operands into
the completed call's positional arguments, then continue through
the live callers. Retain partial evidence when the observation ends.
The extra explanation leaves the comparison verdict unchanged.

## Tradeoffs

The opt-in mode costs additional host work at instruction boundaries
and storage in a private v5 reference. The VM remembers at most eight
recent numeric graph calls per activation. The SDK follows one
completed helper per observed level. It cannot reconstruct an
arbitrary detached call tree. References pool fingerprints of guest
values. Small inputs may be guessable. Earlier modes retain their
protocols and formats.

## Verification

Run `./djinn package --offline` and [the example](../../readme.md#trace-a-completed-call).
Run `hive.live-wire`, `hive.live-rerun`, `hive.visit-returns`,
`hive.visit-arithmetic`, `hive.visit-paths` and `hive.sdk`. Verify
two equal results from distinct sites, changed return paths,
observations missing on one side, edited return expressions, compact
index promotion, relocated Ny and Matrix hosts and restoration in
the original VM. Check all 21 source packages with
`./djinn package --all-units --offline`.

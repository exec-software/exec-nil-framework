# NIL-0264: Author counted loops once for live and native NIL

**Status** Implemented December 29, 2026.

## Problem

A Python loop in a Hivemind builder emits another copy of the body
on each pass. A loop bounded by guest data needs one graph body
with a runtime counter. Stillwater maintained its own lowering in
order to use the same drawing code on the desktop and phone.

## Decision

Ship [Hivemind counted loops](https://github.com/exec-software/exec-nilf-hive/blob/04a8548e40a85ed34614854c18ab88c825875f51/docs/adr/0034-counted-loops.md)
with the SDK. The named decorator and the inline context manager
both emit an ordinary graph v1 cell, loop, exit test and update.
Keep the existing lexical boundaries, early return, nested break
and literal placement rules. Use half-open signed i32 bounds with
a constant nonzero stride. A multi-step update must stop on wrap
when the stop could be near a numeric boundary.

The [live example](https://github.com/exec-software/exec-nilf-hive/blob/04a8548e40a85ed34614854c18ab88c825875f51/samples/host/counted.py) calls the graph
from Ny and computes terms in Matrix. One editable graph literal
controls the number of rows. Changing it needs no new VM operation
or Python runtime in the compiled program.

## Tradeoffs

A named helper supplies a separate profiler label. An inline body
attributes work to the enclosing builder. Regenerate source maps
after moving code. Unlike an unrolled body, a loop uses a counter
and a test at runtime. Keep explicit unrolling available for short
fixed runs. Use ordinary graph loops for dynamic strides.

## Verification

Package with `./djinn package --offline` and run the
[three-language example](../../readme.md#edit-a-counted-loop).
Expect 14, 30 and 14 from one VM. Run `hive.spans`, `hive.live-buffer`,
`hive.hoisted-literals`, `hive.origins` and `hive.sdk`. Check the
binary round trip, text and binary VM routes, LLVM native execution,
aborted builders, scope errors, both signed boundaries and byte
parity with the explicit loop. In Stillwater run
`python3 -I tools/sculpt.py --check` with this SDK.

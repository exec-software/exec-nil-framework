# NIL-0240 — Run a scratchpad in any frontend

**Status** Implemented in the compiler and Hivemind units, December 28, 2026.

## Problem

A three-line terrain probe required naming an entry, declaring a result
and arranging a return. A separate evaluator would make a probe less
useful for measuring compiled code, inspecting a graph or testing a live
edit that preserves state.

## Decision

An explicit `main` remains the normal application structure. Let one
direct Ny or Matrix input supply statements at file scope. The
[compiler decision](https://github.com/exec-software/exec-nilf-compiler/blob/13441a5850b25da34a17d2f2048d9dc9e918336b/docs/design/NIL-0240-scratchpad-entries.md)
keeps module storage visible to helpers and preserves statement order.
The [Hivemind builder](https://github.com/exec-software/exec-nilf-hive/blob/895e93c876a529c3e79230ad2a843fbc3fa44f50/docs/adr/0020-scratchpad.md)
seals a `scratchpad` block into the same graph as an equivalent explicit
entry. Ship it in `hive.zip`. All three produce a normal checked, zero-argument
`i32` entry and return zero on fallthrough.

Use the existing live buffer, rerun, snapshot, freeze and profiling
operations. A compatible named global carries state across a reload.
An initializer following an executable statement runs at that point on
each pass. A new process starts from the frozen source's initial values.
The [language reference](../language-reference/modules.md#scratchpads)
shows all three forms.

## Tradeoffs

There is no new VM protocol or binary format. An executable scratchpad
owns the entry. Extract reusable code into a module without an entry.
Loose statements in imports, library output and ambiguous text entries
are errors. A declaration-only input continues to describe a module.
Hivemind uses a scoped host block to isolate graph IDs and discard failed
traces. Live editing requires a POSIX host.

## Verification

Run `nil.scratchpad`, `hive.scratchpad` and `hive.scratchpad-execution`
with CTest. Check byte equivalence, generator origins, diagnostics,
explicit returns, text and binary NIL, strict bounds and native code.
In each language, a counter should print 41, 42, 53 and 54 in one VM
through a rerun, rejected draft, accepted edit and another rerun.
Verify both freezes, the PID and a paired profile of the first run.

Build the SDK and all unit archives with Djinn. Run Stillwater's three
terrain probes against that SDK, then edit the inline trail graph on
step three. The reported distance should return to zero without resetting
the probe's position.

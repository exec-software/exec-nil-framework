# NIL-0212: Author and measure live Hivemind frames

**Status** Implemented in the Hivemind, compiler and interpreter units.

## Problem

Stillwater's animation sends clipped spans from a graph to a Ny canvas.
Its manual cursor arithmetic could leave the two sides of the record
contract out of sync. Sharing a shape between the still and moving scene
also required defining the helper before every graph that used it. A
single profile could show an expensive operation but could not distinguish
a cold frame from steady work or measure the effect of a live edit over
the same sequence of ticks.

## Decision

Pin [Hivemind 8ab5358](https://github.com/exec-software/exec-nilf-hive/tree/8ab53587dab03d8beb313a1db38ba12205c4cc8b)
with the [compiler](https://github.com/exec-software/exec-nilf-compiler/blob/0a3e6fda3297fefae2eefb7ab0a687df73df58a9/docs/design/NIL-0213-live-frame-heap.md)
and [interpreter](https://github.com/exec-software/exec-nilf-interpreter/blob/6483cc958f54cc4113ec03acfa376492b90c4064/docs/design/NIL-0214-live-frame-metrics.md)
in both the inventory and the Git tree. Ship the public APIs and guide
in the existing SDK archive. Keep graph revision 1 and the current ABI.

- A [record writer](https://github.com/exec-software/exec-nilf-hive/blob/8ab53587dab03d8beb313a1db38ba12205c4cc8b/docs/adr/0003-structured-writer.md)
  checks the cursor, capacity and field ranges before storing any field.
  The caller owns the array and can reuse it across frames.
- [Deferred tracing](https://github.com/exec-software/exec-nilf-hive/blob/8ab53587dab03d8beb313a1db38ba12205c4cc8b/docs/adr/0004-deferred-graphs.md)
  is opt-in. It supports forward helpers and returns structured authoring
  diagnostics. The existing eager path keeps its evaluation order.
- [Frame windows](https://github.com/exec-software/exec-nilf-hive/blob/8ab53587dab03d8beb313a1db38ba12205c4cc8b/docs/adr/0005-frame-windows.md)
  summarize completed live runs without resuming the VM. The completed
  profile remains a JSON mapping. The VM adds elapsed time, logical heap
  bytes, block count and collection count as one optional group.

## Tradeoffs

Complete records cost extra checks. Deferred builders observe bindings at
trace time. Compact windows can drop older runs and omit per-node detail.
Use full profile captures for node comparisons. A profiled VM walks the
heap once at a frame boundary without forcing collection. Heap readings
can include unswept objects. Instrumented VM time does not measure native
display cadence. Counts-only mode avoids reading a clock per instruction.

## Verification

Run `./djinn package --offline` and `./djinn package --offline --all-units`.
In the Djinn build run the `hive.writer`, `hive.deferred`, `hive.frame-window`,
`hive.live-profile`, `hive.live-wire`, cross-language and SDK packaging tests.
Verify full commands on the VM and native routes, short buffers, retry after
a failed trace, old profiles without boundary data, and equal warm ranges
across a hot edit. In Stillwater compare all five reference scenes, 300
motion ticks and the exported animation. Measure the same ticks twice in
one VM with only the water fleck count changed.

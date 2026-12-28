# NIL-0217: Rank measured graph nodes and share repeated literal operands

**Status** Implemented in the Hivemind unit and packaged through Djinn.

## Problem

Stillwater's busiest drawing line expands to a checked sequence of
branches and stores. Listing IDs in source order could point at an
operation skipped for most frames. The graph also repeated the same
integer limits and Boolean operands for every field in a record.

## Decision

Pin [Hivemind 9348b41](https://github.com/exec-software/exec-nilf-hive/tree/9348b41e96dc330bb97cf83a9477369b094004c0)
in the framework and the source inventory. Publish both changes through
the existing SDK archive.

- [Measure the operations on a line](https://github.com/exec-software/exec-nilf-hive/blob/9348b41e96dc330bb97cf83a9477369b094004c0/docs/adr/0012-node-costs.md)
  with `NodeCosts`. Accumulate one additive metric over consecutive full
  receipts within a single generation. Reconcile line totals and rank
  only contributing IDs. Keep the omitted cost visible.
- [Share implicit literals](https://github.com/exec-software/exec-nilf-hive/blob/9348b41e96dc330bb97cf83a9477369b094004c0/docs/adr/0013-shared-literals.md)
  with `@fn(share_literals=True)` or the corresponding graph option.
  Reuse an integer or Boolean only when the earlier binding is visible.
  Preserve an independent editable ID for explicit literals.

Neither feature requires a graph format or VM protocol change.

## Tradeoffs

The collector uses extra host time and space for one chosen measurement.
It refuses incomplete data and batches over its bounds. Begin another
batch on reload. A shared literal has one origin and multiple users.
Leave sharing off by default so existing source IDs and edit behavior
remain stable. An author enabling it must regenerate maps and review
the consumers before changing a shared value.

## Verification

Package the SDK with `./djinn package --offline` and the source units with
`./djinn package --offline --all-units`. Run `hive.shared-literals`,
`hive.frame-window`, `hive.live-profile` and `hive.sdk`. Verify the strict
text and binary VMs, native output, graph round trips and the behavior of
an explicit edit. Check a saved allocation receipt together with a live
rerun and refuse a cross-generation join. Compare Stillwater's warm
instruction counts, ordered strokes and clipped mask tails.

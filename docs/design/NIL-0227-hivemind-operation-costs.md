# NIL-0227: Group measured operations and short-circuit record validation

**Status** Implemented in the Hivemind unit and packaged through Djinn.

## Problem

Stillwater's checked span writer costs more than any other generator
line in its animation. Its three highest ranked IDs account for only
about 11% of that line. Assessing the cost of an operation repeated
at many sites required processing raw receipts a second time.

## Decision

Pin [Hivemind 7493f0e](https://github.com/exec-software/exec-nilf-hive/tree/7493f0e24efcb5c218f810b77614f2052cb92022)
in the framework and the Djinn source inventory. Ship two additions.

- [Group costs by operation](https://github.com/exec-software/exec-nilf-hive/blob/7493f0e24efcb5c218f810b77614f2052cb92022/docs/adr/0016-operation-costs.md)
  with `NodeCosts.operations(row)`. Group all contributing IDs by opcode
  and operator before ranking. Keep a separate remainder for the grouped
  result so the totals reconcile to the original line.
- [Short-circuit writer checks](https://github.com/exec-software/exec-nilf-hive/blob/7493f0e24efcb5c218f810b77614f2052cb92022/docs/adr/0017-short-circuit-writer.md)
  with `writer(out, shape, start=at, short_circuit=True)`. Use one exit
  for all failed checks. Preserve alignment, current capacity, signed
  cursor bounds, exact field ranges and the sticky failure result.
  Keep arguments eager and write only complete records.

## Tradeoffs

Grouping scans existing node totals on demand. Different branches can
contribute to one entry. Keep the per-ID view for investigation.
Additional control flow can have different costs in the interpreter and
native code. The writer keeps its original default. Regenerate maps when
opting in and measure each backend independently. The VM protocol and
graph stream are unchanged.

## Verification

Run both `./djinn package --offline` and
`./djinn package --offline --all-units`. Run `hive.frame-window`,
`hive.live-profile`, `hive.writer` and `hive.sdk`. Compare complete
and truncated operation rankings, deterministic ties, wide cursor and
field aliases, dynamic buffer sizes and non-power-of-two records.
Exercise strict text and binary VM execution and native code. Replay
Stillwater's matching 120 warm ticks and compare the drawing commands
over five complete loops.

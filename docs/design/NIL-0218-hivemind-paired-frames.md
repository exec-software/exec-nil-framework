# NIL-0218: Compare matching runs and move scalar literals out of hot loops

**Status** Implemented in the Hivemind unit and packaged through Djinn.

## Problem

Stillwater repeats the same animation after each live edit. Averages
can conceal a regression at a specific tick, even when both versions
miss the same number of deadlines. The motion graph also spent VM
instructions recreating constants inside each of 340 water iterations.
Reusing an operand within the same iteration still paid that cost.

## Decision

Pin [Hivemind a82a9c9](https://github.com/exec-software/exec-nilf-hive/tree/a82a9c95264bf91f29a07444fd3b5b4336c83f07)
in the framework and its source inventory. Ship both options through
the existing SDK archive.

- [Pair live frames](https://github.com/exec-software/exec-nilf-hive/blob/a82a9c95264bf91f29a07444fd3b5b4336c83f07/docs/adr/0014-paired-frames.md)
  with `vm.profile(frames=120, paired=True)`. Require matching run numbers
  across consecutive generations. Compare each counter before summarizing
  its signed differences. Include newly missed and recovered deadlines
  when the caller supplies a frame budget.
- [Bind scalar literals before a loop](https://github.com/exec-software/exec-nilf-hive/blob/a82a9c95264bf91f29a07444fd3b5b4336c83f07/docs/adr/0015-loop-literals.md)
  with `@loop(hoist_literals=True)`. Move only implicit built-in integers
  and Booleans. Preserve the first use's source location, the original
  effect order and independently editable explicit literals.

## Tradeoffs

The profile query reuses bounded history. Clients must replay equivalent
inputs and check the actual pair count. The loop prefix can lengthen
live ranges or bind an unused operand before an early exit. Both changes
are opt-in. Existing streams, default reports and VM protocols stay
unchanged. Regenerate maps after changing graph construction.

## Verification

Run `./djinn package --offline` and `./djinn package --offline --all-units`.
Run `hive.frame-window`, `hive.live-profile`, `hive.hoisted-literals`,
`hive.shared-literals` and `hive.sdk`. Check unequal replay windows,
budget crossings, counters above floating-point precision, nested
regions and failed traces. Compare default bytes, strict text and binary
execution, and native results. Replay the same 120 warm ticks in
Stillwater and compare ordered drawing commands across complete loops.

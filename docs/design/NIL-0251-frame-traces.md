# NIL-0251: Compare ordered debugger observations across live frames

**Status** Implemented December 28, 2026.

## Problem

An animation can repeat a drawing operation hundreds of times per
tick. The first stroke can look correct even when a later one moves.
Running a separate inventory pass or replay for each hit advances the
clock of a cooperative application.

## Decision

Ship the [interpreter visit counter](https://github.com/exec-software/exec-nilf-interpreter/blob/db79fe4dd962682fd71dacc1771de1693c9bb617/docs/design/NIL-0250-repeated-probes.md)
with the [matching Hivemind SDK](https://github.com/exec-software/exec-nilf-hive/blob/eb31fde7cb0991bb8f7dd95777cfffc06d62ce76/docs/adr/0027-repeated-probes.md).
Require confirmation for multiple hits. Keep the default first-hit
behavior and existing graph and source-line references unchanged.

Add `capture_trace` and `nilprofile --regress` options to follow
one graph node or text line for up to 120 consecutive frames. After
warmup restore any named checkpoint inputs once and carry state into
the next frame. Use the existing live VM for the entire measurement.
Compare the ordered previews, total visits, selected state, output,
exit status and observed graph slice. Report the first differing
frame, hit and input when available. Instruction counts may vary.

## Tradeoffs

A trace records the first 2–128 hits per frame at one instruction.
The VM continues counting visits to that instruction after reaching
the bound. A change to omitted values may go unseen. The CLI reports
the retained and omitted counts separately. Detailed references include
guest data. Workloads must tolerate repeated effects. Run numbers and
suspended locals cannot be restored by a scalar checkpoint.

## Verification

Run `./djinn package --offline` and the `hive.live-rerun`,
`hive.probe-regression` and `hive.probe-trace` tests. Follow the
[sample loop](https://github.com/exec-software/exec-nilf-hive/blob/eb31fde7cb0991bb8f7dd95777cfffc06d62ce76/README.md#follow-a-loop-across-frames)
through the installed command. Expect 15 visits and nine previews.
Change the temporary bias without changing the result. Verify that
the diagnostic identifies frame two, hit three, then restore the
caller and compare it against the original reference.

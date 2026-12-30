# NIL-0229: Inspect a retained run and its preceding frames

**Status** Implemented in the Hivemind unit and packaged through Djinn.

## Problem

The paired profiler can identify the worst tick across a reload. Its
group ranking describes the whole window. A follow-up query for one
frame used to report only the newest run, which could be unrelated.
Replaying the guest can alter input, allocations and timing.

## Decision

Pin [Hivemind 282a777](https://github.com/exec-software/exec-nilf-hive/tree/282a777bcb6f1f65160e8dc3c0579a07d8d17ce6)
and ship [exact frame selection](https://github.com/exec-software/exec-nilf-hive/blob/282a777bcb6f1f65160e8dc3c0579a07d8d17ce6/docs/adr/0019-frame-endpoints.md)
through the SDK. Use `receipt(frames=1, end_run=n, paired=True)` to
compare one run. Increase `frames` to see preceding work. Resolve the
inclusive endpoint within each selected generation. Preserve existing
calls that omit it, including those made through `vm.profile_frames`.

## Tradeoffs

No VM protocol or storage changes are required. History remains bounded
by sample count, group count and name bytes. A missing endpoint fails
explicitly. The available prefix may be short, and paired windows still
require identical run numbers. Users must reproduce the same inputs
on both sides. This query reads summaries and cannot rewind VM state.

## Verification

Run `hive.frame-window`, `hive.live-profile` and `hive.sdk`. Exercise
early and evicted endpoints, asymmetric retention, invalid captures,
timed and counts-only profiles and saved receipts across reloads.
Package with `./djinn package --offline` and `./djinn package --offline
--all-units`. In Stillwater, compare the focused change with the
largest signed instruction delta across the 120 measured ticks.

# NIL-0253: Compare every visit to one debugger location

**Status** Implemented December 28, 2026.

## Problem

A long loop can change one late argument without changing any sampled
prefix, visit count or printed result. Repeating a cooperative frame
to collect more hits would advance the application. Saving entire
debugger events would retain private values and repeat static metadata.

## Decision

Ship [interpreter streaming](https://github.com/exec-software/exec-nilf-interpreter/blob/3f3b29991c41163a86d300f22415423e4844bbe1/docs/design/NIL-0252-stream-probe-visits.md)
and [Hivemind visit comparisons](https://github.com/exec-software/exec-nilf-hive/blob/20060c77cc0dff4ff64978a459e93e0ffa2a22dd/docs/adr/0028-visit-diff.md)
together. Include `hive/visits.py` in Djinn source packages and the
deterministic SDK archive. Keep the legacy pre-profiler inventory.

Add `--all-visits` to `nilprofile --regress` for one Hivemind operation
or one Ny or Matrix line. Require an explicit stream receipt. Count
every changed visit and retain a bounded diagnostic list with optional
current values. Use the same frame, checkpoint and path rules as
[NIL-0251](NIL-0251-frame-traces.md). Preserve first-hit sweeps and
the original sampled mode. A transport failure has no match verdict.

## Tradeoffs

The POSIX live debugger compares ordered previews at one instruction.
It cannot see changes hidden by a preview or realign insertions. The
reference grows with visible fields and visits. Store it privately.
The SDK refuses incomplete coverage, including more than 65,536 visits
in a frame or a reference over 64 MiB. Readers must drain each live
channel promptly. Debugger traffic affects timings.

## Verification

Run `./djinn package --offline` and the `hive.sdk`, `hive.live-wire`,
`hive.live-session`, `hive.live-rerun`, `hive.probe-trace` and
`hive.visit-diff` tests. Follow the [installed example](https://github.com/exec-software/exec-nilf-hive/blob/20060c77cc0dff4ff64978a459e93e0ffa2a22dd/README.md#compare-every-visit).
Check that the sample matches across directories and changing `then 7`
to `then 9` identifies `bias` at frame 2, visit 3. Verify a later
change to a graph call at visit 199 and the restored revision. Run
the same command with `--project DIR` using Djinn's live launcher.

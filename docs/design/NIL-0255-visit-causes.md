# NIL-0255: Explain graph differences at the observed call site

**Status** Implemented December 28, 2026.

## Problem

An ordered visit comparison can identify a changed argument deep
inside an animation loop. A static list of callers cannot identify
which call supplied the value on that visit. Another replay can
change the program's state or advance a cooperative frame.

## Decision

Ship the [interpreter caller receipt](https://github.com/exec-software/exec-nilf-interpreter/blob/803470ea11bbfdfc92394010a1a11043333bb769/docs/design/NIL-0254-live-probe-caller.md)
and [Hivemind dependency tracing](https://github.com/exec-software/exec-nilf-hive/blob/cb71cb196c765cfeb3b23e706ef066788e9ff636/docs/adr/0029-visit-causes.md)
in the same Djinn SDK. Include `causes.py` in the unit package and
the deterministic SDK archive. Retain the prior pre-profiler layout.

For `nilprofile --regress --all-visits --probe`, opt into `--explain`
when recording and comparing. Use a separate v2 reference for the
per-visit caller codes, graph topology and direct producer identities.
Keep the ordinary [visit comparison](NIL-0253-visit-diff.md) unchanged.
Only retained value differences receive explanations. The comparison
verdict still depends on the measured values and frame outputs.

## Tradeoffs

The opt-in mode costs one bounded stack walk per visit and retains the
accepted graph indexes. It only identifies dependencies visible to
the debugger. A trace stops at a direct positional graph caller or a
Ny or Matrix line. Missing or incompatible evidence must not produce
a guessed argument. Keep references private. They contain source names
and deterministic fingerprints. Normal replay precautions still apply.

## Verification

Run `./djinn package --offline` and `hive.live-wire`, `hive.live-rerun`,
`hive.visit-diff`, `hive.visit-causes` and `hive.sdk`. Follow the
[installed example](../../readme.md#explain-a-changed-input). Check
caller identity across an offset-changing reload, two callers of one
graph operation, a changed scalar with a stable ID, a moved project,
absent caller data and an incompatible reference. Verify the saved
caller and graph input slot against the two source revisions.

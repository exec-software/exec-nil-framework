# NIL-0247: Set a graph probe limit for a live session

**Status** Implemented December 28, 2026.

## Problem

Comparing compiler revisions requires checking both the program's output
and the values visible at the same graph locations. Stillwater's `phase`
calculation has ten nodes and eleven edges upstream of its return.
The SDK default of eight clipped two traces per generation. Python
callers had no way to request a wider view through Djinn.

## Decision

Pin [Hivemind's live probe implementation](https://github.com/exec-software/exec-nilf-hive/blob/7adfc2e478fce17ce5820fefd830e99021c10629/docs/adr/0024-probe-limit.md).
Choose `probe_limit` once per `LiveSession` or `LiveBuffer`. Accept
integers from 1 through 128 with a default of eight. The limit bounds
nodes and edges separately on startup, edits, reruns and replay.

The SDK launcher clears inherited overrides and sets `NIL_HIVE_PROBE_LIMIT`
only for an explicit change. The watcher consumes the option before
starting subprocesses and applies it only to a private event connection.
The SDK checks the active limit on `ready`. An older host without a
receipt can serve the default. A different request must be acknowledged.
Keep the command-line `--limit` behavior, profile aggregation, guest
arguments, VM protocol and graph representation unchanged.

## Tradeoffs

Larger graphs expose more values and increase the size of events. Reopen
the session to change the bound. Check `truncated` for an incomplete
graph and `locals_truncated` for incomplete VM locals. A wider graph
cannot recover missing VM locals. An unreached probe has no report.

## Verification

Run `./djinn package --offline` and the `hive.live`, `hive.live-output`
and `hive.live-checkpoint` tests. Exercise both limits of the range,
invalid options, inherited settings and a probe change during replay.
Check that a one-node probe still produces a full profile. Use the
previous package as the host to verify the default and a refused override.

Run the three Stillwater Djinn scratchpads with `probe_limit=32`.
Verify a single VM per project and complete `phase` traces after an edit.
Run `python3 -I tools/check_probes.py --probe-limit 11` in Stillwater.
Compare both generations with a saved detailed report. Limit 10 should
stop at the return because its eleventh edge would be omitted.

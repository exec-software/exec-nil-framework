# NIL-0242 — Read bounded output at a live boundary

**Status** Implemented in the Hivemind unit and packaged through Djinn.

## Problem

Stillwater's short Ny, Matrix and Hivemind programs each print three
terrain values and return. Associating that output with a specific VM
run required a temporary file and a second file position. An ordinary
pipe can deadlock a guest that fills it before returning.

## Decision

Ship [Hivemind 3de688e](https://github.com/exec-software/exec-nilf-hive/blob/3de688eaa0330d94fed04bf43e468ffc4aa3bc06/docs/adr/0021-live-stdout.md)
in the SDK. Accept `stdout_limit` in `LiveSession` and `LiveBuffer`. The
private watcher drains only the interpreter's stdout between consecutive
completed boundaries. Return a bounded byte prefix, full byte count and
truncation flag on `waiting`. Include the starting generation and run when
execution spans a code change. An unchanged push returns the same receipt.
A rejected draft never produces a new completed frame.

Preserve the default stream behavior, the existing VM protocol, the graph
encoding and the journal format. Djinn forwards the opt-in setting to
the SDK host. Capture bytes do not appear in public event logs.

## Tradeoffs

Only the POSIX live host supports this mode. The prefix can end in the
middle of a character or line. It is limited to 64 KiB per receipt. Use
an explicit output stream to retain a complete transcript. Output written
after the final boundary is drained during shutdown without a new receipt.

## Verification

Run `hive.live-output`, the remaining live tests and `hive.sdk`. Cover
binary and silent output, a full pipe during execution and cleanup,
mid-run code replacement, cooperative points, rejected edits, journal
recovery and separation from the event log. Package the SDK and all
source units with Djinn. Start each Stillwater terrain probe with the
project launcher and compare 64 steps across the three live languages.

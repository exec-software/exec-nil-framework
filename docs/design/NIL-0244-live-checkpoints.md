# NIL-0244: Replay named inputs across live edits

**Status** Implemented in the Hivemind and interpreter units, packaged by Djinn.

## Problem

A live run can change the inputs to the next run. In Stillwater the
walker moves a cell on each invocation and a hot edit takes another step.
To measure a change to the trail, the original and edited functions must
see the same coordinates.

## Decision

Ship [Hivemind checkpoints](https://github.com/exec-software/exec-nilf-hive/blob/47aa7201d88698a95c6b7c0c4fe98c4c800ba157/docs/adr/0022-live-checkpoints.md)
and [round-trip floating-point inspection](https://github.com/exec-software/exec-nilf-interpreter/blob/2a9e89cacf459b5277b4113169b92ec30d30dd7b/docs/design/NIL-0243-live-f64-snapshots.md)
in the same SDK. Use `vm.checkpoint(*names)` to save mutable global
values at a waiting boundary, then `vm.replay(mark)` to update those
slots atomically before a new execution. Ny, Matrix and Hivemind use
the same state interface. Keep the VM protocol and bytecode unchanged.

Each capture validates the existing 64-name, 64 KiB write limits. A
session can reuse a checkpoint after compatible edits. A different
session rejects it even when the program or operating system PID matches.

## Tradeoffs

There is one inspection per capture. Replay costs one normal rerun. The
caller holds potentially sensitive values in memory. No runtime values
are added to frozen sources or the journal. Unselected globals, suspended
locals and external effects continue. The caller must account for the
automatic first execution of each revision when pairing measurements.

## Verification

Run `hive.live-checkpoint`, `hive.live-tune`, `hive.live-wire` and the
live SDK suite. Verify rejected inputs, session ownership, exact floating
point and byte preservation, a suspended loop and an edited program with
the compiler removed after reload. Package through Djinn and check the
source archives. Replay the same walk in three Stillwater scratchpads
and compare positions, heights and distances before and after the edit.

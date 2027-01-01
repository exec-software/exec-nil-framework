# NIL-0309 — Recognize a process that exits during a status read

**Status** Implemented January 1, 2027.

## Problem

The Linux detached process test waits for a discarded process group to
exit. Reading `/proc/<pid>/stat` can fail with `ENOENT` when the process
has already exited or `ESRCH` if it exits after the file opens. The
second case ended the test before it could check the rest of the group.

## Decision

Treat both disappearance errors as evidence that the queried process
is gone. Keep checking the other process and retain the existing
zombie check and timeout. Let unrelated read errors propagate.

## Tradeoffs

The probe still uses Linux process IDs and can observe PID reuse.
This change affects only the test. It leaves process supervision and
the runtime unchanged.

## Verification

Run `ctest -R '^process[.]logged-detached-contract$' --output-on-failure`
in the configured Linux build. The test simulates each disappearance
error and verifies that a permission error still propagates. It then
runs the real process group checks with both NIL representations.

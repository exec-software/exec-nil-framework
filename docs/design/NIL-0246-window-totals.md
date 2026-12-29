# NIL-0246: Account for both sides of a live profile

**Status** Implemented December 28, 2026.

## Problem

A live comparison showed different instruction counts for Ny, Matrix
and Hivemind on the same terrain inputs. The change list omitted every
file with equal work before and after the edit. We needed to separate
the entry code from the shared computation and verify the effect of a
compiler change without losing graph probes.

## Decision

Ship [the shared integer conversion rule](https://github.com/exec-software/exec-nilf-compiler/blob/c0ad613ec58f245fb6f0c9ba8501db958963803c/docs/design/NIL-0245-integer-boundaries.md)
alongside [the window accounting API](https://github.com/exec-software/exec-nilf-hive/blob/ead9eaa1c0365caa3e7fbdbac3aae3b7368b2380/docs/adr/0023-window-totals.md).
Preserve the graph source and every local binding. Skip a generated
integer conversion only for an immediate, same-line producer that
already guarantees that exact integer representation.

Rank the previous and current windows independently. For either side,
add the displayed group totals, the cost of groups below the ranking
limit (`remainder`) and the work outside the grouping (`unattributed`)
to recover `total`. Use exact integer counts throughout. Provide the
same accounting for frames over budget. Leave the profile input format,
VM protocol and graph encoding unchanged.

## Tradeoffs

The prior ranking costs another sort at query time. Each ranking is
bounded, so a file may appear on only one side even when it ran on both.
The existing deltas still use all groups. Lower instruction counts measure
VM work. Timing and native performance require separate measurements.

## Verification

Run `ny.scalar-boundaries` across text NIL, binary NIL and native code.
Run `hive.frame-window` and `hive.live-profile` for exact totals, truncated
rankings and missed frames. Package the SDK and source units with Djinn.
Compare the same 64 positions in all three Stillwater entries across an
inline edit. Verify active graph IDs, probe values and source positions
against the preceding SDK, allowing instruction counts and PCs to change.
Measure 120 warm animation runs and check the renderer outputs.

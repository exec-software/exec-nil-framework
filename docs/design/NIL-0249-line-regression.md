# NIL-0249: Compare Ny and Matrix source lines and checkpoint state

**Status** Implemented December 28, 2026.

## Problem

Graph regression requires an executed Hivemind node. A standalone Ny or
Matrix application has no such nodes. An intermediate calculation can
change without affecting stdout, even in an application that also uses
graphs. A scratchpad can hold its entire state in globals.

## Decision

Ship [Hivemind's line comparison](https://github.com/exec-software/exec-nilf-hive/blob/50db46d9ef3904e74a5fe5a0dadd612a7d5eb12d/docs/adr/0026-line-regression.md)
through the existing Djinn package. Expose `nilprofile --regress --lines`
and repeatable `--line FILE:N`. Keep the default graph check explicit
about missing graph coverage. Share the replay budget, output checks
and private reference handling. Use the existing live line debugger
and state inspection protocol.

Bind sites from the current execution profile. For each source line,
compare the first visible local previews. Compare each checkpointed
global's type and values before and after execution. Use a separate
`nil.lines.v1` schema and validate mode, selection and checkpoint names
before launching the guest. Report the differing site and local name
when available. With Djinn, point an early launcher exit to the project
audit and log. Leave the integrity policy unchanged.

## Tradeoffs

Each selected line needs another run and a state read when globals
are selected. Only checkpointed globals reset. External effects repeat.
Line numbers may move between edits. The debugger bounds local previews.
Detailed references include guest data. A match covers only the selected
observations and the captured output. Instruction costs may change.

## Verification

Run `./djinn package --offline` and the `hive.probe-regression` and
`hive.live-session` tests. Follow the
[examples](https://github.com/exec-software/exec-nilf-hive/blob/50db46d9ef3904e74a5fe5a0dadd612a7d5eb12d/README.md#compare-ny-and-matrix-source-lines).
Check both standalone programs through Djinn in fresh directories.
Each should report four lines and two visible locals. Change both
threes in the Ny example to fours. Its output stays two while the
debugger observes a different `bias` at `main.ny:5`.

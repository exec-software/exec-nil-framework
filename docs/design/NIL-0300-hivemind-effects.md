# NIL-0300: Checked effect limits in Hivemind

**Status** Implemented in the Hivemind authoring package and framework tests.

## Problem

A Hivemind author could express a checked postcondition with `ensures`
but had to assemble a binary annotation by hand for a scalar effect
limit. The ordinary annotation encoder correctly preserves strings as
text. The shared checker expects an unquoted symbol for this declaration.

## Decision

Adopt [the Hivemind decision on effect limits](https://github.com/exec-software/exec-nilf-hive/blob/88bfe156a7f9b2aed52459510b745c293993343d/docs/adr/0045-checked-effect-limits.md).
Deliver `hive.effects("none")` and `hive.effects("output")` in
`hive.zip`. Retain the existing binary format and the shared compiler
check. The helper describes a limit on a function's operations. It
cannot grant access to a service or change the order of graph operations.

## Tradeoffs

Keep the data graph and limited live-edit APIs from mainline in the same archive.
The authoring package lists the two supported symbols. A future extension
will need a corresponding package change. Existing annotations, including
text that happens to spell a limit, retain their meaning.

## Verification

Run `hive.effects`, `hive.sdk` and `hive.proofs` in the framework test
suite. The first checks accepted and refused graphs, transitive output,
reflection, binary round trips, `--no-effects`, text and binary NIL and
linked execution when LLVM is enabled. The archive test imports the helper
from the generated SDK package with normal Python bytecode writes enabled.

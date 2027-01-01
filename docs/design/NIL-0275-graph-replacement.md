# NIL-0275: Check and replace a generated graph in a running program

**Status** Implemented December 29, 2026.

## Problem

A drawing tool needs to change a calculation while retaining its caller,
neighboring functions, VM state and the option to restore an earlier
version. A change in graph shape can add dozens of bytes and instructions.
A literal-only edit cannot express that transformation.

## Decision

Pin the owner lookup and composed kernel lowering from
[NIL-0273 and NIL-0274](README.md) together with the Hivemind source
editor. Keep the existing graph encoding and live protocol.

A NIL author creates a result, serializes the original with `hive_inline`,
then uses `hive_graph_of` and the original value to add arithmetic. Save
a second inline declaration. The host indexes the target using assembler
spans. It checks the new declaration against the original interface,
validates the candidate with the compiler and explicitly submits it to
the VM. A session can restore the earlier generation or freeze the
accepted replacement as ordinary source files.

```python
original = live.source("main.hvb")
before = original.graph_declaration("blend")
changed = original.replace_graph("blend", replacement)
assert changed.same_except(original, "blend")
event = live.push("main.hvb", changed)
```

## Tradeoffs

Checking the entire module costs an additional compiler analysis. It
keeps state references in scope and preserves outer annotations, proofs
and unrelated declarations. A replacement supplies its own node IDs.
Reacquire probes after structural changes. A snapshot restores sources
while the VM keeps its state. Use a checkpoint separately to rewind
application inputs.

Expansion applies to direct, positional, same-width kernel calls in one
module. Recursion, implicit argument or result widening and divisions
hidden in strict conditional arms are rejected. The standard library
writer and the Python graph editor remain optional authoring tools.
The renderer consumes ordinary graph v1 source.

## Verification

From an initialized checkout with LLVM enabled, run

```sh
./djinn setup --offline
./djinn package --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^(nil.kernels|nilstd.hive|hive.authoring|hive.editor)$'
```

The [editor fixture](../../tests/hive/editor_integration.py) checks
state, annotations, an identical declaration embedded as a literal,
round-trip restoration and invalid replacement attempts. The relay
program should still produce 12 and 42 across all three frontends.
The writer fixtures cover extending a generated result while keeping
the earlier bytes unchanged.

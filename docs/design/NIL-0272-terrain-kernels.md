# NIL-0272: Build and replay integer kernels in the SDK

**Status** Implemented December 29, 2026.

## Problem

A NIL tool could use its own function's signature to construct a
Hivemind graph but still had to repeat the calculation. The handwritten
graph also lacked the comparison and selection needed by Stillwater's
distance function. Correct numeric output alone does not verify what
a live editor sees when it targets a node.

## Decision

Pin the compiler's kernel lowering, the standard library's typed predicates
and the three Hivemind sample authors together in the Djinn inventory.
See [NIL-0270 and NIL-0271](README.md) for the writer and language rules.
The new compiler emits an ordinary function that builds an editable
graph on demand. The scalar function is callable independently. Snapshot
publication, compilation and live replacement remain explicit host actions.

The relay example now creates one literal for two operands by using one
local. Editing that literal changes both uses while preserving node IDs.
The SDK tests compare bytes with a separate host builder and execute both
snapshots through a cross-language client. The compiler tests additionally
derive a builder from both tree and graph forms of binary source.

## Tradeoffs

The generated builder depends on the matching standard library. Older
compilers may accept declaration metadata without generating the named
function. Use the source inventory as a unit. There is no change to the
VM, LLVM backend or graph v1 encoding. An existing graph still runs with
its existing consumer. Rebuilding a graph from a structurally different
body can change IDs. Literal edits retain the current topology.

The first version accepts straight-line signed integer functions. Strict
selection evaluates both arms. The compiler rejects guarded division and
remainder, captures and effects. Keep richer drawing code on the full
frontend. Importing the writer has an initialization and image-size
cost. Pull in the specific codec and text units to limit it. Once the
writer is present, the measured scalar sweep takes the same number of
VM instructions with and without the four generated builders. Their
bodies still add bytes to the program that contains them.

## Verification

```sh
./djinn setup --offline
./djinn package --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^(nil.kernels|nilstd.hive|hive.authoring|nil.authoring)$'
```

Use an initialized checkout for offline builds. Repeat with LLVM enabled
to include native replay. The relay client should return 12 then 42. Run
the three authors in separate temporary directories using the
[sample instructions](../../hive/samples/authoring/README.md).

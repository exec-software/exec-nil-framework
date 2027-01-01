# NIL-0293: Decoding source is a framework service a tool should ask for

**Status** Proposed December 30, 2026. ⚠ **The framework already decodes Ny and
Matrix and already exports symbols.** This record was first written proposing to
build that; running it proved it exists. What follows is the corrected
finding — the capability is there and is not being used, not missing.

## What is already true, measured

`nilcompiler --analyze --semantic-index -I <root> <file.matrix>` succeeds today
and emits, for one Matrix file in the Djinn tree:

| payload | schema | count |
| --- | --- | --- |
| `semantic.symbols` | `nil.semantic.v1` | **2,957** |
| `semantic.references` | `nil.semantic.v1` | **5,041** |
| `reflection.declarations` | `nil.reflection.v1` | **2,358** |
| `dependencies` (path + sha256) | `nil.analysis.v1` | 61, complete |

with `success: true` and zero diagnostics. The shapes are what a consumer needs:

```json
{"id":0,"kind":"function","name":"assert_true","path":".../assert.ny","start":62,"length":11}
{"symbol_id":1496,"path":".../array_checked.matrix","start":487,"length":5}
{"id":0,"kind":"global","name":"WAREHOUSE_SHARD_KEY_BYTES",
 "qualified_name":"djinn::warehouse::WAREHOUSE_SHARD_KEY_BYTES","type_name":"i64","line":51}
```

Symbols with byte spans, references carrying `symbol_id` — the
who-uses-this-value relation — and declarations with qualified names. No LSP
handshake. Hivemind has the same thing by a different door,
`nilassembler --hvb-dump`.

## The problem, restated

**A tool that ships with the compiler is not asking the compiler.** Djinn's code
graph carries a hardcoded extension list and a hand-rolled extractor, and
reports **0 source files** for a tree of ~100 Matrix files. Measured with a
control: the same 80-file corpus indexes 80/80 as `.py` and 0/0 as `.matrix`.
Djinn carries three disagreeing extension lists (`format`, `refactor`, `graph`),
while the compiler beside it produces a richer graph than any of them.

So the gap is not capability. It is three smaller things:

1. **Discoverability.** Nothing states that the semantic index is *the* way a
   tool decodes source. It is a flag on `--analyze`, documented as being "for
   editor navigation", which reads as an LSP concern rather than a service any
   tool may call. This record was itself written proposing to build what already
   existed, which is the clearest evidence of the problem.

2. **Two shapes for one question.** Ny and Matrix answer through
   `--analyze --semantic-index` (`nil.semantic.v1`); Hivemind answers through
   `--hvb-dump` (nodes, ids, inputs, offsets). A consumer writes two readers.
   One shape, or a documented mapping between them, is the ask.

3. ⚠ **Per-file cost, which is the part worth measuring.** One file takes
   **0.62 s** and resolves **61 dependencies**. A batch indexer pays that per
   file, re-resolving the same closure every time. For Djinn's ~100 Matrix files
   that is about a minute; the cost is in the closure, not the file, so it grows
   with the dependency graph rather than with what is being indexed.

## Decision

**Name the semantic index as the supported way for a tool to decode NIL source**,
and give it a batch mode that resolves a dependency closure once and indexes
many files against it.

Not a new parser, not a fourth extension list. A tool asks the framework what it
can decode and gets symbols, references and declarations back.

## Consequences

- Djinn's code graph can index the estate's own languages by calling the
  compiler, deleting its extractor rather than extending it.
- The three extension lists collapse to one question with one answer.
- A batch mode is a measurable win with an obvious control: index the same tree
  per-file and batched, compare wall time and assert the records are identical.
  That is the Stillwater loop applied to the toolchain.
- **NIL-0292's Hivemind default gains a measured support**: Hivemind's graph is
  exported outright, with operation ids and explicit inputs, while a text
  language reaches the same answer through a type-checked analysis pass.

## Nothing is retired

The LSP path, `--analyze` and `--hvb-dump` all stay exactly as they are. The
proposed batch entry point has yet to ship.

## Verification

Run `ctest --test-dir build -R 'nil.semantic-index|hive.analysis'` in a
configured framework checkout. Check the symbol spans and reference IDs
for Ny and Matrix, then inspect a Hivemind module with
`nilassembler --hvb-dump`. When batch mode is implemented, compare the
results with separate invocations over the same files and time both runs.

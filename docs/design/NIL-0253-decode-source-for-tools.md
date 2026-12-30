# NIL-0253: Let a tool ask the framework to decode source

**Status** Proposed December 30, 2026. Hivemind already answers; Ny and Matrix
do not.

## Problem

A tool that wants to know what is *in* a source file has no way to ask the
framework. Djinn's code graph is the case that exposed it: it indexes Python,
Rust, TypeScript, PHP and HTML, and reports **0 source files** for a tree of
~100 Matrix files, because its extractor carries a hardcoded extension list and
the NIL languages are not on it.

That is a symptom rather than the problem. The problem is that **the framework
is the only thing that knows how to decode NIL source, and it does not offer
that knowledge to anyone else.** So every tool either reimplements a parser or
goes without. Djinn already carries three separate extension lists, in `format`,
`refactor` and `graph`, and they disagree with each other.

A parser living in a tool is a second parser to keep in step with the compiler,
and it will fall behind — quietly, because falling behind looks like a file with
no symbols rather than an error.

## Hivemind already does this

`nilassembler --hvb-dump` emits what a consumer needs, as JSON:

```json
{"offset":155,"end":421,"depth":0,"opcode":18,"name":"function_decl"}
{"offset":215,"end":220,"depth":2,"opcode":71,"name":"g_binary",
 "id":6,"inputs":[1,5],"input_offsets":[218,219]}
```

Declarations and the dataflow graph together, with stable operation ids,
explicit `inputs` and byte offsets. A code graph can be written from that
without a parser, because **Hivemind stores outright what a text language has to
be parsed to recover.**

## Decision

**Expose the same thing for Ny and Matrix.** One flag on the toolchain, emitting
the same JSON shape `--hvb-dump` already emits, so a consumer writes one reader
rather than three.

What it must report, because this is what a code graph is made of:

| field | why |
| --- | --- |
| declarations — module, import, function, type, constant | the symbols a tool indexes and cross-references |
| the name and the byte span of each | so a tool can point at the source it found |
| references between them | the who-uses-this relation; the reason to hold a graph at all |
| a revision for the extractor | so a consumer knows when to re-index |

The framework already parses both languages — `nillsp` is a language server for
Ny and Matrix, so `textDocument/documentSymbol` is computed today. What is
missing is a way to get it **without speaking LSP**: a batch indexer should not
have to run a language-server handshake per file.

⚠ `matrix_lex_dump` is not this. It reports
`tokens=630 keywords=329 names=196 errors=0` — a lexer summary with no symbols.

## Consequences

- A tool asks the framework *what it can decode* rather than carrying a list of
  extensions. Adding a language stops being an edit in every tool.
- Djinn's code graph can index the estate's own languages, which it cannot do
  today.
- The three disagreeing lists in Djinn collapse to one question with one answer.
- **This is a measured argument for NIL-0252's Hivemind default**: Hivemind's
  code graph is already computed and already exported, while a text language
  needs a parser to recover the same thing. The default is not a style
  preference.

## Nothing is retired

The LSP path stays as it is; this is a second door onto the same knowledge, for
callers that want one file at a time without a session. `--hvb-dump` is
unchanged and is the shape the new flag copies.

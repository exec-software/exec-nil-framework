# Goblin

Goblin is the Anomalous shell — the PowerShell slot in the
[NIL](https://github.com/exec-software/exec-nil-framework) language family,
beside [Ny](../ny/README.md) and [Matrix](../matrix/README.md). Scripts are
`.goblin`.

**Pre-alpha, and only a front end exists.** It lexes, parses and renders a
tagged tree. It does not run anything. See [Status](#status) before expecting
otherwise.

## What it is

A typed, capability-explicit command language. The design is
[Anomalous decision 0010](https://github.com/exec-software/exec-anomalous/blob/main/docs/adr/0010-canticle-secure-semantic-command-language.md)
and its 711-line
[architecture spec](https://github.com/exec-software/exec-anomalous/blob/main/specs/languages/canticle.md),
written there under the name **Canticle**. Goblin is that language, renamed —
`execute/docs/adr/0002` records the decision and why the surface was kept
rather than redesigned.

The foundational rules, which the front end already enforces where a front end
can:

- values and pipelines are typed and structured, never implicitly split text;
- there is no ambient authority: every system operation names the sigil
  bindings presented to it with a `with` clause, and the clause is never
  optional;
- observations use `invoke`; state changes separate `preview` from `commit`;
- **a string is inert** — no interpolation, no command substitution, no
  globbing, no option parsing, no second parse;
- `requires` declares the bindings a program expects, and cannot acquire,
  broaden or embed one.

```goblin
goblin 0.1

requires {
    workspace_read: [fs.list]
}

let entries = invoke fs.list(
    at: path("./src"),
    include_hidden: false,
) with [workspace_read]?

entries
    |> records.select(fields: ["name", "kind", "size"])
    |> records.sort(field: "name", order: sort_order.ascending)
```

## Status

Honest, and measured by running the artifact rather than reading the source.

| Part | State |
| --- | --- |
| Lexer | **Done.** Tokens, escapes, inertness, snake_case enforcement, Trojan-Source-safe diagnostics |
| Parser | **Done for the minimum slice.** `let`, `requires`, calls, pipelines, lists, records, `invoke`/`preview`/`commit`, `?` |
| Tagged AST + canonical rendering | **Done.** A flat arena with integer edges |
| `goblin check` / `form` / `tokens` | **Done.** Runs, with line:column diagnostics and meaningful exit codes |
| Name resolution | **Not started** |
| Type checker | **Not started** |
| Effect checker, rite schemas, policy | **Not started** |
| Evaluator | **Not started.** Nothing executes |
| Canonical JSON machine form | **Not started.** The s-expression rendering is a test oracle, not the wire form |
| Formatter, completion, renderer | **Not started** |

The grammar actually implemented is [`docs/grammar.ebnf`](docs/grammar.ebnf).
It differs from Anomalous decision 0010 in the sole-positional argument rule.
That rule resolves a conflict between the record's EBNF and its examples.
The record still needs the same correction.

## Build and check

```sh
./scripts/build.sh    # build/goblin.nil
./scripts/test.sh     # 86 checks
```

Both take `NIL_SDK` and default to the sibling `../sdk`. The front end needs
an SDK with `nil.std.text`'s `byte_at` and `from_byte`; an older SDK without
them cannot build this revision.

```sh
nilinterpreter build/goblin.nil check samples/01-read-only.goblin
nilinterpreter build/goblin.nil form  samples/02-inert-strings.goblin
```

## Why it is written in Matrix

The other two NIL front ends are C++ inside `nilcompiler`. Goblin is Matrix,
for two reasons.

Anomalous decision 0010 gives the first reason. *"The full parser, compiler,
session state, and semantic command environment will run in an unprivileged
Canticle shell vessel"* — not in
the kernel, and by extension not inside the shared compiler either. A shell's
parser is a hostile-input boundary, and putting it in the binary that compiles
every other NIL program gives it the widest blast radius available.

The second is that a command language people are expected to read should have a
front end they can read. Matrix does the string work itself, so none of this
needs FFI, and the whole of it answers to the same tests as any other Matrix
program.

The cost is stated rather than hidden: this runs on the interpreter, so it is
slower than a C++ front end, and it is not yet qualified against a published
SDK.

## Layout

```text
src/main.matrix              the check/form/tokens tool
src/goblin/lexer.matrix      source -> tokens
src/goblin/ast.matrix        the tagged node table
src/goblin/parser.matrix     tokens -> arena
src/goblin/form.matrix       arena -> canonical text
docs/grammar.ebnf            what the parser accepts today
samples/                     programs that parse
tests/                       the checks, run by scripts/test.sh
```

A book lives at the path its name spells: `book goblin.lexer` is
`src/goblin/lexer.matrix`.

## The name

Goblin was the first pseudo-language Nathan wrote, in middle school. It became
official on 2026-12-23 and retired two working names, **Matrix CLI** and
**Morpheus**, plus the generated name **Canticle** from Anomalous
decision 0010 — the same language slot. The earlier `exec-goblin`, a Rust agentic
IDE workspace, gave the name up with the owner's say-so; its tree is preserved
rather than deleted, because nothing here is ever fully retired.

## Licence

MIT, as the framework. Copyright MMVIII - MMXXVI Execute Software.

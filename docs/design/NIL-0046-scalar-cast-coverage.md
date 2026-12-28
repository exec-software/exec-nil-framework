# NIL-0046: Scalar cast coverage and external decisions

- **Status:** Implemented for interpreter and bundled routes.
- **Scope:** Scalar route tests, Goblin compatibility and references to external decisions.

[NIL-0049](NIL-0049-unsigned-scalars.md) extends the successful `u64` case
to JIT and native applications. The unsupported signed widths retain their
negative tests.

## Context

[Anomalous decision 0180](https://github.com/exec-software/exec-anomalous/blob/main/docs/adr/0180-add-unsigned-integer-types-to-ny-and-matrix.md)
introduced unsigned widths in the Ny interpreter. The route suite still
expected a runtime error for `u64` and an outdated target list for `i16`.
Bare decision numbers in the implementation and in Goblin also made it
unclear which project's records described those choices. Running Goblin's
own suite exposed another blocker. Its lexer used the Matrix keyword
`escape` as a local name.

## Decision

Exercise `u64` with type checking enabled. A value above the 32-bit range
detects narrowing, and converting `-1` through `u64` back to `i64` checks
that all bits survive independently of unsigned display conventions.
Use `i8` and `i16` to test exact runtime rejections with type checking
disabled. Run all three cases through loose and bundled text and binary NIL.
The existing scalar contract checks source rejections and the native backend
separately.

Name the owning project when referring to an external decision. Anomalous
owns 0010 and 0180, Execute owns Goblin's renaming decision 0002, and the
library cites the Startkit record 0005. Framework identifiers remain reserved
for local records.

Rename that local to `escape-code`. The parser keeps its existing keyword
rules and Goblin keeps the same token and diagnostic text.

## Tradeoffs

Exact diagnostics make changes to the advertised target list visible and
require fixture updates when another width ships. Keeping external record
numbers makes the original design traceable across repositories, though
some readers may lack access to those repositories.

## Verification

After building the compiler and interpreter with testing enabled, run

```sh
ctest --test-dir build --output-on-failure \
  -R '^ny\.(repository-policy(-controls)?|scalar-contract|routes\.scalar-cast-(u64|unsupported-i8|unsupported-i16))$'
```

Each new or updated route must pass all four interpreter variants. Run
`NIL_SDK=/path/to/sdk sh goblin/scripts/test.sh` for all 86 lexer and parser
checks, including the string escape cases.

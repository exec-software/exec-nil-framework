# NIL-0041 — Local functions and private globals in another module

- **Status** — Implemented
- **Date** — 2026-12-27
- **Scope** — Checked source name resolution

## Problem

A desktop test declared a helper named `preview`. A module it imported
used that name for a private integer constant. The checker looked for
global storage before binding the function. It reported a private read
for both `preview()` and `let callback = preview`. Changing an internal
constant in a dependency could therefore break a caller that never used
the constant.

## Decision

When the caller's own module defines a function, a private global found
through a whole-module or wildcard import cannot claim that bare name.
Check the declared visibility while collecting global candidates, before
testing for ambiguity. Leave the ordinary function resolver responsible
for the direct call and the function value. This works in either source
order, including when a global's initializer has yet to be checked.

A qualified reference or specifically named import still requests that
declaration and receives its existing visibility checks. Local variables
retain priority. Ambiguous public globals retain their diagnostics and
their failed resolution identity even in unchecked compilation.

## Tradeoffs

This deliberately narrow rule keeps existing public import precedence.
It leaves [conflicts between exported names](NIL-0035-disambiguating-imported-names.md)
open. A unified resolver could replace it once source globals, functions
and explicit imports share a precedence contract. No runtime, storage
layout or callable ABI changes are required.

## Verification

Run `ctest --test-dir build -R '^ny.global-contract$' --output-on-failure`
with the compiler, interpreter, assembler, linker and runtime built.
The controls call the local function while the provider reads its own
private constant. The text and binary interpreters also invoke a callback.
LLVM builds execute the direct call natively. The negative cases retain
the private access and ambiguous global diagnostics.

# Checked contracts in Ny and Matrix · 21 December 2026

The comparison used the [Rattle preview](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/README.md)
and framework `8746213`. The two NIL frontends share a typed tree,
instruction generator and execution routes. A checked claim needs the
same meaning in both languages.

## What a check establishes

Direct calls to checked functions carry ordered input obligations. A
conditional postcondition covers only its guarded result. The profile
includes scalar results, optional read-only array inputs and induction
over bounded integer loops. Ordinary signed arithmetic still wraps at the
inferred width. Optional checked operations remain available in the
[standard library](https://github.com/exec-software/exec-nilf-std/blob/v1-rc.1/src/math/checked_integer.matrix).

[Pattern loops](../docs/language-reference/statements.md#while-a-variant-matches)
consume the first mismatch and exit. Branch-sensitive ownership,
[declaration effects](../docs/language-reference/effects.md) and
[trait defaults](../docs/language-reference/traits.md) share compiler
checks. An effect bound does not authorize access to a host resource.

## Reviewing evidence

Inspect guards and clause locations with `--analyze --semantic-index`.
Keep a negative fixture that changes only the body. The
[Ny](../examples/proofs/reservations.ny) and
[Matrix](../examples/proofs/reservations.matrix) reservation examples
show the same review from each frontend.

[Proof record replay](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/docs/tools/proof-records.md) regenerates the
conditions from current inputs and rechecks Z3 queries with cvc5.
Comparison asks whether the new contract still covers earlier callers,
results and safety conditions. A comment can invalidate a recorded snapshot
without weakening a claim. A stronger guard can weaken coverage without
changing the body. Both solvers rely on the compiler’s translation. Keep
route tests for executable behavior. [NIL-0033](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/docs/design/NIL-0033-checked-properties.md)
defines the trust boundary.

## Component notes

- [NIL Build](https://github.com/exec-software/exec-nilf-build/blob/v1-rc.1/notebook/2026-12-21-rattle-and-nil.md) — Feature switches and project reuse
- [NIL Compiler](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-12-21-rattle-and-nil.md) — Shared static checks for Ny and Matrix
- [NIL Interpreter](https://github.com/exec-software/exec-nilf-interpreter/blob/v1-rc.1/notebook/2026-12-21-rattle-and-nil.md) — Direct calls and callback names
- [NIL Test](https://github.com/exec-software/exec-nilf-test/blob/v1-rc.1/notebook/2026-12-21-rattle-and-nil.md) — Test discovery follows compiler policy

---

Source record · NIL Framework `22516aa` · `notebook/2026-12-21-rattle-and-nil.md`

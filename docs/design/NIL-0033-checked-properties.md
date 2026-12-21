# NIL-0033: Checked function properties

**Status** — Implemented for the [scalar source fragment](../language-reference/properties.md)
in Ny and Matrix. No change to the NIL format or the supported release profile.

## Why a separate construct

A generated test can find errors in the inputs it samples. A checked
property asks the compiler to rule out every counterexample in its stated
domain. A proof must still hold when a test region is absent, in a library
dependency, and on the code path that normally continues after type errors.

A custom metadata annotation would be unsafe here. A compiler that did
not understand it could accept an unchecked promise. We use previously
invalid combinations of existing words in the function header. Older
compilers reject the header and programs without clauses keep their meaning.

## Syntax and scope

Ny combines the assertion and property keywords. Matrix uses the same
output binding relation as assembly (`giving`), the universal condition
`always`, and the same guard as a choice arm (`provided`). The explicit
result identifier avoids reserving `result` or hiding a parameter. Each
predicate has its own scope and the guard sees only parameters.

Both parsers produce the same function clauses. Normal type checking
resolves integer widths and lexical references before the verifier runs.
The semantic index includes result bindings and references to parameters.
Successful proof checking confers no authority to change code generation.

## Verification condition

Let D describe all input values of the parameter types. Let G be a guard,
P the predicate, R the relation between inputs and the actual returned
value, and H the union of reachable arithmetic errors, out-of-range
storage conversions and missing returns. An unguarded clause has G true.

1. Require D and G to have a model. Reject vacuous domains.
2. Require the guard to be defined for all inputs in D and the predicate
   to be defined on R within D and G. In particular, mathematical integer
   division by zero has no value.
3. Ask whether D and G and (H or (R and not P)) have a model. A model
   provides a counterexample. Only an unsatisfiable result proves the
   obligation. Resource exhaustion and unknown results fail compilation.

The checker constructs terms directly through the Z3 C++ API. No source
is executed to prove a property. Arithmetic in assertions uses mathematical
integers. Arithmetic in the body adds range obligations at every machine
operation, before any widening or later cancellation. Division operates on
magnitudes and restores the sign to agree with NIL truncation. Remainder
uses the same quotient and checks that the quotient fits. Short-circuit
operators and branch conditions restrict the paths on which hazards apply.

Bodies are acyclic. Immutable bindings let a block return only the condition
under which control continues past it. This avoids enumerating path lists.
The initial limits per function are 64 input parameters, 32 clauses,
4,096 visited expression and statement nodes and nesting depth 128.
Solver queries have a 1.5 second limit and a resource limit. The checker
also applies a five second budget across queries in each function.

## Trust and compatibility

The current trust boundary includes both parsers, the type checker, the
symbolic execution rules and Z3. A successful check proves the typed source
property within this model. It supplies no machine-code certificate, no
theorem about foreign code, and no assumption for callers or optimizers.
NIL execution, LLVM and the platform still need their own validation.

The compiler rejects a property-bearing unit if semantic checking fails,
including under `--no-typecheck`. Code generation independently refuses
unchecked functions. With no property clauses the ordinary path stays
available on hosts without a solver. Builds that enable Z3 must supply
its library on the compiler host if linked dynamically.

The [regression suite](../../tests/tools/proof_contract.py) checks both
grammars, success reports, imported failures, guard scope, overflow,
missing returns, preservation of earlier artifacts and execution after
erasing the clauses. The [notebook comparison](../../notebook/2026-12-21-rattle-and-nil.md)
records the remaining differences from Rattle.

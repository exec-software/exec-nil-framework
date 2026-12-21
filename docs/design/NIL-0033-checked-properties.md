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

Ny constrains a type with `where T: Trait` and an input with
`where (predicate)`. Matrix uses `requires` in a paragraph header.
A book-level authority declaration remains reserved. Each precondition
sees only the parameters and precedes all output properties.

Both parsers produce the same function clauses. Normal type checking
resolves integer widths and lexical references before the verifier runs.
The semantic index includes result bindings and references to parameters.
Successful proof checking confers no authority to change code generation.

## Verification condition

Start with all input values of the parameter types. For each requirement
in order, rule out undefined expressions in the domain so far, then
intersect it with the requirement and check that an input remains.

Let D be this resulting domain. Let G be a guard,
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

## Direct calls

The type checker records a declaration identity for each direct call to a
contracted function after ordering named arguments. Symbolic execution
checks each argument at its own width and the target parameter width.
For a reachable call, the caller must imply every input requirement in
order. The checker substitutes actual arguments into the resolved body
and uses conditional expressions to combine the values of its returns.
Each callee also undergoes verification independently. No return clause
is accepted as an axiom. A cycle in the active call stack is an error.

Functions declaring input requirements or invoking partial functions must
be safe over their entire domain D. This includes computations that decide
whether a call is reached. Output guards cannot conceal a violated input
requirement. A remaining call outside a checked body must be provable with
an empty environment, such as a call with literal arguments. Only the
actual call nodes visited in a successful check receive approval.

The source checker rejects escaping a partial function as a value,
passing it to a parallel worker, and untyped variable dispatch in programs
with preconditions. Code generation checks the call and target again.
A compiler-generated call, such as one to the panic handler, cannot
target a partial function. The existing NIL function annotation table
retains `@nil_direct_only` for these functions in text and binary form.
The current interpreter resolves a declared direct target before consulting
a local slot and rejects an indirect call to a marked target. Genuine
source callbacks use separate compiler-generated slots. Predicate
expressions generate no runtime instructions. Foreign callers, older
interpreters and hand-written NIL remain outside the source proof.

Bodies are acyclic. Immutable bindings let a block return only the condition
under which control continues past it. This avoids enumerating path lists.
The initial limits per function are 64 input parameters, 32 clauses,
4,096 visited expression and statement nodes, nesting depth 128 per body
and up to 32 active bodies. The node budget includes expanded calls.
Solver queries have a 1.5 second limit and a resource limit. The checker
also applies a five second budget across queries in each function.

## Trust and compatibility

The current trust boundary includes both parsers, the type checker, the
symbolic execution rules and Z3. A successful check proves the typed source
property within this model. It supplies no machine-code certificate, no
theorem about foreign code, and no assumption for callers or optimizers.
NIL execution, LLVM and the platform still need their own validation.

The compiler rejects a contract-bearing unit if semantic checking fails,
including under `--no-typecheck`. Code generation independently refuses
unchecked functions. With no contract clauses the ordinary path stays
available on hosts without a solver. Builds that enable Z3 must supply
its library on the compiler host if linked dynamically.

The [regression suite](../../tests/tools/proof_contract.py) checks both
grammars, success reports, imported failures, guard scope, overflow,
missing returns, preservation of earlier artifacts and execution after
erasing the clauses. The [caller suite](../../tests/tools/caller_contract.py)
also checks nested calls, ordered requirements, callback rejection and
cross-language calls through source and binary libraries.
The [notebook comparison](../../notebook/2026-12-21-rattle-and-nil.md)
records the remaining differences from Rattle.

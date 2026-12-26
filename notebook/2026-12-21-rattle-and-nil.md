# Rattle and NIL. Checks that belong in both languages

Reviewed Anthropic's [research preview](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/README.md) at
`3237c1496bb7566637d2bacf51c67d8c984d4e56` against NIL framework
`8746213`. Ny and Matrix have distinct grammars and share the typed tree,
NIL generator, interpreter, standard library and native lowering. The
same guarantee needs the same meaning from either surface.

## What transfers

| Area | Rattle | NIL before this change | Decision |
| --- | --- | --- | --- |
| Functional correctness | [Function contracts](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/GUIDE.md) generate obligations over MIR. Preconditions create duties at call sites. | Type checking, selected static contracts, checked assertions and generated tests. A test can miss one input. | Implemented [checked postconditions](../docs/language-reference/properties.md) on functions with scalar results and optional read-only array inputs. A conditional claim limits its own guarantee. Direct calls now prove ordered input requirements on checked functions. |
| Mathematical proofs | [AnTT](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/antt/README.md) is a dependent type theory and proof assistant with checkable terms. Authors can use tactics and supply proofs. | No general proof language. | Z3 now checks for counterexamples to the supported properties. The compiler trusts the solver. The checker supports induction for bounded integer loops. cvc5 independently rechecks the recorded conditions. User-written proof terms and a proof kernel remain open. |
| Arithmetic | The [operator rules](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/REFERENCE.md) include safety obligations in the verified dialect. The [integer library](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/core/src/num/signed/arithmetic.rt) also exposes checked operations. | Signed integer arithmetic wraps at the inferred width. Invalid division and remainder stop execution. | Preserve ordinary operators. Check intermediate widths in proofs. Offer optional results for [checked signed arithmetic](../nilstd/src/math/checked_integer.matrix) from either language. |
| Pattern loops | [Loop patterns](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/REFERENCE.md) bind payloads on successful matches. | A loop around an explicit match needs a manual exit arm. | Implemented [pattern loops](../docs/language-reference/statements.md#while-a-variant-matches) through the existing match and loop nodes. The first mismatch consumes its value and exits. |
| Ownership and effects | A [borrow checker](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/borrowck/README.md) assists with loans and moves. Logical specifications can restrict effects. | [Owned buffers](../docs/advanced/owned-buffers.md) have lexical loans. The parallel worker check restricts a transitive set of calls. | Both surfaces now track ownership across branch exits and check [scalar effect limits](../docs/language-reference/effects.md). Keep Matrix's [authority design](../matrix/docs/authority-and-sandboxing.md) separate from logical effect proofs. |
| Generic interfaces | The [language reference](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/REFERENCE.md) includes associated types and trait method bodies. | [Traits](../docs/language-reference/traits.md) support bounded static dispatch with a narrower method contract. | Both languages now bind associated types on implementations and check inherited method bodies before static dispatch. |
| Program translation | Rattle relates its MIR to executable code under a model of x86 and Linux. The source frontend and correspondence with the real environment still carry assumptions. | NIL has multiple interpreters and native paths tested against common fixtures. | Keep route tests. An independent NIL instruction semantics and translation validation would be separate projects. |

## How the syntax stays small

The [Matrix design principles](../matrix/README.md#minimal-keywords-maximum-context)
allow a word to do more work when it still expresses the same relation.
The output binding is `giving`, the invariant relation is `always`, and
`provided` introduces a guard. A pattern loop uses the existing
`value … is` binding and `holding` payload syntax. Ny combines
`assert property` and `while let`. Neither lexer reserves a new word.
A property is a compiler obligation rather than ignorable metadata.

## How to review a change

Compare the claim and its input domain separately from the implementation.
A weaker predicate or stronger guard can turn a failed check into a pass
without fixing the function. Check for unconditional coverage first. Use
`--analyze --semantic-index` to find clause owners, guards and source
locations. Review the text at those locations even when every check passes.
Keep a negative fixture that changes the body alone and expects a witness.

The reservation examples in [Ny](../examples/proofs/reservations.ny) and
[Matrix](../examples/proofs/reservations.matrix) are the starting point.
The [proof suite](../tests/tools/proof_contract.py) and
[loop suite](../tests/tools/pattern_loop_contract.py) exercise both
surfaces. [NIL-0033](../docs/design/NIL-0033-checked-properties.md)
records the solver and trust boundaries.

## Direct caller checks

A Ny `where (predicate)` or Matrix `requires predicate` introduces a duty
at the call site. Both reuse an existing constraint word. A return guard
still narrows just its own guarantee. A useful review test is to remove
one branch in the [Ny](../examples/proofs/calls.ny) or
[Matrix](../examples/proofs/calls.matrix) packet example. The caller
must fail even if every remaining return claim is conditional.

The checker expands the resolved source body for direct, acyclic calls.
The [caller tests](../tests/tools/caller_contract.py) include argument
order, short-circuit evaluation and narrowing across languages. A
binary-only import uses the checked source interface in its NIL module.
This gives the same proof obligation as a source import. The underlying
machine instructions are still outside the proof.

An indirect call was an unexpected way to break the contract. The
interpreter represents a callback by name. A text local that happened to
match a mangled function name could redirect a direct call. The interpreter
now gives the declared target precedence. A direct-only function retains
an annotation so that a callback built from a name cannot enter it. The
[loader checks](../tests/nil_loader_tests.cpp) exercise both NIL encodings.

## Bounded array scans

The [Ny](../examples/proofs/scan.ny) and [Matrix](../examples/proofs/scan.matrix)
examples reuse `assert property` and `always` just after the loop condition.
There is no result binder at that point. Each clause describes the state
before every condition test. Both front ends report clause locations in
`reflection.invariants`. [NIL-0033](../docs/design/NIL-0033-checked-properties.md#array-reads-and-loop-induction)
records the checks for entry, one arbitrary iteration, progress and exit.

A useful negative test is a scan with a 32-bit counter. Both execution
routes return a 64-bit length. An input one larger than the maximum
counter exposes the overflow without allocating a huge array. Either
use a wide counter or require a length the caller can prove fits.

The examples prove a length sentinel or a valid negative element. A later
negative element would satisfy the same contract. The [regression suite](../tests/tools/scan_contract.py)
independently checks the first match, including repeated hits, empty
arrays and signed endpoints. A predicate over every preceding element
would be a useful extension. Until then, keep that behavior in the tests.
When using a scan result twice, bind it once. Separate symbolic calls can
have different exits consistent with the same loop invariants.

## Contract review and replay

The [proof record workflow](../docs/tools/proof-records.md) now works
on both surfaces without new language syntax. The opt-in analysis captures
each Z3 query, including successful satisfiability checks for requirements
and guards. Replaying a saved record regenerates it from current inputs
and checks the conditions with cvc5. Source identity covers implicit reads
such as included files and the source interface in a binary library.

Two checks are worth keeping separate. Replay asks whether the source still
matches the recorded evidence. Comparison asks whether the new promises
cover old callers and results. A refactor or a comment can invalidate a
snapshot while preserving the contract. A change from equality to a lower
bound can weaken the contract without changing the body at all. Test that
second case with an unconstrained return value. Also compare safety coverage
because narrowing the guard of a tautology leaves its logical result unchanged.

The [regressions](../tests/tools/proof_record_contract.py) cover both
surfaces, array postconditions, imported calls, weakened guarantees, stale
inputs and inconclusive replay. For an automated review, preserve a trusted
baseline and collect the machine-readable diff. Independent solver agreement
still shares the compiler's translation. A future proof-term checker would
need its own validation of the translation and evidence.

## Ownership at branch exits

The [downmix examples](../examples/README.md#owned-audio-frames) need no
new syntax. A path can move a buffer and return. Only the other path
reaches the final borrow. When a loop or switch exit carries a move, the
checker records it against the destination chosen by the type checker.
It projects moves onto the bindings visible at that destination so an
inner loan never escapes its scope. A loop must preserve outer owners on
every path that repeats. Recovery can still execute after a pending
return, so the restriction in fault regions applies at the move itself.
One important exception concerns a move made *before* the attempt.
If `recover` always returns, a pending `continue` never repeats the loop.
Check cleanup against the entry bindings first. When it always replaces
the transfer, hide the enclosing exit targets while checking the body and
handlers. Inner loops and switches still need all their local checks.

The [route tests](../tests/tools/ownership_branches.py) compare execution
in both languages. The [native lifetime test](../tests/tools/native_owned_lifetime.py)
also exercises moves before returning, breaking and raising under a memory
limit. Markup holes and conditions need the same checks as ordinary reads.
Evaluate a repeat source before binding a row that shadows an owner.

## Compiler policy

Keep new language mechanisms on by default and make their
[compiler switches](../docs/tools/index.md#language-feature-switches)
independent. The same policy applies to analysis and imported interfaces.
Disabling proofs rejects declared contracts. Disabling branch tracking
restores conservative joins. Recording and replay stay explicit review
operations. The [option tests](../tests/tools/feature_options.py) check
flag order and ensure a failed build preserves existing artifacts.

## Effects as checked declaration metadata

The [shipping examples](../examples/README.md#shipping-costs-and-effect-limits)
use the existing annotation grammar. Matrix can write `note effects with none`.
A scalar calculator may mutate its own locals. A reporting paragraph adds
`output`. No new lexer token or bytecode version is needed.

The key regression is a shared helper reached first from an output function
and then from a calculation. Cache the pair of function and allowed effects.
A cache keyed only by function would silently reuse the weaker check. Also
check a callback-free helper declared `output` whose current body never
prints. A caller restricted to `none` must reject that *declared* allowance
today, even if the actual print is added tomorrow. The [route tests](../tests/tools/effect_contract.py)
repeat this across source and binary imports in both language directions.

A local slot without a store can fall back to a global in the interpreter.
The source profile requires an initializer. The NIL check intersects stored
names at each branch destination. This also keeps hand-written NIL and
ordinary source subject to the same effect restriction.

## Iterator items and default methods

The [Ny](../examples/traits/iterator.ny) and [Matrix](../examples/traits/iterator.matrix)
examples read two kinds of data. A timeline supplies timestamps in milliseconds.
A beacon supplies boolean states. Both inherit the same operation to read a
value and advance. The timeline overrides the stride. Resolving the call
inside the inherited body to the default stride by mistake gives different
timestamps on the very first run.

Each implementation needs a private copy of the default body. The checker
writes inferred types and resolved callees into the tree. A shallow copy
would allow the second receiver to change the first receiver's result
type. Check the original default in the trait's scope too, so a missing
member or invalid return cannot hide behind an explicit override.

Two kinds of names matter here. A call on the receiver must find the
concrete implementation. A call to a free helper must keep the declaring
module, even when the importing program has a helper of the same name.
The [route tests](../tests/tools/trait_members.py) exercise this collision
with source and binary imports in both directions. A second case nests
a generic packet inside a reader. The complete receiver type must reach
the native signature even if the interpreter can run with a shorter name.

For an agent working from [analysis](../docs/language-reference/traits.md#compiler-and-analysis),
use the implementation entry in `reflection.trait_defaults` to see which
defaults apply. Follow the source declaration to edit the body. Never
treat an inherited entry as another paragraph written by the user.

The compiler has independent `--associated-types` and `--trait-defaults`
switches. Both are enabled by default. They reuse the type and function
syntax already present in each frontend. A type parameter's item stays
opaque in generic code. Put an operation that needs a concrete representation
in the contract and implement it for each receiver.

## Regression checks for new frontends

Keep call order fixed and reverse the imports of two modules that declare
the same generic type. The [module test](../tests/tools/trait_module_identity.py)
expects the first receiver to return 17 and the second to return 41 or
the text `forty-one`. A shared short name must never determine the
specialization. Check both the call label and the serialized receiver type.

Repeat the check inside a function whose generic parameter has the same
name as an alias or record parameter. The [projection test](../tests/tools/trait_projections.py)
uses a text source outside a batch of numbers. The return type, field
lookups and native layout must agree on the numeric binding. Also try a
default that calls `Self.create` before any instance exists, and one
that would mutate an immutable receiver. The former must run and the
latter must be diagnosed even without a concrete implementation.

Use the same feature switches for `nilcompiler`, `nilbuild` and `niltest`.
The [project test](../tests/tools/feature_project_options.py) checks
analysis, dependencies, discovery, compilation and cache reuse. It changes
the flag order without changing the effective settings, then disables proofs
and checks that a previously accepted contract cannot slip through.

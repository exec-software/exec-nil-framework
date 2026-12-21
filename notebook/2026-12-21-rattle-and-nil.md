# Rattle and NIL. Checks that belong in both languages

Reviewed Anthropic's [research preview](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/README.md) at
`3237c1496bb7566637d2bacf51c67d8c984d4e56` against NIL framework
`8746213`. Ny and Matrix have distinct grammars and share the typed tree,
NIL generator, interpreter, standard library and native lowering. The
same guarantee needs the same meaning from either surface.

## What transfers

| Area | Rattle | NIL before this change | Decision |
| --- | --- | --- | --- |
| Functional correctness | [Function contracts](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/GUIDE.md) generate obligations over MIR. Preconditions create duties at call sites. | Type checking, selected static contracts, checked assertions and generated tests. A test can miss one input. | Implemented [checked postconditions](../docs/language-reference/properties.md) on scalar source functions. A conditional claim limits its own guarantee. Direct calls now prove ordered input requirements on checked scalar functions. |
| Mathematical proofs | [AnTT](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/antt/README.md) is a dependent type theory and proof assistant with checkable terms. Authors can use tactics and supply proofs. | No general proof language. | Z3 now checks for counterexamples to the supported properties. The compiler trusts the solver. No user-written proof terms, induction or independent proof replay yet. |
| Arithmetic | The [operator rules](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/REFERENCE.md) include safety obligations in the verified dialect. The [integer library](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/third_party/rust/core/src/num/signed/arithmetic.rt) also exposes checked operations. | Signed integer arithmetic wraps at the inferred width. Invalid division and remainder stop execution. | Preserve ordinary operators. Check intermediate widths in proofs. Offer optional results for [checked signed arithmetic](../nilstd/src/math/checked_integer.matrix) from either language. |
| Pattern loops | [Loop patterns](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/REFERENCE.md) bind payloads on successful matches. | A loop around an explicit match needs a manual exit arm. | Implemented [pattern loops](../docs/language-reference/statements.md#while-a-variant-matches) through the existing match and loop nodes. The first mismatch consumes its value and exits. |
| Ownership and effects | A [borrow checker](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/borrowck/README.md) assists with loans and moves. Logical specifications can restrict effects. | [Owned buffers](../docs/advanced/owned-buffers.md) have lexical loans. The parallel worker check restricts a transitive set of calls. | Future work should start with branch exits, then explicit effect limits. Keep Matrix's [authority design](../matrix/docs/authority-and-sandboxing.md) separate from logical effect proofs. |
| Generic interfaces | The [language reference](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/REFERENCE.md) includes associated types and trait method bodies. | [Traits](../docs/language-reference/traits.md) support bounded static dispatch with a narrower method contract. | Investigate associated types for iterator items and default implementations once both front ends agree on method resolution. |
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

## Next milestones

1. Add length and indexing facts, then loop invariants. Start with a
   bounded scan and prove initialization, preservation and the exit result.
2. Record a versioned verification condition alongside source identity.
   Compare it across revisions so reviewers can see a weakened claim.
   Explore replay with an independent checker before trusting proof artifacts.
3. Extend ownership across branch exits, then study generic effects and
   associated types. Each step needs positive and negative fixtures on
   both surfaces and unchanged behavior on earlier programs.

# Source targets, inferred variants and imports

The deferred-work audit found three cases where a successful compile could
hide the wrong decision. Reuse these small checks when adding another front
end or host.

1. Ask the compiler for its target, then analyze a different target with an
   `@error` in the branch that should be inactive. Repeat in an included
   file. Check a named feature both with and without a zero-valued macro.
   The [target contract](../tests/tools/source_target_contract.py) covers
   project reuse as well as direct invocations. [NIL-0048](../docs/design/NIL-0048-source-targets.md)
   defines the boundary between source selection and machine code.
2. Remove the destination annotation from a dotted enum constructor. Bind
   all payload fields and compare execution. An arm with the wrong number
   of fields must fail during analysis. [NIL-0036](../docs/design/NIL-0036-multi-payload-variant-patterns.md)
   records when type arguments still need help.
3. Reverse two imports of functions with the same signature. Two different
   declarations need an explicit choice. Two paths to one declaration are
   fine. The [import contract](../tests/tools/imported_function_contract.py)
   removes the original sources before repeating the binary-library check.
   See [NIL-0035](../docs/design/NIL-0035-disambiguating-imported-names.md).

A fourth example was already working. A record can hold populated vectors
of text and records on the Linux x86-64 native path. The new
[vector fixture](../tests/language/vector-fields.ny) reads the elements
as well as the lengths. The standard library inventory comes from the
packaged manifest. This tree has 97 sources across 22 logical modules.

## Follow-up

Cross-host analysis does not run platform APIs. Keep the real Windows linker
and both macOS architectures in host testing. Further audit cases include a
Matrix value hiding an imported type, missing executable entry points and
the limit on splitting text with an empty separator.

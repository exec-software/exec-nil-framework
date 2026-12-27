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

## Follow-up checks

4. Declare a Matrix local with the same folded spelling as an imported
   record. Both a qualified and a selected constructor must still check
   the declared fields. Repeat with the source removed and only the library
   capsule present. [NIL-0050](../docs/design/NIL-0050-matrix-constructor-lookup.md)
   also covers the implicit constructor used by `raise`.
5. Build a page without `main` over a working program. The compiler must
   refuse the bundle and leave the old output and project cache intact.
   Analysis, loose NIL and library builds still work. See
   [NIL-0051](../docs/design/NIL-0051-bundle-entry.md).
6. Split `"abc"` with an empty separator and a limit of two. Both languages
   must return `"a"` and `"bc"`. A byte boundary can fall inside a UTF-8
   character. [NIL-0052](../docs/design/NIL-0052-bounded-text-splitting.md)
   describes how to check this without printing invalid text.

The 24 focused Linux suites passed together, including the project and
package drivers, checked text spans, binary imports and native output.
Cross-host analysis does not run platform APIs. Keep the real Windows linker
and both macOS architectures in host testing.

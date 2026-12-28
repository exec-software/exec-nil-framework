# NIL-0050: Resolve Matrix record constructors in the type namespace

**Status** Implemented for Matrix constructors and the shared Ny and Matrix
record checker.

## Problem

Matrix folds case, hyphens and underscores for local references. In a page
that imports `TextModel`, a local called `text-model` changed the spelling
of `build TextModel` to the local's symbol. The compiler then reported a
missing member on a record that actually declared that member. If the local
had exactly the same spelling, the shared checker could accept an unknown
field because it found a variable instead of the record declaration.

## Decision

Resolve the type after `build` and the implicit constructor after `raise`
using the page's type declarations. Preserve an imported type's written
spelling and normalize qualified paths. Field initializers and ordinary
expressions continue to use lexical scope.

Resolve record and class declarations in the type namespace before checking
fields. A named selector takes precedence over a whole-book import. Multiple
paths to the same original declaration count once. Competing visible
constructors require qualification or one selector. A private record cannot
be constructed from another module. The compiler's intrinsic `range` factory
retains its declaration-free result for the standard collection helpers.

```matrix
book client
read model_kit
main returns override integer begin paragraph
    value text-model is 17
    value fresh is build TextModel with content being 42
    say fresh.content
    say TEXT_MODEL
    give 0
end paragraph
```

With the record from the [contract fixture](../../tests/tools/matrix_constructor_lookup.py),
the output is 42 followed by 17.

## Tradeoffs

This rule is specific to explicit type positions. It preserves local value
lookup and existing same-page declaration diagnostics. An external declaration
still needs its actual exported spelling. Programs that relied on an arbitrary
imported constructor or skipped field checks now receive a diagnostic.

## Verification

Run `ctest --test-dir <build> --output-on-failure -R '^nil[.]matrix-constructor-lookup$'`.
The contract removes the provider sources before repeating the binary-library
checks. It tests matching and folded locals, a parameter, a generic alias,
typed faults, re-exports, private records, ambiguous imports
and a local record. Both source and binary consumers exercise the strict
interpreter, binary NIL, both bundles and LLVM JIT and native output when
enabled. Invalid constructions must preserve existing output files.

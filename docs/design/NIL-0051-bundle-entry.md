# NIL-0051: Check the application entry before publishing an interpreter bundle

**Status** Implemented for Ny and Matrix.

## Problem

Compiling a library page with default options produced an executable.
`nilbuild` could record it as an up-to-date application. Launching it then
failed because the interpreter could not find `main`. With checking disabled,
a parameterized entry could fail for the same reason at startup.

## Decision

Require exactly one zero-parameter function named `main` in the generated NIL
module for a bundle. Inspect the final function list after specialization,
test-only filtering and any test harness generation. Validate before writing
the private payload or looking up the interpreter. Both payload encodings
use the same check, even with `--no-typecheck`.

A failure returns a compiler error before replacing the output. The project
driver already publishes its cache record only after a successful build.
Analysis, loose NIL and library capsules still accept pages without an
application entry. Test discovery needs no entry and `--test` generates one.
Native and JIT builds retain their own entry checks.

## Tradeoffs

A caller that previously used the default executable as a compile-only
check must now select `--analyze` or `--no-bundle`. Checking the generated
module avoids guessing from source spellings or signatures before filtering.
The rule preserves existing interpreter return types. It only checks the
launch target. The interpreter still validates its input when loading it.

## Verification

Build `nilcompiler`, `nilinterpreter`, `nilbuild` and `niltest`, then run
the following tests from the build directory.

```sh
ctest --output-on-failure -R '^(nil[.]bundle-(entry|contract)|nilbuild[.](project|package)-contract|niltest[.]compiler-contract)$'
```

The [entry contract](../../tests/tools/bundle_entry_contract.py) exercises
text and binary bundles, missing and duplicate entries, skipped declarations,
parameterized entries with checking disabled and generated test drivers.
It also compiles loose NIL and library capsules and checks both initial
failure and preservation of an earlier project output and cache record.

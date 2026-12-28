# NIL-0241: Qualify workspace browsing and saving across hosted routes

**Status:** Implemented in the Linux SDK.

## Problem

NIL-0237 covered directory admission and reading. An application that
listed entries or saved a buffer still failed native assembly. Comparing
only the success status could miss a changed file, a missing entry or a
result that loses its text when the collector runs.

## Decision

Pin NIL-0240 and exercise the same filesystem scenarios in Ny with ordinary
operations and in Matrix with verified operations. Use fresh directories
for each route. Derive expected metadata from the filesystem, verify the
binary replacement independently and compare deterministic errors with
the text NIL interpreter. Check the shared runtime separately with reordered
fields, forced collection and inconsistent identity arguments.

## Tradeoffs

The workspace contract relies on Linux descriptor and filesystem behavior.
A test that races writers accepts either winner and checks the final bytes.
The native schema checks run only when LLVM is enabled. The VM, bundle and
shared-runtime checks also run without the LLVM backend.

## Verification

Build with Djinn, then run the following from the framework checkout.

```sh
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R 'rooted-workspace|verified-rooted-snapshot|hosted-io-abi'
```

The [workspace guide](../standard-library/rooted-workspace.md) links to
both applications. Run the same contract with the installed SDK against
both the source and precompiled libraries.

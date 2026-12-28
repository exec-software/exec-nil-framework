# NIL-0244: Qualify portable application builds in the combined SDK

**Status:** Implemented for development SDKs.

## Problem

Packaging Photon exposed SDK and checkout paths in an ordinary native
executable. The WebView download changes and the workspace improvements
were also on separate branches. A fix built from just one branch would
require consumers to choose which features to test.

## Decision

Retain both histories in the compiler and framework. Pin the compiler
source labels from NIL-0242 and project driver from NIL-0243 together.
Build the same Ny and Matrix applications with a local reference, a
reachable standard-library call, an assertion and a deliberate path
literal. Check both the bytes and behavior of their outputs. Build twice
without cleaning to prove changed labels reach the project outputs.

## Tradeoffs

Test fixtures use distinct directories for SDK inputs, project sources
and generated output. A search for these names detects regressions in
compiler-generated metadata. It cannot guarantee a whole executable is
free of every possible private string. Mapped paths do not configure an
editor's workspace or change the files used by the compiler.

## Verification

Use a recursive checkout, build with Djinn, and run the following command.

```sh
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R 'release-source-paths|library-assertion-paths|webview-intrinsic|rooted-workspace'
```

Repeat the source label fixture with LLVM disabled. With the packaged
tools, check the source and compiled libraries, including the opt-in
WebView extension and its missing-symbol behavior. See the
[project guide](../tools/projects.md#portable-source-labels) for usage.

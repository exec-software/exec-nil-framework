# NIL-0327: Verify selected tests and window-owned folder dialogs

**Status** Implemented on the development branch.

## Problem

The SDK combines independent compiler and standard library pins. A build
can pass host checks while discovering the wrong mobile tests or exposing
a wrapper that the installed runtime cannot dispatch.

## Decision

Exercise compiler discovery and loose test output with the same foreign
target for Ny and Matrix. Check that a harness cannot replace an input.
Test folder selection at the GTK provider boundary and through the public
Matrix API. Check the event target, accepted path and dismissal separately.
Keep the tests inside the existing display and compiler contracts so the
normal framework gates exercise the paired pins.

## Tradeoffs

The GTK checks need a private display. Real device services still need
a platform runner. The [iOS application](NIL-0323-ios-application.md)
and [Windows checks](NIL-0322-windows-targets.md) cover additional
platform-specific build and execution paths.

## Verification

In a testing-enabled LLVM build, run

```sh
ctest --test-dir build --output-on-failure -R '^(niltest.compiler-contract|nil.source-target|nil.platform-builds|nil.ui-runtime|nil.ui-display)$'
```

Check for a passing display test on Linux with Xvfb, xauth and GTK 4.
A skipped case supplies no evidence of a working dialog.

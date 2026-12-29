# NIL-0254: Verify Unicode scalars across installed and hosted routes

**Status:** Implemented for Ny and Matrix.

## Problem

The public conversion wrappers passed VM-only tests. A consumer assembling
the same page parser from loose NIL discovered the missing native lowering.
A successful compiler build alone would still miss an absent runtime symbol.

## Decision

Adopt NIL-0253 and compare UTF-8 bytes with an independent Python reference
at every encoding width and around the surrogate gap. Exercise text and
binary NIL, the bundled interpreter, direct native builds, separate assembly
and linking, and JIT. Require the native checks to appear in the hosted
application report. Include both languages in the installed SDK fixtures.

Test invalid inputs in separate processes. Require the specific diagnostic
and a preserved prior object on ABI or freestanding rejection. Call the
static and shared runtimes directly to check malformed byte sequences.

## Tradeoffs

Process isolation adds time. It tests the real fatal error boundary while
keeping the VM's support for U+0000 explicit. Hosted checks alone cannot
qualify an installed SDK. The focused Windows and macOS workflow mode omits
the editor and broader platform checks for faster runtime feedback.

## Verification

Run `./djinn sdk --offline` with LLVM and tests enabled. Run
`scripts/check-sdk-routes.py` against the resulting SDK and its source
revision. For focused platform coverage dispatch the web runtime workflow
with `native_only=true`. Its Windows, Apple Silicon and Intel Mac jobs run
the same five application checks as the local native contract driver.

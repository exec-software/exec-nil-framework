# NIL-0249: Exercise explicit scalar casts on every hosted application route

**Status:** Implemented in the development SDK and platform checks.

## Problem

NIL-0246 covered signed integer output but still required a native failure
when reading numbers from text. That prevented an ordinary Ny or Matrix
program from parsing and displaying a field on every hosted route. Passing
the interpreter workflow alone also gave no evidence of native support.

## Decision

Adopt the compiler and runtime from NIL-0248. Test identical Ny and Matrix
output for signed limits, unsigned narrowing, decimal exponents, floating
rounding, fixed formatting and Boolean spelling. Feed the same malformed
fields to previously compiled programs so parsing must happen at run time.
Exercise ordinary and strict interpreters with textual and binary NIL, both
bundles, LLVM executables and JIT. Retain invalid handle and operand checks.
Test the C ABI with static and shared linkage.

Include the cast contract in the four-host interpreter matrix. Run a shared
native application check on both Mac architectures and on manual Windows
runs. Require the complete four-test inventory, no skips and explicit
native cast evidence. Verify release paths, library assertion labels and
hosted I/O alongside casts. The Windows job checks the LLVM 18.1.8 archive
digest and the actual compiler configuration before building with MSVC.

## Tradeoffs

Windows native builds need an additional large toolchain download, so they
run on demand. The Mac jobs reuse their existing LLVM application build.
These are source checks. Installed SDKs, freestanding code and release
qualification have separate coverage. Explicit casts still stop execution
on malformed input. Programs that need to recover should use checked parsing.

## Verification

Build with Djinn and LLVM enabled, then run the native checks from the root.

```sh
python3 -I -B scripts/ci/native-application-contracts.py .execute/djinn-void/cmake /tmp/nil-applications.xml
ctest --test-dir .execute/djinn-void/cmake --output-on-failure -R '^native[.]((shared-)?runtime-abi|dynamic-values-(static|shared))$'
```

Dispatch Web runtime platform checks and macOS application platform checks
on the same revision. Inspect the Windows and Mac JUnit reports. A run
without LLVM must fail the native check. Use the Windows-only dispatch
option to repeat just the MSVC build.

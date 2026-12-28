# NIL-0229: Preserve the process capture contract on native routes

**Status:** Implemented in the hosted framework.

## Problem

The interpreter could execute `nil.std.system.process::run`, but a reachable
call stopped both native compilation and standalone assembly. Changing
between `nilstd` and `nillib` did not help. The old VM also restarted its
timeout after it finished draining output. A child could run for longer
than the caller allowed.

## Decision

Pin the compiler implementation described in NIL-0230. Keep both captured
overloads and the existing checked result. Pass literal arguments without
a shell and drain stdout and stderr independently. Use one deadline for
draining and waiting, including a writer inherited by a descendant.
An unsuccessful child exit returns its code and both streams. Failure to
launch and timeout return a checked error.

Share the implementation across the strict VM, bundled executables, JIT,
direct native compilation and standalone assembly with the hosted runtime.
For interactive execution, see the [foreground contract](NIL-0232-hosted-desktop.md).

## Tradeoffs

The caller gets the first 16 MiB of each stream. The record has no flag
to distinguish an exact fit from overflow. VM text can retain embedded NUL.
Native capture reports a checked error when the retained output contains
NUL. The freestanding runtime has no process host.

## Verification

Build with `./djinn build` and run both suites in an LLVM build.

```sh
ctest --test-dir .execute/djinn-void/cmake --no-tests=error --output-on-failure \
  -R '^nil[.]process-capture-(routes|abi)$'
```

The route fixture exercises Ny and Matrix and includes both output close
orders, literal arguments, caps, checked errors and child cleanup. A
one-second limit must stop a child that closes its pipes after 600 ms
and stays alive for another 700 ms. The ABI fixture checks managed and
unmanaged assembly and preservation of a previous object on failure.
Repeat the route fixture with LLVM disabled and use the
[installed SDK probe](../../notebook/2026-12-28-native-process-run.md) with
both library formats.

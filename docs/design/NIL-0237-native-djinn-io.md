# NIL-0237: Qualify the workspace and terminal operations used by Djinn

**Status:** Implemented in the hosted SDK.

## Problem

Building the complete Djinn Matrix entry point exposed six gaps after
the compiler learned unsigned arrays. The CLI depends on directory
admission, verified snapshot reads and four interactive terminal calls.
Testing only its CMake launcher missed them.

## Decision

Pin the implementation in NIL-0236. Exercise both languages with a
directory whose identity changes while its pathname stays the same.
Compare every byte, the modification timestamp and the digest on a
successful read. Cover plain and binary NIL, bundling, JIT, direct native
compilation and standalone assembly with the matching runtime.

Test all seven terminal operations on private pseudo-terminals. Check
the terminal attributes before and after explicit release, normal return
and a fault. A separate shared-runtime check runs two contexts in the
same process. The worker cannot take, read or release the caller's terminal.

## Tradeoffs

The admitted workspace calls currently require Linux. Directory listing
and conditional replacement still require the interpreter. Native terminal
reads report an error for a chunk containing NUL. The full CLI check uses
an external source checkout, so the repeatable framework tests use
small fixtures with the same public declarations.

## Verification

After building with Djinn, run these checks from the framework root.

```sh
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R 'terminal-|hosted-io-abi|rooted-|process-capture-abi'
```

See the [Djinn integration notes](../../notebook/2026-12-28-hosted-desktop.md)
for the full application check. Keep the framework bootstrap and consumer
pins unchanged during qualification.

# NIL-0045: Public re-exports and transparent type aliases

**Status** Implemented in the shared checker and the Ny and Matrix parsers.

## Problem

A library often has several implementation modules and a single public entry
point. A consumer should be able to import that entry point, construct a record
under a public alias and call a generic function without knowing its file
layout. Previously, one-hop glob lookups differed between types, functions and
globals. A Ny selector could be discarded, and a private alias could be
expanded before checking visibility. The installed prelude carried a stale
warning about parser support.

## Decision

Keep the existing Ny `pub use` and Matrix `cite` spellings. Named exports select
only the listed public declarations. A whole-module export forwards the public
surface, including earlier re-exports. In the merged declaration pass, propagate
public names to dependent modules and record the original qualified name for
each public spelling. Resolve imports and namespace aliases through that map
before checking a signature, specializing a function or accessing storage.

Two paths to one declaration are valid. A collision between distinct owners
is an error, as is a private or missing named export. The module loader still
rejects dependency cycles. Expansion checks the visibility of each alias in
the caller, resolves its target in the declaring module and checks the public
alias for private nominal types. The alias retains the target's identity.

The installed `prelude` now explicitly re-exports `nil.std.core`. Programs
choose it with `import prelude` or `read prelude`. There is no automatic import.

## Tradeoffs

The map uses one entry per forwarded spelling. It avoids forwarding wrappers,
duplicate mutable state and additional generics in emitted NIL. More public
names can collide when a dependency grows. Use named exports for a stable API.
A transparent alias cannot create an opaque abstraction. A distinct record
can do that. Applications relying on an accidental export need an explicit
import or an additional public selector.

## Verification

Build the compiler, interpreter, assembler, linker and parser tests with
testing enabled. From the build directory run

```sh
ctest --output-on-failure -R '^(parser[.]inline-assembly|nil(compiler|interpreter)[.]module-scope|nil[.](module-alias|module-context|public-exports))$'
```

The public export contract builds a mixed-language diamond, removes source
files for the binary-library pass, and checks both consumers through textual
and binary NIL, both bundles and, with LLVM, native and JIT execution. It
also exercises the actual prelude and checks rejection without replacing
an existing artifact. See the [module guide](../language-reference/modules.md#re-exports).

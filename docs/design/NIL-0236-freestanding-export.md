# NIL-0236: Export one freestanding function

**Status:** Implemented for x86-64 ELF. Verified on Linux with LLVM 18.1.3.

## Problem

A host with its own entry point needed to pass a value, a status flag and
an output pointer to a Ny function. The unbundled NIL contained the full
signature, but native code generation started at `main`. Adding a dummy
`main` left the unused function out of the object. Calling the function
from `main` still gave it internal linkage and pulled in the program entry
and runtime hooks. The host needed a symbol it could call directly.

## Decision

Let `nilassembler --export <name>` select exactly one function by its NIL
name. Use that name as the external symbol. Require `--unmanaged`,
`--freestanding` and `--no-red-zone`. Accept a standalone textual executable
NIL module without dependencies or embedded context. Ordinary program
assembly and the wire formats stay unchanged.

The initial calling convention is x86-64 System V on ELF. Accept an `i64`
return and up to six `i64` or `ptr<i32>` arguments. The caller supplies
valid storage for any pointer the function dereferences. The assembler
rejects missing or ambiguous names, globals, calls and operations that
would introduce runtime dependencies. Omit the entry wrapper, context
management and profiling hooks.

Check the selected instructions before lowering, then inspect the LLVM IR
for calls or extra definitions. Lowering can add a helper even when the
source contains no call. Inspect the final object before publishing it.
It must define just the requested global function and have no undefined
symbols.

## Tradeoffs

Explicit selection lets a host audit each object's imports and keeps
unrelated Ny functions private. The six-argument limit keeps the public
signature within the integer argument registers. The host must check
pointer lifetimes and match the declaration exactly. Functions that
allocate, call helpers or need runtime state still require the ordinary
program route. This decision leaves shared libraries, additional calling
conventions and release qualification open.

## Verification

On x86-64 Linux, use a framework build with LLVM and tests enabled.

```sh
ctest --test-dir build --output-on-failure --no-tests=error \
  -R '^nil\.(freestanding-export|native-symbol-surface|freestanding-runtime)$'
```

The framework test `tests/tools/freestanding_export_contract.py` links two
Ny exports and a Matrix export above 4 GiB without startup files or a
runtime archive. The caller checks a full-width result, an unchanged slot
on success and a four-byte store on failure. It checks both adjacent words
to detect an oversized store. The test also checks the IR, the ELF symbols,
reproducible objects and preservation of an existing output after rejected
exports. The ordinary program tests still observe `__ny_entry` and its
required hooks. For a manual example, see the framework guide
`docs/advanced/freestanding-targets.md` under “Exporting one function”.

# NIL-0237: Export a freestanding function for Darwin x86-64

**Status:** Implemented for x86-64 macOS Mach-O objects.

## Problem

A Darwin host needs to link a Ny or Matrix function into an image that
provides its own entry point. [NIL-0236](NIL-0236-freestanding-export.md)
accepts x86-64 ELF. A Mach-O linker needs a matching object format and
expects the C external symbol to have one additional leading underscore.
Adding that underscore to the requested NIL name would prevent lookup
of the original function.

## Decision

Accept x86-64 macOS and Darwin triples that select Mach-O, including
`x86_64-apple-macos11` and `x86_64-apple-darwin`. Keep the qualified
name in the NIL declaration, `--export` argument and LLVM IR. LLVM adds
the target's prefix during object emission. For example, `reply__result`
defines `_reply__result` in Mach-O and `reply__result` in ELF.

Keep the signature and instruction limits from NIL-0236. After verifying
that the selected function makes no calls, mark the Mach-O leaf
`nounwind` to avoid an implicit unwind table and its relocation.
Check the emitted object's architecture, format and symbols before
publishing it. Require exactly the expected global definition and no
undefined symbols. Leave ELF lowering and the NIL wire format unchanged.

## Tradeoffs

The same textual NIL module can supply either object format. The caller
must use a matching linker and own the startup code and pointer storage.
These leaf functions have no unwind metadata. The decision covers neither
exception propagation nor a general macOS runtime. It adds no iOS, arm64
or Windows export target and does not change release qualification.

## Verification

Use an LLVM-enabled framework build on x86-64 Linux with testing enabled.

```sh
ctest --test-dir build --output-on-failure --no-tests=error \
  -R '^nil\.(freestanding-export|cross-target-objects|native-symbol-surface|freestanding-runtime)$'
```

The framework test `tests/tools/freestanding_export_contract.py` checks
Mach-O headers, prefixing, imports and relocations for the tested leaves.
It also checks that rejected exports leave existing output intact.
The ELF caller still exercises the full-width result and guarded
four-byte store above 4 GiB. The Mach-O checks inspect object files.
Execution in a Darwin host requires a separate integration test.

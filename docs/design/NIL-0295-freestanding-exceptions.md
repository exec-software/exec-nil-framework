# NIL-0295: Select freestanding exceptions and unwind tables

**Status** Implemented for the development SDK. Extends
[NIL-0294](NIL-0294-freestanding-rtti.md).

## Problem

A freestanding C++ application that throws across a C bridge needs
exception handlers and cleanups in its C++ code, plus unwind records
for every intervening frame. Most freestanding targets do not provide
an unwinder or the C++ exception ABI. Their programs must continue to
build without dependencies on those facilities.

## Decision

Accept `--exceptions` in `nilcc c++ --freestanding`. Select Clang's
`-fexceptions`, `-fcxx-exceptions` and `-fdwarf-exceptions`. Also enable
RTTI and synchronous unwind tables so typed handlers and intervening
frames use a consistent ABI.

Accept `--unwind-tables` in either freestanding language to request
`-funwind-tables` independently. Keep asynchronous unwind tables disabled.
Allow explicit `--rtti` and `--unwind-tables` alongside `--exceptions`
in any order. Reject duplicate switches, C exception mode and raw Clang
overrides. Preserve the default profile and independent controls for
static lifetimes and floating-point registers.

## Tradeoffs

The target must supply the C++ exception runtime, personality routine,
type information and unwinder. Its linker must retain and relocate the
`.eh_frame` and `.gcc_except_table` sections, including suffixed variants,
for live code. The unwinder must understand the pointer encodings used by
the assembler and large code model. A table-only C++ frame lacks cleanup
handlers. Use `--exceptions` wherever an object must be destroyed during
unwinding. Synchronous tables cover call sites and do not guarantee
arbitrary instruction-level sampling or interrupt recovery.

## Verification

Build `nilcc` and run `ctest --test-dir build -R '^nilcc.contract$'
--output-on-failure`. Run `python3 tests/tools/nilcc_contract.py --driver
"$NIL_SDK/nilcc"` on the packaged driver. The contract checks defaults,
invalid options, macro settings, LLVM landing pads, guard aborts and ELF
sections and symbols. On x86-64 Linux it links the freestanding objects
with the host C++ runtime and verifies cleanup, rethrow, base-class
matching and normal return through a C bridge. A target SDK still needs
to test its own linker and runtime in the target environment.

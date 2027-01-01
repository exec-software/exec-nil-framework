# NIL-0287: Select runtime type information for freestanding C++

**Status** Implemented for the development SDK. Extends
[NIL-0230](NIL-0230-clang-companion-driver.md).

## Problem

A freestanding C++ port using a polymorphic class can need a runtime
downcast, a cross-cast or the dynamic type of an object. The default
compiler profile excludes the type descriptors and runtime calls these
operations require. Enabling them for every program would add dependencies
to targets that have no C++ type information runtime.

## Decision

Accept one `--rtti` option with `nilcc c++ --freestanding`. Pass `-frtti`
to Clang when selected and keep `-fno-rtti` as the default. Reject the
option in freestanding C, reject duplicates and continue to reject raw
Clang overrides. Hosted compilation retains the host toolchain's options.

Keep exception handling and unwind tables disabled. Select runtime type
information independently of [static lifetimes](NIL-0285-static-lifetimes.md)
and [floating-point registers](NIL-0286-x87-sse2.md).

## Tradeoffs

The caller must supply a target-compatible `<typeinfo>` and link the ABI
support required by the chosen operations. Depending on the source,
Clang can reference type descriptors, class type information vtables,
`__dynamic_cast`, `__cxa_bad_cast` or `__cxa_bad_typeid`. A target without
exceptions must define how it handles a failed reference cast or a
null polymorphic operand of `typeid`. Compile every translation unit
defining or using a participating polymorphic hierarchy with the same
RTTI setting, including static library members. This option makes no
change to the target's headers, linker or runtime.

## Verification

Build `nilcc` and run `ctest --test-dir build -R '^nilcc.contract$'
--output-on-failure`. Exercise the packaged driver with
`python3 tests/tools/nilcc_contract.py --driver "$NIL_SDK/nilcc"`.
The contract checks feature macros, type descriptors and ABI references
in LLVM IR and ELF objects. It checks the default, both register profiles,
static initialization, rejected options and continued exception exclusion.
The target SDK is responsible for linking and running the application.

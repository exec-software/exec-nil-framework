# NIL-0212: Emit independently linkable freestanding functions

**Status** Implemented for the x86-64 ELF profile in the development SDK.

## Problem

Linking one function from a large C or C++ translation unit can pull every
other function into a fixed-size image. Anomalous has two pages for code
and read-only data. Also, Clang 18 emits an empty LLVM autolink section in
C++ assembly. GNU binutils 2.42 treats its section type as a warning, which
breaks builds that assemble with fatal warnings.

## Decision

Allow `-ffunction-sections` in the [freestanding driver](NIL-0211-clang-companion-driver.md).
Disable implicit C++ autolinking for that profile. Library selection belongs
to the consumer's explicit static link. Hosted invocations keep Clang's defaults.

## Tradeoffs

Function sections increase relocatable object size and require a linker
script that accepts named text sections. The option is explicit. Consumers
can discard unused library sections during a partial link while keeping
their application objects intact for validation.

## Verification

Run `ctest --test-dir build -R '^nilcc.contract$' --output-on-failure` with
Clang 18 or later. The contract checks the named section in both assembly
and ELF for C and C++. On x86-64 Linux with GNU binutils it also reassembles
both files with `as --64 --fatal-warnings`.

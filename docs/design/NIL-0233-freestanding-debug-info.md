# NIL-0233: Emit freestanding C and C++ debug information

**Status** Implemented in the development SDK for x86-64 ELF.

## Problem

CMake passes `-g` in Debug and RelWithDebInfo builds. The freestanding
[Clang driver](NIL-0230-clang-companion-driver.md) refused this option,
so developers could not resolve native addresses to lines in their
ported applications. Absolute checkout paths can reveal local directory
names and cause two builds of the same program to differ.

## Decision

Accept Clang's `-g`, levels zero through three, `-gline-tables-only`,
`-gdwarf-4` and `-gdwarf-5`. Accept `-ffile-prefix-map=OLD=NEW` so the
caller can give source files stable names in both DWARF and macros.
Allow `-fdata-sections` alongside the existing function section switch
for builds that separate both kinds of symbols. Keep selection of
loaded sections and the final debug file with the target linker.

## Tradeoffs

Debug information increases object sizes and can include source paths.
A prefix map changes the value of `__FILE__` too. These options leave
the register and exception rules unchanged. Do not enable split DWARF
or arbitrary `-g*` switches. A compiler-generated companion file would
bypass the driver's output checks and staged publication.

## Verification

Run `ctest --test-dir build -R '^nilcc.contract$' --output-on-failure`.
Inspect C and C++ objects for debug sections, path remapping, named data
sections and `-g0` cancellation. The contract also checks that unsupported
debug options leave an existing object intact. Repeat it with
`python3 tests/tools/nilcc_contract.py --driver "$NIL_SDK/nilcc"`.

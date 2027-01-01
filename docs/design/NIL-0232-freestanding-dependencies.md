# NIL-0232: Emit Make dependencies for freestanding objects

**Status** Implemented in the development SDK for the x86-64 ELF profile.
Extends the [Clang driver](NIL-0230-clang-companion-driver.md)
and its [section options](NIL-0231-freestanding-function-sections.md).

## Problem

Build systems need a list of included headers for each translation unit.
The freestanding driver rejected the dependency options used by CMake and
Ninja. Simply passing them through would name a temporary object in the
generated rule. Clang could also replace an existing dependency file during
a failed compile.

## Decision

Allow `-MD` or `-MMD` with an explicit `-MF FILE` for `-c` or `-S` when
the primary output has a filename. Accept one `-MT` or `-MQ` override
and optional `-MP`. Keep flag validation in Ny. Let Clang track includes
and escape Make syntax. If no target was requested, pass the original
output spelling to Clang with `-MQ` before invoking it on staged paths.

Stage the two outputs in private sibling directories. Reject source and
output aliases, nonregular destinations, and coincident paths even when
neither file exists yet. Require a successful compiler exit and both
regular output files before publishing either. Publish the dependency
file first so the final object is the completion signal.

## Tradeoffs

Each rename is atomic. Two independent filesystem operations cannot
guarantee a joint transaction across directories. An interruption or
filesystem error during final publication can leave a new rule with the
old object. A failed command must be retried. The driver never infers a
dependency filename from its staging path. Standalone dependency scans
and multiple targets remain outside this profile.

## Verification

Run `ctest --test-dir build -R '^nilcc.contract$' --output-on-failure`.
The contract checks C and C++ includes, explicit and quoted targets, path
aliases, missing headers, and preservation of both previous outputs.
Run the same test with `python3 tests/tools/nilcc_contract.py --driver
"$NIL_SDK/nilcc"` after packaging. In Dimension use `make cc-cmake`
to check actual incremental rebuilds after a header edit.

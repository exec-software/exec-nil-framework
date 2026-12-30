# NIL-0285: Opt into freestanding C++ static lifetimes

**Status** Implemented for the development SDK. Extends
[NIL-0230](NIL-0230-clang-companion-driver.md).

## Problem

A freestanding host might have no startup code for dynamic initialization,
no guard runtime and no exit handler registry. Rejecting global constructors
and exit-time destructors protects those consumers. It also prevents hosts
with these services, including the Anomalous C++ entry adapter, from
compiling programs that use them.

## Decision

Accept `--static-lifetimes` once in `nilcc c++ --freestanding`. Consume the
option in the Ny driver. In this mode leave Clang's local static guards
enabled and permit its normal initializer and destructor generation.
Keep the diagnostic defaults for other freestanding builds. Reject this
switch in freestanding C. Hosted commands keep their own Clang arguments.

The target owns the initializer array, guard acquisition and release,
the DSO token, destructor registration and the ordering of exit handlers.
The option grants no other runtime facilities. The object format, register
restrictions, disabled exceptions and disabled RTTI stay unchanged.

## Tradeoffs

The new mode allows objects that require additional startup and teardown.
Linkers must validate initializer sections, and the runtime must implement
the guard semantics appropriate to its execution model. Generating guard
calls alone provides no concurrency guarantee. An unprepared target
should keep the default.

## Verification

Build the `nilcc` target and run `ctest --test-dir build -R '^nilcc.contract$'
--output-on-failure`. For the packaged driver run
`python3 tests/tools/nilcc_contract.py --driver "$NIL_SDK/nilcc"`.
Check constructor and guard emission, destructor registration, rejection
without the option, duplicate and C-mode errors, and continued exception
and RTTI restrictions. Run the target's lifetime tests to check execution.

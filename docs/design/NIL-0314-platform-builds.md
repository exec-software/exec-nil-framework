# NIL-0314: Test target selection through the shipped SDK

**Status** Implemented in the development SDK.

## Problem

A project can type-check a host branch, cache the result and then package
code for the wrong runtime. A CPU check alone misses iOS device versus
simulator selection and Windows toolchain differences. A valid object
alone cannot demonstrate application or device compatibility.

## Decision

Pair the [compiler, project builder and assembler decisions](README.md)
NIL-0312, NIL-0313 and NIL-0315. Publish the
[profile and linking guide](../tools/platform-builds.md) with the SDK.
Keep host bundles as the default. Give explicit target objects and loose
NIL separate output identities. Never run a foreign object implicitly.

Exercise all profiles using Ny, Matrix and Hivemind. Run the selected NIL
through a strict interpreter. For available backends inspect object format,
architecture, selected literals and Apple's platform load command. Link
and run the matching desktop slice using the SDK's own linker. Check
references, cache reuse and preservation of previous outputs. Independently
inspect generated IR and disassemble x86-64 freestanding objects.

## Tradeoffs

Cross-object tests run without foreign platform SDKs. The tests cannot
prove that a third-party runtime, launcher, system service or device will
accept a given application. Record those results separately. Limit repeated
project fingerprints on Darwin while retaining the complete compiler matrix.

## Verification

Use a recursive checkout and the [Djinn build](../../readme.md#build-the-toolchain).
In a testing-enabled build, run the targeted gates with

```sh
ctest --test-dir .execute/djinn-void/cmake --no-tests=error --output-on-failure \
  -R '^(nil[.](source-target|platform-builds|general-registers|cross-target-objects|freestanding-export)|nilbuild[.]project-contract)$'
```

The disassembly gate requires LLVM code generation and an ELF-capable
disassembler. With LLVM disabled, the platform test exercises every
portable selection and checks that each object request fails cleanly.
Repeat against a relocated SDK using the [notebook](../../notebook/2027-01-01-platform-builds.md).

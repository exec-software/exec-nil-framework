# NIL-0048: Source selection follows the running compiler

**Status** Implemented for Ny and Matrix.

## Problem

A platform guard could silently select a Linux or x86-64 branch while building
for another system. An editor, a project build and a direct invocation could
also disagree about which features were present. On Windows, looking up x64
tools and libraries unconditionally could then give a native build inputs for
the wrong machine.

## Decision

Report the running compiler's platform and CPU with `nilcompiler --print-target`.
Use the executable's architecture even under translation. Both parsers and
analysis receive the same target, named features and preprocessor builtins.
Reset restores the caller's builtins and drops source definitions. Invalid
active conditions produce diagnostics. Nested conditions under a disabled
parent do not require the inactive platform's definitions.

Allow `--cfg-target=OS/ARCH` for analysis and executable loose NIL. Choose
branches before imports and declaration checking. Keep the override out of
bundles, native and JIT runs, test discovery and source-bearing library
capsules. A capsule can be parsed again on a different host. A later
`nilassembler --target` chooses an object format and cannot redo preprocessing.

Accept repeatable `--cfg-feature=NAME` in the compiler, project driver and
test runner. A named flag affects presence queries without replacing tokens.
Include the sorted feature set and build host in project reuse decisions.
See [conditional source selection](../language-reference/annotations.md#conditional-source-selection)
for the spelling and aliases.

Use LLVM's process triple for native host output. Pair the Windows linker
with MSVC libraries for its output architecture and a matching pair of
Windows SDK libraries. Check ordinary COFF and bigobj machine fields before
linking. Package the architecture reported by the staged compiler so running
Python under translation cannot relabel an SDK.

## Tradeoffs

Checking a foreign branch is useful without a device. It cannot establish
native ABI support, dependencies, instruction availability or a working
linker. A caller producing a foreign object must keep its assembler target
consistent with its source selection. Unknown platform or CPU names are
errors, so a new spelling requires a table update. A missing feature is a
valid false condition. The project can use the same source with that
feature switched off.

## Verification

Build with tests enabled, including the linker fixtures and the Windows
target test. Run these suites from the build directory.

```sh
ctest --output-on-failure -R '^(nil[.]source-target|ny[.](preprocessor-identity|preprocessor-conditionals|windows-target|sdk-matrix-sources|inline-assembly)|matrix[.]routes[.]inline-assembly-.*|nillinker[.]host-object)$'
```

The source tests exercise both languages, included fragments, feature changes
and cache reuse, analysis, strict textual and binary NIL, host bundles and
LLVM native execution when enabled. The Windows mapping and object header
tests run on any host. Run the Windows linker suite on Windows for actual
driver and SDK integration.

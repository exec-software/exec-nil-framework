# NIL-0230: Compile C and C++ companions with Clang

**Status** Implemented for development SDKs. The execution tests cover x86-64 Linux.

## Problem

A native NIL program can call a C ABI symbol, but SDK users have had to
reconstruct the compatible compiler flags for each C or C++ object. An
ordinary hosted object can introduce a red zone, an address truncated to
32 bits, or imports that a freestanding host cannot resolve. The native
assembler reads serialized NIL. It has no C or C++ parser.

## Decision

Ship `nilcc` in the SDK. Its Ny driver passes an argument vector to Clang
through `nil.std.system.process`. Clang owns preprocessing, language rules,
diagnostics, LLVM generation and hosted linking. Native objects are the
shared boundary with `nilassembler`. This leaves the NIL file format,
interpreter language semantics and existing linker unchanged.

The SDK embeds the compiled Ny program in a small VM host so compiler
switches reach the driver verbatim. The default interpreter bundle handles
its own leading options first. Use the normal SDK tool hash, version and
smoke checks and continue accepting sealed older inventories.

Generate the embedded program in a separate directory for each build
configuration. A dedicated target orders the generated include before
host compilation. Listing the include as an executable source caused
macOS configuration to look for it before the first build. The host
waits for the bytecode target, but the file rule only reruns when the
output is missing or an input changes.

Require an explicit output for freestanding object and assembly generation.
The host checks file identity before replacing the output argument with
a path in a private sibling directory. Publish with NIL's atomic file
replacement helper only after a successful compile. This avoids truncating
the source through a path alias or losing a previous object on failure.
Hosted builds retain Clang's own output handling.

Hosted mode selects C23 or C++23 and the host's library search. The
explicit freestanding profile accepts one translation unit and a limited
set of compile options. It uses the x86-64 ELF large code model, general
registers and no red zone, hosted includes, unwind tables or default
Clang configurations. The consumer supplies the entry, link policy and
any additional headers or libraries. See the [command reference](../tools/index.md#nilcc).

## Tradeoffs

The SDK can be built and inspected without Clang. Compiling C or C++ needs
a compatible external Clang installation. Language modes do not ensure a
complete standard library. A trusted compiler, source and explicit include
directories can still introduce target-specific code. A freestanding build
needs a final link and a separate runtime test. There is no C-to-NIL
translation or implicit C++ ABI bridge.

## Verification

Build with Clang 18 or later on PATH for the integration contract. From a
populated checkout run these commands.

```sh
cmake -S . -B build -DBUILD_TESTING=ON
cmake --build build --parallel 4
ctest --test-dir build -R '^(nilcc.contract|ny.release-identity|ny.sdk-qualification|ny.sdk-native-archive-validation)$' --output-on-failure
```

Configure fresh Unix Makefiles and Ninja Multi-Config build trees.
In each, run `cmake --build build --config Release --target nilcc` twice.
The first build must generate the include before compiling the host.
The second must reuse it. Remove the generated include, rebuild and
verify that the same command restores it.

The contract runs a hosted mixed-language program, checks x86-64 ELF,
bitcode, LLVM attributes and preprocessor macros, and tests diagnostics,
paths with spaces, output preservation, missing Clang and rejected ABI overrides. Run the same
test against the staged executable with
`python3 tests/tools/nilcc_contract.py --driver "$NIL_SDK/nilcc"`.

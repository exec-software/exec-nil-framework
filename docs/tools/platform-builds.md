# Build for another platform

Start with `nilcompiler --list-targets`. In the `nil.targets.v1` JSON,
`host` names the compiler's platform and CPU. Each entry in `targets`
specifies a source selection, LLVM triple, object format, entry symbol
and `object` boolean. A true value means this compiler has the code
generator for that profile. Check the destination runtime, linker and
packaging tools separately.

## Choose a profile

| Platform | `--cfg-target` | Object and ABI |
| --- | --- | --- |
| Android | `android/arm64`, `android/x86_64` | ELF, API 29. Link with the matching NDK runtime and application launcher. |
| iOS device | `ios/arm64` | Mach-O, iOS 15. Use the device SDK. |
| iOS simulator | `ios-simulator/arm64`, `ios-simulator/x86_64`, `ios/x86_64` | Mach-O, iOS 15 simulator. The Intel shorthand also selects simulator source. |
| Windows | `windows/x86_64`, `windows/arm64` | COFF, MSVC. |
| Windows with MinGW | `windows-gnu/x86_64` | COFF, GNU ABI. Select this for the NIL Mobile MinGW launcher. |
| Linux | `linux/x86_64`, `linux/arm64` | ELF, GNU userspace. |
| macOS | `macos/arm64`, `macos/x86_64` | Mach-O, macOS 11. `osx` and `darwin` select `macos`. |
| Anomalous | `anomalous/x86_64` | Freestanding static ELF with `__ny_entry`, large code model, manual memory and no red zone. |

Select the most specific [conditional source](../language-reference/annotations.md#conditional-source-selection)
first. For example, `cfg(platform = "ios-simulator")` and
`cfg(platform = "ios")` are both true in a simulator build. Both Windows
ABIs match `cfg(platform = "windows")`. Use `windows-gnu` to select MinGW.

## Build a project

With the SDK on `PATH`, run these commands in the project directory.

```sh
nilcompiler --print-target
nilcompiler --list-targets
nilbuild check --cfg-target=android/arm64 --format json
nilbuild build --no-bundle --cfg-target=android/arm64
nilbuild build --target object --cfg-target=android/arm64
```

The [project builder](projects.md#check-and-build-for-another-target)
selects the same branches for project references, checks and compilation.
It prints the artifact path under `<outputDirectory>/android-arm64/`.
Use loose NIL for a compatible interpreter. A portable program can be
tested this way on the host. Target-specific services still require their
own runtime. For device tests use the same selector for
[test discovery and loose harness output](testing.md#discover-tests-for-a-different-destination).
Compile each ABI separately when conditional source depends on the CPU.

The [iOS application example](../../examples/ios/README.md) links a mixed
Matrix and Ny calculation into a UIKit app and checks its displayed result
on an Apple simulator. The Windows target workflow runs a native x64
program under MSVC and inspects the other object profiles.

An LLVM-enabled compiler also accepts Ny, Matrix and Hivemind inputs
directly. It lowers checked code through NIL in memory and writes one
relocatable file. No intermediate NIL file is needed.

```sh
nilcompiler --emit-object --cfg-target=ios/arm64 -o device.o main.ny
nilcompiler --emit-object --cfg-target=ios-simulator/arm64 -o simulator.o main.ny
nilcompiler --emit-object --cfg-target=windows-gnu/x86_64 -o app.obj main.matrix
nilcompiler --emit-object --cfg-target=macos/arm64 -o graph.o main.hvb
```

Hosted objects define `main` with the platform's symbol conventions.
For a matching Linux x86-64 host, link against the installed runtime.

```sh
nilcompiler --emit-object --cfg-target=linux/x86_64 -o app.o main.ny
nillinker --runtime "$NIL_SDK" -o app app.o
./app
```

For foreign objects, supply a matching native runtime and destination
toolchain. Android's Mobile launcher also renames `main` to
`nil_mobile_main` before linking the JNI library. An object by itself
cannot be installed on a phone. Apple device and simulator builds require
their respective SDKs and platform packaging steps. For a normal desktop
application, `nilbuild build` still creates a host executable containing
the interpreter. `nilbuild build --target native` links a native host
executable.

## Freestanding integration

For an Anomalous vessel, use the matching OS entry, runtime archive and
linker script. Only request the optional register restriction for code
that can meet it.

```sh
nilbuild build --target object --cfg-target=anomalous/x86_64 --general-regs-only
nilcompiler --no-stdlib --emit-object --cfg-target=anomalous/x86_64 \
  --general-regs-only -o vessel.o leaf.ny
```

For existing loose NIL, the equivalent explicit assembler route is

```sh
nilassembler --target x86_64-unknown-none-elf --unmanaged --freestanding \
  --no-red-zone --code-model large --general-regs-only -o vessel.o leaf.nil
llvm-objdump -d vessel.o
```

The restriction excludes floating-point, vector and inline-assembly
operations. Inspect the final linked image as well. Startup code, libraries
and other inputs retain their own register policies. See the
[validation matrix](../platform-support.md) for evidence and remaining work.

# Building and verifying target objects

The [target guide](../docs/tools/platform-builds.md) gives the commands and
the [ADR](../docs/design/NIL-0314-platform-builds.md) explains the test
boundary. The first checks ran on a Linux x86-64 development host. The application
runs below identify their target environments. Consumer pins are unchanged.

## Repeating the SDK checks

In a recursive framework checkout, point `NIL_SDK` at a flat LLVM-enabled
SDK. Supply an ELF-capable LLVM or GNU disassembler.

```sh
python3 -B tests/tools/platform_builds.py --sdk "$NIL_SDK" --llvm ON \
  --compiler "$NIL_SDK/nilcompiler" --builder "$NIL_SDK/nilbuild" \
  --interpreter "$NIL_SDK/nilinterpreter" --linker "$NIL_SDK/nillinker" \
  --runtime "$NIL_SDK"
python3 -B tests/tools/general_registers.py \
  --compiler "$NIL_SDK/nilcompiler" --assembler "$NIL_SDK/nilassembler" \
  --objdump "$(command -v llvm-objdump || command -v objdump)"
```

Compare the actual emitted object and the selected program. On Apple
targets check `LC_BUILD_VERSION` as well as the CPU. ARM64 alone cannot
tell a device build from either kind of Apple desktop-hosted build.

## Results with application toolchains

- NIL Mobile `e89ac07` supplied the Android launcher and runtime archives.
  After renaming `main` to `nil_mobile_main`, NDK 30 linked both API 29
  libraries with undefined symbols forbidden. Both expose JNI symbols
  and use 16 KiB load alignment. See the later emulator run below.
- The same project's MinGW linker needed the GNU stack probe ABI. An MSVC
  x64 object had the right COFF header but failed to link. With
  `windows-gnu/x86_64` the desktop launcher and runtime linked a PE32+
  application. The native Windows runner below covers the MSVC host.
- The Anomalous `ae0459d9` vessel entry and linker script accepted a minimal
  program returning 17. A generic position-independent object required
  relocations outside the vessel contract. Static large-model code linked
  at `0x600000001000` using each of the SDK and Dimension runtime archives
  with no unresolved symbols. This check stops before boot.
- The Radeon `d133317b` ReBAR and resize policies contained 4 and 28
  non-scalar instructions with the baseline assembler. The consumer's own
  scalar disassembly check found zero in both with `--general-regs-only`
  through the assembler and direct compiler routes. The global symbol
  lists were unchanged. The high-argument-count framework fixture checks
  the same behavior without requiring the consumer repository. Repeat
  disassembly after final linking because each input controls its own ABI.

## The mixed-language example

The shipped `hello-mixed` example found a gap in the generated profile
tests. Its Ny module and function share the name `greeting`. The module
entry hid the function's parameter labels, including on the previous
SDK. The compiler now resolves bare references and calls to that function
using the ordinary import rules. No change to the example was needed.
The bundle, strict VM, native executable and explicitly linked Linux object
all printed `Hello from Ny and Matrix`. The callback variant runs on the
VM. General native function values still need a calling convention and
lifetime rules. See [NIL-0320](../docs/design/NIL-0320-mixed-project-regression.md).

## Application and runner checks

Use the [platform SDK source](https://github.com/exec-software/exec-nilf/commit/49ee95ae68fd5e7e479a6d8ea8c45f6b24185c2e)
with the [Mobile target builds](https://github.com/exec-software/exec-nilf-mobile/commit/5edf46614438e7a2e4187a709e75ae93e2151dd3)
and matching destination runtimes. The flat Linux SDK supplies the host
tools. Android needs the NDK, the launcher and runtime archives for both
ABIs. The separate Mobile project documents its build steps in
[Mobile’s destination build decision](https://github.com/exec-software/exec-nilf-mobile/blob/5edf46614438e7a2e4187a709e75ae93e2151dd3/docs/adr/0003-destination-builds.md).

- The signed APK passed alignment and signature checks. An isolated
  Android 16 x86-64 emulator printed `NIL Android x86_64` from Ny. Six
  window cases and all nine interactive Counter checks passed in a single
  run, including text input, Back, restart and Close. ARM64 has link and
  packaging evidence only. The emulator used software rendering.
- The [Windows x64 run](https://github.com/exec-software/exec-nilf/actions/runs/53103604399)
  passed `nil.platform-builds`, `nil.source-target` and
  `nil.general-registers`. It produced all fourteen object profiles and
  linked and ran the host cases. The six Windows Mobile window cases
  ran separately under Wine. They still need a Windows desktop run.
- The Anomalous team independently tested the
  [Radeon integration](https://github.com/exec-software/exec-anomalous-vesper-radeon/commit/845dc8af2c76a5474f61cbb229ae88bd775138e0)
  with framework `b2df91e`. The final kernel disassembly check and
  ten owner scenarios passed on QEMU q35 with simulated PCI. These
  checks cover the scalar kernel path separately from the vessel link.
- The first Apple Silicon run on `efca949` recorded thirteen failures
  among 807 registered tests. Track journal locks, physical workspaces,
  AppKit diagnostics and the read-only provider separately. Emitting
  Mach-O and running portable NIL leave the Apple SDK link, simulator
  and device execution checks outstanding.

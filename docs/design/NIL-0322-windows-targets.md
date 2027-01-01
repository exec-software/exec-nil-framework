# NIL-0322: Verify target objects and native execution on Windows x64

**Status** Implemented as a development check.

## Problem

The Windows web-runtime job builds the interpreter without LLVM. A Linux
compiler can inspect COFF headers, but that leaves the actual MSVC link
and Windows process untested. Even a successful MinGW run uses a different
ABI from the Windows SDK's default native route.

## Decision

Run [Windows target builds](../../.github/workflows/windows-targets.yml)
on a Windows 2022 x64 runner. Check the recursive source pins. Fetch
LLVM 18.1.8 into fresh runner storage using the size, digest and archive
inventory pinned by NIL WebView. Require both X86 and AArch64 codegen
libraries and the matching disassembler. Use the selected Visual Studio
x64 developer environment and its DIA library for a single-config Ninja
Release build. Keep the same MSVC environment during native linking.

Require the compiler to identify its host as `windows/x86_64` and enable
every advertised object profile. The existing platform test requires
all fourteen profiles by name. It checks the selected portable code in
the interpreter and inspects foreign objects. It links the matching Ny,
Matrix and Hivemind objects with `nillinker` and the built Windows runtime,
runs each executable and compares its output. The source-target test adds
host bundles and compiler-driven native execution. The register test
independently disassembles the freestanding x86-64 ELF slice.

## Tradeoffs

The complete LLVM archive adds download time and several gigabytes of
temporary storage. This focused source job can run without a desktop,
database services or an active SDK installation. It leaves installed
SDK qualification, foreign platform execution and release approval to
their own workflows. It makes no machine-wide telemetry changes.

## Verification

Run the workflow on the platform acceptance branch or select the workflow
manually. Check the uploaded `targets.json`, `windows-targets.xml` and
CTest log. A missing backend, omitted test, skip, failed link or incorrect
program output must fail the job. For an existing testing-enabled MSVC
build, repeat the focused checks from the same developer shell.

```powershell
build/windows-targets/bin/nilcompiler.exe --list-targets
ctest --test-dir build/windows-targets --no-tests=error --output-on-failure `
  -R '^nil[.](platform-builds|source-target|general-registers)$'
```

Verify that all three test names appear and pass. The workflow also checks
the compiler image's stack reserve before compiling the programs.

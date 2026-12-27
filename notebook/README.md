# NIL Framework engineering notebook

This notebook records decisions shared by Ny, Matrix and the NIL toolchain.
Use the [language notes](../NOTES.md) for a quick introduction and the
[design index](../docs/design/README.md) for current decision status.
A dated result describes the named revision and execution routes. Check
the current release documentation before choosing a deployment target.

## Component notebooks

The links below open the initial component notebooks at their source tags.
In a verified framework checkout, open the notebook under each component
path to see the history for the currently selected revision.

- [NIL Compiler](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/README.md)
- [NIL Assembler](https://github.com/exec-software/exec-nilf-assembler/blob/v1-rc.1/notebook/README.md)
- [NIL Interpreter](https://github.com/exec-software/exec-nilf-interpreter/blob/v1-rc.1/notebook/README.md)
- [NIL Linker](https://github.com/exec-software/exec-nilf-linker/blob/v1-rc.1/notebook/README.md)
- [NIL Debugger](https://github.com/exec-software/exec-nilf-debugger/blob/v1-rc.1/notebook/README.md)
- [NIL Build](https://github.com/exec-software/exec-nilf-build/blob/v1-rc.1/notebook/README.md)
- [NIL Test](https://github.com/exec-software/exec-nilf-test/blob/v1-rc.1/notebook/README.md)
- [NIL Agent](https://github.com/exec-software/exec-nilf-agent/blob/v1-rc.1/notebook/README.md)
- [NIL Standard Library](https://github.com/exec-software/exec-nilf-std/blob/v1-rc.1/notebook/README.md)
- [NIL Freestanding Runtime](https://github.com/exec-software/exec-nilf-runtime-freestanding/blob/v1-rc.1/notebook/README.md)
- [Aperture](https://github.com/exec-software/exec-nilf-aperture/blob/v1-rc.1/notebook/README.md)
- [NIL for Visual Studio Code](https://github.com/exec-software/exec-nilf-vscode/blob/v1-rc.1/notebook/README.md)

## Integration and platform history

- 2026-12-21 · [Checked contracts in Ny and Matrix](2026-12-21-rattle-and-nil.md)
- 2026-12-03 · [Bundled project defaults](2026-12-03-bundled-project-defaults.md)
- 2026-11-26 · [Language and standard library qualification](2026-11-26-language-library-hardening.md)
- 2026-11-21 · [Windows durable I/O qualification](2026-11-21-windows-durable-parity.md)
- 2026-11-21 · [Combining compiler fixes and durable I/O](2026-11-21-goetic-enigma-sdk.md)
- 2026-11-20 · [Compiler and SDK qualification](2026-11-20-compiler-correctness.md)
- 2026-11-13 · [Formatted text and structured markup](2026-11-13-formatted-markup-handoff.md)
- 2026-11-12 · [Web server boundary tests](2026-11-12-web-server-boundaries.md)
- 2026-11-12 · [Matrix WebView qualification](2026-11-12-matrix-webview.md)
- 2026-11-11 · [Web runtime and installed SDK validation](2026-11-11-web-runtime-parity.md)
- 2026-11-09 · [A freestanding target for Anomalous](2026-11-09-anomalous-abi.md)
- 2026-11-04 · [macOS platform validation](2026-11-04-macos-parity-plan.md)
- 2026-11-02 · [Windows platform validation](2026-11-02-windows-port.md)
- 2026-09-13 · [Executable toolchain checkpoint](2026-09-13-toolchain-debugger-milestone.md)
- 2026-09-09 · [Recovery baseline](2026-09-09-recovery-baseline.md)

## Architecture decisions and shared designs

- [NIL-0001: Production applications are executable conformance specifications](decisions/NIL-0001-production-apps-are-conformance.md)
- [NIL-0002: `nilinterpreter` is the runtime command](decisions/NIL-0002-nilinterpreter-is-the-runtime-command.md)
- [NIL-0003: serialized NIL is a toolchain boundary](decisions/NIL-0003-serialized-nil-is-a-toolchain-boundary.md)
- [NIL-0004: debugger state belongs to the VM](decisions/NIL-0004-debugger-state-belongs-to-the-vm.md)
- [NIL-0005: generated non-void fallthrough is explicit](decisions/NIL-0005-generated-nonvoid-fallthrough-is-explicit.md)
- [AI-native runtime and executable context](design/ai-native-runtime.md)
- [Opt-in executable context manifest](design/executable-context-manifest.md)
- [Fault execution and recovery contract](design/fault-execution-contract.md)
- [Polymorphic class execution contract](design/polymorphic-class-execution.md)

## Focused records

- [Standard-library capability ledger](https://github.com/exec-software/exec-nilf-std/blob/v1-rc.1/notebook/design/standard-library-capability-ledger.md)
- [Reflection for a single source unit](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-12-26-primary-reflection.md)
- [Byte conversions after restoring class payloads](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-12-26-native-byte-conversions.md)
- [Class handles in Result and Option](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-12-26-class-payloads.md)
- [Editor glob compatibility · 21 November 2026](https://github.com/exec-software/exec-nilf-vscode/blob/v1-rc.1/notebook/2026-11-21-editor-minimatch.md)

## Recording a result

Use an ISO date for a work log. State the question, status, source revision,
evidence, decision and next measurable check. Keep shared decisions in the
[scoped design index](../docs/design/README.md). File implementation notes
with the component that owns the behavior.

Distinguish source checking, textual and binary NIL, bundled programs, LLVM
JIT and linked native execution. Record expected output, diagnostics, exit
status and side effects. An ignored instruction fails the route. Treat a
skipped test, an interrupted run and a missing artifact separately from a
pass. Keep machine-specific setup details and raw logs outside public notes.

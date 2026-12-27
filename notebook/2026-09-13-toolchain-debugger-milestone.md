# Executable toolchain checkpoint · 13 September 2026

The Linux LLVM-enabled pipeline passed the complete registered CTest suite.
The installed SDK also had to reproduce source → executable NIL → host
object → linked program and verify program output, diagnostics and exit
status. Validation checked the library structure and runtime archive index
before exercising each installed tool. Use the SDK manifest for exact build
identity and capabilities.

Two independent decisions governed the result.
[NIL-0003](decisions/NIL-0003-serialized-nil-is-a-toolchain-boundary.md)
requires executable metadata to survive serialization.
[NIL-0004](decisions/NIL-0004-debugger-state-belongs-to-the-vm.md)
makes the running VM the sole owner of execution state.

The Windows evidence at this milestone was a cross-build. Native execution
was established in [later campaigns](2026-11-02-windows-port.md).
Separate-module native linking, richer source maps and a toolchain descriptor
were follow-up work at the checkpoint.

## Component notes

- [NIL Assembler](https://github.com/exec-software/exec-nilf-assembler/blob/v1-rc.1/notebook/2026-09-13-toolchain-debugger-milestone.md) — From executable NIL to a host object
- [NIL Debugger](https://github.com/exec-software/exec-nilf-debugger/blob/v1-rc.1/notebook/2026-09-13-toolchain-debugger-milestone.md) — Debugger state and program admission
- [NIL Linker](https://github.com/exec-software/exec-nilf-linker/blob/v1-rc.1/notebook/2026-09-13-toolchain-debugger-milestone.md) — Linking captured host objects

---

Source record · NIL Framework `22516aa` · `notebook/2026-09-13-toolchain-debugger-milestone.md`

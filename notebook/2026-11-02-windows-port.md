# Windows platform validation · 2–9 November 2026

The campaign moved from cross-compilation to native builds, installed
applications and interactive desktop tests. Compare identical source revisions,
build options and registered test names before comparing pass counts.

## Matched SDK checkpoint

At `5630388`, Windows passed 570 of 571 source registrations with one
noninteractive skip. Linux passed all 568. The two inventories shared 566
names. Each installed SDK exercised 74 consumer fixtures across 1,184
executions. The Windows seal covered 259 files, including 11 tools, 18
libraries and 66 documentation pages. These were development SDKs.

The editor campaign covered 88 groups, 31 tasks, two debugger sessions and
four paths longer than 260 UTF-16 code units. Earlier GTK coverage included
ten VM/native runs and 235 lifecycle checks. The 9 November Win32 provider
superseded that GTK path. Its interactive run must be distinguished from
headless results that exclude window discovery or UI tests.

## Interpreting the evidence

- A JIT run at `af38ebd` timed out after 1,461 seconds across a suspend
  interval. Six repeats passed with the original deadlines. Treat the
  interrupted result separately from the successful repeats.
- An earlier lifecycle process exited successfully with no expected evidence.
  Exit status alone could not qualify that run.
- A separate transport codec demonstrated framing and validation. The VM
  control interface still used JSON v1. Codec tests could not establish a
  protocol migration.

## Component notes

- [Aperture](https://github.com/exec-software/exec-nilf-aperture/blob/v1-rc.1/notebook/2026-11-02-windows-port.md) — Windows launch and long paths
- [NIL Agent](https://github.com/exec-software/exec-nilf-agent/blob/v1-rc.1/notebook/2026-11-02-windows-port.md) — Window discovery on Windows
- [NIL Build](https://github.com/exec-software/exec-nilf-build/blob/v1-rc.1/notebook/2026-11-02-windows-port.md) — Establishing Windows cache identity
- [NIL Compiler](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-11-02-windows-port.md) — Windows code generation and source resolution
- [NIL Debugger](https://github.com/exec-software/exec-nilf-debugger/blob/v1-rc.1/notebook/2026-11-02-windows-port.md) — Installed debugger validation on Windows
- [NIL Interpreter](https://github.com/exec-software/exec-nilf-interpreter/blob/v1-rc.1/notebook/2026-11-02-windows-port.md) — VM checkpoints and control
- [NIL Linker](https://github.com/exec-software/exec-nilf-linker/blob/v1-rc.1/notebook/2026-11-02-windows-port.md) — Windows link completion
- [NIL Standard Library](https://github.com/exec-software/exec-nilf-std/blob/v1-rc.1/notebook/2026-11-02-windows-port.md) — Windows paths, byte I/O and database coverage
- [NIL Test](https://github.com/exec-software/exec-nilf-test/blob/v1-rc.1/notebook/2026-11-02-windows-port.md) — Reading process identities during replacement
- [NIL for Visual Studio Code](https://github.com/exec-software/exec-nilf-vscode/blob/v1-rc.1/notebook/2026-11-02-windows-port.md) — Editor paths and document identity

---

Source record · NIL Framework `22516aa` · `notebook/2026-11-02-windows-port.md`

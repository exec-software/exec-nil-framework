# Web runtime and installed SDK validation · 11 November 2026

The final comparison used source `59ffa97` and tested merge `7c552dd`.
Linux passed all 590 LLVM-enabled registrations. The LLVM-disabled run
passed 441 with 143 skips. The editor suite recorded 162 checks. Both
macOS architectures passed 22 selected checks each, split into six
packaging, six debugger, eight native and two incremental cases. Each Mac
also exercised four DAP sessions and 88 editor groups.

## What the campaign established

The 653 web checks exercised the local runtime and consumer contracts,
including framing, ranges and containment. The fixtures do not establish
availability of a deployed service. Compare the later
[web server boundary tests](2026-11-12-web-server-boundaries.md) separately.

Staging at `3cc2515` creates fresh sealed `nillib` entries that inherit the
destination ACL. Copying private staging permissions would leave an
otherwise valid installation unreadable. A truncated historical packaging
log retained only eight of 13 result lines. Later capture at `b6ad3a5`
increased its limit to 64 KiB. Preserve the distinction between the suite
result and the details available for replay. The candidate remained a
development installation.

## Component notes

- [NIL Build](https://github.com/exec-software/exec-nilf-build/blob/v1-rc.1/notebook/2026-11-11-web-runtime-parity.md) — Darwin tool identity and cache reuse
- [NIL Compiler](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-11-11-web-runtime-parity.md) — Native web, time and desktop contracts
- [NIL Debugger](https://github.com/exec-software/exec-nilf-debugger/blob/v1-rc.1/notebook/2026-11-11-web-runtime-parity.md) — DAP execution stays on the process main thread
- [NIL Linker](https://github.com/exec-software/exec-nilf-linker/blob/v1-rc.1/notebook/2026-11-11-web-runtime-parity.md) — Replacing an executable on Windows
- [NIL for Visual Studio Code](https://github.com/exec-software/exec-nilf-vscode/blob/v1-rc.1/notebook/2026-11-11-web-runtime-parity.md) — Extension-host evidence on Darwin

---

Source record · NIL Framework `22516aa` · `notebook/2026-11-11-web-runtime-parity.md`

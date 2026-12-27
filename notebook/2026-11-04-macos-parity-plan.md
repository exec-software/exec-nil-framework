# macOS platform validation · 4–9 November 2026

The target matrix paired Intel and Apple Silicon with LLVM enabled and
disabled. All four profiles built at `c123849`. A later build at `e087964`
also succeeded while runtime failures remained open. The campaign covered
64-bit hosts. IA-32 was deferred.

## Execution and installation

At `2f5d695`, the source run passed 566 of 571 registrations. Incremental
reuse and numeric scope failed and three tests skipped. Each installed
library campaign recorded 1,184 executions, comprising 888 command records
and 296 object-and-link cases. The Intel retry at `0c88d2f` passed 567 of 571
with one cache failure and three skips. Its independent database, debugger
and checkpoint checks passed, including 12 PostgreSQL checks and 146 debugger
assertions.

For APFS activation, retain the prior symlink inode through a verified hard
link in a private sibling on the same filesystem before replacement. The
rollback check must recover the original identity. The procedure left old
generations available for explicit cleanup.

## Desktop scope

The AppKit campaign ran 93 controls on each machine. The 9 November
provider lifecycle and Matrix desktop suite passed. These cases exercised
the application’s own views. They cannot certify arbitrary external event
injection or every desktop configuration.

## Component notes

- [NIL Build](https://github.com/exec-software/exec-nilf-build/blob/v1-rc.1/notebook/2026-11-04-macos-parity-plan.md) — Darwin incremental builds
- [NIL Compiler](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-11-04-macos-parity-plan.md) — Darwin native output and desktop ownership
- [NIL Debugger](https://github.com/exec-software/exec-nilf-debugger/blob/v1-rc.1/notebook/2026-11-04-macos-parity-plan.md) — Replaying a macOS SDK
- [NIL Linker](https://github.com/exec-software/exec-nilf-linker/blob/v1-rc.1/notebook/2026-11-04-macos-parity-plan.md) — Darwin desktop framework linkage

---

Source record · NIL Framework `22516aa` · `notebook/2026-11-04-macos-parity-plan.md`

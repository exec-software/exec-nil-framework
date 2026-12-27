# Windows durable I/O qualification · 21 November 2026

Source `b564ef6` added Windows support for eight private-entry, lock and
durability operations. Its MSVC/LLVM build passed seven focused CTests.
The clean headless build passed 609 of 611 registrations, skipping the
two interactive display tests. SQLite and PostgreSQL ran. The installed
development SDK exercised 78 fixtures against both standard libraries on
eight routes, for 1,248 ordinary executions.

## Separating the SDK from its test harness

The first installed durability campaign nested its workspace deeply enough
to exceed native path limits during manifest staging. Successful directory
creation in Python did not prove the child tools could create longer atomic
filenames. The corrected helper at `6bd3b18` used a shallow execution root
and verified an evidence copy separately. The SDK remained at `b564ef6`.

The rerun passed 16 installed durable executions, 24 ABI and 72 foreign
library refusals, 184 console checks per library and 16 nominal-global VM
executions. The [four-host runtime campaign](https://github.com/exec-software/exec-nil-framework/actions/runs/44910080429)
and [macOS application jobs](https://github.com/exec-software/exec-nil-framework/actions/runs/44910080427)
provide separate source evidence. No shared SDK activation, desktop
qualification or power-cut guarantee followed from these results.

## Component notes

- [NIL Build](https://github.com/exec-software/exec-nilf-build/blob/v1-rc.1/notebook/2026-11-21-windows-durable-parity.md) — Windows cache inputs and workspace depth
- [NIL Standard Library](https://github.com/exec-software/exec-nilf-std/blob/v1-rc.1/notebook/2026-11-21-windows-durable-parity.md) — Windows private files, locks and publication

---

Source record · NIL Framework `22516aa` · `notebook/2026-11-21-windows-durable-parity.md`

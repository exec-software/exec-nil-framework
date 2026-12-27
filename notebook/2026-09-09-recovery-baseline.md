# Recovery baseline · 9 September 2026

**Historical checkpoint.** Both LLVM-enabled and LLVM-disabled SDK builds
and their registered smoke tests passed. A minimal program ran through
textual and binary NIL, a bundle and LLVM JIT. Textual NIL had the broadest
early coverage of recursion, control flow, arrays, records, concrete methods,
specialization, simple enum matches, modules and raw allocation.

The baseline exposed missing binary function identities, dropped operations,
range-loop control errors and call-frame gaps. A successful parse could hide
incomplete lowering. These findings explain the order of the repairs. They
are superseded as an issue list.

[NIL-0001](decisions/NIL-0001-production-apps-are-conformance.md) makes
applications the unit of conformance. Start with a packaging example,
checksum, inventory, multi-module program and manual-memory store. Share
the runner, fix each observed defect with a focused test, and require
explicit refusals where a route lacks support.

## Component notes

- [NIL Standard Library](https://github.com/exec-software/exec-nilf-std/blob/v1-rc.1/notebook/2026-09-09-recovery-baseline.md) — Recovery inventory

---

Source record · NIL Framework `22516aa` · `notebook/2026-09-09-recovery-baseline.md`

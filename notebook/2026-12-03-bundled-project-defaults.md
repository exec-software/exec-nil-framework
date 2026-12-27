# Bundled project defaults · 3 December 2026

An interpreted application now ships as a platform executable containing
the interpreter and binary NIL. Project builds retain explicit native and
loose-NIL routes. External libraries and application assets still need
deployment. A copied edition 2026 executable must preserve strict bounds
away from the original project.

One early LLVM-disabled check launched a stale copy. CMake had skipped a
new executable with the same timestamp. Removing just the owned destination
before copying preserved its executable permissions and fixed the fixture.
A separate IPC discovery limit surfaced during a fresh complete run.

Linux `1bdbd3a` passed 636 of 639 local checks. Two PostgreSQL checks and
one display check skipped. The installed project suite passed 97 checks
per library form. The [hosted run](https://github.com/exec-software/exec-nil-framework/actions/runs/47267585327)
passed 639 LLVM-enabled tests, 487 with 145 expected skips without LLVM,
and 216 editor tests plus the production build. This was a Linux development
candidate with no change to SDK activation or other platform qualification.

## Component notes

- [NIL Agent](https://github.com/exec-software/exec-nilf-agent/blob/v1-rc.1/notebook/2026-12-03-bundled-project-defaults.md) — Discovery in a busy temporary directory
- [NIL Build](https://github.com/exec-software/exec-nilf-build/blob/v1-rc.1/notebook/2026-12-03-bundled-project-defaults.md) — Project output selection
- [NIL Interpreter](https://github.com/exec-software/exec-nilf-interpreter/blob/v1-rc.1/notebook/2026-12-03-bundled-project-defaults.md) — Execution flags in copied bundles
- [NIL for Visual Studio Code](https://github.com/exec-software/exec-nilf-vscode/blob/v1-rc.1/notebook/2026-12-03-bundled-project-defaults.md) — Bundled project tasks

---

Source record · NIL Framework `22516aa` · `notebook/2026-12-03-bundled-project-defaults.md`

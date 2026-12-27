# Language and standard library qualification · 26–27 November 2026

The work proceeded from lexical scope, initialization and collection
storage to record arrays, variants, nested arrays, class and reference
elements, recursive schemas and binary32 values. Each stage paired
positive Ny and Matrix fixtures with malformed input and preservation
checks. Support for one element family did not establish the next.

At `87600ac`, four negative tests rejected their input as intended but
failed exact output comparisons after the compiler added a diagnostic at
the declaration. The fixtures retained rejection and artifact checks and
now expect both source locations.

## Final development candidate

At `600a25a`, Linux passed 635 of 638 local registrations with three
PostgreSQL and display skips. [Hosted source validation](https://github.com/exec-software/exec-nil-framework/actions/runs/45950383679)
passed all 638 with LLVM, 486 with 145 expected skips without LLVM, and
213 editor tests. The sealed development SDK contained 11 tools, 19
binary library modules, 76 documentation pages and 279 files.

Capability checks covered 24 groups and 50 fixtures on six routes. The
installed consumer suite used 97 fixtures, two library forms and eight
routes, yielding 1,552 successful executions. Four pure web suites and
eight synthetic WebView routes provided bounded compatibility checks.
They launched no real service or browser. Windows and macOS SDK
qualification and stable release approval remained separate.

## Component notes

- [NIL Compiler](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-11-26-language-library-hardening.md) — Lexical analysis, typed arrays and binary32
- [NIL Interpreter](https://github.com/exec-software/exec-nilf-interpreter/blob/v1-rc.1/notebook/2026-11-26-language-library-hardening.md) — Reserved storage and aggregate arrays
- [NIL Standard Library](https://github.com/exec-software/exec-nilf-std/blob/v1-rc.1/notebook/2026-11-26-language-library-hardening.md) — Reservation, ring queues and ordered hash maps
- [NIL for Visual Studio Code](https://github.com/exec-software/exec-nilf-vscode/blob/v1-rc.1/notebook/2026-11-26-language-library-hardening.md) — Array completion and binary32 spelling

---

Source record · NIL Framework `22516aa` · `notebook/2026-11-26-language-library-hardening.md`

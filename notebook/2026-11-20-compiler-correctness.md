# Compiler and SDK qualification · 20 November 2026

Source `332b6f5` passed 601 LLVM-enabled registrations, 450 with LLVM
disabled and 145 expected native skips. Extension tests recorded 167
passes. The relocated Linux development SDK included 11 tools, 19 modules,
84 source files and 72 HTML pages. The campaign verified 275 payload hashes,
1,184 installed executions, 32 additional markup cases and the rooted-file
contract.

The first four-host workflow omitted `nilassembler` from its focused build.
That prevented a required conversion test on Apple Silicon. Adding the
declared dependency preserved the test inventory and deadlines. The later
`83dd093` source and four-host runtime campaigns passed. Installed-generation
identity remained separate from those workflow and editor changes.

## Component notes

- [NIL Compiler](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-11-20-compiler-correctness.md) — Function identity and checked conversions
- [NIL for Visual Studio Code](https://github.com/exec-software/exec-nilf-vscode/blob/v1-rc.1/notebook/2026-11-20-compiler-correctness.md) — Completion ownership and include caches

---

Source record · NIL Framework `22516aa` · `notebook/2026-11-20-compiler-correctness.md`

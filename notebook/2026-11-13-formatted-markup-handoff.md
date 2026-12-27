# Formatted text and structured markup · 13 November 2026

Ny and Matrix gained a serialized document format for trusted source
templates. It provides context-specific escaping. XML, DOM construction,
compact rendering, dynamic attribute sets and automatic omission of
optional attributes remained outside the implementation. Consumers needed
a matching compiler and standard library.

The [reviewed change](https://github.com/exec-software/exec-nil-framework/pull/38)
passed 595 LLVM-enabled checks at source `e38145c` and merge `7e0af86`.
A separate local build passed 593 with two PostgreSQL skips because
development headers were missing. Adding a database server alone could
not enable the provider.

All four host families ran 200 markup and 150 formatted-text controls,
plus 16 positive interpreter and bundle observations per host. Both Macs
ran 392 markup and 216 formatted-text checks and 88 editor checks each.
These results describe source qualification. They did not activate a
new SDK.

The [integration review](https://github.com/exec-software/exec-nil-framework/pull/41)
combined the WebView and rooted-file changes with freestanding comparison.
Two Intel project timeouts and a separate Apple Silicon setup failure
remained unexplained. Later diagnostics retained child output, the failed
setup operation and its error without relaxing the existing deadlines.

## Component notes

- [NIL Compiler](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-11-13-formatted-markup-handoff.md) — Scanning multiline and markup expressions
- [NIL for Visual Studio Code](https://github.com/exec-software/exec-nilf-vscode/blob/v1-rc.1/notebook/2026-11-13-formatted-markup-handoff.md) — Editing multiline source

---

Source record · NIL Framework `22516aa` · `notebook/2026-11-13-formatted-markup-handoff.md`

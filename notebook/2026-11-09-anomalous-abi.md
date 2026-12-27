# A freestanding target for Anomalous · 9 November 2026

Anomalous separates a fixed C-layout message from the interrupt that
submits it. A vessel places its request in a mailbox and invokes
`int $0xf3`. Each operation requires a corresponding right. The ABI was
pre-alpha. Its bindings stay with the operating system, leaving NIL
responsible for emitting a freestanding object with a verifiable entry
point and import list.

The first change landed in [framework PR 36](https://github.com/exec-software/exec-nil-framework/pull/36).
Linux recorded 574 registrations with no failures and three environment
skips. Symbol inspection and execution without the hosted runtime showed
that the object could meet a bounded consumer contract. Testing a vessel
boot, a real kernel request or a new SDK pin requires independent evidence
from Anomalous. The work did not qualify a release profile.

See the [freestanding target contract](https://github.com/exec-software/exec-nilf-runtime-freestanding/blob/v1-rc.1/docs/advanced/freestanding-targets.md)
for the host interface and conformance tests.

## Component notes

- [NIL Assembler](https://github.com/exec-software/exec-nilf-assembler/blob/v1-rc.1/notebook/2026-11-09-anomalous-abi.md) — Freestanding entry and code inspection
- [NIL Compiler](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-11-09-anomalous-abi.md) — Freestanding text comparison
- [NIL Freestanding Runtime](https://github.com/exec-software/exec-nilf-runtime-freestanding/blob/v1-rc.1/notebook/2026-11-09-anomalous-abi.md) — Host-owned memory for freestanding objects

---

Source record · NIL Framework `22516aa` · `notebook/2026-11-09-anomalous-abi.md`

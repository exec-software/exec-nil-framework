# Combining compiler fixes and durable I/O · 21 November 2026

The Goetic and Enigma development SDK needed the compiler fixes from
`2bed655` and durable-file work from `c2fa80b` together. The first
`2db8c9b` candidate passed source and installed checks, but full application
startup exceeded its ten-second deadline. Profiling separated repeated
NIL admission from file reads. The corrected `167ae3a` build reached HTTP
readiness in 0.560294 seconds in one isolated application run, without
extending the deadline.

## Evidence

- Linux passed 609 source tests and 1,248 installed execution routes. A
  relocation replay verified all 279 payload files and both library forms.
  Console input, durable filesystem effects and nominal globals each had
  separate checks beyond fixed-output comparisons.
- Goetic’s completed run recorded 26 Matrix fixtures, 101 HTTP checks,
  23 migration tests and nine Node checks. An earlier partial run failed
  test discovery and was excluded.
- Each of four host families ran 18 interpreter contracts and 32 fixture
  routes. Both macOS architectures also completed 88 editor groups.
  [The macOS campaign](https://github.com/exec-software/exec-nil-framework/actions/runs/44876499033)
  tested the integration merge.

The Windows checks at this point verified an explicit unsupported result
and no mutation. [Windows durable support](2026-11-21-windows-durable-parity.md)
has its own revision and evidence. Synchronization checks cannot qualify
hardware against power loss. The development handoff left the shared SDK
selection unchanged.

## Component notes

- [NIL Compiler](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-11-21-goetic-enigma-sdk.md) — Retaining nominal receiver identity
- [NIL Interpreter](https://github.com/exec-software/exec-nilf-interpreter/blob/v1-rc.1/notebook/2026-11-21-goetic-enigma-sdk.md) — Admission cost and nominal values
- [NIL Standard Library](https://github.com/exec-software/exec-nilf-std/blob/v1-rc.1/notebook/2026-11-21-goetic-enigma-sdk.md) — Private directory and durable I/O checks

---

Source record · NIL Framework `22516aa` · `notebook/2026-11-21-goetic-enigma-sdk.md`

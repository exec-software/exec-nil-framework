# NIL-0263: Trace nested and sibling graph results

**Status** Implemented December 29, 2026.

## Problem

A [single completed call](NIL-0261-completed-call-traces.md) can
delegate to another helper or take its input from a sibling call.
Both activations have already ended when a drawing probe receives
the result. Equal values, reused functions and reordered arguments
make it easy to attribute a changed coordinate to the wrong producer.
Running helpers again could repeat effects.

## Decision

Ship the [interpreter observations](https://github.com/exec-software/exec-nilf-interpreter/blob/47b219d8af62fa7da3d1aeb5270a7d608aa526b7/docs/design/NIL-0262-completed-call-chains.md) and
[SDK comparison](https://github.com/exec-software/exec-nilf-hive/blob/4f02123b7e85c94e33dc6f5f8420c5567d48dfc0/docs/adr/0033-completed-call-chains.md)
together in the Djinn package. On an all-visit graph comparison with
`--explain --caller-depth 2 --returns`, set `--return-depth` to the
same value on capture and replay. Count suspended callers and nested
completions independently. In Python, specify `return_depth` on the
live session. Require both peers to acknowledge the deeper mode.

Depth one retains the v5 contract. Depths two through eight use
`nil.visits.v6`. Each result belongs to one CALL in its enclosing
activation and to the RET that actually executed. Verify the observed
result and share its fingerprint index with the parent's call. Trace
only changed operands. Resume a positional argument in the enclosing
activation, where a sibling can have computed it. Preserve the verified
prefix when observations end or control flow changes. The explanation
does not change the comparison verdict.

## Tradeoffs

The opt-in mode adds host work and private reference data. Keep recent
shallow evidence first, up to eight direct sites and 32 records per
activation. A long or wide calculation can yield a partial trace even
at the maximum depth. The fingerprints can reveal small values by
guessing. Existing regression modes retain their protocols and formats.

## Verification

Run `./djinn package --offline` and [the host example](../../readme.md#trace-completed-call-chains).
Run `hive.visit-chains`, `hive.visit-returns`, `hive.live-wire`,
`hive.live-rerun` and `hive.sdk`. Check a sibling argument, a
different inner RET, a changed inner helper, depth limits, missing
root values, inconsistent producers, relocated Ny and Matrix hosts,
and a restore in the original VM. Repeat with `--returns` alone for
v5 compatibility. Verify all 21 source packages with
`./djinn package --all-units --offline`.

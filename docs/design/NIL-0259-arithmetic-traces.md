# NIL-0259: Trace observed inputs of arithmetic call arguments

**Status** Implemented December 28, 2026.

## Problem

A [nested trace](NIL-0257-forwarded-arguments.md) can reach a
helper that passes a calculated row to a drawing operation. Even if
the calculation is identical across revisions, its inputs can differ.
A path through every static input would implicate unchanged values.
Evaluating the calculation again would require more guest execution.

## Decision

Package the [interpreter observations](https://github.com/exec-software/exec-nilf-interpreter/blob/acdf4d1ebd35c87af838e9204b668d20932d78a1/docs/design/NIL-0258-caller-arithmetic.md)
and [Hivemind operand comparison](https://github.com/exec-software/exec-nilf-hive/blob/4e302a35481e5931f8a094fbf257f626bba1170d/docs/adr/0031-arithmetic-operands.md)
together. Accept `--arithmetic` on capture and replay of a
`nilprofile --regress --all-visits --explain --probe` comparison
at caller depth 2 through 8. Require matching VM and watcher
acknowledgements. Include the arithmetic module in the SDK archive
and in the Hivemind source unit.

Match each intermediate result against the observed downstream
argument. Follow changed, measured inputs through identical arithmetic
instructions. Report changed definitions and continue through parameter
slots where possible. A Ny or Matrix caller supplies a source line.
When evidence is incomplete retain the verified part of the trace.
The comparison verdict still depends on the probed visit and requested
state, including when two operand changes cancel.

## Tradeoffs

The default modes and existing v1 through v3 references remain
available. Enabling arithmetic requires a new private v4 reference.
The interpreter reads at most 64 numeric bindings per intermediate
graph site. The watcher retains fingerprints for at most 32 relevant
nodes per site. Repeated numbers share storage within a frame. Keep
references private because small numbers can be guessed. The extra
traffic, hashing and reference space buy an explanation at the same
visit without extra guest ticks. The result is bounded evidence about
observed values and cannot establish a unique cause.

## Verification

Run `./djinn package --offline` and the
[SDK example](../../readme.md#trace-arithmetic-in-a-caller).
Run `hive.visit-arithmetic`, `hive.visit-paths`, `hive.visit-causes`,
`hive.visit-diff`, `hive.live-wire`, `hive.live-rerun` and `hive.sdk`.
Check changed inputs at two sites, a shared operand, a chain of two
calculations, changed definitions, unchanged output, whole-valued
floating-point arguments and relocated Ny and Matrix callers.
Reject mismatched modes and malformed references. Restore the original
revision in the same VM and compare every visit again.

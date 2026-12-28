# NIL-0229: Preserve the process capture contract on native routes

**Status:** Proposed. Strict VM execution works. Native lowering remains open.

## Problem

A Matrix tool can call `nil.std.system.process::run` in the VM, but the
same reachable operation stops both the native compiler and standalone
assembler. Changing from source to compiled standard libraries has no
effect on this distinction.

## Decision

Track native support against the existing checked process result. Preserve
argument boundaries, independent bounded output streams, the deadline,
exit status and error reporting. Distinguish a child that exits unsuccessfully
from failure to launch or a timeout. Keep the existing native diagnostic
until a backend implements and tests those semantics. Require both the
direct compiler and the standalone object pipeline to support the operation.

## Tradeoffs

Programs that need captured subprocess results currently require the VM.
A single synchronous shell command would discard argument and result
semantics. A native implementation will need platform-specific process
management and shared tests for stream draining and lifetime.

## Verification

Start with the [minimal Matrix probe](../../notebook/2026-12-28-native-process-run.md).
Repeat with both library formats and Ny callers. Native acceptance also
needs nonzero exits, missing programs, literal arguments containing spaces,
both output close orders, truncation, deadlines and process cleanup. Reuse
the existing [pipe-order fixture](../../tests/tools/process_pipe_order.matrix)
on Linux. Treat interactive foreground execution as a separate operation.

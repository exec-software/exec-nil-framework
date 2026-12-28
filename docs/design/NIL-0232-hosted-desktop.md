# NIL-0232: Combine desktop profiles and foreground process execution

**Status:** Implemented in the hosted development SDK.

## Problem

The Linux WebView profile and captured process builds were on separate
branches. A desktop application needed both changes from one SDK. Tools
that inherit an interactive terminal, including Djinn, also needed the
existing `run_foreground` API to work after native compilation.

## Decision

Merge both parent and compiler histories and pin one compiler revision.
Keep the existing profile mount optional. A host file lock must remain held
until the mounted provider has released the profile. Preserve the existing
capture limits and deadlines from [NIL-0229](NIL-0229-native-process-run.md).

Qualify foreground execution on the strict VM, the default bundle, LLVM
JIT, direct native builds and separately assembled and linked NIL. The
child inherits the caller's standard streams. A successful wait reports
the child's status, including nonzero exits. The native ABI checks
distinguish this integer result from the record returned by capture.

## Tradeoffs

An interactive call can wait indefinitely. Use the captured operation
when the caller needs a deadline. Website profiles require a compatible
Linux provider supplied separately. This integration leaves the SDK pins
of downstream projects under their owners' control.

## Verification

Run `./djinn build --offline` after setup. Run the framework tests matching
`process-(foreground|capture)-|webview|durable-vm-lifecycle` in the LLVM
build. Repeat the process route tests with LLVM disabled. Check both
`nilstd` and `nillib` in the installed SDK. The foreground fixture exercises
a private POSIX terminal, redirected streams, literal arguments, exit
codes and launch errors. Follow the [desktop notebook](../../notebook/2026-12-28-hosted-desktop.md)
for the downstream checks.

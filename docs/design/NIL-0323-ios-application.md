# NIL-0323: Link an iOS application and verify the displayed result

**Status** Implemented as a development acceptance gate.

## Problem

An ARM64 object can belong to an iOS device, an iOS simulator or macOS.
Even the correct platform command leaves runtime compatibility untested.
The hosted Apple runtime selects AppKit and Cocoa. UIKit applications
also need their own startup and scene lifecycle.

## Decision

Use a real mixed [Ny and Matrix application](../../examples/ios/README.md)
with a scalar return value. Keep type checking enabled. Select
`--unmanaged`, `--no-stdlib` and `--no-context-registration` for its
object. Rename the Mach-O entry from `_main` to `_nil_mobile_main` so
UIKit owns startup. Inspect the actual object and require exactly the
five expected runtime hooks for ABI version, context begin and end,
profiling attribution and failure.

Compile the portable freestanding runtime source as position-independent
code for each Apple target. Its default failure handler stops in place,
so the application supplies the supported host override and aborts after
reporting the error. The application controller calls the generated entry
and presents its result. The simulator records the displayed label only
after the view appears.

Build both the device and simulator apps with their respective Xcode SDKs.
Use a new simulator for each launch and require a fresh, exact result.
Use the strict VM and an independent expected value as controls. Keep
device signing and distribution separate.

## Tradeoffs

The example can exercise actual UIKit startup without a developer identity.
Its integer-only computation needs no heap, hosted services or garbage
collector. Expanding to those features requires a separate iOS runtime
contract. Simulator execution cannot establish device behavior.

## Verification

Follow the [example instructions](../../examples/ios/README.md).
The object-only mode checks three slices on an LLVM-enabled host. The
[iOS application workflow](../../.github/workflows/ios-targets.yml)
builds the paired compiler and interpreter on Apple Silicon, checks both
ARM64 links and verifies 161 on a fresh iPhone simulator. A missing
simulator runtime, unexpected import, failed launch or stale result must
fail the gate.

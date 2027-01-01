# Seats for iOS

Seats shows how to call a small NIL program from a UIKit application.
[Matrix](main.matrix) passes named arguments to [Ny](seating.ny) to compute
14 rows of 12 seats with 7 held. The [scene controller](Seats.mm) displays
the returned number. The expected result is **161**.

## Build and run on macOS

Use a recursive framework checkout, Xcode with both iOS SDKs, an installed
iPhone simulator runtime, Homebrew LLVM 18 and a matching LLVM-enabled
NIL SDK. Run from the checkout root. Choose a new output directory on
each invocation.

```sh
python3 -B examples/ios/build.py --compiler "$NIL_SDK/nilcompiler" \
  --llvm-bin "$(brew --prefix llvm@18)/bin" --output build/seats --launch
```

The helper builds an unsigned ARM64 device app and an ad hoc signed
simulator app for the Mac's CPU. Omit `--launch` to stop after linking.
Find each `Seats.app` under the target's directory in `build/seats`.
Device installation requires separate signing and provisioning.

The launch check creates a disposable iPhone simulator. After the view
appears, the simulator build writes the label text to its own Documents
directory. The helper waits for that value, compares it with 161 and
removes the simulator. An absent runtime or a missing result fails the
check. Existing simulators are used only to discover compatible device
types.

## Check the objects on Linux

On a Linux host with LLVM 18 installed at the path below, run

```sh
python3 -B examples/ios/build.py --compiler "$NIL_SDK/nilcompiler" \
  --llvm-bin /usr/lib/llvm-18/bin --output build/seats-objects --objects-only
```

The helper runs the same program on the strict VM and checks the Mach-O
CPU, platform, entry and imported symbols for the ARM64 device and both
ARM64 and Intel simulator slices. Native linking and execution require
the Mac steps above.

## Scope

This sample uses the checked manual-memory route and the five scalar hooks
from the framework's [portable runtime](../../nilruntime-freestanding/freestanding_runtime.cpp).
The UIKit host owns application startup and presentation. The example
does not provide the hosted standard library, garbage collection, a
mobile implementation of the desktop UI, or an App Store package. See
[NIL-0323](../../docs/design/NIL-0323-ios-application.md).

# NIL-0256: Verify silent canvases and game audio independently

**Status:** Implemented for Linux with a private test provider.

## Problem

Games are allowed to play silently when no device exists. A drawing test
could therefore pass while the runtime opened an unwanted device, and a
playback test could pass with a broken audio provider.

## Decision

Adopt NIL-0255 and add a counting platform check to the input tests.
Build a test-only ALSA library without an install rule. Only game test
children receive its temporary lookup directory. A private virtual display
and software rendering keep the test independent of a desktop.

Measure library load, device setup and close. Exercise Ny and Matrix drawing,
then use a Ny application to load a valid WAV, reject invalid playback and
start two voices twice across separate window lifetimes. Repeat with device
open forced to fail. Check both the strict VM and linked applications when
LLVM is enabled. Keep mixer sample checks in the existing core fixture.

## Tradeoffs

The fixture observes synchronous device events. Actual sample delivery is
scheduler dependent, and these checks cannot establish speaker output or
latency on real devices. The core tests still check mixing, fades and pause.

## Verification

Run `ctest -L game --no-tests=error --output-on-failure -V` in an LLVM
build with Xvfb and software GL. Require the display test to run and both
routes to pass. The expected event log stays empty for drawing, loading
and invalid requests. A successful session opens and closes once. A failed
open retries only after the window reopens.

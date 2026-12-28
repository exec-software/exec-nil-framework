# NIL-0204: Keep the game test display available between windows

**Status:** Implemented in the Linux game display contract.

## Problem

The game contract closes its only window, checks that its handle is stale,
then immediately opens another window. The Linux runtime closes the X
connection with the first window. Xvfb can reset when that last client
disconnects. A new connection during the reset sometimes fails and the test
reports that there is no graphical session. The later Matrix and Ny processes
also connect to this display one at a time.

## Decision

Start the test's private Xvfb with `-noreset`. Keep automatic display selection,
disabled TCP listening and the existing teardown. Keep the immediate reopen,
the stale-handle checks and the application runtime unchanged.

## Tradeoffs

Display state can persist between programs in one invocation. Each invocation
still owns a fresh server and terminates it on exit. Retrying a failed open or
sleeping before it would weaken the behavior the contract checks.

## Verification

Run on Linux with Xvfb on `PATH` and an LLVM-enabled build.

```sh
ctest --test-dir build -R '^nil[.]game-display$' --repeat until-fail:10 --output-on-failure
```

In a paired test with a fresh server per run, the default server failed the
immediate reopen in six of sixteen trials. All sixteen trials with `-noreset`
passed the 270 core checks. Three separate runs of the complete harness also
passed the core, Matrix and Ny checks on both interpreter and native routes.

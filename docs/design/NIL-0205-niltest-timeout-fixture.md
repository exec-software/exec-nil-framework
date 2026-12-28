# NIL-0205: Check that niltest continues after a timeout

**Status:** Implemented in the niltest process contract.

## Problem

The fixture gives one worker two cases. The first launches a descendant
and sleeps for 60 seconds. After it times out, the second must run normally.
Each deadline includes starting Python, importing the fixture helpers and
reading the case configuration. Under parallel load, the 150 ms POSIX limit
sometimes expired for both cases. The assertion reported only the missing
pass status, hiding the second timeout.

## Decision

Use the existing Windows fixture budget of two seconds on every host. Keep
the single worker, both process identity checks and the outer 20-second
runner limit. Require the second case to print a distinct marker, exit with
the harness success code and report a pass without a timeout. Include the
case record in assertion failures so the runner's status and duration are
available for diagnosis.

## Tradeoffs

The deliberate timeout costs about two seconds on POSIX. This keeps the
deadline much shorter than the fixture sleep while giving the next case
room to start. There are no retries or changes to the niltest executable,
its default deadline or its handling of timed-out descendants.

## Verification

From a framework checkout with the tools built, run the process contract.

```sh
ctest --test-dir build -R '^niltest[.]process-contract$' --repeat until-fail:3 --output-on-failure
```

In 16 isolated Linux runs during a parallel build, three unmodified follow-up
cases timed out. A scratch control delayed just the second case by 180 ms.
With that delay the old deadline failed three times and the updated deadline
passed three times. The delay is confined to the diagnostic control.

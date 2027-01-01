# NIL-0310: Keep Windows process handling and interpreter linkage together

**Status** Implemented January 1, 2027.

## Context

Djinn builds a Windows VM bundle by pairing compiler output with a Windows
interpreter. On a case-sensitive Linux host the MinGW linker failed to find
two Windows import libraries. On native Windows the VM ran Djinn's checks
and tests, then stopped making progress during the final build. The driver
writes a module list to standard error before it exits. The VM was waiting
for the end of standard output, so a full error pipe could block the driver
before the VM started waiting with a deadline.

## Decision

Pin the compiler's shared VM process implementation and the interpreter's
MinGW link fix together. Keep the Git links and `nilf.units.json` in sync.
Use NIL-0310 for this framework decision. Retain the compiler's
published NIL-0307 in the component index alongside its other records,
so both the graph and VM decisions keep working links.

The VM must collect both output streams while the child runs and account
for the timeout during collection. Preserve the separate streams, exit
status and capture limits. Use the import library names installed by MinGW.

## Tradeoffs

Consumers must rebuild the interpreter and any bundle containing the old VM.
Updating a host compiler alone leaves embedded interpreters unchanged.
The two component pins can be reviewed independently. A passing VM build
covers only the tested toolchain and target. Native code generation, desktop
providers and full SDK qualification have their own checks.

## Verification

1. Run `./djinn setup` and `./djinn check --offline`. Compare the two
   selected revisions with their Git links and run
   `python3 -I -B scripts/check_unit_drift.py --pinned`.
2. Run the Windows process tests from the compiler's NIL-0307 record.
   Check both output streams, a nonzero exit and a child that outlives
   its deadline.
3. Follow the interpreter's NIL-0305 cross-build instructions on Linux.
   Link without library aliases and build a fresh Windows Djinn bundle.
4. On a Windows x64 host, point `NIL_SDK` at the matching flat SDK. In
   the Execute starter run `.\djinn.ps1 build --windows` and then
   `.\djinn.ps1 ci` from a clean checkout. The final build must emit the
   full compiler log, return success and leave tracked files unchanged.

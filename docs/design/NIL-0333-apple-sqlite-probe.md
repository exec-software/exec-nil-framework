# NIL-0333: Measure system SQLite controls on both Mac hosts

**Status** Implemented in the manual macOS host checks.

## Problem

The read-only provider and language tests failed on Apple Silicon. The
previous runtime grouped multiple connection checks under one diagnostic.
SQLite compiled with the same feature omissions on another OS can still
return different control results.

## Decision

Compile a small C client against Apple's SDK and open a disposable database
by its physical path. Report the library version and each result for the
read-only flag, disabled extensions, trusted schema, query-only readback
and authorizer installation. Keep the log even on failure. The probe neither
changes runtime policy nor opens user databases.

## Tradeoffs

A native probe isolates the system library from NIL's dynamic loader.
It cannot establish the behavior of the full authorizer or language bindings.
Both require the framework tests.

## Verification

Dispatch `macos-host-probes.yml`. Inspect `sqlite-readonly.log` on Intel
and Apple Silicon. Compare against `nil.database-runtime` and
`nil.database-readonly` in the corresponding SDK workflow.

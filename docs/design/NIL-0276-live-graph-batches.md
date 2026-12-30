# NIL-0276: Check graph batches and restore selected bodies

**Status** Implemented December 30, 2026.

## Problem

Stillwater generates two functions in each of two modules. Sequential
edits check intermediate modules that never run. Replaying an entire
source generation to compare just one change discards the other edit.

## Decision

Ship the Hivemind graph batch editor in the existing Djinn SDK archive.
Keep the compiler analysis, live compatibility protocol and generation
format unchanged. A single-module edit indexes the starting spans once
and submits one complete candidate to the compiler. The live API checks
each target module before submitting all files in one revision.

The SDK command `python3 -m hive current.hvb --copy-graphs old.hvb motion stroke`
uses the same checks for a historical comparison. The default dry run
reports selected names as JSON. Use `-o` to write a new sibling file or
`--apply` to update a private working copy.

A restore reads selected declarations from retained sources. Check them in
the current context and keep unrelated graph bodies, Ny and Matrix sources,
and compatible state. A no-op keeps the existing generation. A rejected
draft needs a repair or a full restore before a selective edit.

## Tradeoffs

This works for changes that preserve each interface. A coordinated
signature migration needs a project edit. One analysis per file is still
required, and the live VM checks the combined project. Only retained
generations can supply bodies. Reacquire node IDs in replaced functions.

## Verification

Build the pinned sources and exercise the editor and live host.

```sh
./djinn setup --offline
./djinn package --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^(hive.editor|hive.live-buffer|hive.live-journal|hive.live-rerun)$'
```

The [editor test](../../tests/hive/editor_integration.py) checks the
analysis count, individual declaration boundaries and diagnostic location.
The [live test](../../tests/hive/live_buffer.py) checks rollback before a
bad second edit, restores different bodies in two modules, verifies the
frozen bytes and observes a persistent counter from Ny.

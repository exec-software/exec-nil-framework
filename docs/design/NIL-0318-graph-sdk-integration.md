# NIL-0318: Keep graph effects and accepted media authoring together

**Status** Implemented in the development SDK.

## Problem

Current mainline added graph call queries, strict conditions, media and
bounded data reads after the effect helper branched. Selecting either
Hivemind tip alone would omit part of the SDK. Both branches also assigned
some of the same design record numbers.

## Decision

Merge both Hivemind histories, use the accepted standard library pin and
exercise both authoring surfaces in the installed archive test. Retain the
mainline framework numbers. The two development-only framework records
are now [NIL-0316](NIL-0316-replayable-tests.md) and
[NIL-0317](NIL-0317-hivemind-effects.md). Qualify colliding component
records by owner in the [index](README.md) and keep the original links
to their versioned repositories.

## Tradeoffs

The new archive has a distinct identity and must be rebuilt. No consumer
is repinned by the framework merge. Historical snapshots keep their own
record numbers.

## Verification

Run `python3 -B tests/hive/sdk_packaging.py` and the Hivemind graph and
effect tests in a testing-enabled Djinn build. Verify the package includes
both `effects` and the newer `Graph` authoring methods. Check that both
previous Hivemind commits are ancestors of the recorded unit revision.

# NIL-0304: Resolve recorded effects in asset coordinates

**Status** Implemented January 1, 2027.

## Problem

After a run, a recorder can identify byte ranges affected by a visit.
A debugger that starts with a pixel may need to select a corresponding
cue or a sound sample. Making each client decode raw offsets separately
would duplicate format parsers and risk mismatched interpretations of
Unicode scalars, channels, frame order and padding.

## Decision

Ship [Hivemind's reverse lookup and related outputs](../../hive/docs/adr/0052-related-outputs.md)
in the existing SDK library. Reuse the matched asset parsers and pinned
visit evidence for all three frontends. A single typed query finds all
known writers and collects the union of their effects in one forward
traversal. Each client specifies the format of the outputs it wants to
navigate. It can also add a derived representation to a new capture
without running any source. Keep the original capture immutable.

The existing Djinn source unit, library inventory, archive format,
debugger visit protocol and runtime already carry the required data.
Register reverse lookup and media boundary cases with CTest alongside
the packaged offline reader.

## Tradeoffs

A shared writer establishes a connection between recorded effects.
It does not establish a direction of causation between them. Endpoints
identify touched values. The exact byte ranges remain authoritative.
Format indexing costs are paid only on request. A saved child embeds
the assets and source, so it needs a fresh approval and the same
handling as other sensitive captures.

## Verification

```sh
./djinn package --offline
./djinn package --all-units --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^hive[.](asset-coordinates|reverse-text|provenance|media-watch|sdk)$'
```

Use a moved capture and the staged ZIP with an empty project directory.
Check partial and unknown coverage, duplicate contributors, typed
endpoints and an unchanged parent. In Stillwater, the edited cue at
line 166, right-channel sample 10,624 and pixel (378, 171) must all
resolve to the same visit. A fully covered stroke must still have a
cue and sound samples without any visible output.

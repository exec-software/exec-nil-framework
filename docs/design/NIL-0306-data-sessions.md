# NIL-0306: Ship revisioned data graph sessions

**Status** Implemented January 1, 2027.

## Problem

Repeated previews of a recorded graph pay for opening the capture,
constructing its derived views and saving a full file for every edit.
A debugger needs to hold the data in memory and separate manual changes
from writes it observed in a VM.

## Decision

Expose [Hivemind data sessions](../../hive/docs/adr/0054-data-sessions.md)
in the sealed SDK library and the Djinn Hivemind source unit. Update the
CMake inputs, current ZIP inventory and historical pre-profiler exception
together. Hosts can use the API on recordings from any NIL frontend.
There is no new instruction, executable, container or VM requirement.

Keep borrowed archives open, index dependencies once and stage edits in
memory using immutable archive overlays. An accepted edit consumes the
current revision. Restore prior states without replaying host transforms.
Only an explicit freeze publishes a complete capture. Recorded bindings
keep their evidence. Manually changed slots have no observed VM writer.
Release decoded text caches with discarded views.

## Tradeoffs

A host must supply trusted deterministic transforms, serialize requests,
protect its input pin and choose a fresh output path. The API bounds
logical slot history. Active indexes, host state and retained selections
also use memory. Freeze still writes the entire independent snapshot.
Use a new baseline for variable layouts or changed dependencies. Closing
a session discards unpublished work and its undo history.

## Verification

Build with `./djinn package --offline` and `./djinn package --all-units --offline`.
Check the Hivemind source archive and the installed ZIP for
`hive/data_session.py`. Run the CTest groups `hive.data-session`,
`hive.archive-overlay`, `hive.incremental`, `hive.archive-edits`,
`hive.reverse-text` and `hive.sdk`. Exercise the isolated library, stale
requests, rejected batches, bounded history, source rebinding, text
cache lifetime, overlapping dependencies and byte-identical publication.
Verify the Stillwater session on both direct and forwarded calls.

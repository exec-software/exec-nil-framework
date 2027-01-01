# NIL-0308: Ship Matrix graph queries with the Hivemind AI workload

**Status** Implemented January 1, 2027.

## Problem

Agents currently need the Python graph library even for a single
pinned pixel or byte. An application can already read these graphs
from NIL. We want the same operation in the installed SDK and on a
small worker. An Anomalous host also needs the visibility calculation
without a Linux process, runtime or filesystem.

## Decision

Pin the [Hivemind query contract](../../hive/docs/adr/0056-native-graph-probes.md)
with its authoring and profiling library. Always include the Matrix
sources, C header and guide in new SDK copies of `hive.zip`. Preserve
previous sealed SDK inventories. When the build includes `hivepick`,
require the corresponding ZIP inventory and include the binary in the
build evidence, install, validation and release archive modes.

On native x86-64 Linux builds with LLVM, compile the Matrix program
against this checkout's standard library once. Use that unbundled
NIL program in the VM and assemble it for the host. Link the static
NIL runtime as for other native programs. Compile the shared span
function separately with the large code model, no red zone and a single
export for a freestanding x86-64 host.

`./djinn package --workload ai` uses the pinned driver to build, then
installs the Hivemind component into an empty directory. Check its
inventory, tool versions and library against the pinned source.
Record every payload's size, SHA-256 and executable bit in
`workload.json`. Normalize the tar and gzip metadata and atomically
replace the previous archive after packaging succeeds.

## Tradeoffs

The regular SDK gains one executable on eligible builds. The standalone
workload duplicates the interpreter, profiler and optional agent so a
worker can perform queries and inspect captures offline. It omits the
compiler and debugger. Python is still required for the higher-level
library. Hosts on other platforms retain the portable sources.

This is a Djinn package, independent of the proposed installer catalog.
Its checksums support comparison with a trusted copy. Distribution
still needs a trusted archive digest or signature. Only the span
function has a freestanding ABI. An OS integration supplies its entry
point, input validation and service bindings.

## Verification

Build `./djinn package`, `./djinn package --workload ai` twice and
`./djinn package --all-units`. Compare the two workload digests, extract
elsewhere and verify all payloads. Run the launcher and packaging tests
with `python3 -B -m unittest discover -s tests -p 'test_nilf_*.py'`.
Run the Hivemind CTests, especially `hive.native-pick` and
`hive.freestanding-pick`. Test the clean SDK via `./djinn sdk` and
`scripts/validate-sdk.py`. Confirm earlier sealed inventories still
validate and a missing expected probe or source is rejected.

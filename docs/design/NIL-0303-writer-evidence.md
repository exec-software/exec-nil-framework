# NIL-0303: Retain writer evidence with graph assets

**Status** Implemented January 1, 2027.

## Problem

A Hivemind visit comparison identifies a runtime change. A data watch
identifies a changed output. Once the VM exits and temporary files are
gone, neither record alone can answer which visit produced a byte.

## Decision

Ship the [writer evidence API](../../hive/docs/adr/0051-persistent-writers.md)
and offline CLI in the Hivemind source unit and matched SDK. Include the
module in the Djinn, CMake and ZIP inventories. Keep the historical
pre-profiler inventory unchanged. Use the existing HVA1 container and
the same visit stream from Ny, Matrix and Hivemind. No runtime, bytecode,
language syntax or standard library change is required.

An opt-in comparison can retain the actual observed reference of the
edited program without a second VM run. A capture stores the supplied
source, assets and observed or derived byte ranges. A client can trace a
typed selection to its writer or start at a visit and ask which recorded
ranges it affected. Check a trusted capture root on both paths.

## Tradeoffs

The offline reader needs only the SDK ZIP and Python. Self-contained
captures use additional disk and can include sensitive data. Saving
one is an explicit action. The host must establish what a cursor or
derived range means. An uncovered location has no inferred writer.

## Verification

```sh
./djinn setup --offline
./djinn package --offline
./djinn package --all-units --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^hive[.](provenance|visit-diff|visit-chains|media-watch|sdk)$'
```

Run Stillwater's `python3 -IB tools/check_motion.py --provenance tick.hva`.
After exit, check the saved root with `python3 -m hive.provenance verify`.
Follow the edited pixel at (378, 171) back to visit 293. Reverse that
lookup and check the direct command range and the derived BGR bytes.
Confirm that the previous position has no recorded motion writer.

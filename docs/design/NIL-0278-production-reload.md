# NIL-0278: Use the checked build for live dependency tracking

**Status** Implemented December 30, 2026.

## Problem

Preparing a Stillwater reload required two complete trips through the
frontends. The editor analyzed all imports and then a second process
compiled them. We need a way to keep the same VM, verify a particular
source revision and avoid redundant checks when tests run separately.

## Decision

Package the compiler's NIL-0277 dependency report with the matching
Hivemind host. Ny, Matrix and Hivemind share the option. A caller chooses
`LiveSession(..., production=True)`, `LiveBuffer(..., production=True)`
or `python3 -m hive.live main.ny --production`. A private SDK setting
passes through Djinn. The client requires confirmation on startup.

The watcher builds checked debug binary NIL and accepts only a complete
report from that successful invocation. It compares the consumed bytes
with current disk digests, checks file metadata and relocates probes
before sending the existing reload packet. A failed compiler invocation
can request editor diagnostics and expand the watch set, but can never
advance the VM. Compatible globals, reruns and the runtime ABI are
unchanged.

## Tradeoffs

The default still analyzes test bodies and uses editor source limits.
The opt-in route uses production test pruning and compilation limits.
Individual graph edits may also run editor checks. This saves one
compiler invocation per successful watcher build. It does not cache
a previous graph or reduce the cost of rendering a frame.

## Verification

```sh
./djinn setup --offline
./djinn package --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure -R 'nilbuild.analysis-dependencies|hive.live-session'
```

Check text imports, preprocessing, binary libraries, edited graph
offsets, invalid reports, concurrent saves and recovery after bad edits.
In Stillwater, run `python3 -IB tools/verify_live.py --djinn --production`
with the extracted SDK to exercise the cross-language call graph.

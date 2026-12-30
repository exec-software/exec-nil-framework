# NIL-0216: Trace generated graph operations to their builders

**Status** Implemented in the Hivemind unit and packaged through Djinn.

## Problem

When a profiler reports a hot graph node, the next edit often belongs
in a Python helper that produced many nodes. A regenerated function can
reuse the old IDs. A line-based comparison can also count moving a
helper as removing and adding the same work.

## Decision

Pin [Hivemind 6134d9b](https://github.com/exec-software/exec-nilf-hive/tree/6134d9b069b8b28714cf655f0139b182fe4824a7)
in the Git tree and Djinn source inventory. Include `origins.py` in
the SDK archive, validator, build dependencies and source unit.

- [Trace trusted builders](https://github.com/exec-software/exec-nilf-hive/blob/6134d9b069b8b28714cf655f0139b182fe4824a7/docs/adr/0011-generator-origins.md)
  with `trace_origins`. Bind exact graph declarations and store a private
  sidecar keyed to the SHA-256 digest of the complete HVB file.
- [Query origins](https://github.com/exec-software/exec-nilf-hive/blob/6134d9b069b8b28714cf655f0139b182fe4824a7/docs/adr/0010-origin-queries.md)
  from a runtime location, node, slice or eager-call review with
  `python3 -m hive ... --origins MAP`. Look up generated IDs in the
  reverse direction with `OriginMap.find`.
- [Attribute VM work](https://github.com/exec-software/exec-nilf-hive/blob/6134d9b069b8b28714cf655f0139b182fe4824a7/docs/adr/0009-origin-profiles.md)
  using checked snapshot digests on full frame reports. Compare lines
  with `group="origin"` or combine lines with `group="helper"`.
  Count each measured site once and report unattributed work separately.

Graph v1 and the runtime protocol remain unchanged. Binary source can
still be compiled, debugged and shipped without a generator or a map.

## Tradeoffs

Tracing and additional profile groups use host resources. Generator
locations can reveal project structure. Save maps separately and keep
them with trusted build artifacts. A graph digest cannot identify a
Python-only line move. Trace again after editing the builder. Helper
comparisons group identical names within the same path and graph function.
Unmatched digests disable the optional views for affected windows.

## Verification

Run `./djinn package --offline` and `./djinn package --offline --all-units`.
Run the `hive.origins`, `hive.origin-queries`, `hive.frame-window`,
`hive.live-profile` and `hive.sdk` tests and the mixed-language suite.
Compare a traced build with the untraced bytes. Check nested and deferred
builders, saved reports, hot reload, stale sidecars and moved helpers.
Use Stillwater to trace the warm motion path and verify every native
stroke across five full animation loops.

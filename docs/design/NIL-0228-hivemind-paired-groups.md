# NIL-0228: Track added and saved work for matching runs

**Status** Implemented in the Hivemind unit and packaged through Djinn.

## Problem

Stillwater moved water placement and drawing into specialized helpers.
Function averages could hide costs that rise on one tick and fall on
another. Even the total for every frame can stay flat if two functions
exchange work. Individual node IDs cannot reliably follow the same
computation across graph regeneration.

## Decision

Pin [Hivemind d3c48a9](https://github.com/exec-software/exec-nilf-hive/tree/d3c48a9eea098a3b47652c6fdb1dd831d7ac8712)
in the framework and its source inventory. Ship
[paired group rankings](https://github.com/exec-software/exec-nilf-hive/blob/d3c48a9eea098a3b47652c6fdb1dd831d7ac8712/docs/adr/0018-paired-group-costs.md)
through the existing Hivemind archive. For `paired=True`, combine sites
within each group on each run and compare matching runs before summing
the magnitudes of increases and decreases separately. Include each
direction's peak run, affected run count, truncated remainder and total.
Keep changes in unattributed work separate.

## Tradeoffs

The extra calculation uses the existing bounded summaries at query
time. It adds no guest work or stored history. The grouping controls
what cancels. A line that moves within the same helper may appear in
both directional origin lists while the helper remains unchanged.
Clients must replay equivalent inputs and check the actual frame count.
Existing net changes and ordinary window queries keep their semantics.

## Verification

Package the SDK and source units with `./djinn package --offline` and
`./djinn package --offline --all-units`. Run `hive.frame-window`,
`hive.live-profile` and `hive.sdk`. Cover cancelling exchanges, moved
lines, peak ties, partial rankings, missing targets and integer counters
above floating-point precision. In Stillwater, compare the same 120
ticks by line and helper and reconcile both views with the total change.

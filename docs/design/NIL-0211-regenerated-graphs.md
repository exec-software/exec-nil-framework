# NIL-0211 — Query regenerated Hivemind graphs

**Status** Implemented in the Hivemind unit and tested through Djinn.

## Problem

Stillwater generates Hivemind from a scene description. Editing a single
operation preserves its ID, but regenerating an entire function may assign
new IDs. Searching for an integer by requesting each node and its users
repeatedly scanned the function. Matching profiles by node number also
obscured the cost of changing a drawing loop.

## Decision

Pin [Hivemind 648799a](https://github.com/exec-software/exec-nilf-hive/tree/648799a375e1097757f320a926b9194eff3acca8)
in the inventory and Git tree together. Ship both additions through the
existing `hive.zip` and `nilprofile` entry points. The language revision,
graph encoding and full capture schemas stay unchanged.

- [Typed queries](https://github.com/exec-software/exec-nilf-hive/blob/648799a375e1097757f320a926b9194eff3acca8/docs/adr/0001-literal-queries.md)
  compare encoded literals within a selected function. A checked edit
  requires exactly one match. CLI queries page integer IDs.
- [Function profiles](https://github.com/exec-software/exec-nilf-hive/blob/648799a375e1097757f320a926b9194eff3acca8/docs/adr/0002-profile-by-function.md)
  group additive site counters by source file and graph function. Keep
  non-graph work visible in a separate subtotal.

## Tradeoffs

A duplicate literal still requires choosing an ID. A function rename
appears as removal and addition in a comparison. Aggregation can hide
opposing changes within one function. The original site and graph views
remain available. Per-site memory peaks cannot be added meaningfully.

## Verification

Run `./djinn package --project hive` and `./djinn package` from the framework
checkout. Verify the source archive includes both unit ADRs and the
packaged tools expose `--find-int` and `--by-function`. Run the
`hive.editor`, `hive.slice`, `hive.profile`, `hive.profile-summary` and
`hive.live-profile` tests in the Djinn build. The tests cover exact types,
ambiguous edits, pagination, changed graph IDs, accounting for host work
and rejection of incomplete captures. Compare the same Stillwater scene
before and after specializing the eleven-pixel loop. The total instruction
delta should equal the change in `box` and the rendered bytes must match.

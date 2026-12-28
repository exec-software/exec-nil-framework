# NIL-0215: Review eager choices and measure live calls

**Status** Implemented in the Hivemind unit and packaged through Djinn.

## Problem

Stillwater computed both possible colors of every water fleck. A function
profile showed the work in the blend routine. It did not identify the
choice consuming those results or count how often a particular caller
reached that routine over a sequence of ticks. Rebuilding the graph
renumbered hundreds of nodes, obscuring the scope of the change.

## Decision

Pin [Hivemind 45b0a14](https://github.com/exec-software/exec-nilf-hive/tree/45b0a147f3f339c33557b9172a8e2228a9c60c0e)
in both the Git tree and the source inventory. Ship the following APIs
through the existing SDK archive, keeping the graph format and VM
protocol unchanged.

- [Review calls and check an edit](https://github.com/exec-software/exec-nilf-hive/blob/45b0a147f3f339c33557b9172a8e2228a9c60c0e/docs/adr/0008-review-eager-calls.md)
  with `Source.eager_calls`, the CLI flag `--eager-calls` and exact
  comparisons outside named graph bodies using `Source.same_except`.
- [Make lazy choices explicit](https://github.com/exec-software/exec-nilf-hive/blob/45b0a147f3f339c33557b9172a8e2228a9c60c0e/docs/adr/0007-lazy-value-choices.md)
  with `condition.choose(yes_fn, no_fn)`. Keep `select` eager. Diagnose
  a callable where a value was expected and the converse.
- [Measure dispatches](https://github.com/exec-software/exec-nilf-hive/blob/45b0a147f3f339c33557b9172a8e2228a9c60c0e/docs/adr/0006-frame-call-targets.md)
  by file, caller and target spelling over the existing bounded live
  window. Compare mean calls per run across an accepted reload.

## Tradeoffs

Static use of a result cannot prove a call is safe to skip. An author
must review effects and faults before changing evaluation order. Matching
surrounding bytes does not verify external dependencies or runtime state.
Target spellings may group several implementations. Additional target
entries count toward the existing history limits.

## Verification

Package with `./djinn package --offline` and `./djinn package --offline --all-units`.
Run the `hive.choices`, `hive.eager-calls`, `hive.diff`, `hive.frame-window`,
`hive.live-profile` and `hive.sdk` tests. Check mixed Ny and Matrix calls
and both inline forms. In Stillwater compare the native stroke stream
for all five views and compare 120 warm ticks on each side of a live
graph change with the prepared foreground held constant.

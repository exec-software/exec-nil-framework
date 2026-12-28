# NIL-0195: Check the same component list before every framework build

**Status:** Implemented for source initialization, SDK evidence, published
pin checks and direct CMake configuration.

## Problem

The launcher checked for an array called `units` anywhere in the root
project. A misplaced list could pass. The native SDK helpers and the
published pin check did not read the root project at all. A contributor
could update Git and the inventory while Djinn still built a different
component set. A direct CMake configure of a partial clone then failed
one missing input at a time.

## Decision

Extend the [first-run checks](NIL-0190-first-run.md) so the same pin
validator reads the root project's direct `build.units` array. Require
one entry per registered mount. Reject duplicate lists, missing mounts
and a list under another object. Local builds read the working project
and index. The publication check reads the project, inventory and Git
links from the requested commit before fetching any unit. A change to
the root project also triggers that workflow.

Keep historical comparisons useful. Every selected source directory
must contribute at least one comparable file after exclusions. Report
the total so a change of scope is visible.

A direct CMake configure checks required source inputs before detecting
the compiler. It lists missing inputs together and prints the initializer
command. It checks optional tools only when enabled and never fetches
sources or runs Git.

## Tradeoffs

The bootstrap recognizes the simple declarations used in these project
files. Djinn remains responsible for the complete NILData grammar. New
build units need a registry entry and a project declaration. CMake can
configure a prepared source tree offline, but finding files alone cannot
verify a release. SDK builds still require clean, pinned components.

## Verification

Run the local regression tests from the framework root.

```sh
python3 -B -m unittest discover -s tests -p 'test_nilf_*.py'
python3 -I tests/tools/source_unit_checkout.py --cmake cmake
python3 -I -B scripts/nilf_units.py verify
```

The fixtures exercise a misplaced or stale list, a clean SDK checkout with
the wrong build inputs, two revisions with different project files, an
empty historical projection, a partial clone and optional tools. With
network access, run `python3 -I -B scripts/check_unit_drift.py --pinned`
to check the published revisions. On a full checkout of the first split,
adding `--rev 10154fb` compares 660 historical files across 21 units.

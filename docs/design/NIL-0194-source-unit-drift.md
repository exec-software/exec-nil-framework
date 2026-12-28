# NIL-0194: Check source units across the repository split

- **Status:** Implemented in the framework drift checker.
- **Scope:** The framework Git tree, its source unit inventory and the published unit repositories.

## Context

Before the split the framework stored files under each unit path. Git now
records each unit as a single entry with mode `160000`, called a gitlink.
Looking for paths below that entry let the drift checker report success
after comparing zero files.

## Decision

Read the tree selected by `--rev` without checking out its submodules.
Compare its gitlink paths and commit IDs with the selected
[inventory](../../nilf.units.json). A full check covers every mount.
`--only` limits the check to a named unit and rejects unknown names.

Fetch each selected repository's default branch tip and compare its
commit ID with the pin. With `--pinned`, fetch the recorded commit
directly so a subsequent branch advance does not invalidate a published
generation. Neither mode updates the framework or its child checkouts.

For a revision before the split, use the inventory as the list of source
directories. Compare their files with the corresponding child trees,
retaining the original kit and [transform](../../nilf.projection.json)
exemptions. Every selected directory must supply at least one comparable
file. A comparison failure identifies the unit or file involved.

## Tradeoffs

Commit identity includes changes to a child's guide or packaging even
when its compiler inputs are unchanged. This makes such changes visible
for review. Pin availability and default branch currency are different
questions. Both require access to the published repositories. Verifying
a pin does not qualify an SDK or test the mounted working copy.

## Verification

From the framework root, run the offline tests and both live checks.

```sh
python3 -I tests/tools/source_unit_drift.py
python3 -I scripts/check_unit_drift.py --pinned
python3 -I scripts/check_unit_drift.py
```

The [offline tests](../../tests/tools/source_unit_drift.py) use temporary
repositories to check a branch advance, an unavailable pin, a mismatched
gitlink, an unknown unit and historical file comparisons. A live check
of the split framework reports the number of gitlinks compared. To test
an older revision, pass `--rev` and its matching `--manifest` and
`--transforms` files.

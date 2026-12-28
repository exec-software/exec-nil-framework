# NIL-0191: Check pinned source units

- **Status:** Implemented for the split framework and historical source trees.
- **Scope:** The framework inventory, Git submodules, Djinn build inputs and source unit workflow.

## Problem

After the source split, Git lists a unit such as `nilcompiler` as a single
entry with mode `160000`. The original checker searched the parent tree for
files starting with `nilcompiler/`. It reported 21 clean units on the first
split revision even though it compared zero files. Checking out submodules
does not change the parent tree that Git reports.

## Decision

Check the revision's complete set of Git links against `nilf.units.json`,
the paths in `djinn.nilf.nildata` and the repository, path, URL and branch
in `.gitmodules`. These checks run before any unit lookup. A unit name
selects a repository in the Execute Software GitHub organization. The
checker constructs the URL from that name and never fetches a URL from
the proposed Git configuration.

Compare the unit commit and the contents of its `version` file in three modes.

- Push and pull request checks use `--pinned` to fetch the exact published
  commits. They run even when a change touches only a Git link.
- The scheduled check compares each unit's `main` tip with the framework
  pin. A new unit release can trigger a review without blocking builds of
  earlier pinned revisions. Neither mode updates the pins.
- `--local` checks the initialized unit HEADs offline. It inspects committed
  objects, so ordinary worktree edits do not change this result.

For a revision before the split, compare projected files with their unit
copies, retaining kit and transform exclusions. A unit with no comparable
files fails. Revisions that predate the inventory use the supplied checkout's
manifest and projection rules. Use `--manifest` and `--transforms` to select
the corresponding records when replaying an older import.

The component guides call `python3 scripts/nilf_units.py verify` from the
parent. Restore that command as the offline mode of the same checker.
[The checkout decision](NIL-0190-materialize-pinned-source-units.md)
covers recursive initialization. CMake reports any missing build inputs
in one diagnostic, including a partially fetched tree with a compiler but
no runtime. Optional development tools are checked only when requested.

The root Djinn inspection also flagged a literal connection string in an
isolated PostgreSQL test. Generate a synthetic redaction marker on each
run. Keep the exact error assertions and the loopback-only test peer.
This lets the regular Djinn audit run with its normal settings. Ignore the
local Djinn build directory so configuring cannot dirty SDK provenance.

## Tradeoffs

Publication checks need network access and an available unit repository.
A unit may advance without changing its library sources, so a scheduled
alert can also identify a documentation-only update. The local check is
fast but cannot demonstrate that another machine can fetch the pin.
The bootstrap reads the simple string list used for Djinn's `build.units`
before compiling any framework tools. It leaves full project validation to
Djinn.

## Verification

Run these commands from the framework root. Only the last two contact
GitHub.

```sh
python3 -I tests/tools/source_unit_drift.py
python3 -I tests/tools/source_unit_checkout.py --cmake cmake
python3 scripts/nilf_units.py verify
python3 -I scripts/check_unit_drift.py --local
python3 -I scripts/check_unit_drift.py --pinned
python3 -I scripts/check_unit_drift.py
```

The offline tests create temporary Git repositories and exercise an
independent release, wrong pins, mismatched metadata and a historical
projection with no source files. Use `--only framework/nilcheck` to limit
unit lookups while retaining the full layout check. On a full clone with
the original split pins initialized, `--rev 10154fb --local` compares
660 source files across 21 units.

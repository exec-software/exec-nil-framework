# NIL-0195: Assemble the pinned framework on first use

**Status:** Implemented in the framework launcher and SDK checks.

## Problem

The split into independently versioned repositories left a plain clone
with empty component directories. Djinn needs a readable project in each
mount before it can inspect or build the framework. An empty checkout
can still have a clean Git status. Following the latest branch of each
component would also let a compiler, interpreter and library from different
releases enter one SDK.

## Decision

Use a small project launcher before the pinned Execute CMake driver. Check
the approved repositories, Git submodule declarations, index gitlinks,
`nilf.units.json` and Djinn mount list. Inspect populated mounts before
fetching missing ones. Require each checkout to be clean at its selected
commit and to declare the recorded name and version. Cache the verified
Execute checkout by revision outside the framework. Default to building
the toolchain and make offline use explicit.

Keep the SDK builder responsible for qualification. Native builds and
evidence collection verify the component inputs without fetching them.
Most hosted jobs use the recursive checkout from
[NIL-0190](NIL-0190-materialize-pinned-source-units.md). The Linux
LLVM-off job starts with an empty cache and no components so it can
exercise the same first run as a developer. Use the include-safe pins from
[NIL-0194](NIL-0194-pin-include-safe-source-units.md) for the linker,
debugger and agent. Review checks verify
the published pins, while the daily comparison reports branch movement
without changing what developers build. Legacy projections remain available
for historical snapshots.

Export the selected commits through private Git indexes for source
packaging. Use each unit's declared files and release identity. Stage
generated SDK links, builds and component archives under the framework's
ignored Djinn directory. This keeps even units without build ignore rules
clean on a second run.

## Tradeoffs

The first build needs Git and access to the published repositories unless
the exact inputs are already present. Checking every mount adds work to
incremental builds. A new component requires a registry entry alongside
the Git and Djinn declarations. Developers can use native component build
tools for local edits before selecting the resulting release in the parent.
The pinned Djinn executable currently targets x86-64 Linux. Other hosts
use the portable initializer and their native build tools.

## Verification

Start with a non-recursive clone and an empty cache. Run `./djinn` and
`./djinn --offline`. Confirm that `git status --porcelain` stays empty,
then run `./djinn ci` and `./djinn sdk`. Follow the
[packaging guide](../djinn.md#ship-one-component) to compare a single
archive with the same component from the complete set. Verify that a
changed or unpinned unit blocks dispatch without altering its contents.

```sh
python3 -B -m unittest discover -s tests -p 'test_nilf_*.py'
python3 -I -B scripts/check_unit_drift.py --pinned
```

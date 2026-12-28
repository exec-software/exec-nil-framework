# NIL-0199: Verify history and file modes when recovering the source split

**Status:** Implemented in the framework, compiler and affected source units.

## Problem

A source split can preserve the last monolithic tree and still miss accepted
work. [Matrix shell support](https://github.com/exec-software/exec-nilf/pull/16)
landed on a branch after its earlier contents had reached the default branch.
The final monolith lacked the submission commands. Separately, three scripts
kept their contents but lost their executable bits during extraction.
A blob-only comparison reported no content change for those scripts.

## Decision

Compare accepted review heads with the default branch, then inspect the tree
and both parents of each missing merge. Check replacement commits for the
same changes. For a split parent, expand each recorded Git link at its exact
revision before comparing the old paths. Compare Git modes as well as object
IDs. Check generated files against the declared transforms and read changed
guides in both trees.

Restore the [Matrix submission profile](NIL-0018-matrix-shell-profile.md)
using the current compiler's lexical scopes and the original acceptance tests.
Keep the parent tests, manual and samples together. Ship the compiler sources
in their unit and record its commit in both the Git link and the inventory.
Keep the library assertion path fix in the same compiler revision. Restore
executable scripts and current guide content in their owning units.

The repository policy scan prunes the root Djinn output directory before
walking it. During parallel testing, Djinn's temporary fixture directories
can disappear between enumeration and inspection. Keep checking adjacent
configuration files and same-named directories in source trees. Unreadable
source files and directories remain errors.

## Tradeoffs

An ancestry check cannot establish runtime behavior. A tree comparison
cannot find work missing before the snapshot. Running both checks takes
longer and requires the old history. Some changes, including new packaging
instructions, need a human assessment. Leave abandoned prototypes and active
feature branches separate from the recovery.

## Verification

From a clean recursive checkout, verify the historical ancestry, the public
pins and the executable modes. Run the drift regression, build with Djinn
and exercise the hosted shell and packaged library checks.

```sh
git merge-base --is-ancestor 83c4e65 HEAD
python3 scripts/check_unit_drift.py --pinned
python3 -B tests/repository_policy_tests.py
python3 -B -m unittest discover -s tests -p 'test_nilf_*.py'
test -x framework/nilcheck/scripts/build.sh
test -x goblin/scripts/build.sh
test -x goblin/scripts/test.sh
./djinn build
ctest --test-dir .execute/djinn-void/cmake -L shell --no-tests=error --output-on-failure
ctest --test-dir .execute/djinn-void/cmake -R '^nil[.]library-assertion-paths$' --no-tests=error --output-on-failure
```

See the [recovery notebook](../../notebook/2026-12-28-mainline-recovery.md)
for the original comparison and the remaining scope of the shell.

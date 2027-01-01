# NIL-0332: Use physical workspaces for hosted fixture output

**Status** Implemented in the development checks.

## Problem

macOS can report a temporary directory through `/var` while its physical
parent is `/private/var`. Five Hive tests passed this alias into APIs that
require a real output directory. On Linux, putting a symlink in `TMPDIR`
reproduced all five failures. The bundle entry test ran out of its two-minute
aggregate budget on Apple Silicon with no indication of the last project
build it had reached.

## Decision

Resolve the test-owned temporary root once, before constructing filenames
for execution, replay and publication. Keep checks on paths supplied by
applications, including negative tests for symlinks. Resolve the bundle
workspace in the same way. Mark each language and project phase in the
test log with command counts and report elapsed time. Allow six minutes
for the whole bundle case on Apple hosts. Keep its 45-second limit on
each subprocess and the shorter aggregate limit on other platforms.

## Tradeoffs

The expanded budget can delay reporting a slow aggregate run. The phase
markers distinguish repeated slow launches from an individual stalled
tool. A Linux test using an alias exercises path handling but cannot
establish Apple filesystem locking, AppKit behavior or native performance.

## Verification

With a testing-enabled Djinn build, run these checks with a disposable
alias. The same cases must pass with the ordinary temporary directory.

```sh
(
  work=$(mktemp -d) || exit 1
  trap 'rm -rf "$work"' EXIT
  mkdir "$work/real directory"
  ln -s "$work/real directory" "$work/alias"
  TMPDIR="$work/alias" ctest --test-dir .execute/djinn-void/cmake \
    --no-tests=error --output-on-failure \
    -R '^(nil\.bundle-entry|hive\.(scratchpad-execution|live|live-output|live-session|live-rerun))$'
)
```

Check the bundle phase timings in the Intel and Apple Silicon SDK logs.
The [Hive journal decision](NIL-0331-hive-journal-locks.md)
covers independent SQLite transaction failures on the same runners.

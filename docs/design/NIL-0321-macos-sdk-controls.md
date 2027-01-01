# NIL-0321: Check SDK evidence against its physical workspace

**Status** Implemented in the development SDK controls.

## Problem

The Apple Silicon staging job stopped before compilation. macOS can
spell the temporary directory under `/var/folders` while the physical
path begins with `/private/var/folders`. The qualification driver resolves
the output directory and the retention helper resolves the source root.
The controls used the original spelling for an equality assertion and
for two simulated file metadata responses. Both responses missed the
entry the helper actually inspected.

## Decision

Compare the requested output's physical directory with the execution
parent. Build the simulated link and Windows reparse paths from the
resolved workspace root. Leave the final entry unresolved so the test
still exercises the helper's `lstat` check. Add a POSIX fixture with a
real directory alias above the workspace and a real link inside it.
The latter must prevent publication and leave the source bytes intact.

## Tradeoffs

The controls depend on the driver's existing physical path contract.
An alias above the workspace is allowed. Entries inside it must pass
the unchanged retention checks. Windows still exercises both simulated
metadata responses without requiring permission to create links. The
real-link fixture runs on POSIX hosts.

## Verification

On a POSIX host, use fresh directories for both spellings.

```sh
root="$(mktemp -d)"
mkdir "$root/physical"
ln -s "$root/physical" "$root/alias"
for parent in physical alias; do
  TMPDIR="$root/$parent" python3 -B tests/sdk_consumer_routes_tests.py -v || exit 1
done
```

Both invocations must pass. The old controls fail three assertions
through the alias. Run the other five suites in the macOS development
SDK workflow's staging step with each parent as well. These checks
exercise the evidence harness. The native SDK build and execution
campaign still require their own successful runs.

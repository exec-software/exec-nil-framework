# NIL-0179: Allow for the first macOS project build

**Status** Implemented December 28, 2026.

## Problem

The first real VM build in `nilbuild.project-contract` can reach the
180-second deadline on hosted Intel Macs. A [successful run](https://github.com/exec-software/exec-nilf/actions/runs/52412618512/job/162128146681)
spent 166.537 seconds on its first build and about 30–37 seconds on later
VM builds. The whole contract took 752.74 seconds. [Another run](https://github.com/exec-software/exec-nilf/actions/runs/52416023674/job/162139898661)
timed out after the compiler reported emitting the bundle. Darwin reads
the full loaded images and shared cache when checking build inputs.
The timings are consistent with variable cold I/O.

## Decision

Allow 300 seconds for the first Darwin VM build in the mixed project
contract. Keep the 180-second limit for later Darwin VM builds and the
existing 300 seconds for native builds. Give this test alone 1,080
seconds under CTest on Apple hosts. Keep the existing 1,750-second
workflow limit for the six SDK checks. Preserve input validation,
diagnostic output, assertions and the normal build driver.

## Tradeoffs

A stalled first build can take two extra minutes to report. The
per-command elapsed times remain visible so repeated slow builds can
be distinguished from initial filesystem work. This changes no SDK
behavior or deadline on other operating systems.

## Verification

Run `ctest --test-dir build/application -V -R '^nilbuild[.]project-contract$'`
on both hosted Mac architectures. Check the first build logs a 300-second
limit, the next VM build uses 180 and the six SDK contracts complete
without skips. Inspect the CTest inventory for the unchanged 900-second
Apple feature-project limit. On Linux the mixed contract still has 180
seconds overall and uses the ordinary 45-second build deadline.

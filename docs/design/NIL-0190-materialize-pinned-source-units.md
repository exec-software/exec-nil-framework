# NIL-0190: Materialize pinned source units before building

**Status:** Proposed for framework source checkout and hosted build jobs.

## Problem

The framework pins compiler, runtime and tool sources as Git submodules.
A checkout without submodules leaves their CMake sources absent. Hosted
source validation, notebook validation and web runtime checks failed at
configuration after the split. Filtered workflows can also miss a pin update
when their path filters only match files inside the source unit.

## Decision

Have each hosted job that builds the SDK or framework explicitly check out
submodules recursively. The editor extension job also needs its source unit. Include the gitlink path in filtered jobs that already
watch a source unit. Document the recursive clone and update commands, and
give a direct diagnostic when the compiler unit is absent at configuration.

Recursive checkout adds a network step to source builds and uses the commits
pinned by the framework. Jobs that only inspect the parent Git history still use the parent checkout. The build itself
stays offline, so prepared source trees can be built without invoking Git.
Source mount paths and the installed SDK layout stay stable.

## Verification

Clone the framework with `--recurse-submodules`. Check that
`git submodule status --recursive` shows all units at their pinned revisions
and configure with `cmake -S . -B build -DNIL_ENABLE_LLVM=OFF`.
Configure a plain clone and check that CMake prints the submodule update
command. Confirm that the source-validation jobs configure from their
checkout and that filtered jobs list both the gitlink and child paths.

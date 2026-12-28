# NIL-0210: Verify Djinn archives against the pinned source

**Status:** Implemented for individual and all-unit source packages.

## Problem

All 21 source packages built successfully even though the linker archive
omitted a file required by CMake and the test runner lacked its Hivemind
fixture. The editor source package also lacked its VSIX selection rules.
The files were present in Git. The package manifests selected fewer inputs,
so checking the checkout alone missed the omissions.

## Decision

After Djinn builds each component, stream its archive and compare it with
the pinned Git tree. Expect one regular file per tracked path except for
the root Git ignore file and GitHub metadata. Check the label, names, file
modes and contents before moving any archive to the output directory.
Use Git blob IDs for identity and retain SHA-256 for the archive digest.

Exercise this path in the clean first-run CI job. A failed check leaves
the preceding package set available for diagnosis and local development.

## Tradeoffs

The launcher reads every file in each archive once more. A new tracked file
must be included in its unit package or reviewed as an explicit exception.
This rule applies to component source packages. Installed SDKs and VSIX
extensions have their own file lists.

## Verification

Run the launcher tests and build all source packages from a pinned checkout.

```sh
python3 -B -m unittest discover -s tests -p 'test_nilf_djinn.py'
./djinn setup
./djinn package --offline --all-units
```

The test driver omits, modifies, changes the mode of and duplicates a file.
Each case must fail while preserving the earlier verified package. To review
the original omissions, compare the linker and niltest archives with the
source files named by their CMake build and test declarations.

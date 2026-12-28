# NIL-0194: Pin include-safe source units

**Status:** Framework integration.

## Problem

After the repository split, the linker, debugger and agent C++ targets could
search package roots before the C++ standard library. A package's release
metadata named `version` shadowed libc++'s `<version>` header. The hosted macOS
runtime build reported the metadata as invalid C++.

## Decision

Advance the framework's source unit entries and Git links together to the
three revisions that remove the package roots from C++ header search.
Keep the source mounts, package versions and all other source revisions.

The source-unit check compares gitlinks against the inventory directly.
Its historical projected-source mode still compares individual files.
A newer component branch is visible without changing the framework pin.

The PostgreSQL redaction tests use Djinn's explicit dummy password marker
for their rejected options and owned loopback fixtures. The checks still
assert that connection failures return exactly the redacted error.

## Tradeoffs

The framework now depends on three coordinated component changes. Retaining
the package version files gives Djinn and the release tooling the same
identity metadata, while dedicated include paths preserve header lookup.

## Verification

Compare the three `nilf.units.json` revisions with the gitlinks at the same
paths. Run `djinn check` from the framework root and build the three units
through Djinn. Confirm the generated compile commands do not add a package
root that contains a case-insensitive `version` file. Run the affected
runtime and application jobs in the hosted macOS matrix.

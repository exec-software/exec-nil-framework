# NIL-0181: Version framework source units independently

- **Status:** Implemented for source integration and local packaging
- **Scope:** Component ownership, documentation and SDK assembly

## Context

A downstream application needs to select a specific tool or library without
making every project inherit one release number. The compiler, hosted runtime,
front ends and VM share source contracts. The SDK must remain testable as a
whole, including offline consumers.

## Decision

Keep NIL Framework as the integration repository. Mount [each unit](../source-units.md#repository-map)
at its existing source path. Select exact commits in Git and record their
names, revisions and rolling Execute versions in `nilf.units.json`. The
[Djinn project](../../djinn.nil-framework.nildata) lists those mounts. A
component’s project lists its source package inputs. The framework keeps its
native product version in `VERSION`.

Keep the hosted runtime and front ends with the compiler because they share
its core. The freestanding runtime has its own archive and source unit. Keep
the shared CMake graph, language references, system tests, SDK qualification
and release policy in the framework. Editor packages keep their own versions.

A unit owns its technical guides and engineering notes. Keep short routing
pages at published manual paths and assemble the offline manual from pinned
files using the [guide map](../unit-guides.json). Cross-project decisions
stay in the framework.

## Tradeoffs

Separate reviews allow independent delivery and rollback. They require more
checkouts and a framework pin change to adopt a new version. Ordinary source
archives omit submodule contents. Build from an initialized Git checkout.
Component archives can be inspected alone. The framework supplies their
integrated build context. SDK consumers retain the same bootstrap contract.

The framework revision binds the selected commits. Qualification checks
each unit for a clean checkout and matching version before using that
identity. Save local work on a branch before changing any revision.

Platform checks watch the inventory and exact gitlink paths. A pin update
changes a single index entry, so a workflow matching only paths below the
former directory would miss the change. Use the host’s configured Python
command to initialize the checkout.

## Verification

Follow [the checkout and upgrade procedure](../source-units.md). Run
`python3 -B -m unittest discover -s tests -p 'test_nilf_*.py'`, verify all
pins, build the manual and run CTest. Compare a standalone source package
with one from the pinned checkout using [Djinn](../djinn.md). Confirm that
a different revision, edited source or missing mount blocks qualification.

## Release staging

Compare release tags against the product version prefixed with `v`. Keep
the bare number in native filenames. Before assembly, verify the mounted
sources again. Pass the assembler’s flat output to the release job and
verify the Linux checksums before combining platform files. Include the
framework’s source inventory with the release metadata and checksum the
final files after writing provenance. Preserve the tag and qualification
gates. Component tags cannot trigger the framework’s release workflow.

Use a temporary directory to test the version gate with matching and
mismatched tags. Exercise staging with sample files and confirm that
`sha256sum -c SHA256SUMS` succeeds and a missing input stops assembly.

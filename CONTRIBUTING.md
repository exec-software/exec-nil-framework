# Contributing to NIL Framework

Ny and Matrix are separate frontends over one compiler framework. Changes to
shared behavior belong in the common semantic/runtime layer where practical;
changes to surface syntax belong in the corresponding frontend.

## Source units

[Assemble the checkout](docs/getting-started/index.md#assemble-the-source-tree)
before configuring CMake. Use the [inventory](nilf.units.json) to find
the repository that owns a mount, for example `exec-nilf-compiler` for
`nilcompiler/`. Make the source change and its decision record there.
Once the revision is published, update the submodule commit and matching
version and commit in the parent inventory in one review. If adding or
renaming a unit, update `.gitmodules` and `djinn.nilf.nildata` as well.

Keep shared build rules, cross-language tests and the SDK manual here.
Record decisions that affect how units work together in the framework
design index. After committing a pin update, run
`python3 scripts/nilf_units.py verify` and
`python3 -I scripts/check_unit_drift.py --pinned` before submitting it.
The older projection and reconciliation scripts describe the pre-split tree.

## Local workflow

1. Build and run the checks described in [the SDK build instructions](readme.md#build-the-sdk).
2. Add a focused reproducer for a language/runtime change. Exercise both
   frontends when the shared behavior is affected, and the relevant interpreter,
   bundle, JIT, AOT, assembler/linker, or debugger routes.
3. Keep generated artifacts under ignored `build` directories. Do not commit
   SDK generations, binaries, local editor state, credentials, or test databases.
4. Update the public documentation when behavior changes. Record confirmed
   language/library friction in the [findings document](matrix/docs/next-version-findings.md).
5. Run `git diff --check` and the affected tests before submitting a change.

For editor work, use `npm ci` and `npm test` under `vscode`. `npm run test:host`
requires a local VS Code installation and exercises the actual extension host.
SDK packaging is a separate validation step; its source identity must match the
commit being qualified.

## Decisions and scope

Use the [design index](docs/design/README.md) for new architectural records:
`NIL-` covers shared infrastructure, `NY-` covers Ny-only behavior, and `MAT-`
covers Matrix-only behavior. Preserve existing decision numbers and link
superseding decisions rather than silently changing their meaning.

Experimental code belongs in clearly marked experimental areas. Compilation
alone does not establish runtime support. Document platform and API boundaries
with the evidence actually available, and avoid widening a release claim merely
because a new declaration or test exists.

## Licensing and attribution

First-party contributions are made under the repository's [MIT License](LICENSE).
Retain existing copyright and third-party notices. Document the origin and
license of any added dependency or copied third-party source.

Original and community contributors are recognized in
[CONTRIBUTORS.md](CONTRIBUTORS.md). You may add your preferred name to the
community section when submitting a contribution.

Stable version tags and distribution publication require the
[release qualification process](docs/release/v1-profile.md#qualification-and-publication).
Ordinary source contributions do not change the product version or publish a
release.

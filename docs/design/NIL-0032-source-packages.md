# NIL-0032: Source packages

**Status:** implemented in `nilbuild` for source packages; native package
artifacts are not part of this profile.

## Goal

A project should be able to use code that lives in another repository by
naming it, without copying it in or configuring import paths by hand, and two
builds of the same project should compile the same package code. This covers
the first three milestones of the [nypm proposal](nypm.md): a manifest and
lock file, deterministic local resolution, and one interface to the compiler.

## Decisions

- **Packages live in git.** A project lists each package by name, git location
  and exactly one of a tag or a full commit. There is no registry; a registry
  can later map names to these same locations.
- **A lock file fixes the commit.** The first resolution writes
  `nil.lock.nildata` beside the project manifest with each package's commit
  and a digest of its files. Later builds use the locked commit even if the tag
  has moved; `nilbuild fetch --update` resolves every package again. Projects
  commit the lock file.
- **The digest is checked on every use.** Packages are stored once per commit in
  a shared cache. A cached copy whose files no longer match the lock is refused
  instead of compiled.
- **Resolution runs no package code.** Packages are source: resolving one only
  downloads files and reads its NILData manifest. Git runs with the external and
  file-descriptor transports disabled and without a terminal for credential
  prompts. A package may not contain symbolic links or submodules, and its
  import paths must stay inside it.
- **One revision of each package.** Packages may depend on packages. If two
  requests for one name disagree on location or revision, resolution stops and
  names both; there is no version-range solver yet.
- **Project modules win.** Package import roots come after the project's own
  roots, so a project module shadows a package module of the same name.
- **Unencrypted locations are refused.** Remote packages use HTTPS or SSH.
  Local repositories (paths or `file://` URLs) serve development and tests; only
  a project manifest may use a bare path, which resolves against that manifest.

## Not in this profile

Native artifacts and build steps, version ranges, a registry, publishing,
signatures and an offline mode beyond the cache are future work. A package that
needs a native library must still document how to build and configure it.

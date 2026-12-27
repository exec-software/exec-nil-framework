# Working with NIL Framework source units

A framework commit selects a complete set of source revisions. Each of the
18 components is a Git submodule at its usual source path, so an initialized
checkout still builds from the framework root. The framework owns integration
tests, SDK packaging, shared language documentation, examples, and the
`ny/` and `matrix/` trees.

If you already use a built SDK, the source split requires no change to your
application or its import paths. If you build from source, start with the
pinned revisions below. [NIL-0181](design/NIL-0181-version-framework-source-units.md)
records the ownership and versioning decision.

## Get the pinned sources

```sh
git clone --filter=blob:none https://github.com/exec-software/exec-nilf.git
cd exec-nilf
python3 scripts/nilf_units.py list
python3 scripts/nilf_units.py init
python3 scripts/nilf_units.py verify
```

`list` prints the repository, rolling version, full Git revision and checkout
path for each unit. It works before downloading component contents. `init`
checks the registered sources and fetches missing units over HTTPS. `verify`
checks the local files without fetching. A complete checkout prints
`Verified 18 NIL source units.`

A recursive Git clone also populates the components. Run `verify` afterward.
An archive containing just the framework omits the files at the submodule
paths. For an offline SDK build, prepare and verify the Git checkout with all
its components and build dependencies before disconnecting.

## Update an existing checkout

If `origin` points to the former `exec-software/exec-nil-framework` repository
over HTTPS, update its URL from the checkout root. You can keep the directory
name and your existing SDK paths. Leave fork remotes in place.

```sh
git remote set-url origin https://github.com/exec-software/exec-nilf.git
```

Before moving the framework or any component to a new revision, inspect local
work. A detached HEAD is normal for a pinned submodule. If you made changes
there, create a branch in that component and save the work before switching.
Save any framework changes separately.

```sh
git status --short --ignore-submodules=none
git submodule status
```

From a clean checkout on the framework’s `master` branch, fast-forward to the
desired framework revision. Inspect the new selection before updating the
component directories.

```sh
git pull --ff-only --no-recurse-submodules
python3 scripts/nilf_units.py list
git submodule update --init --checkout
python3 scripts/nilf_units.py verify
```

For a release or another reviewed framework commit, check out that revision
instead of pulling. Use the instructions shipped with that revision if it
predates the split. To preserve an older checkout unchanged, use a separate
clone for the new layout.

`init` deliberately rejects an already populated unit at a different revision.
When `git submodule status` shows `+`, inspect that component’s status and
history before selecting the pin. A `-` marks an uninitialized component and
`U` indicates a merge conflict. Resolve conflicting framework pins and
inventory entries together. Avoid `git submodule update --remote` for a
reproducible build because it follows branch tips.

## Repository map

Each checkout path is relative to the framework root. The repository links
open the current component projects. Use `list` to identify the exact sources
selected by your checkout.

| Checkout path | Repository | Responsibility |
| --- | --- | --- |
| `nilcompiler` | [NIL Compiler](https://github.com/exec-software/exec-nilf-compiler) | Compile Ny and Matrix programs into NIL bytecode and native code. |
| `nilassembler` | [NIL Assembler](https://github.com/exec-software/exec-nilf-assembler) | Assemble NIL input and emit native objects through the framework toolchain. |
| `nilinterpreter` | [NIL Interpreter](https://github.com/exec-software/exec-nilf-interpreter) | Run NIL bytecode using the same virtual machine as the compiler. |
| `nillinker` | [NIL Linker](https://github.com/exec-software/exec-nilf-linker) | Link native object files with the NIL runtime and host libraries. |
| `nildebugger` | [NIL Debugger](https://github.com/exec-software/exec-nilf-debugger) | Debug Ny and Matrix programs through the command line and Debug Adapter Protocol. |
| `nillsp` | [NIL Language Server](https://github.com/exec-software/exec-nilf-lsp) | Provide editor diagnostics and language services for Ny and Matrix. |
| `nilbuild` | [NIL Build](https://github.com/exec-software/exec-nilf-build) | Build and run projects described by NIL project manifests. |
| `niltest` | [NIL Test](https://github.com/exec-software/exec-nilf-test) | Discover and run tests in Ny and Matrix projects. |
| `nilagent` | [NIL Agent](https://github.com/exec-software/exec-nilf-agent) | Coordinate local development sessions and application reloads. |
| `nilschema` | [NIL Schema](https://github.com/exec-software/exec-nilf-schema) | Find and copy Ny source files marked `@schema`. |
| `nilstd` | [NIL Standard Library](https://github.com/exec-software/exec-nilf-std) | Use shared collections, text, I/O and platform APIs from Ny and Matrix. |
| `nilruntime-freestanding` | [NIL Freestanding Runtime](https://github.com/exec-software/exec-nilf-runtime-freestanding) | Link NIL programs for targets that run without a host operating system. |
| `aperture` | [Aperture](https://github.com/exec-software/exec-nilf-aperture) | Trace memory activity in interpreted and native NIL applications. |
| `framework/nilcheck` | [NIL Check](https://github.com/exec-software/exec-nilf-check) | Check NIL source trees against language profiles and coding standards. |
| `goblin` | [Goblin](https://github.com/exec-software/exec-nilf-goblin) | Parse Goblin scripts and inspect their syntax trees. |
| `sdkinstaller` | [NIL SDK Installer](https://github.com/exec-software/exec-nilf-sdk-installer) | Describe and select workloads for a modular NIL SDK installation. |
| `vscode` | [NIL for Visual Studio Code](https://github.com/exec-software/exec-nilf-vscode) | Edit, build and debug Ny and Matrix projects in Visual Studio Code. |
| `nilaix` | [NIL AIX](https://github.com/exec-software/exec-nilf-aix) | Explore user interfaces and editor integrations built with Ny and native platform bindings. |

## Versions and lifecycle

The framework records three pieces of information about each component.

- [`.gitmodules`](../.gitmodules) maps each checkout path to its public
  repository. The [registry](../scripts/nilf_units.py) checks those mappings.
- The Git index records a commit at that path, called a **gitlink**. A
  committed framework tree preserves it independently of the component’s
  current `main` branch.
- [`nilf.units.json`](../nilf.units.json) pairs the same revision with the
  repository name and the component’s rolling version. Within the component,
  `version` and `djinn.<project>.nildata` must agree with this entry.

Each component advances independently. For example, `v1-rc.1` identifies a
candidate. Its maintainers can publish another candidate while checks are
open. A qualified release uses a whole number such as `v1`, then `v2` at the
next qualified release. Keep prior release identities available for existing
framework revisions. Two components carrying `v1` need not implement the same
protocol or work together at every commit.

The framework’s SDK product version, runtime ABI, serialized NIL formats and
editor package version each have their own meaning. A component update alone
does not publish a new SDK or change the [release profile](release/v1-profile.md).

## Review a component upgrade

A change starts in the repository that owns the implementation. For example,
create a branch inside `nilcompiler` before editing it. Include its tests,
component guide and any changed release declarations in that review. Use
the framework checkout for integration builds that need the shared CMake
targets. Once the reviewed commit is available from the public component
repository, propose its adoption in the framework.

### Inspect the candidate

Start from a verified framework checkout. Fetch the compiler history and
compare the proposed revision with the currently selected one. Set
`REVISION` to the full reviewed commit ID before running these commands.

```sh
git -C nilcompiler fetch origin main
git -C nilcompiler log --oneline HEAD.."$REVISION"
git -C nilcompiler diff --stat HEAD "$REVISION"
git -C nilcompiler show "$REVISION:version"
git -C nilcompiler show "$REVISION:djinn.nilf-compiler.nildata"
```

Check the implementation changes, source and binary compatibility, relevant
tests and any coordinated changes to other units. A full commit ID makes the
selection reproducible if `main` advances during review.

### Record the framework selection

Switch the clean compiler checkout to the reviewed commit.

```sh
git -C nilcompiler switch --detach "$REVISION"
git -C nilcompiler rev-parse HEAD
cat nilcompiler/version
```

In `nilf.units.json`, set the `nilcompiler` entry’s `revision` to that full
commit ID and `version` to the value just printed. Keep `repository`
unchanged. Stage the gitlink and inventory together because the verifier
compares against the Git index.

```sh
git add -- nilcompiler nilf.units.json
git diff --cached --submodule=log -- nilcompiler nilf.units.json
python3 scripts/nilf_units.py verify
```

Review all affected pins together if the change spans several components.
Verification checks the checkout, revision, clean working tree, version and
Djinn declarations of every unit. It rejects missing or nested submodules
and uncommitted component files. Test the integrated change, then validate
the SDK from the clean framework commit that contains the new selection.
To roll back, restore the previous pins and matching inventory together and
repeat verification and testing.

## Build and trace an SDK

Use the [build prerequisites](getting-started/index.md#prerequisites) and
run these commands from a clean, verified framework checkout.

```sh
CMAKE_BUILD_PARALLEL_LEVEL=4 CTEST_PARALLEL_LEVEL=4 ./scripts/build-sdk.sh
python3 scripts/validate-sdk.py sdk --expected-revision "$(git rev-parse HEAD)"
```

The build runs the integrated suite and validates the staged SDK before
updating `sdk/`. Record the framework revision, platform, build options and
test results with the SDK. In `sdk/manifest.json`, `source.revision`
identifies the framework commit and `source.worktree_dirty` distinguishes a
locally modified build. For a clean SDK, inspect that commit’s inventory to
recover the component revisions, even after their branches advance.

```sh
git show HEAD:nilf.units.json
git ls-tree HEAD -- nilcompiler
```

Replace `HEAD` with the manifest’s framework revision when inspecting an
older SDK. A dirty development build can include changes outside that commit.
Qualification checks require the component checkouts themselves to match
their pins. A successful source check alone cannot establish a stable SDK
release.

For Execute project checks and component packaging, follow the
[Djinn setup guide](djinn.md) to set `DJINN` to the executable in a separate
starter checkout. These examples check the framework and package one source
unit.

```sh
"$DJINN" check --project .
"$DJINN" package --project nilcompiler
```

## Find or update documentation

Start with the [framework manual](README.md) for language references,
platform support, shared workflows and release policy. Component guides live
beside their implementations. For example, edit `nilbuild/docs/tools/projects.md`
in [NIL Build](https://github.com/exec-software/exec-nilf-build/blob/main/docs/tools/projects.md)
when changing the project format.

The framework keeps short routing pages at previous guide paths.
[The guide map](unit-guides.json) selects the checked-out component copy
for each path when assembling the offline SDK manual. Web links to a
component’s `main` branch may describe a newer revision. For the matching
instructions use your verified checkout or `sdk/docs/index.html`.

Use the [engineering notebook](../notebook/README.md) for cross-component
decisions and platform evidence. Follow its component links in an initialized
checkout for local implementation history.

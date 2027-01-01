# Build and package NIL with Djinn

The framework selects a compatible set of component releases. Each component
has its own Git history, version and source package. A checkout of the
framework records which revisions fit together.

## Start from a plain clone

Use x86-64 Linux with Git, Python 3.12 and the
[native build dependencies](getting-started/index.md#prerequisites). The
launcher downloads project sources and the Execute kit. Install system
packages separately.

```sh
git clone https://github.com/exec-software/exec-nilf.git
cd exec-nilf
./djinn
```

The first run fills the 21 component directories, including `nilcompiler`,
`nilstd`, `hive` and `framework/nilcheck`. It downloads the
[Execute kit at the selected revision](https://github.com/exec-software/exec/tree/b1544f1ca078d34c90cca51ac9e07c5f2b9795e1)
and runs the kit's CMake driver. The default Release build produces 12
tools in `.execute/djinn-void/cmake/bin`. The notebook wheel and VS Code
extension have separate build steps. The toolchain build needs neither
npm nor a Python package install.

Use `./djinn setup` to fetch and verify without compiling. On other hosts
use `python3 scripts/nilf_units.py init`, then follow the
[native instructions](getting-started/index.md#build-the-sdk). A source ZIP
from GitHub lacks the Git index that records the component revisions.

## Check a checkout without building

Run `python3 scripts/nilf_units.py verify` from the framework root.
The local verifier checks the mounts under `build.units` in
`djinn.nilf.nildata` alongside the Git links, inventory and component
identities. A list under another object cannot supply the build inputs.
Use `python3 scripts/check_unit_drift.py --pinned` to verify that a clean
machine can retrieve the revisions in the committed project.

## Repeat a build

| Command | Result |
| --- | --- |
| `./djinn --offline` | Recheck local inputs and rebuild without fetching missing repositories. |
| `./djinn inspect` | Show the framework and component identities. |
| `./djinn check` | Scan the inputs and configure CMake. |
| `./djinn ci` | Build and run CTest. |
| `./djinn package` | Stage the CMake install under `.execute/djinn-void/packages/nilf-v1.0.0/`. |
| `./djinn package --workload ai` | Build a standalone Hivemind tool archive for x86-64 Linux. |
| `./djinn sdk` | Run the SDK builder with its tests, compiled modules, documentation and manifest. |

The launcher defaults to four build jobs. Set `CMAKE_BUILD_PARALLEL_LEVEL`
and `CTEST_PARALLEL_LEVEL` to suit the host. The kit lives under
`${XDG_CACHE_HOME:-$HOME/.cache}/execute/djinn/<revision>`. To supply it
yourself, set `DJINN_KIT` to the absolute path of a clean Git checkout at
the pinned revision. Keep the executable and its provider scripts together.
The `--offline` flag controls Git downloads. It does not isolate tests
from the network.

Djinn places the SDK and its generation store under `.execute/djinn-void/`.
Use `export NIL_SDK="$PWD/.execute/djinn-void/sdk"` for SDK examples.
The native helper still defaults to `sdk` in the checkout. If a previous
native build left a directory symlink there, use a clean checkout for
Djinn. The source audit rejects directory links. When overriding
`NIL_SDK_DIR`, keep the link and store outside the source tree or inside
the generated directory.

## Package the Hivemind AI workload

Install LLVM development files and verify that CMake reports a detected
LLVM backend. From the framework checkout, build and unpack the workload.

```sh
./djinn package --workload ai
package="nilf-ai-v$(cat VERSION)-linux-x86_64"
work=$(mktemp -d)
tar -xzf ".execute/djinn-void/packages/$package.tar.gz" -C "$work"
cd "$work/$package"
./hivepick --version
./nilinterpreter --no-ai hivepick.nil -- --version
PYTHONPATH="$PWD/hive.zip" python3 -m hive --version
```

Keep the printed archive digest with your build records. The extracted
`workload.json` lists each payload and its digest. The native command
needs only its Linux system libraries. For example, given a trusted
wire SHA-256 for a BGR24 graph, run
`./hivepick pixel frame.hvd "$FRAME_PIN" 378 171`. The supplied
`README.md` explains how to query byte windows and visible commands
and how to link `hivespan.o` into a freestanding host.

Use `hive.zip` for authoring, sessions and replay. The workload also
contains `nilprofile` and, when experimental tools are enabled,
`nilagent`. Install the full SDK to compile code or run a debugger.
The SDK and the workload use the same library and native query binary.

## Ship one component

```sh
./djinn package --project nilcompiler
./djinn package --project framework/nilcheck
./djinn package --all-units
```

Use a mount path from `python3 scripts/nilf_units.py list`. Each command
exports the selected commits to temporary directories and packages the
files declared by each component. The launcher checks each archive against
its pinned Git tree, including executable modes. Only the root `.gitignore`
and `.github/` are excluded. An omitted, changed, extra or duplicate file
fails the check before any previous archive is replaced.
The launcher prints a SHA-256 digest
for each archive. Find the results under `.execute/djinn-void/sources/`,
for example `nilf-compiler-v1-rc.1.tar.gz`. The archives contain source
and release metadata. A component may need other parts of the framework
to compile. Packaging leaves all component checkouts untouched and does
not create tags or upload releases.

To release a change, work in the component repository, update its
`version` file and matching Djinn manifest, test it and publish the
approved revision there. In a separate framework review, check out that
commit in the component directory. Update its `commit` and `version`
in `nilf.units.json`, stage the mount and inventory together and refresh
any pinned documentation links to that component. Keep other pins unchanged.

```sh
git add -- nilcompiler nilf.units.json
python3 scripts/nilf_units.py verify
./djinn ci
./djinn package --project nilcompiler
```

## Resolve a mismatch

The launcher fills only missing or empty mounts. It stops if an existing
checkout has local changes, an unexpected revision or a different version.
Check `git submodule status` and `git -C nilcompiler status` for the affected
mount. Save local work in the component repository before changing revisions.
After a framework update, run `git submodule update --init --checkout -- nilcompiler`
for a clean mount that needs the new pin. Then run `./djinn setup` again.
Do not use `--remote` to assemble a release.

The drift check verifies that each recorded commit is available from its
published repository. The scheduled comparison also reports newer branch
tips for review. Neither check updates a framework pin.

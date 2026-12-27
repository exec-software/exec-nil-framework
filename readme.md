# NIL Framework

NIL is the compiler, runtime and standard library for **Ny** and **Matrix**.
Write a library in either language and import it from the other. Both use
the same type system and can run on the NIL virtual machine or compile to
native code through LLVM.

[Build the SDK](#build-the-sdk) · [Source units](docs/source-units.md) ·
[Ny reference](ny/README.md) ·
[Matrix guide](matrix/MATRIX-GUIDE.md) · [Standard library](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/index.md) ·
[Developer tools](docs/tools/index.md) ·
[Support Execute Software on Ko-fi](https://ko-fi.com/execsoftware)

## Two languages, one program

These functions calculate the squared distance from the origin. Ny uses
symbolic operators and positional arguments. Matrix names the inputs at the
call site and writes the operations as words. Both examples print `25`.

**Ny** · `distance.ny`

```ny
fn squared_length(x: i64, y: i64) -> i64
    return x * x + y * y
end fn

fn main() -> i32
    println(squared_length(3, 4))
    return 0
end fn
```

**Matrix** · `distance.matrix`

```matrix
book distance

squared-length receives x as number, y as number returns number begin paragraph
    give x times x plus y times y
end paragraph

main returns override integer begin paragraph
    say squared-length with x being 3, y being 4
    give 0
end paragraph
```

## Build the SDK

The framework pins 18 independently versioned [source units](docs/source-units.md)
as Git submodules. One checkout gives you the matching compiler, runtime,
tools, libraries and documentation. Use Git with submodule support.
A framework-only source archive omits those components.

For Linux, install a C++17 compiler, CMake 3.21 or later, a build tool such
as Ninja, Python 3.12 or later and Pandoc. Install LLVM development packages
for native builds and Z3 for [compile-time property checks](docs/language-reference/properties.md).
The [setup guide](docs/getting-started/index.md) lists packages and optional
providers. Run the following from a clean workspace.

```sh
git clone --filter=blob:none https://github.com/exec-software/exec-nilf.git
cd exec-nilf
python3 scripts/nilf_units.py init
python3 scripts/nilf_units.py verify
CMAKE_BUILD_PARALLEL_LEVEL=4 CTEST_PARALLEL_LEVEL=4 ./scripts/build-sdk.sh
```

Verification prints `Verified 18 NIL source units.` The build runs CTest
and installs a validated SDK under `sdk/` with executables, matching
library sources, compiled modules, an HTML manual and a manifest. For a
VM-only build, set `NIL_ENABLE_LLVM=OFF` before running the build script.

Already have a checkout? Follow [updating the framework](docs/source-units.md#update-an-existing-checkout)
after pulling changes. The [source unit guide](docs/source-units.md#review-a-component-upgrade)
covers reviewing a new component revision and tracing an SDK to its sources.
The [1.0 source release](docs/release/v1-profile.md) has its own tagged
source tree and release profile.

## Compile and run

By default, `nilcompiler` bundles the interpreter and bytecode into one
executable. Build with the SDK for your destination platform. Users
can run the result without installing the SDK or a separate NIL file.
Ship any external native libraries and application assets alongside it.

After building the SDK, run these commands from the repository root.

```sh
sdk/nilcompiler tests/smoke/hello.ny -o hello-ny
./hello-ny
sdk/nilcompiler tests/matrix/execution/hello.matrix -o hello-matrix
./hello-matrix
```

You should see `Hello from Ny` and `Hello from Matrix`. On Windows the
executables have an `.exe` extension.

For native machine code, use an LLVM-enabled SDK and a host C++ linker.
Save the Matrix example above as `distance.matrix`. This program prints
`25`.

```sh
sdk/nilcompiler --native distance.matrix -o distance
./distance
```

To inspect a separate NIL file or choose the interpreter at run time,
request unbundled output.

```sh
sdk/nilcompiler --no-bundle distance.matrix -o distance.nil
sdk/nilinterpreter distance.nil
```

In a project with a manifest, `nilbuild build` produces a bundled executable
and `nilbuild run` builds and launches it. Use `nilbuild build --target native`
for machine code or `nilbuild build --no-bundle` for a separate NIL file.
See [application outputs](https://github.com/exec-software/exec-nilf-build/blob/main/docs/tools/projects.md#application-outputs) for
filenames and deployment requirements.

## Develop an application

| Task | Where to start |
| --- | --- |
| Organize a project | [nilbuild](https://github.com/exec-software/exec-nilf-build/blob/main/docs/tools/projects.md) reads the entry point, module paths and analysis rules from `nil.project.nildata`. |
| Work in VS Code | Set `ny.sdkPath` in the [extension](https://github.com/exec-software/exec-nilf-vscode) for compiler diagnostics, completion, navigation, tests and debugging. |
| Test both languages | [niltest](https://github.com/exec-software/exec-nilf-test/blob/main/docs/tools/testing.md) discovers tests beside the implementation and runs each in an isolated VM or native process. |
| Process structured data | Use [NILData](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/nildata.md), [queries](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/queries.md), [text patterns](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/text-patterns.md) or the [database APIs](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/database.md). |
| Create an interface | Use [desktop widgets](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/ui.md) for forms and controls, or [the canvas API](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/game.md) for custom drawing and input. |
| Investigate allocations | [Aperture](https://github.com/exec-software/exec-nilf-aperture) records allocation sites, retained storage and peak memory use. |

The [application examples](examples/applications/README.md) include a
dispatch board, an inventory model and a telemetry processor. For a smaller
example, compare the [Ny](examples/proofs/reservations.ny) and
[Matrix](examples/proofs/reservations.matrix) implementations of a seat
reservation rule checked at compile time.

## Check program behavior

Ny and Matrix share the same checks for ownership, effects and function
contracts. Each pair of examples shows how to express one rule in both
languages.

| Rule | Ny | Matrix |
| --- | --- | --- |
| [Move an owned audio buffer](docs/advanced/owned-buffers.md#moves-across-branches) on a branch that returns, then use it on the path that continues. | [Downmix](examples/ownership/branches.ny) | [Downmix](examples/ownership/branches.matrix) |
| [Limit effects](docs/language-reference/effects.md) so a shipping calculation stays free of console output, including in helpers it calls. | [Shipping](examples/effects/shipping.ny) | [Shipping](examples/effects/shipping.matrix) |
| [Prove a caller meets a function's requirements](docs/language-reference/properties.md#proving-a-caller-meets-a-requirement) before subtracting a packet header. | [Packet length](examples/proofs/calls.ny) | [Packet length](examples/proofs/calls.matrix) |
| Use [loop invariants](docs/language-reference/statements.md#loop-invariants) to prove a read-only array scan stays in bounds and makes progress. | [Scan](examples/proofs/scan.ny) | [Scan](examples/proofs/scan.matrix) |
| Define an iterator with [associated types and default methods](docs/language-reference/traits.md#associated-types-and-default-methods) so each implementation can choose its item type. | [Iterator](examples/traits/iterator.ny) | [Iterator](examples/traits/iterator.matrix) |

A compiler built with Z3 checks intermediate arithmetic for overflow and
can report an input that violates a property. [Record and replay proofs](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/tools/proof-records.md)
with a separate cvc5 solver, or compare revisions to see whether a change
weakens a guarantee.

These features and [pattern loops](docs/language-reference/statements.md#while-a-variant-matches)
are enabled by default. The [feature switches](docs/tools/index.md#language-feature-switches)
let you select them independently in `nilcompiler`, `nilbuild` and `niltest`.
Disabling proofs rejects code with proof contracts.

## Language and library behavior

- The Matrix editor resolves names and completion suggestions in the current
  lexical scope. [Definite assignment](docs/language-reference/statements.md#definite-assignment)
  checks for reads before initialization.
- [Collection storage](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/index.md#collection-storage-and-lookup)
  includes array reservation, a ring queue and bucketed `HashMap` lookup.
  Reserving space preserves the array's length and existing aliases.
- [Native arrays](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/index.md#checked-arrays) support
  records, enum values, classes, shared references and nested arrays within
  the documented schema limits. Class elements preserve virtual dispatch.
  Shared references preserve object identity. Uninitialized reads of these
  elements fail.
- [Binary32 arithmetic](docs/language-reference/types.md#arithmetic-and-conversions)
  rounds `f32` values at typed boundaries and after each operation. Native
  arrays store four bytes per `f32` element.

The [language and library validation record](notebook/2026-11-26-language-library-hardening.md)
lists the covered execution modes and remaining gaps.

## Rendering examples

The validation programs render scenes on the CPU. Their test drivers compare
the output with independent Python calculations and across execution modes.

| [Ny mesh renderer](validation/ny-3d/README.md) | [Matrix ray tracer](validation/matrix-3d/README.md) |
| --- | --- |
| ![A triangle mesh with towers on uneven terrain](validation/ny-3d/images/mesh-terrain.png) | ![Five shaded spheres on a checkerboard](validation/matrix-3d/images/matrix-spheres.png) |

The Ny suite also includes a separate [scene playback case](validation/ny-3d/README.md#known-finding-scene-player-disagrees-with-its-oracle)
with a documented mismatch. The Matrix guide records a
[native numeric conversion limitation](validation/matrix-3d/README.md#known-limitation-number-to-text-casts-on-native-routes).

## Platform support

The [platform matrix](docs/platform-support.md) distinguishes Linux, Windows
and macOS development coverage from the [release profile](docs/release/v1-profile.md).
Sockets and arbitrary random bytes require the interpreter. Native code
supports [byte conversions](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/text-spans.md#byte-values),
but native text cannot contain a zero byte. Keep binary data in `array<u8>`.
Native aggregate globals remain unsupported.

[Durable writes and advisory locks](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/durable-files.md)
have platform-specific requirements. On Windows, durable writes and
directory synchronization require local NTFS. Check the
[Windows validation record](notebook/2026-11-21-windows-durable-parity.md)
and [Goetic and Enigma integration notes](notebook/2026-11-21-goetic-enigma-sdk.md)
for the tested SDK revisions and deployment limits.

## Working on the framework

The [repository map](docs/source-units.md#repository-map) lists each
component and its checkout path. The framework keeps the Ny and Matrix
language documentation, examples, integration tests and SDK packaging.
Component repositories own their implementation guides and engineering
notes. Start with the [framework notebook](notebook/README.md) for shared
decisions and platform evidence.

For Execute project checks and source packaging, follow the
[Djinn setup guide](docs/djinn.md). With `DJINN` set to the executable
in a separate starter checkout, run these commands from the framework root.

```sh
"$DJINN" check --project .
"$DJINN" package --project nilcompiler
```

The second command packages the compiler source unit. Use the SDK build
above for a working compiler and its matching runtime.

Read the [contribution guide](CONTRIBUTING.md) and [design index](docs/design/README.md)
before proposing a language or runtime change. For a bug report, include the
source, SDK revision and commands needed to reproduce it.

[Documentation](docs/README.md) · [Contributors](CONTRIBUTORS.md) ·
[Security](SECURITY.md) ·
[Enterprise support](mailto:admin@executesoftware.com)

Execute Software distributes NIL under the [MIT License](LICENSE).
See the third-party notices for the [toolchain](release/THIRD_PARTY_NOTICES.txt)
and [editor extension](https://github.com/exec-software/exec-nilf-vscode/blob/main/THIRD_PARTY_NOTICES.txt).

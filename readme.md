# NIL Framework

NIL is the compiler, runtime and standard library for **Ny**, **Matrix** and
**Hivemind**. Write a library in any of them and import it from the others:
all three share one type system and one semantic core, and can run on the NIL
virtual machine or compile to native code through LLVM.

[Build the SDK](#build-the-sdk) · [Ny reference](ny/README.md) ·
[Matrix guide](matrix/MATRIX-GUIDE.md) · [Hivemind](https://github.com/exec-software/exec-nilf-hive/blob/d4261fc7f9f37e7ab09f2349162d14fdc96bc6a0/README.md) ·
[Standard library](docs/standard-library/index.md) ·
[Developer tools](docs/tools/index.md) ·
[Support Execute Software on Ko-fi](https://ko-fi.com/execsoftware)

## One program, written three ways

Ny and Matrix are the two source languages a person writes by hand; Hivemind,
below, is the one a machine writes. These functions calculate the squared
distance from the origin. Ny uses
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

### Hivemind

Hivemind is the machine-authored third language: it stores operations and
data dependencies as a binary graph, so a program can be generated, edited
and inspected without a textual round trip. The compiler takes `.hvb` source
directly, and Ny and Matrix can embed a graph with
`inline hive "file.hvb"`.

The SDK exposes graph functions and tests, checked edits to individual input
edges, typed state that survives an edit, and live inspection by node ID,
including a [node profiler](https://github.com/exec-software/exec-nilf-hive/blob/d4261fc7f9f37e7ab09f2349162d14fdc96bc6a0/README.md#profile-graph-nodes) that ranks
time, calls, logical allocations and faults. See the
[Hivemind guide](https://github.com/exec-software/exec-nilf-hive/blob/d4261fc7f9f37e7ab09f2349162d14fdc96bc6a0/README.md) and the
[NIL binding example](https://github.com/exec-software/exec-nilf-hive/blob/d4261fc7f9f37e7ab09f2349162d14fdc96bc6a0/samples/nil_interop/README.md), which shows a
handwritten NIL program calling a graph that calls back into NIL.

Live profiling requires a POSIX host.

## Build the toolchain

Start with Git, Python 3.12, CMake 3.21 or newer, a C++17 compiler, a build
tool and the LLVM development libraries. The [setup guide](docs/getting-started/index.md)
lists Linux packages and optional providers.

On x86-64 Linux, clone the framework and run Djinn once.

```sh
git clone https://github.com/exec-software/exec-nilf.git
cd exec-nilf
./djinn
```

Djinn checks out all 21 components at the revisions selected by the framework,
fetches the pinned Execute kit and builds the tools in
`.execute/djinn-void/cmake/bin`. Run `./djinn --offline` to rebuild from
those same inputs. To package just the compiler source, run
`./djinn package --project nilcompiler`. The [Djinn guide](docs/djinn.md)
covers independent releases and the full set of source packages.

Native builds can also start with `git clone --recurse-submodules`. After
updating the framework, save any work in the components before running
`git submodule update --init --recursive` to select the new pins.

## Build the SDK

For the [1.0 source release](docs/release/v1-profile.md), install Pandoc and
the [test dependencies](docs/getting-started/index.md), then run the following
from a clean checkout. You can start with this command on a fresh clone too.

```sh
CTEST_PARALLEL_LEVEL=4 ./djinn sdk
export NIL_SDK="$PWD/.execute/djinn-void/sdk"
```

The SDK build runs CTest and assembles the tools, matching library sources,
compiled modules, HTML manual and manifest. For a VM-only SDK, set
`NIL_ENABLE_LLVM=OFF` when running `./djinn sdk`.

## Compile and run

By default, `nilcompiler` bundles the interpreter and bytecode into one
executable. Build with the SDK for your destination platform. Users
can run the result without installing the SDK or a separate NIL file.
Ship any external native libraries and application assets alongside it.

After building the SDK, run these commands from the repository root.

```sh
"$NIL_SDK/nilcompiler" tests/smoke/hello.ny -o hello-ny
./hello-ny
"$NIL_SDK/nilcompiler" tests/matrix/execution/hello.matrix -o hello-matrix
./hello-matrix
```

You should see `Hello from Ny` and `Hello from Matrix`. On Windows the
executables have an `.exe` extension.

For native machine code, use an LLVM-enabled SDK and a host C++ linker.
Save the Matrix example above as `distance.matrix`. This program prints
`25`.

```sh
"$NIL_SDK/nilcompiler" --native distance.matrix -o distance
./distance
```

To inspect a separate NIL file or choose the interpreter at run time,
request unbundled output.

```sh
"$NIL_SDK/nilcompiler" --no-bundle distance.matrix -o distance.nil
"$NIL_SDK/nilinterpreter" distance.nil
```

In a project with a manifest, `nilbuild build` produces a bundled executable
and `nilbuild run` builds and launches it. Use `nilbuild build --target native`
for machine code or `nilbuild build --no-bundle` for a separate NIL file.
See [application outputs](docs/tools/projects.md#application-outputs) for
filenames and deployment requirements.
Release assertions show the filename and line. Use
[`--source-prefix-map`](docs/tools/projects.md#portable-source-labels)
for portable project labels such as `app/src/main.ny`.

## Develop an application

| Task | Where to start |
| --- | --- |
| Organize a project | [nilbuild](docs/tools/projects.md) reads the entry point, module paths and analysis rules from `nil.project.nildata`. |
| Run a notebook | [nilnotebook](docs/tools/nilnotebook.md) keeps Python, Ny and Matrix values across cells in JupyterLab. Run textual NIL and browse linked Markdown notes alongside them. |
| Work in VS Code | Set `ny.sdkPath` in the [extension](https://github.com/exec-software/exec-nilf-vscode/blob/b322b6305b256528ee6f9c81be3e7f7b563e03c1/README.md) for compiler diagnostics, completion, navigation, tests and debugging. |
| Test both languages | [niltest](docs/tools/testing.md) discovers tests beside the implementation and runs each in an isolated VM or native process. |
| Process structured data | Use [NILData](docs/standard-library/nildata.md), [queries](docs/standard-library/queries.md), [text patterns](docs/standard-library/text-patterns.md) or the [database APIs](docs/standard-library/database.md). |
| Build a command-line tool | [Read keys on a terminal](docs/standard-library/terminal.md) or [list, read and conditionally save Linux workspace files](docs/standard-library/rooted-workspace.md) from the VM and hosted native builds. |
| Run a child process | [Capture output or inherit the terminal](docs/standard-library/process.md) in Ny and Matrix on hosted VM and native builds. |
| Create an interface | Use [desktop widgets](docs/standard-library/ui.md) for forms and controls, [overlapping panels](docs/standard-library/ui.md#overlapping-panels-on-linux) for a Linux workspace, or [the canvas API](docs/standard-library/game.md) for custom drawing and input. |
| Handle new-window links | [Receive a proposed address](docs/standard-library/ui.md#new-window-links-on-linux) and decide whether to open a panel in your Linux application. |
| Handle browser downloads | [Approve or cancel a proposed download](docs/standard-library/ui.md#approved-downloads-on-linux) with a compatible Linux WebView provider. |
| Investigate allocations | [Aperture](https://github.com/exec-software/exec-nilf-aperture/blob/5b9b6a0dd35704ce965ddbc590f594328ad92f00/README.md) records allocation sites, retained storage and peak memory use. |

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
| Use [unsigned scalars](docs/design/NIL-0049-unsigned-scalars.md) for wrapping arithmetic, logical shifts and full-width decimal output. | [Unsigned words](tests/language/unsigned-scalars.ny) | [Unsigned words](tests/language/unsigned-scalars-matrix.matrix) |
| Keep all 64 bits in [unsigned arrays and vectors](docs/design/NIL-0235-unsigned-array-routes.md), including nested rows. | [Unsigned arrays](tests/language/unsigned-arrays.ny) | [Unsigned arrays](tests/language/unsigned-arrays-matrix.matrix) |
| [Move an owned audio buffer](docs/advanced/owned-buffers.md#moves-across-branches) on a branch that returns, then use it on the path that continues. | [Downmix](examples/ownership/branches.ny) | [Downmix](examples/ownership/branches.matrix) |
| [Limit effects](docs/language-reference/effects.md) so a shipping calculation stays free of console output, including in helpers it calls. | [Shipping](examples/effects/shipping.ny) | [Shipping](examples/effects/shipping.matrix) |
| [Prove a caller meets a function's requirements](docs/language-reference/properties.md#proving-a-caller-meets-a-requirement) before subtracting a packet header. | [Packet length](examples/proofs/calls.ny) | [Packet length](examples/proofs/calls.matrix) |
| Use [loop invariants](docs/language-reference/statements.md#loop-invariants) to prove a read-only array scan stays in bounds and makes progress. | [Scan](examples/proofs/scan.ny) | [Scan](examples/proofs/scan.matrix) |
| Define an iterator with [associated types and default methods](docs/language-reference/traits.md#associated-types-and-default-methods) so each implementation can choose its item type. | [Iterator](examples/traits/iterator.ny) | [Iterator](examples/traits/iterator.matrix) |

A compiler built with Z3 checks intermediate arithmetic for overflow and
can report an input that violates a property. [Record and replay proofs](docs/tools/proof-records.md)
with a separate cvc5 solver, or compare revisions to see whether a change
weakens a guarantee.

These features and [pattern loops](docs/language-reference/statements.md#while-a-variant-matches)
are enabled by default. The [feature switches](docs/tools/index.md#language-feature-switches)
let you select them independently in `nilcompiler`, `nilbuild` and `niltest`.
Disabling proofs rejects code with proof contracts.

Use `nilcompiler --print-target` to see which platform and CPU a build uses.
Ny and Matrix share [conditional source selection](docs/language-reference/annotations.md#conditional-source-selection).
For example, `nilcompiler --analyze --cfg-target=macos/arm64 main.ny`
checks the Apple Silicon branch from another host. See the
[tool guide](docs/tools/index.md#source-targets) for feature flags and output limits.

## Interactive Matrix

Run `nilcompiler --matrix-shell` to keep immutable bindings between
submissions. Enter `value amount is 40` and then `amount plus 2`.
The second result is `42`. Use `:quit` to end the session.

For a script or an editor, the [submission commands](docs/tools/matrix-submissions.md)
accept Matrix source or a structured NILData request and return JSON.
The hosted evaluator accepts pure expressions and local bindings.

## Language and library behavior

- A [bundled program](docs/design/NIL-0051-bundle-entry.md) needs exactly one
  zero-argument `main`. Use `--analyze` to check a library page or
  `--no-bundle` to emit loose NIL.
- Matrix [record constructors](docs/design/NIL-0050-matrix-constructor-lookup.md)
  resolve types independently of local values. In both languages,
  [`split_n("abc", "", 2)`](docs/design/NIL-0052-bounded-text-splitting.md)
  returns `"a"` and `"bc"`.
- The Matrix editor resolves names and completion suggestions in the current
  lexical scope. [Definite assignment](docs/language-reference/statements.md#definite-assignment)
  checks for reads before initialization.
- [Collection storage](docs/standard-library/index.md#collection-storage-and-lookup)
  includes array reservation, a ring queue and bucketed `HashMap` lookup.
  Reserving space preserves the array's length and existing aliases.
- [Native arrays](docs/standard-library/index.md#checked-arrays) support
  records, enum values, classes, shared references and nested arrays within
  the documented schema limits. Class elements preserve virtual dispatch.
  Shared references preserve object identity. Uninitialized reads of these
  elements fail.
- [Explicit text conversions](docs/language-reference/types.md#arithmetic-and-conversions)
  parse numeric fields and format scalars in Ny and Matrix across the
  interpreter, bundles, hosted native applications and JIT.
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
with a documented mismatch. The Matrix renderer exercises
[signed integer conversion](validation/matrix-3d/README.md#integer-sample-formatting)
while formatting every RGB triple.

## Platform support and contributions

The [platform matrix](docs/platform-support.md) distinguishes Linux, Windows
and macOS development coverage from the [release profile](docs/release/v1-profile.md).
Sockets require the interpreter. Hosted native code
supports [byte conversions](docs/standard-library/text-spans.md#byte-values)
and [Unicode scalars](docs/standard-library/text-spans.md#unicode-scalars).
For example, `Convert.i32_to_char(128640)` produces 🚀 in Ny and Matrix.
The VM, JIT and linked programs preserve zero bytes in text. `"A\0B"` has
length three, and [raw random bytes](docs/standard-library/random.md) can
include zero. File paths and foreign C string arguments reject embedded NUL.
Rebuild native applications with the matching runtime to use counted text.
Native aggregate globals remain unsupported.

[Durable writes and advisory locks](docs/standard-library/durable-files.md)
have platform-specific requirements. On Windows, durable writes and
directory synchronization require local NTFS. Check the
[Windows validation record](notebook/2026-11-21-windows-durable-parity.md)
and [Goetic and Enigma integration notes](notebook/2026-11-21-goetic-enigma-sdk.md)
for the tested SDK revisions and deployment limits.

Read the [contribution guide](CONTRIBUTING.md) and [design index](docs/design/README.md)
before proposing a language or runtime change. For a bug report, include the
source, SDK revision and commands needed to reproduce it.

[Documentation](docs/README.md) · [Contributors](CONTRIBUTORS.md) ·
[Security](SECURITY.md) ·
[Enterprise support](mailto:admin@executesoftware.com)

Execute Software distributes NIL under the [MIT License](LICENSE).
See the third-party notices for the [toolchain](release/THIRD_PARTY_NOTICES.txt)
and [editor extension](https://github.com/exec-software/exec-nilf-vscode/blob/b322b6305b256528ee6f9c81be3e7f7b563e03c1/THIRD_PARTY_NOTICES.txt).

# NIL Framework

NIL is an open-source programming language framework for systems and application
development. It brings together **Ny**, with its compact systems syntax, and
**Matrix**, which expresses the same programming model in structured prose.
Both languages share a type system, standard library, and runtime. Programs
can run in the NIL virtual machine or compile to native code through LLVM.

This repository contains the compiler, runtime, standard library, debugger,
and editor tools for both languages.

[Documentation](docs/README.md) · [Getting started](docs/getting-started/index.md) ·
[Ny](ny/README.md) · [Matrix](matrix/MATRIX-GUIDE.md) ·
[Contributing](CONTRIBUTING.md)

[![Support us on Ko-fi](https://img.shields.io/badge/Support_us-Ko--fi-FF5E5B?logo=kofi&logoColor=white)](https://ko-fi.com/execsoftware)

## Ny and Matrix

### Ny

Ny uses familiar function declarations, explicit types, and symbolic operators.
It combines records, classes, and generic programming with direct control over
pointers and allocation.

```ny
fn squared_length(x: i64, y: i64) -> i64
    return x * x + y * y
end fn

fn main() -> i32
    println(squared_length(3, 4))
    return 0
end fn
```

### Matrix

Matrix uses declarations that read as sentences, named arguments, and operators
written as words. Its grammar is designed for human readers and code-generating
agents, with explicit types and direct control over memory.

```matrix
book example

squared-length receives x as number, y as number returns number begin paragraph
    give x times x plus y times y
end paragraph

main returns override integer begin paragraph
    say squared-length with x being 3, y being 4
    give 0
end paragraph
```

Both programs print `25`. Save the Ny example as `example.ny`, or the Matrix
example as `example.matrix`. Matrix also accepts the `.mat` extension.

The [Ny language reference](docs/language-reference/types.md) and
[Matrix guide](matrix/MATRIX-GUIDE.md) cover the syntax and programming model.
The [Matrix design notes](matrix/README.md) explain the rationale behind its
grammar.

## The framework

Ny and Matrix compile through a shared semantic core to **NIL**, a stack-based
intermediate representation. The interpreter executes NIL directly; the native
backend lowers it through LLVM. A common module system lets programs in either
language use libraries written in the other.

The framework includes:

- **Systems programming facilities.** Typed scalar and bitwise operations,
  raw pointers, managed values, typed faults, and bounded parallel execution.
  [Owned scalar buffers](docs/advanced/owned-buffers.md#moves-across-branches)
  can move on a branch that returns while remaining available on the path
  that continues. Try the downmix examples in [Ny](examples/ownership/branches.ny)
  and [Matrix](examples/ownership/branches.matrix).
- **Shared language features.** Structural tuples provide typed multiple
  results and local destructuring. Explicit string interpolation supports
  expressions with consistent scalar formatting across execution routes, including
  multiline blocks. [Structured markup](docs/standard-library/markup.md) keeps
  generated HTML and its conditionals in one checked document, with context-specific
  escaping and document composition in both Ny and Matrix.
  [Collected queries](docs/standard-library/queries.md) compose filtering, stable
  ordering and projection. [Text patterns](docs/standard-library/text-patterns.md)
  offer readable declarations, bounded regex matching with named captures,
  splitting and literal replacement.
- **Checked properties.** In a compiler built with Z3, Ny and Matrix can
  [prove function properties](docs/language-reference/properties.md) for
  every input in a stated domain. The compiler checks intermediate
  arithmetic for overflow and proves that direct calls satisfy the callee's
  input requirements. A failed proof can show the exact input that breaks
  the guarantee. See the packet examples in [Ny](examples/proofs/calls.ny)
  and [Matrix](examples/proofs/calls.matrix).
  [Loop invariants](docs/language-reference/statements.md#loop-invariants)
  let the compiler prove index bounds and progress in read-only array
  scans. Try the [Ny scan](examples/proofs/scan.ny) or the
  [Matrix scan](examples/proofs/scan.matrix).
  [Record and replay](docs/tools/proof-records.md) the checks with a
  second solver, or compare two revisions to catch a weakened guarantee
  even when the implementation stays the same.
- **Pattern loops.** [Loop while a variant matches](docs/language-reference/statements.md#while-a-variant-matches)
  in either language. For example, [checked arithmetic](docs/standard-library/checked-arithmetic.md)
  can double a buffer capacity until the next value would overflow.
- **[Effect limits](docs/language-reference/effects.md).** Keep a calculation
  free of console output with `@effects(none)` or allow a reporting function
  to print scalars with `@effects(output)`. The compiler follows calls through
  unannotated helpers. Try the shipping examples in [Ny](examples/effects/shipping.ny)
  and [Matrix](examples/effects/shipping.matrix).
- **[Associated types and default methods](docs/language-reference/traits.md#associated-types-and-default-methods).**
  Define an iterator once and let each implementation choose its item type.
  The [Ny](examples/traits/iterator.ny) and [Matrix](examples/traits/iterator.matrix)
  examples use the same operation to read a timestamp and a beacon state.
- **Compiler settings.** Branch-aware ownership, pattern loops, effect limits,
  proof contracts, associated types and default methods are on by default. Use the [feature switches](docs/tools/index.md#language-feature-switches)
  with `nilcompiler`, `nilbuild` or `niltest` to select them independently
  for analysis, builds and tests. Disabling proofs rejects code with contracts.
- **A shared standard library.** `nil.std.*` provides collections, text,
  mathematics, binary I/O, diagnostics, and reflection, alongside SQLite and
  PostgreSQL access. [NILData](docs/standard-library/nildata.md) provides
  structured data with prose-style blocks, exact numeric values, one array type
  and checked JSON interchange. Existing `ny.lang.*` imports remain aliases.
- **Interpreted and native execution.** The toolchain supports NIL
  interpretation, LLVM JIT and ahead-of-time compilation, and separate
  assembly and linking through `nilassembler` and `nillinker`.
- **Program analysis and debugging.** Structured diagnostics, declaration
  metadata, and source debugging provide a common basis for editor support
  and analyzers written in Ny or Matrix.
- **Opt-in runtime control.** Local AI/tool connections can pause, step and
  inspect the interpreter. Restricted deterministic VM programs support reusable
  same-process execution checkpoints. External-state rollback and code hot
  reload remain unsupported; see the [control contract](docs/design/NIL-0006-ai-module.md).
- **Project tooling.** `nilbuild` shares project settings and default analyzer
  rules with VS Code, and checks applications before VM or native builds.
  Live editor analysis includes unsaved source dependencies through a shared
  workspace snapshot. Compiler-resolved source bindings support Go to Definition
  for local variables, parameters and imported functions across both languages.
  Certified local variables also support references and checked rename.
- **Tests beside code.** `niltest` discovers compiler-checked test declarations,
  annotated functions, and suites in Ny and Matrix. Inline test regions can
  check a function's local state. Cases run in isolated VM or native processes
  and appear in VS Code's Test Explorer. See the
  [testing guide](docs/tools/testing.md).
- **Desktop applications.** The Matrix-authored
  [`nil.std.ui`](docs/standard-library/ui.md) provides windows, layout containers,
  standard controls, typed events, and explicit model synchronization. VM and
  native desktop checks pass with GTK4 on Linux, Win32 on Windows and AppKit on
  Intel and Apple Silicon macOS. Linux requires an external GTK4 runtime;
  desktop tests require an interactive session. Installed SDK and release
  qualification remain separate from these development checks.
- **Games and application canvases.** [`nil.std.game`](docs/standard-library/game.md)
  draws shapes, pictures and text, reads keyboard, mouse and touch input, and
  plays sound. Use `open-canvas` for a responsive layout with nested clips and
  ordered pointer, wheel, key and text events, or `open-game` for a fixed
  logical size. Editors can display input method previews, track modifiers
  on each event and [transfer plain text](docs/standard-library/game.md#plain-text-clipboard)
  on explicit clipboard commands. Both window types can
  animate with `next-frame` or redraw on demand with `wait-frame`.
  The VM and native code support Linux and Windows. Windows canvas
  testing has used Wine.
- **Aperture runtime diagnostics.** Memory profiles record runtime allocations,
  frees, retained storage, peaks and source locations for VM and native programs.
  Saved JSON reports support inspection and automated analysis. See
  [aperture/README.md](aperture/README.md) for coverage and planned capabilities.

See the [standard-library reference](docs/standard-library/index.md),
[analysis API](docs/analysis-api.md), and [tool reference](docs/tools/index.md)
for available APIs and commands. The [NIL format documentation](docs/advanced/nil-format.md)
describes executable artifacts and the current library import model.

## Getting started

### Build the SDK

Building on Linux requires a C++17 compiler, CMake 3.21 or later, Python 3.12 or
later, LLVM development packages, and Pandoc. The
[setup guide](docs/getting-started/index.md) lists platform dependencies and
options for database support and builds without LLVM. Install the Z3
development headers and library to enable compile-time properties.

```sh
git clone https://github.com/exec-software/exec-nil-framework.git
cd exec-nil-framework
CMAKE_BUILD_PARALLEL_LEVEL=4 CTEST_PARALLEL_LEVEL=4 ./scripts/build-sdk.sh
```

The build runs the test suite and creates an SDK in `sdk/`, including the
compiler, runtime tools, standard library, and HTML documentation. It expects
a clean checkout; see the setup guide for building with local changes.

### Compile and run

Compile the Matrix example to NIL and run it:

```sh
sdk/nilcompiler --no-bundle example.matrix -o example.nil
sdk/nilinterpreter example.nil
```

Or compile it to a native executable:

```sh
sdk/nilcompiler --native example.matrix -o example-native
./example-native
```

Use `example.ny` in the same commands to compile the Ny version. Native linking
uses the host C++ toolchain and the SDK's runtime library.

To check a program and emit structured diagnostics:

```sh
sdk/nilcompiler --analyze example.matrix
```

### Visual Studio Code

The [VS Code extension](vscode/README.md) supports both languages with syntax
highlighting, completion, compiler diagnostics, quick fixes, build tasks, and
source debugging. Follow its installation instructions, then set `ny.sdkPath`
to the SDK directory. The extension also discovers `sdk/` when working in this
repository. Compiler-backed completion includes visible locals, imported functions
and supported receiver members. Signature help follows resolved call parameters,
including Matrix named arguments. Definition navigation follows
checked bindings across both languages; references and rename are available for
locals whose complete occurrence sets the compiler can certify.

For projects with multiple source modules, add a
[`nil.project.nildata`](docs/tools/projects.md) manifest. Project check, build and
run commands use the same import paths and analyzer policy as live checks.

### Tests beside the code

[`niltest`](docs/tools/testing.md) discovers named tests and annotated test
functions in Ny and Matrix, then runs each case in an isolated process through
the interpreter, native code, or both. Inline test blocks share their enclosing
function's locals and run when a test calls that function. Ordinary builds omit
test-only code. `nilbuild test` uses the project configuration, and the VS Code
Test Explorer offers interpreter and native run profiles.

```sh
sdk/niltest run --target all example.matrix
```

## Examples

[`validation/ny-3d`](validation/ny-3d) is an independent consumer of the SDK:
three CPU 3D renderers written in Ny, driven by a Python harness that checks
each execution route against an independently written reference. The sphere
scene is compared pixel for pixel against a float64 oracle, including per-row
hashes, so a pass means the Ny program and the oracle agree exactly.

![Ray-traced spheres on a checkerboard floor, rendered in Ny](validation/ny-3d/images/ray-traced-spheres.png)

The indexed mesh renderer rasterizes triangles into raw depth buffers:

![Indexed mesh terrain and towers, rendered in Ny](validation/ny-3d/images/mesh-terrain.png)

The third renderer is an animated scene player with reused buffers and an
atomic binary checkpoint. It currently disagrees with its own oracle on both
routes, while the first two agree exactly. That is tracked as a
[known finding](validation/ny-3d/README.md#known-finding-scene-player-disagrees-with-its-oracle),
not a passing case, so `--quick` exits nonzero on four passes and two failures.

Build the SDK, then run the matrix from that directory:

```bash
cd validation/ny-3d
python3 scripts/validate.py --quick
```

The harness covers eight routes — textual and binary NIL through the
interpreter, bundled executables, LLVM JIT, native ahead-of-time, and
assembler/linker — verifies the SDK payload against its sealed manifest before
and after every run, and refuses to execute an SDK that changed underneath it.

[`validation/matrix-3d`](validation/matrix-3d) is the same discipline applied
to a single raytracer written in **Matrix**. It checks every route twice —
against an independent float64 oracle and against every other route — so a pass
means the interpreted and LLVM backends produce byte-identical images that also
match the reference exactly. All eight routes currently do.

![Five lambert-shaded spheres on a checkered ground plane, rendered in Matrix](validation/matrix-3d/images/matrix-spheres.png)

It also turned up a real defect: numeric-to-text casts (`say (5 becomes text)`)
compile on all four interpreted routes but are rejected by the LLVM native
backend. The renderer works around it and the
[README](validation/matrix-3d/README.md#known-limitation-number-to-text-casts-on-native-routes)
records the reproduction. For portable scalar formatting, use explicit
[formatted interpolation](docs/language-reference/expressions.md#formatted-text),
such as `say formatted "value={5}"`; it works on interpreted and native routes.

## Project status

The current version is **1.0.0**, published as source. The
[v1 release profile](docs/release/v1-profile.md) lists what it supports and its known
limitations. Development coverage spans Linux x86_64,
Windows x86_64, Intel macOS and Apple Silicon macOS. Relocated development SDKs
on all four hosts pass 1,184 installed standard-library routes, twelve PostgreSQL
source/binary routes, 146 debugger checks and same-process execution checkpoints.
Linux's current SDK also passes all 590 source tests, twenty installed GTK
desktop/input cases and all 88 real VS Code host groups without exclusions.

Windows uses Win32 and macOS uses AppKit. Windows and both Mac architectures
also pass twenty installed desktop/input cases, four desktop debugger sessions
and all 88 editor groups. Both Macs pass the expanded application campaign and
native incremental reuse. An earlier Intel installed-editor timeout passed a
diagnostic rerun within the unchanged deadline; its cause remains unconfirmed
and the failed report is retained. A separate Windows account exposed a
packaged-library permission defect; the correction passes real cross-account
access tests.

The newer socket, entropy and text-byte APIs pass the same interpreter contracts
on every host; these APIs currently require the interpreter on all platforms.
File timestamps also pass textual/binary NIL, LLVM JIT and AOT checks everywhere.
The [platform support matrix](docs/platform-support.md) records exact SDK/source
revisions, retained failures and remaining deployment boundaries.

The [current framework integration](https://github.com/exec-software/exec-nil-framework/pull/41)
combines rooted file snapshots, the Matrix WebView bridge and the completed
formatted-text/markup work. Its [qualification record](notebook/2026-11-13-formatted-markup-handoff.md#current-framework-integration)
tracks current-source checks separately from the installed SDK results above.

These are development results. Windows and macOS release qualification remains
pending. The
[release profile](docs/release/v1-profile.md) defines supported configurations
and release requirements. Known limitations and planned improvements are
tracked in the [development findings](matrix/docs/next-version-findings.md).

## Contributing

NIL is developed by Execute Software and its [contributors](CONTRIBUTORS.md).
Community contributions are welcome across the languages, compiler, runtime,
standard library, documentation, and developer tools.

Start with [CONTRIBUTING.md](CONTRIBUTING.md) for the build and test workflow.
Use the [issue tracker](https://github.com/exec-software/exec-nil-framework/issues)
to report bugs or propose changes. Bug reports should include a small program
that reproduces the problem and the commands used to build or run it.

Architectural decisions are recorded in the [design index](docs/design/README.md):
`NIL-` for the shared framework, `NY-` for Ny, and `MAT-` for Matrix.

## Support our work

Execute Software develops these projects in the open, and they stay free to
use. If one of them has been useful to you, a contribution helps fund the time
that goes into it. It is entirely optional, and it does not change what the
project gives you or what the license permits.

[Support us on Ko-fi](https://ko-fi.com/execsoftware).

For enterprise licensing and support, contact
[admin@executesoftware.com](mailto:admin@executesoftware.com).

## License

NIL Framework is licensed under the [MIT License](LICENSE).

Copyright (C) 2008 - 2026 Execute Software.  All rights reserved.

Third-party components retain their own licenses. See the
[toolchain notices](release/THIRD_PARTY_NOTICES.txt) and
[extension notices](vscode/THIRD_PARTY_NOTICES.txt).

# Bundled interpreted applications by default — 2026-12-03

The requested application workflow is interpreted execution with the runtime
embedded in a platform executable. Native compilation remains an explicit
alternative, and loose NIL remains available for development and tooling.
The compiler already supported both executable routes in one source-to-output
command; `nilbuild` had been explicitly selecting loose NIL for its VM route.

`nilbuild build` and `nilbuild run` now select a binary-NIL bundle by default.
`--target vm` names that same backend. `--no-bundle` selects a separate textual
NIL file for VM builds/runs; it also works with `build --target all`, where the
native output is still built normally. It is rejected for a native-only target
or non-build/run commands. Project test-runner targets are unchanged.

The output names are distinct so all routes can coexist:

| Output | Windows | Linux/macOS |
| --- | --- | --- |
| Default interpreted bundle | `name.exe` | `name` |
| Explicit native build | `name.native.exe` | `name.native` |
| Explicit loose NIL | `name.nil` | `name.nil` |

The project description reports `vmOutput`, `nativeOutput`, and `nilOutput`.
Fixed private staging names keep literal project names, including a `.nil`
suffix, independent of the compiler's output-extension rules. Existing input
protection, atomic publication, output locks and failure preservation remain.

A bundled build fingerprints the exact interpreter stub as a build input and
passes that path through the compiler's new `--interpreter` override. Missing
or invalid explicit overrides never fall back to another runtime. Updating the
stub invalidates the bundle cache even if its size and timestamp stay the same.
Loose NIL has independent output/state and does not need a stub to build.

Edition `2026` previously enabled strict bounds through the external runner's
arguments. A copied bundle must retain that policy itself. The compiler's
`--bundle-strict-bounds` option writes a version-2 bundle trailer containing the
execution flags; the interpreter validates and applies them before execution.
Ordinary bundles retain the original `NYBUNDLE` layout. Version 2 uses the
`NYBNDL02` marker and rejects unknown flags and invalid payload sizes. The NIL
payload formats and native backend semantics do not change. Explicit runtime
overrides must be compatible with the compiler's bundle and bytecode formats.

VS Code project tasks prefer the bundled interpreter and expose `noBundle: true`
for loose NIL. Explicit single-file Compile-to-NIL and debugger workflows remain
available. Documentation distinguishes application delivery from those workflows,
including the need to deploy external native libraries and application assets.
The editor's project parser and schema also accept the existing `original` and
`2026` editions; previously the parser rejected that supported manifest field.

The initial focused runs pass all 17 project/bundle/edition and adjacent compiler,
runner and staging tests. All 216 editor tests and the production extension build
pass. The focused coverage includes
copied standalone applications, both payload formats, exact runtime selection,
stub-content invalidation, output coexistence, argument forwarding, and bounds
policy after copying an executable away from its project. Evidence is retained
under `bundled-project-default-20261203-y1udhpe6`; broader results follow after
the committed-source run. No active SDK or release is changed by this work.

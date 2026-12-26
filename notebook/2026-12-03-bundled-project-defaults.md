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

The first committed-source run (`1c1b6c5`) passes 636 local tests with the three
existing PostgreSQL/display environment skips. GitHub source validation
[47209130476](https://github.com/exec-software/exec-nil-framework/actions/runs/47209130476)
passes all 639 LLVM-enabled tests and all 216 editor tests plus the production
extension build. LLVM-disabled validation reports 486 passes, 145 expected
skips, and one failure in the copied-edition fixture.

That failure exposed a test-copy problem: CMake `file(COPY)` skips a destination
with the same timestamp even when the source bytes differ. Fast successive
builds could therefore launch the original-edition copy after building edition
2026. A fixed-timestamp reproduction retains the stale bytes before the fix;
removing only the owned destination before copying installs the new bytes and
preserves executable permissions. The edition fixture now does that, and five
consecutive local repetitions pass. Production code is unchanged by this fix.
`copy-timestamp-proof.json` and `edition-copy-fixed.log` retain this evidence.

The fixture fix (`76954f1`) passes all three jobs in
[source validation 47211085743](https://github.com/exec-software/exec-nil-framework/actions/runs/47211085743).
A fresh local full run exposed an unrelated existing IPC discovery limit:
`nilagent.ipc` missed its synchronously created socket because discovery stopped
after the first 4,096 directory entries, including unrelated temporary files.
This host had 4,878 entries in `/tmp`; no host files were removed to accommodate
the test. The scan now limits matching advertised endpoints to 4,096 and retains
the existing 250 ms deadline on both platform branches. All ten focused IPC
repetitions pass after rebuilding. Failed and successful reports are retained
as `full-ctest-fixed.xml`, `ipc-recheck.xml` and `ipc-discovery-fixed.xml`.

Final local validation at clean source `1bdbd3a71bee2b2d00bfb32851c9d33951d341c8`
passes all 636 runnable tests out of 639. The three environment skips remain
`nil.database-postgresql-client`, `nil.database-postgresql` and `nil.ui-display`.
The installed SDK passes its layout, module, documentation and runtime smoke
validation. Its project contract passes 97 checks with `nilstd` source imports
and another 97 with `nillib` binary-library imports, covering bundled defaults,
isolated copied executables, loose NIL, native output and artifact coexistence.

The separate development SDK candidate is at
`/home/nathan/vm/nil-win11/artifacts/bundled-project-default-20261203-y1udhpe6/sdk-candidate`.
It contains 11 root tools, 19 strictly checked logical standard-library modules,
and 76 compiled documentation pages. Its `manifest.json` SHA-256 is
`711cac42c3edbfc958f1f6a5d5231e5600c1a010812e92daaad581b9daae1908`.
The existing active SDK pointer is unchanged; this candidate is neither an
activation nor a language release declaration.

Final GitHub [source validation 47267585327](https://github.com/exec-software/exec-nil-framework/actions/runs/47267585327)
is green on that exact code revision: LLVM ON passes all 639 tests with no
skips; LLVM OFF passes 487 with 145 expected backend skips and no failures;
the editor passes all 216 tests and its production build. Both the copied
edition fixture and IPC discovery checks pass in both framework jobs. This
evidence update changes only the notebook; the sealed SDK remains pinned to
the validated code revision above. These new results are Linux validation;
this change does not claim a new Windows or macOS qualification run.

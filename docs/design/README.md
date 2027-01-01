# NIL Framework design records

Design records describe the shared framework and its Ny, Matrix and Hivemind front ends.
A design document is not evidence that its command, protocol, or package ships.
Each record states its implementation status and distinguishes current source
paths from future work.

The [platform support matrix](../platform-support.md) records current development
evidence. Historical design rationale remains in each record; an implemented
feature does not by itself qualify every platform or a release package.

## Identifier conventions

| Prefix | Scope |
| --- | --- |
| `NIL-` | Shared compiler, intermediate language, runtime, library, tools, and release contracts |
| `NY-` | Ny-specific syntax and language decisions |
| `MAT-` | Matrix-specific syntax and language decisions |

Assign an unused number within the appropriate prefix. Framework records use
four digits; retained Ny feature references keep their original three-digit
numbers. The identifier belongs in a record's filename, title, and references.
An implementation in shared code does not by itself change the scope of an
older language decision. Matrix's numbered discussion lists are local lists,
not assigned architecture identifiers.

## Framework records

| Identifier | Record | Status |
| --- | --- | --- |
| NIL-0001 | [Production applications are executable conformance specifications](../../notebook/decisions/NIL-0001-production-apps-are-conformance.md) | Accepted |
| NIL-0002 | [`nilinterpreter` is the runtime command](../../notebook/decisions/NIL-0002-nilinterpreter-is-the-runtime-command.md) | Implemented |
| NIL-0003 | [Serialized NIL is a toolchain boundary](../../notebook/decisions/NIL-0003-serialized-nil-is-a-toolchain-boundary.md) | Implemented as a preview |
| NIL-0004 | [Debugger state belongs to the VM](../../notebook/decisions/NIL-0004-debugger-state-belongs-to-the-vm.md) | Implemented as a preview |
| NIL-0005 | [Generated non-void fallthrough is explicit](../../notebook/decisions/NIL-0005-generated-nonvoid-fallthrough-is-explicit.md) | Implemented and verified |
| NIL-0006 | [Opt-in AI control for NIL programs](NIL-0006-ai-module.md) | Implemented local Windows/Unix control, VM inspection and restricted same-process execution checkpoints. VM code replacement uses the separate live SDK host |
| NIL-0007 | [Integer literal widths and range validation](NIL-0007-integer-literal-widths.md) | Implemented |
| NIL-0008 | [Shared project context and default analysis](NIL-0008-project-tooling.md) | Implemented initial local-project profile |
| NIL-0009 | [Workspace source snapshots for analysis](NIL-0009-workspace-analysis.md) | Implemented initial source-overlay contract |
| NIL-0010 | [Compiler bindings for source navigation](NIL-0010-semantic-source-index.md) | Implemented initial partial source index and definition navigation |
| NIL-0011 | [Completion queries at checked lexical scopes](NIL-0011-completion-queries.md) | Implemented initial value-identifier completion query |
| NIL-0012 | [Signature queries at resolved calls](NIL-0012-signature-queries.md) | Implemented initial source-backed call signatures |
| NIL-0013 | [Project-scoped references and transactional rename](NIL-0013-project-semantic-editing.md) | Proposed |
| NIL-0014 | [Explicit formatted text with original expression locations](NIL-0014-formatted-text.md) | Implemented initial scalar/text profile |
| NIL-0015 | [Structural tuples](NIL-0015-structural-tuples.md) | Implemented nonempty typed values and local destructuring |
| NIL-0016 | [Shared text patterns and collected queries](NIL-0016-patterns-and-queries.md) | Implemented initial byte-pattern and eager array-query profiles |
| NIL-0017 | [Versioned NILData and one shared value model](NIL-0017-nildata.md) | Implemented initial bounded document profile |
| NIL-0018 | [A Matrix profile for interactive shell work](NIL-0018-matrix-shell-profile.md) | Pure checking, bounded hosted evaluation and immutable sessions implemented; host commands and Anomalous execution proposed |
| NIL-0019 | [Explicit binding-reference parameters](NIL-0019-binding-reference-parameters.md) | Accepted; initial scalar/text implementation |
| NIL-0020 | [Declaration annotations as shared metadata](NIL-0020-declaration-annotations.md) | Accepted; initial scalar metadata profile |
| NIL-0021 | [Switch statements and expressions with automatic fallthrough](NIL-0021-fallthrough-switch.md) | Accepted; initial literal and payload-free enum selector profile |
| NIL-0022 | [Incremental project builds and NILData configuration](NIL-0022-incremental-project-builds.md) | Implemented initial local project graph and target scheduling profile |
| NIL-0023 | [Dynamic values and Boolean vocabulary](NIL-0023-dynamic-values-and-booleans.md) | Implemented |
| NIL-0024 | [Tests alongside source](NIL-0024-colocated-testing.md) | Implemented initial unit/integration profile |
| NIL-0025 | [Matrix desktop UI](NIL-0025-matrix-desktop-ui.md) | Implemented GTK4 on Linux, Win32 on Windows and AppKit on Intel/Apple Silicon macOS; release qualification remains separate |
| NIL-0044 | [Engine navigation in mounted WebViews](NIL-0044-mounted-browser-navigation.md) | Optional Linux GTK4 provider extension |
| NIL-0047 | [Overlapping panels in a hosted window](NIL-0047-hosted-free-area.md) | Linux GTK4 placement and hosted menu shortcuts |
| NIL-0026 | [Evolving the language without breaking what is written](NIL-0026-language-evolution.md) | Editions implemented in the project manifest |
| NIL-0027 | [Multiline formatted text and structured markup literals](NIL-0027-structured-markup.md) | Implemented initial multiline text and structural markup profile for Ny and Matrix; installed SDK evidence is recorded separately |
| NIL-0028 | [Durable publication and context-owned file locks](NIL-0028-durable-files-and-locks.md) | Implemented POSIX and Windows providers; local-NTFS Windows source and installed development checks pass; stable-release qualification separate |
| NIL-0029 | [Private directory creation, metadata verdicts, and content digests](NIL-0029-private-entries-and-digests.md) | Implemented POSIX ownership/mode and Windows owner-ACL profiles, with a portable digest; Windows source and installed development checks pass |
| NIL-0030 | [Reading a line without faulting at end of input](NIL-0030-end-of-input.md) | Implemented additive surface on every execution route; installed/release SDK qualification separate |
| NIL-0031 | [Games](NIL-0031-games.md) | Implemented for Linux and Windows; installed/release SDK qualification separate |
| NIL-0032 | [Source packages](NIL-0032-source-packages.md) | Implemented in `nilbuild` for source packages; native package artifacts are future work |
| NIL-0033 | [Checked function properties](NIL-0033-checked-properties.md) | Implemented for scalar Ny and Matrix functions in compilers built with Z3 |
| NIL-0037 | [NILMarkup, and rendering that never executes](NIL-0037-nilmarkup.md) | Reader and text renderer implemented, broader proposal open |
| NIL-0034 | [A vector field whose element is not a scalar, on the native route](NIL-0034-native-vectors-of-structs.md) | Populated text and record vector fields verified on Linux x86-64 |
| NIL-0035 | [Disambiguating a name two modules both export](NIL-0035-disambiguating-imported-names.md) | Implemented for imported free functions in Ny and Matrix |
| NIL-0045 | [Public re-exports and transparent type aliases](NIL-0045-public-exports.md) | Shared Ny and Matrix resolution, explicit STL prelude |
| NIL-0048 | [Source selection follows the running compiler](NIL-0048-source-targets.md) | Shared source targets and features, host-aware SDK and linker |
| NIL-0050 | [Matrix constructor lookup](NIL-0050-matrix-constructor-lookup.md) | Resolve record types independently of local values |
| NIL-0051 | [Bundle entry validation](NIL-0051-bundle-entry.md) | Check the generated launch target before publishing |
| NIL-0052 | [Bounded text splitting](NIL-0052-bounded-text-splitting.md) | Preserve the remaining bytes in the final field |
| NIL-0036 | [Infer the enum owner before binding variant payloads](NIL-0036-multi-payload-variant-patterns.md) | Implemented for Ny and Matrix with checked payload arity |
| NIL-0038 | [The terminal below the console](NIL-0038-the-terminal-below-the-console.md) | Implemented for POSIX, interpreter-backed; refused on Windows and the refusal names itself |
| NIL-0039 | [Checked text fields in binary records](NIL-0039-checked-byte-fields.md) | Implemented in the shared source library |
| NIL-0040 | [A host call takes a typed pointer, and freestanding allocation uses the host's region](NIL-0040-host-calls-take-a-typed-pointer.md) | Implemented for `ptr<T>` arguments and freestanding `allocate`/`deallocate`; a pointer result stays refused |
| NIL-0041 | [Tree matching constructors in the Hivemind authoring library](NIL-0041-tree-matching-constructors.md) | Implemented in `hive/hvb.py`; no wire or compiler change |
| NIL-0042 | [Executable notebooks and linked notes](NIL-0042-executable-notebooks.md) | Optional SDK companion, Linux development validation |
| NIL-0043 | [Live notebook state](NIL-0043-live-notebook-state.md) | Ny and Matrix bindings across cells, Linux development validation |
| NIL-0055 | [Growing compact byte arrays](NIL-0055-compact-byte-array-growth.md) | Implemented in the interpreter for Ny and Matrix |
| NIL-0046 | [Scalar cast coverage and external decisions](NIL-0046-scalar-cast-coverage.md) | Implemented for interpreter and bundled routes |
| NIL-0049 | [Unsigned scalar execution](NIL-0049-unsigned-scalars.md) | Ny and Matrix scalars across VM, bundled and LLVM routes |
| NIL-0054 | [Local functions and private globals in another module](NIL-0054-local-functions-and-private-globals.md) | Implemented |
| NIL-0053 | [Reading an existing SQLite database](NIL-0053-read-only-sqlite.md) | Implemented on the tested Linux interpreter |
| NIL-0093 | [Executable context is artifact self-description](NIL-0093-executable-context.md) | Implemented within the documented inspection profile |
| NIL-0179 | [Allow for the first macOS project build](NIL-0179-darwin-project-build.md) | Hosted macOS project verification |
| NIL-0180 | [Unsigned scalar widths are first-class](NIL-0180-unsigned-scalar-widths.md) | Implemented for u8, u16, u32 and u64; u64 text above 2^63 is a recorded limit |
| NIL-0183 | [Default the experimental HTTP server to loopback](NIL-0183-default-the-experimental-http-server-to-loopback.md) | Implemented in the experimental Ny and native HTTP server |
| NIL-0185 | [Name the Goblin lexer's escape byte explicitly](NIL-0185-lexer-escape-byte.md) | Implemented in the Goblin lexer |
| NIL-0187 | [Hivemind Revision 1](NIL-0187-hivemind-revision-1.md) | Implemented in the development SDK. Live profiling requires a POSIX host. |
| NIL-0188 | [Short-circuit graph conditions and call counts](NIL-0188-graph-conditions-and-call-counts.md) | Implemented in Hivemind, the live VM and `nilprofile` |
| NIL-0189 | [Counts-only profiling and aggregate exports](NIL-0189-counts-and-profile-summaries.md) | Implemented in the development SDK |
| NIL-0190 | [Materialize pinned source units before building](NIL-0190-materialize-pinned-source-units.md) | Framework source checkout and hosted build jobs |
| NIL-0194 | [Pin include-safe source units](NIL-0194-pin-include-safe-source-units.md) | Framework integration and Djinn validation |
| NIL-0195 | [Assemble the pinned framework on first use](NIL-0195-first-run.md) | Implemented in the framework launcher and SDK checks |
| NIL-0196 | [Portable assertion paths in compiled libraries](https://github.com/exec-software/exec-nilf-compiler/blob/f49d55404dca5eee43d2fe2e33f7defddf47640b/docs/design/NIL-0196-library-assertion-paths.md) | Compiler component and SDK packaging |
| NIL-0197 | [Check the same component list before every framework build](NIL-0197-build-inputs.md) | Shared Djinn mount verification and CMake checkout diagnostics |
| NIL-0198 | [Reserve stack space for Windows compilation](https://github.com/exec-software/exec-nilf-compiler/blob/f4fd311478befb46e7007431080bbf4a38d017ae/docs/design/NIL-0198-windows-compiler-stack.md) | Windows compiler |
| NIL-0199 | [Verify history and file modes when recovering the source split](NIL-0199-mainline-recovery.md) | Framework integration and drift checks |
| NIL-0200 | [Preserve the nilcheck build script's executable mode](https://github.com/exec-software/exec-nilf-check/blob/4ba72cefc6db3c91881ea41032fe8b002c767dbd/docs/design/NIL-0200-executable-build-script.md) | nilcheck source archive |
| NIL-0201 | [Preserve executable build and test scripts](https://github.com/exec-software/exec-nilf-goblin/blob/5fc892c15e943d33dd7c7423393ce50397b08140/docs/design/NIL-0201-executable-scripts.md) | Goblin source archive |
| NIL-0202 | [Preserve the standard-library guides](https://github.com/exec-software/exec-nilf-std/blob/7b16e2d247e6a6b0f9e8ed54bf252e9523900c00/docs/design/NIL-0202-standard-library-guides.md) | Standard library |
| NIL-0203 | [Document the freestanding host buffer contract](https://github.com/exec-software/exec-nilf-runtime-freestanding/blob/d6cea9b70edd95f6417f414ba242484b255c5780/docs/design/NIL-0203-freestanding-host-buffers.md) | Freestanding runtime |
| NIL-0204 | [Keep the game test display available between windows](NIL-0204-game-test-display.md) | Linux game display contract and private Xvfb lifetime |
| NIL-0205 | [Check that niltest continues after a timeout](NIL-0205-niltest-timeout-fixture.md) | Per-case process fixture deadline and post-timeout evidence |
| NIL-0206 | [Restore hosted Matrix submissions in the compiler unit](https://github.com/exec-software/exec-nilf-compiler/blob/f4fd311478befb46e7007431080bbf4a38d017ae/docs/design/NIL-0206-matrix-sessions.md) | Hosted compiler and VM |
| NIL-0207 | [Include the NIL binding source in the linker archive](https://github.com/exec-software/exec-nilf-linker/blob/4fcdca4616167aae68fd3649ab2984264c2074ba/docs/design/NIL-0207-package-linker-binding.md) | Linker source package |
| NIL-0208 | [Ship the Hivemind project test in the niltest archive](https://github.com/exec-software/exec-nilf-test/blob/35fb565233ccfe05afd99a5e1d9d1ea823a7e89c/docs/design/NIL-0208-package-hivemind-project-test.md) | Test runner source package |
| NIL-0209 | [Keep VSIX contents consistent in Djinn source packages](https://github.com/exec-software/exec-nilf-vscode/blob/13c4e7c0be2c3767bcd75f51d4de0cd166ca59fe/docs/design/NIL-0209-vsix-source-packaging.md) | Editor source package and VSIX contents |
| NIL-0210 | [Verify Djinn archives against the pinned source](NIL-0210-source-archive-coverage.md) | Per-unit packaging and first-run CI |
| NIL-0211 | [Query regenerated Hivemind graphs](NIL-0211-regenerated-graphs.md) | SDK editor and function profiling |
| NIL-0212 | [Author and measure live Hivemind frames](NIL-0212-live-hivemind-frames.md) | SDK authoring and passive frame windows |
| NIL-0213 | [Measure the live VM heap](https://github.com/exec-software/exec-nilf-compiler/blob/c0ad613ec58f245fb6f0c9ba8501db958963803c/docs/design/NIL-0213-live-frame-heap.md) | VM heap and collection counters |
| NIL-0214 | [Report live frame measurements](https://github.com/exec-software/exec-nilf-interpreter/blob/47b219d8af62fa7da3d1aeb5270a7d608aa526b7/docs/design/NIL-0214-live-frame-metrics.md) | Interpreter profiling protocol |
| NIL-0215 | [Review eager choices and measure live calls](NIL-0215-hivemind-choice-costs.md) | Graph editor, authoring and frame profiling |
| NIL-0216 | [Trace generated graph operations to their builders](NIL-0216-hivemind-generator-origins.md) | Hivemind SDK, debugger queries and live profiling |
| NIL-0217 | [Rank measured graph nodes and share repeated literal operands](NIL-0217-hivemind-measured-nodes.md) | Hivemind authoring and live profiling |
| NIL-0218 | [Compare matching runs and move scalar literals out of hot loops](NIL-0218-hivemind-paired-frames.md) | Hivemind authoring and live profiling |
| NIL-0220 | [Preserve typed values across desktop runtime calls](https://github.com/exec-software/exec-nilf-compiler/blob/c0ad613ec58f245fb6f0c9ba8501db958963803c/docs/design/NIL-0220-desktop-runtime.md) | nilcompiler component |
| NIL-0221 | [Inspect workspace modules without running them](https://github.com/exec-software/exec-nilf-interpreter/blob/47b219d8af62fa7da3d1aeb5270a7d608aa526b7/docs/design/NIL-0221-inspect-workspace-modules.md) | nilinterpreter component |
| NIL-0222 | [Link the configured YAML library into native programs](https://github.com/exec-software/exec-nilf-linker/blob/e70f3e68d63590109767b5bfd450add106d94682/docs/design/NIL-0222-link-native-yaml-dependency.md) | nillinker component |
| NIL-0223 | [Honor strict array bounds on DAP launch](https://github.com/exec-software/exec-nilf-debugger/blob/047ff7900c16b2e749cf8030ac7ce88e53d78d0b/docs/design/NIL-0223-honor-strict-bounds-on-dap-launch.md) | nildebugger component |
| NIL-0224 | [Bounded desktop operations in the standard library](https://github.com/exec-software/exec-nilf-std/blob/1c8151bed149cf11e7ac56447f5af26d345a5f48/docs/design/NIL-0224-desktop-library.md) | nilstd component |
| NIL-0225 | [Guarded project and standalone builds](https://github.com/exec-software/exec-nilf-build/blob/d8f274bc2f6486a8286fe09cc3091187e85eb774/docs/design/NIL-0225-guarded-project-builds.md) | nilbuild component |
| NIL-0226 | [Build a consistent Linux desktop SDK](NIL-0226-desktop-sdk.md) | Runtime, source packages and application verification |
| NIL-0227 | [Group measured operations and short-circuit record validation](NIL-0227-hivemind-operation-costs.md) | Hivemind profiling and checked array writes |
| NIL-0228 | [Track added and saved work for matching runs](NIL-0228-hivemind-paired-groups.md) | Hivemind profiling across live reloads |
| NIL-0229 | [Inspect a retained run and its preceding frames](NIL-0229-hivemind-frame-endpoints.md) | Hivemind live and offline profiling |
| NIL-0230 | [Compile C and C++ companions with Clang](NIL-0230-clang-companion-driver.md) | SDK driver and x86-64 ELF profile |
| NIL-0231 | [Emit independently linkable freestanding functions](NIL-0231-freestanding-function-sections.md) | Library size and GNU assembly compatibility |
| NIL-0232 | [Emit Make dependencies for freestanding objects](NIL-0232-freestanding-dependencies.md) | Incremental C and C++ builds |
| NIL-0233 | [Emit freestanding C and C++ debug information](NIL-0233-freestanding-debug-info.md) | DWARF and source path remapping |
| NIL-0236 | [Export one freestanding function](NIL-0236-freestanding-export.md) | LLVM assembler and x86-64 ELF calling convention |
| NIL-0237 | [Export a freestanding function for Darwin x86-64](NIL-0237-darwin-freestanding-export.md) | LLVM assembler and x86-64 Mach-O external names |
| NIL-0239 | [A monotonic clock for hosted native programs](https://github.com/exec-software/exec-nilf-compiler/blob/c0ad613ec58f245fb6f0c9ba8501db958963803c/docs/design/NIL-0239-native-monotonic-clock.md) | nilcompiler component |
| NIL-0240 | [Run a scratchpad in any frontend](NIL-0240-scratchpad-entries.md) | Ny, Matrix, Hivemind and the live SDK |
| NIL-0241 | [Verify freestanding Boolean expressions in the framework](NIL-0241-freestanding-boolean-integration.md) | Native Linux x86-64 check for [runtime decision NIL-0240](https://github.com/exec-software/exec-nilf-runtime-freestanding/blob/de33c5e198693c82d6b684343426cbbe8dd77529/docs/design/NIL-0240-freestanding-integer-booleans.md) |
| NIL-0242 | [Read bounded output at a live boundary](NIL-0242-live-stdout.md) | SDK host and Djinn live sessions |
| NIL-0243 | [Preserve finite f64 values in live snapshots](https://github.com/exec-software/exec-nilf-interpreter/blob/47b219d8af62fa7da3d1aeb5270a7d608aa526b7/docs/design/NIL-0243-live-f64-snapshots.md) | Interpreter state inspection |
| NIL-0244 | [Replay named inputs across live edits](NIL-0244-live-checkpoints.md) | Hivemind SDK and Djinn live sessions |
| NIL-0245 | [Elide redundant integer conversions](https://github.com/exec-software/exec-nilf-compiler/blob/c0ad613ec58f245fb6f0c9ba8501db958963803c/docs/design/NIL-0245-integer-boundaries.md) | Shared compiler emitter |
| NIL-0246 | [Account for both sides of a live profile](NIL-0246-window-totals.md) | SDK profiler and compiler verification |
| NIL-0247 | [Set a graph probe limit for a live session](NIL-0247-live-probe-limit.md) | Hivemind SDK, Djinn projects and replay |
| NIL-0248 | [Replay executed Hivemind sites across SDK builds](NIL-0248-probe-regression.md) | nilprofile, Hivemind SDK and Djinn projects |
| NIL-0249 | [Compare Ny and Matrix source lines and checkpoint state](NIL-0249-line-regression.md) | nilprofile, live debugger and Djinn projects |
| NIL-0250 | [Sample repeated visits to a live probe](https://github.com/exec-software/exec-nilf-interpreter/blob/47b219d8af62fa7da3d1aeb5270a7d608aa526b7/docs/design/NIL-0250-repeated-probes.md) | Interpreter live protocol |
| NIL-0251 | [Compare ordered debugger observations across live frames](NIL-0251-frame-traces.md) | nilprofile, Hivemind SDK and Djinn projects |
| NIL-0252 | [Stream visits to a live probe](https://github.com/exec-software/exec-nilf-interpreter/blob/47b219d8af62fa7da3d1aeb5270a7d608aa526b7/docs/design/NIL-0252-stream-probe-visits.md) | Interpreter live protocol |
| NIL-0253 | [Compare every visit to one debugger location](NIL-0253-visit-diff.md) | nilprofile, Hivemind SDK and Djinn projects |
| NIL-0254 | [Identify the immediate caller of a streamed probe](https://github.com/exec-software/exec-nilf-interpreter/blob/47b219d8af62fa7da3d1aeb5270a7d608aa526b7/docs/design/NIL-0254-live-probe-caller.md) | Interpreter live protocol |
| NIL-0255 | [Explain graph differences at the observed call site](NIL-0255-visit-causes.md) | nilprofile, Hivemind SDK and Djinn projects |
| NIL-0256 | [Follow nested calls in one streamed probe](https://github.com/exec-software/exec-nilf-interpreter/blob/47b219d8af62fa7da3d1aeb5270a7d608aa526b7/docs/design/NIL-0256-nested-probe-callers.md) | Interpreter live protocol |
| NIL-0257 | [Follow arguments through forwarding functions](NIL-0257-forwarded-arguments.md) | nilprofile, Hivemind SDK and Djinn projects |
| NIL-0258 | [Observe numeric operands in a suspended graph caller](https://github.com/exec-software/exec-nilf-interpreter/blob/47b219d8af62fa7da3d1aeb5270a7d608aa526b7/docs/design/NIL-0258-caller-arithmetic.md) | Interpreter live protocol |
| NIL-0259 | [Trace observed inputs of arithmetic call arguments](NIL-0259-arithmetic-traces.md) | nilprofile, Hivemind SDK and Djinn projects |
| NIL-0260 | [Observe a graph helper after it returns](https://github.com/exec-software/exec-nilf-interpreter/blob/47b219d8af62fa7da3d1aeb5270a7d608aa526b7/docs/design/NIL-0260-completed-probe-calls.md) | Interpreter live protocol |
| NIL-0261 | [Explain values supplied by completed graph calls](NIL-0261-completed-call-traces.md) | nilprofile, Hivemind SDK and Djinn projects |
| NIL-0262 | [Follow chains of completed graph calls](https://github.com/exec-software/exec-nilf-interpreter/blob/47b219d8af62fa7da3d1aeb5270a7d608aa526b7/docs/design/NIL-0262-completed-call-chains.md) | Interpreter live protocol |
| NIL-0263 | [Trace nested and sibling graph results](NIL-0263-completed-call-chains.md) | nilprofile, Hivemind SDK and Djinn projects |
| NIL-0264 | [Author counted loops once for live and native NIL](NIL-0264-graph-spans.md) | Hivemind SDK and Djinn projects |
| NIL-0265 | [Author Hivemind integer graphs in NIL](https://github.com/exec-software/exec-nilf-std/blob/09fcfa9acaf13ec32958158882eadc0bae4f33ae/docs/design/NIL-0265-hivemind-graph-writer.md) | Standard library |
| NIL-0266 | [Capture local values for direct calls](https://github.com/exec-software/exec-nilf-compiler/blob/5810b3a50841e66fa697ce1128a24bfe5358f3a6/docs/design/NIL-0266-local-closures.md) | Compiler and all three frontends |
| NIL-0267 | [Define typed arithmetic on records](https://github.com/exec-software/exec-nilf-compiler/blob/5810b3a50841e66fa697ce1128a24bfe5358f3a6/docs/design/NIL-0267-record-operators.md) | Compiler and all three frontends |
| NIL-0268 | [Check function hooks, signature accessors and lexical cleanup](https://github.com/exec-software/exec-nilf-compiler/blob/5810b3a50841e66fa697ce1128a24bfe5358f3a6/docs/design/NIL-0268-checked-authoring.md) | Compiler and all three frontends |
| NIL-0269 | [Generate a graph on the VM or as native code](NIL-0269-graph-authoring.md) | Djinn SDK and integration tests |
| NIL-0270 | [Typed predicates and literal lookup in integer kernels](https://github.com/exec-software/exec-nilf-std/blob/e421637f9dd3b4f009c79a7a06b2fb179ebf2ca8/docs/design/NIL-0270-integer-kernel-predicates.md) | Standard library |
| NIL-0271 | [Derive an editable graph from a scalar function](https://github.com/exec-software/exec-nilf-compiler/blob/8b60851cd6ee284120dce9d49e4615470527b2b6/docs/design/NIL-0271-kernel-builders.md) | Compiler and all three frontends |
| NIL-0272 | [Build and replay integer kernels in the SDK](NIL-0272-terrain-kernels.md) | Djinn SDK and integration tests |
| NIL-0273 | [Recover the owner of a generated integer graph](https://github.com/exec-software/exec-nilf-std/blob/a0005d3014edc85b0bfe80cb832b05c84c37d808/docs/design/NIL-0273-graph-ownership.md) | Standard library |
| NIL-0274 | [Compose integer kernels in one graph](https://github.com/exec-software/exec-nilf-compiler/blob/f9133753a7e6e824e788863cf444283a33509cb0/docs/design/NIL-0274-composed-kernels.md) | Compiler and all three frontends |
| NIL-0275 | [Check and replace a generated graph in a running program](NIL-0275-graph-replacement.md) | Djinn SDK and Hivemind editor |
| NIL-0276 | [Check graph batches and restore selected bodies](NIL-0276-live-graph-batches.md) | Hivemind editor and live SDK |
| NIL-0277 | [Report disk inputs from a checked binary build](https://github.com/exec-software/exec-nilf-compiler/blob/7fdd1e67c27c9b969f70777da6017cfc1719b3bd/docs/design/NIL-0277-dependency-report.md) | Compiler and all three frontends |
| NIL-0278 | [Use the checked build for live dependency tracking](NIL-0278-production-reload.md) | Djinn SDK and Hivemind watcher |
| NIL-0279 | [Fill a checked array window in one typed operation](https://github.com/exec-software/exec-nilf-compiler/blob/30f6a7a6c91b6616375bc139a89c9960b36079ca/docs/design/NIL-0279-checked-array-fill.md) | Matrix parser, VM and native runtime |
| NIL-0280 | [Back the existing checked array fill with a typed intrinsic](https://github.com/exec-software/exec-nilf-std/blob/81d35897777f824356a5a156bb3e725f6122e86a/docs/design/NIL-0280-checked-array-fill.md) | Standard library collections |
| NIL-0281 | [Ship a common checked array fill for all three frontends](NIL-0281-checked-fill-sdk.md) | Djinn SDK and array tests |
| NIL-0282 | [Validate a complete array layout before filling its rows](https://github.com/exec-software/exec-nilf-compiler/blob/b355ac11328613a41a51f7023519079813a6f41e/docs/design/NIL-0282-checked-array-rows.md) | Compiler and runtime |
| NIL-0283 | [Fill checked rows in a shared array](https://github.com/exec-software/exec-nilf-std/blob/32a2f0549fce9f97bb4163c0e304f99d54ce105e/docs/design/NIL-0283-checked-array-rows.md) | Standard library collections |
| NIL-0284 | [Ship checked row fills for Ny, Matrix and Hivemind](NIL-0284-checked-rows-sdk.md) | Djinn SDK and array tests |
| NIL-0285 | [Opt into freestanding C++ static lifetimes](NIL-0285-static-lifetimes.md) | Explicit target support for initialization, guards and teardown |
| NIL-0286 | [Pack scaled BGR24 pixels into a checked byte window](https://github.com/exec-software/exec-nilf-compiler/blob/9f2fba732e5bf364f7e0d55122b07fcc47b58174/docs/design/NIL-0286-checked-bgr24-packing.md) | Compiler and runtime |
| NIL-0287 | [Pack scaled BGR24 rasters into caller-owned storage](https://github.com/exec-software/exec-nilf-std/blob/fc1c1387d3ab09bd61237868b65d3f913b7d32bf/docs/design/NIL-0287-bgr24-raster-packing.md) | Standard library image module |
| NIL-0288 | [Ship a shared BGR24 packer for Ny, Matrix and Hivemind](NIL-0288-raster-packing-sdk.md) | Djinn SDK and raster tests |
| NIL-0289 | [Read a pinned pixel from a Hivemind data graph](https://github.com/exec-software/exec-nilf-std/blob/7086e9b20f3cf6963829a70ab47bcd3560f56f31/docs/design/NIL-0289-pinned-data-graphs.md) | Shared standard library |
| NIL-0290 | [Ship data graphs and constrained live edits](NIL-0290-data-graphs.md) | Hivemind SDK and cross-language tests |
| NIL-0291 | [Select freestanding x87 and SSE2](NIL-0291-x87-sse2.md) | Floating-point ABI and explicit target headers |
| NIL-0292 | [Which language, and why](NIL-0292-which-language-and-why.md) | Ny, Matrix, Hivemind and the compiler |
| NIL-0293 | [Let a tool ask the framework to decode source](NIL-0293-decode-source-for-tools.md) | nilassembler, nillsp and Djinn's code graph |
| NIL-0294 | [Select freestanding C++ RTTI](NIL-0294-freestanding-rtti.md) | Opt in to type descriptors and runtime casts |
| NIL-0295 | [Select freestanding exceptions and unwind tables](NIL-0295-freestanding-exceptions.md) | Compile C++ exception handlers and unwind through C frames |
| NIL-0296 | [Find graph calls and compare renamed files](NIL-0296-graph-call-queries.md) | Hivemind SDK and nilprofile |
| NIL-0297 | [Compose strict conditions and call graph declarations](NIL-0297-graph-authoring.md) | Hivemind SDK and compiler execution tests |
| NIL-0298 | [Probe a pinned byte across all three languages](https://github.com/exec-software/exec-nilf-std/blob/75a3a4aafed5b2135a623f1532084e96a69cbd07/docs/design/NIL-0298-pinned-bytes.md) | Shared standard library |
| NIL-0299 | [Inspect and replay binary assets through the SDK](NIL-0299-asset-archives.md) | Hivemind SDK and compiler execution tests |
| NIL-0300 | [Read a bounded logical range from one pinned HVD1 graph](https://github.com/exec-software/exec-nilf-std/blob/8eb34fe0758a9da345912b5fc78adfa133c2a7ed/docs/design/NIL-0300-pinned-ranges.md) | Shared standard library |
| NIL-0301 | [Bind typed asset views to checked byte ranges](NIL-0301-asset-views.md) | Hivemind SDK and compiler execution tests |
| NIL-0302 | [Watch text and synchronized audio and video tracks](NIL-0302-media-watches.md) | Hivemind SDK and compiler execution tests |
| Test runner NIL-0297 | [Reduce and replay generated inputs](https://github.com/exec-software/exec-nilf-test/blob/685e1ae2d2108a4001bae5417009fc7029ed0f3c/docs/design/NIL-0297-property-replay.md) | Test runner |
| Project driver NIL-0299 | [Replay generated tests from a project](https://github.com/exec-software/exec-nilf-build/blob/bb7c882c30b823a0d83709b23963f21b3e9e78a7/docs/design/NIL-0299-project-replay.md) | Project driver |
| Compiler and harness NIL-0301 | [Check generated test inputs](https://github.com/exec-software/exec-nilf-compiler/blob/4704b6a3c8844d529b6fdd1b5471e482e166ef3d/docs/design/NIL-0301-generated-tests.md) | Compiler and harness |
| Compiler NIL-0302 | [Fix wall time for a test build](https://github.com/exec-software/exec-nilf-compiler/blob/4704b6a3c8844d529b6fdd1b5471e482e166ef3d/docs/design/NIL-0302-test-clock.md) | Compiler |
| NIL-0303 | [Check selected service implementations and report their call paths](https://github.com/exec-software/exec-nilf-compiler/blob/b39a3c84d6f83d1ae5ed985163df015b0b558321/docs/design/NIL-0303-test-providers.md) | Compiler |
| NIL-0304 | [Record and replay test providers](https://github.com/exec-software/exec-nilf-test/blob/8194dac6e69806ae08cfb4681195b0c191c14810/docs/design/NIL-0304-provider-replay.md) | Test runner |
| NIL-0305 | [Select test providers from a project](https://github.com/exec-software/exec-nilf-build/blob/0ec01e3b39085c942f4fe0e16b4106adc6c148ea/docs/design/NIL-0305-project-providers.md) | Project driver |
| NIL-0306 | [Trace and replay selected services across the framework](NIL-0306-service-testing.md) | Paired SDK and route validation |
| NIL-0307 | [Check integer ranges at record construction](https://github.com/exec-software/exec-nilf-compiler/blob/282e2c819e48ecb07d20eff7cd4ba553fa6a69fa/docs/design/NIL-0307-integer-ranges.md) | Compiler |
| NIL-0308 | [Include refinement policy in project build identity](https://github.com/exec-software/exec-nilf-build/blob/43db6db9cc4ee0f60e84cd1f2548a5c689b850ee/docs/design/NIL-0308-refinement-cache.md) | Project driver |
| NIL-0309 | [Share checked integer ranges across NIL languages](NIL-0309-integer-refinements.md) | Paired SDK and route validation |
| NIL-0310 | [Report escaping typed faults from checked NIL](https://github.com/exec-software/exec-nilf-compiler/blob/97175ef94c30f30f3c53cd72cecf580bb5b35562/docs/design/NIL-0310-escaping-faults.md) | Compiler |
| NIL-0311 | [Compare escaping faults with actual execution](NIL-0311-fault-report.md) | Paired SDK and route validation |
| NIL-0312 | [Select conditional source and the object ABI together](https://github.com/exec-software/exec-nilf-compiler/blob/f14031c4a986e9e7b1ef95e4188b498ed19f115f/docs/design/NIL-0312-target-objects.md) | Compiler |
| NIL-0313 | [Isolate project outputs and cache entries per target](https://github.com/exec-software/exec-nilf-build/blob/4c9adf937828ed38ea256f5e3f98ac95ef42a86c/docs/design/NIL-0313-target-builds.md) | Project builder |
| NIL-0314 | [Test target selection through the shipped SDK](NIL-0314-platform-builds.md) | SDK integration |
| NIL-0315 | [Request general-purpose registers for freestanding x86-64 ELF](https://github.com/exec-software/exec-nilf-assembler/blob/f95dc98e51c3ebb6daf152101de72e7673bbb690/docs/design/NIL-0315-general-regs-only.md) | Assembler |
| NIL-0316 | [Replay the same generated case across NIL languages and routes](NIL-0316-replayable-tests.md) | Matched framework tools and regression tests |
| NIL-0317 | [Checked effects in Hivemind](NIL-0317-hivemind-effects.md) | SDK authoring and existing shared scalar limits |
| NIL-0318 | [Keep graph effects and accepted media authoring together](NIL-0318-graph-sdk-integration.md) | SDK integration |
| NIL-0319 | [Resolve a function that shares its module's name](https://github.com/exec-software/exec-nilf-compiler/blob/58cff93edd5ecebf302ada8249155d5659f12772/docs/design/NIL-0319-module-call-resolution.md) | Compiler |
| NIL-0320 | [Exercise the mixed application as a compiler fixture](NIL-0320-mixed-project-regression.md) | Ny and Matrix |
| NIL-0321 | [Check SDK evidence against its physical workspace](NIL-0321-macos-sdk-controls.md) | macOS staging controls |
| NIL-0322 | [Verify target objects and native execution on Windows x64](NIL-0322-windows-targets.md) | Windows target validation |
| NIL-0323 | [Link an iOS application and verify the displayed result](NIL-0323-ios-application.md) | iOS application |
| NIL-0324 | [Select a local directory through the GTK dialog provider](https://github.com/exec-software/exec-nilf-compiler/blob/c3e2742d3fad7931379b986002feb7da3b030b5a/docs/design/NIL-0324-gtk-folder-dialog.md) | Runtime |
| NIL-0325 | [Expose folder selection through nil.std.ui](https://github.com/exec-software/exec-nilf-std/blob/12a888372b8ce0caec5ab4b17848cc1174c2e2ec/docs/design/NIL-0325-folder-dialog.md) | Standard library |
| NIL-0326 | [Discover and compile tests for a destination](https://github.com/exec-software/exec-nilf-compiler/blob/c3e2742d3fad7931379b986002feb7da3b030b5a/docs/design/NIL-0326-target-test-harness.md) | Compiler |
| NIL-0327 | [Verify selected tests and window-owned folder dialogs](NIL-0327-platform-contracts.md) | SDK integration |
| NIL-0328 | [Preserve workspace APIs in the folder chooser SDK](https://github.com/exec-software/exec-nilf/blob/3fed55949064c092379cf12772c86057e7795b4c/docs/design/NIL-0328-hosted-folder-dialog.md) | Hosted editor branch |
| NIL-0329 | [Distinguish unknown widgets from unavailable controls](NIL-0329-appkit-widget-diagnostics.md) | AppKit |
| NIL-0330 | [Verify each SQLite read-only control](https://github.com/exec-software/exec-nilf-compiler/blob/42a029621877000c3a7885b9c78ff5df70d54813/docs/design/NIL-0330-sqlite-readonly-controls.md) | Database provider |
| NIL-0331 | [Separate journal ownership from SQLite transactions](NIL-0331-hive-journal-locks.md) | Hive |
| NIL-0332 | [Use physical workspaces for hosted fixture output](NIL-0332-apple-test-workspaces.md) | macOS checks |
| NIL-0333 | [Measure system SQLite controls on both Mac hosts](NIL-0333-apple-sqlite-probe.md) | Provider checks |
| NIL-0334 | [Wait for the GTK folder path to finish rendering](NIL-0334-gtk-chooser-readiness.md) | Linux display checks |

## Retained Ny feature references

These identifiers already appeared in implementation comments. Their original
standalone records are not in this repository; the links identify the code
that retains each reference. They do not expand the supported release profile.

| Identifier | Subject | Implementation |
| --- | --- | --- |
| NY-001 | Scalar annotations and return-boundary lowering | [Code generator](../../nilcompiler/src/codegen.cpp) |
| NY-002 | Method dispatch from declared types when checking is disabled | [Code generator](../../nilcompiler/src/codegen.cpp) |
| NY-003 | Floating-point text formatting | [VM](../../nilcompiler/src/vm.cpp) |
| NY-020 | Iterator protocol for `for-in` loops | [VM](../../nilcompiler/src/vm.cpp) |
| NY-050 | Constant declarations | [Parser](../../nilcompiler/src/parser.cpp), [AST](../../nilcompiler/src/ast.hpp) |

## Other design work

- [Matrix design and status](../../matrix/README.md), including the current
  [front-end plan](../../matrix/docs/front-end-plan.md).
- [nypm package-manager proposal](nypm.md); no `nypm` command is built. `nilbuild` implements its first three milestones as [source packages](NIL-0032-source-packages.md).
- [Research notebook](../../notebook/README.md) for dated implementation evidence
  and proposals that have not been assigned architecture identifiers.

## Identifier migration

The public framework naming pass on 2026-10-16 made these changes. Old spellings
appear only in this crosswalk so that earlier development notes remain traceable.

| Previous reference | Current reference |
| --- | --- |
| `NYD-0001` | `NIL-0001` |
| `Decision 0002` through `Decision 0005` | `NIL-0002` through `NIL-0005` |
| `NYG-002` | `NIL-0006` (avoids a collision with the runtime-command record) |
| `ADR 0093` | `NIL-0093` |
| `ADR 0180` | `NIL-0180` |
| `NYL-001`, `NYL-002`, `NYL-003`, `NYL-020`, `NYL-050` | `NY-001`, `NY-002`, `NY-003`, `NY-020`, `NY-050` |

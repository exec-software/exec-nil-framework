# Tool reference

NIL Framework's tools cover Ny/Matrix source compilation, NIL interpretation, debugging,
basic editor services, and explicit native assembly/link stages. The schema
extractor and agent controller remain previews with unstable interfaces.

Commands below use the installed SDK path from `./scripts/build-sdk.sh`. Add
`sdk` to `PATH`, or prefix each command with that directory. SDK commands
live directly at the SDK root.

For contract review, the [proof record guide](proof-records.md) covers the
compiler's `--analyze --proof-record` option and the source checkout's
`nilproof.py` helper for comparison and independent solver replay.

For interactive work, [nilnotebook](nilnotebook.md) runs Python, Ny,
Matrix and textual NIL cells and connects them to Markdown notes.
The SDK manual includes the optional installation kit.

## SDK contract

A complete SDK has the following top-level shape:

```text
nilcompiler  nilinterpreter  nilassembler  nillinker
nillsp       nildebugger     nilschema     nilagent
nilbuild     aperture        niltest       nilprofile
nilcc        hive.zip
nillib/      nilstd/         docs/         manifest.json
```

`nilstd` contains the standard-library Ny and Matrix source hierarchy (`.ny`,
`.matrix`, and `.mat`). `nillib` mirrors
that hierarchy with strictly type-checked binary `.nil` artifacts. A compiler
consumer can resolve imports from either tree; SDK validation deliberately
compiles its smoke program with only `nillib` visible. `docs` contains generated
HTML, and `manifest.json` records the build configuration, module inventory,
aliases, and hashes for the SDK files. The SDK builder validates all of these
artifacts before it publishes the generation.

NIL v2 libraries are bootstrap module capsules: they contain compiled NIL
bodies plus the checked Ny or Matrix source interface needed for generic instantiation
and semantic analysis. The current compiler re-checks that embedded interface
and regenerates imported bodies. Direct compiled-body linking is a later format
step, so `nillib` is a source-independent distribution today, not yet a
zero-recompilation module cache.

Validation continues to accept earlier sealed `nil.sdk.v1` generations with
nine through twelve commands. New SDKs include thirteen commands and a matching
`hive.zip`. Packaging checks tool identities and hashes. Aperture retains
its own preview version.

## `nilcc`

Use Clang to compile C and C++ alongside native NIL code. Install Clang
18 or later and the host development libraries. Set `NIL_CLANG` to a
single executable path to select a different Clang. The SDK includes the
driver, while Clang and the C and C++ libraries come from your toolchain.
The default modes are C23 and C++23. Use `-std=` to select another mode
supported by that installation. Check individual language and library
features on the target you intend to ship.

```sh
nilcc cc -c sum.c -o sum.o
nilcc c++ main.cpp sum.o -o demo
nilcc cc --freestanding -c sum.c -o sum-vessel.o -MMD -MF sum-vessel.d
nilcc c++ --freestanding -S -emit-llvm worker.cpp -o worker.ll
```

Hosted invocations pass arguments to the corresponding Clang driver and
inherit its normal system headers and libraries. Use C linkage for symbols
shared with Ny. A hosted C++ final link can also accept native NIL objects
when you supply their runtime dependencies.

Place `--freestanding` immediately after `cc` or `c++` for a single
x86-64 ELF translation unit. Select `-c`, `-S`, `-E` or `-fsyntax-only`.
For `-c` and `-S`, specify `-o FILE` or `-o -` for standard output.
The driver rejects output symlinks and aliases of the source. It replaces
an existing file only after a successful compile. Preprocessing defaults
to standard output and syntax checking takes no output path.

For Make or Ninja builds, use `-MD -MF FILE` to include every header or
`-MMD -MF FILE` to omit system headers. Both require a named `-c` or
`-S` output. The generated rule names that output with Make quoting.
Use `-MT TARGET` for a literal target or `-MQ TARGET` for a quoted one.
Add `-MP` for phony header targets. Compiler errors preserve both
previous files. See [NIL-0232](../design/NIL-0232-freestanding-dependencies.md)
for publication order and failure behavior.

Combine `-emit-llvm` with `-c` for bitcode or `-S` for textual IR.
The default is `-Os`. See `nilcc --help` for include, macro, optimization
and warning options. Use `-I` or `-isystem` only with target-compatible
headers. The profile keeps Clang resource headers and excludes ambient
host headers, response files and driver configuration. It disables the
red zone and PIE. Unwind tables, C++ exceptions, vector and floating-point
registers, runtime type information and thread-safe static initialization
are disabled by default. The target uses the large code model to match `nilassembler --freestanding --no-red-zone --code-model large`.
Provide startup and a linker script on the target. Clang may still emit
calls to memory routines or other helpers that the final link must resolve.

For targets that preserve x87 and SSE2 state across service calls and
task switches, use `nilcc cc --freestanding --x87-sse2 -c sample.c -o sample.o`
or the equivalent C++ command. This enables scalar floating-point
arguments and returns. AVX stays disabled. Use `-include FILE` for a
target header that must precede the source, such as an ABI marker.
See [NIL-0291](../design/NIL-0291-x87-sse2.md).

Use `nilcc c++ --freestanding --static-lifetimes -c example.cpp -o example.o`
only when the target runs the initializer array and supplies C++ destructor
registration and local static guards. This permits dynamic initialization,
retains the compiler's guard calls and leaves the other ABI restrictions
in place. The default rejects global constructors and exit-time destructors.
See [NIL-0285](../design/NIL-0285-static-lifetimes.md).

Use `nilcc c++ --freestanding --rtti -c example.cpp -o example.o` for
`typeid` or runtime-checked `dynamic_cast` operations. Supply the target's
`<typeinfo>` and ABI runtime. Use the same RTTI setting for all translation
units that share a polymorphic hierarchy, including archive members.
This option works independently of `--x87-sse2` and `--static-lifetimes`.
RTTI alone leaves exceptions disabled. See [NIL-0294](../design/NIL-0294-freestanding-rtti.md).

Use `nilcc c++ --freestanding --exceptions -c handler.cpp -o handler.o`
for code that throws, catches or needs C++ cleanup during unwinding.
This enables DWARF exceptions, RTTI and synchronous unwind tables.
Compile intervening C frames with
`nilcc cc --freestanding --unwind-tables -c bridge.c -o bridge.o`.
The same option adds unwind records to C++ without enabling cleanup
handlers or changing the RTTI setting. Keep the unwind records and
exception tables at link time and provide an unwinder and the C++ ABI
runtime on the target. See [NIL-0295](../design/NIL-0295-freestanding-exceptions.md).

Use `-g` for source locations and variable information, or
`-gline-tables-only` for smaller location tables. Choose a DWARF version
with `-gdwarf-4` or `-gdwarf-5`. Clang also accepts `-g0` through `-g3`.
Use `-ffile-prefix-map=/build=/src` to remap a build root in debug paths
and `__FILE__`. Target linkers must handle nonloaded debug sections.
See [NIL-0233](../design/NIL-0233-freestanding-debug-info.md).

Use `-ffunction-sections` and `-fdata-sections` when building freestanding
libraries for a linker that can remove unused functions or data. The consumer chooses the
linker's collection policy. Freestanding C++ omits Clang autolink metadata
so GNU `as` can assemble the resulting `-S` output with fatal warnings.

## `nilprofile`

Profile a trusted Hivemind, Ny or Matrix program in the VM. Python 3.8 or
later must be on PATH. The report identifies Hivemind operations by
function and stable node ID. Ny and Matrix locations use source lines.

```sh
nilprofile main.hvb --save run.json --limit 10
nilprofile --read run.json --sort allocated
nilprofile --read run.json --sort errors
nilprofile --read run.json --sort calls
nilprofile --read run.json --by-target
```

Only the first command executes the program. Use a new capture file.
Capture takes one runnable source entry. Compiled `.nil` files are unsupported.
Pass import directories with `-I` and guest arguments after `--`. The guest runs
with strict bounds, EOF on standard input and normal file effects.
The JSON report includes elapsed time between VM instructions, logical
memory tracked by Aperture, VM call dispatches and counts of raises,
rethrows and terminal VM errors. Handled faults are counted too.

For repeated runs, `nilprofile main.hvb --counts-only` skips per-instruction
timing and ranks sites by instruction count. The live API accepts
`profile="counts"` for the same measurement. To keep file paths, graph
names and process identifiers out of a report, use
`nilprofile --read run.json --summary --save totals.json`. Both the file
and standard output receive just the aggregate export. Review the totals
before sharing them. See [NIL-0189](../design/NIL-0189-counts-and-profile-summaries.md).

`--by-target` groups named Hivemind call sites by target spelling. With
`--read after.json --compare before.json --by-target` it reports changes
in those counts across regenerated graphs. Add `--include-unchanged` to see
targets whose counts matched. Locate static callers with
`python3 -m hive main.hvb --calls --target blend` using the SDK's `hive.zip`
on PYTHONPATH.

For a moved graph, `nilprofile --read after.json --compare before.json
--rename old.hvb new.hvb` pairs nodes under the new name. Add
`--by-function` to group regenerated IDs. Use names exactly as captured.
See [NIL-0296](../design/NIL-0296-graph-call-queries.md) and the **Profile
graph nodes** section of `hive/README.md` in `hive.zip`.

## `aperture`

Aperture records runtime memory activity from Ny and Matrix programs. Use
`aperture memory --output memory.json example.matrix` for the interpreter or
add `--native` for native compilation and execution. Inspect a saved report with
`aperture memory --report memory.json`, optionally adding `--json`.

Reports include allocated, freed, live and peak logical storage, allocation
sites, and GC activity within their stated accounting scope. They do not measure
process RSS or establish memory leaks. Recording supports POSIX and Windows;
Windows VM/native recording passed in the paired `5630388` development SDK
baseline documented in [platform support](../platform-support.md).
Saved-report inspection does not execute the target. Heap snapshots,
CPU tracing, code exploration and debugger integration remain planned. See the
[Aperture overview](../../aperture/README.md) for options and limitations.

## `nilbuild`

The [project driver](projects.md) provides `init`, `convert`, `describe`, `check`,
`build`, `run` and `test` over a `nil.project.nildata` file. It shares compiler
analysis and project settings with the VS Code extension. The default `vm`
target produces a bundled interpreted executable; `--target native` selects
machine-code compilation, and `--no-bundle` explicitly requests loose NIL for
the interpreted target. VM/native targets share bounded parallel project
scheduling. Incremental reuse requires complete
source and toolchain identities. Both Mac architectures now pass real VM/native
reuse and invalidation, including loaded images and shared-cache backing files;
unsupported dependency profiles rebuild. See the
[incremental build contract](projects.md#incremental-and-parallel-builds).
Project process execution has recorded Linux, Windows and both Mac architecture
development acceptance; [platform support](../platform-support.md) records exact
source and SDK revisions separately from release qualification.

## `niltest`

`niltest list` discovers compiler-checked Ny and Matrix tests. `niltest run`
executes selected cases in isolated interpreter or native processes with
bounded execution and structured reports. `nilbuild test` and the VS Code
Testing view use this runner. See the [testing guide](testing.md) for syntax,
selection, limits and supported routes.

## `nilcompiler`

`nilcompiler` parses and type-checks Ny and Matrix inputs. It can generate
NIL or use the optional LLVM backend.

For Matrix prompt-style input, `--check-submission <path|->` checks local
statements and a final expression against the initial pure shell profile.
`--check-submission-request <path|->` checks the equivalent structured NILData
request. Both return JSON without execution or retained session state.
`--evaluate-submission <path|->` and `--evaluate-submission-request <path|->`
run the same pure profile in a bounded hosted VM and return typed JSON values.
`--matrix-shell` retains immutable values across interactive submissions, with
atomic publication and explicit input blocks. No host commands or native shell
evaluator are included. See [Matrix submissions and pure sessions](matrix-submissions.md).

```text
nilcompiler [options] --output <output> <input.ny> [more-inputs.ny ...]
nilcompiler <input.ny> [more-inputs.ny ...] <output.nil>
```

The explicit `--output` form is recommended because the positional output rule
depends on the selected backend.

Use [`nilcompiler --faults`](../language-reference/faults.md#inspect-escaping-faults)
to see possible escaping payloads, exit locations and unresolved calls in
each lowered function. The report covers production code without running it.

### Language feature switches

The features below are **on by default** in both Ny and Matrix.
The last setting for each feature wins. The same options work with
`--analyze` and apply to the whole compilation, including imported source
and the checked interfaces embedded in NIL libraries.
[Project commands](projects.md#language-features) and the
[test runner](testing.md) accept the same switches. Settings are local to
each invocation. Project builds also track them in the cache key.

| Enable | Disable | Behavior when disabled |
| --- | --- | --- |
| `--branch-ownership` | `--no-branch-ownership` | Use conservative joins for [owned buffers](../advanced/owned-buffers.md#moves-across-branches). A move on a returning branch still counts against the source after the branch. Outer moves in loops and switches are rejected. |
| `--pattern-loops` | `--no-pattern-loops` | Reject Ny `while let` and Matrix `repeat while value`. Ordinary loops and explicit matches still work. |
| `--effects` | `--no-effects` | Reject [effect limits](../language-reference/effects.md) on functions and their imported interfaces. Ordinary code and parallel worker isolation keep their existing behavior. |
| `--associated-types` | `--no-associated-types` | Reject [associated type declarations and bindings](../language-reference/traits.md#associated-types-and-default-methods). Ordinary generic parameters remain available. |
| `--trait-defaults` | `--no-trait-defaults` | Reject [trait or contract method bodies](../language-reference/traits.md#associated-types-and-default-methods). Required signatures and explicit implementations still work. |
| `--refinements` | `--no-refinements` | Reject [checked integer ranges](../language-reference/types.md#checked-integer-ranges) in declarations and imported interfaces. No proof solver is needed to use ranges. |
| `--proofs` | `--no-proofs` | Reject [proof contracts](../language-reference/properties.md), including caller requirements and loop invariants. Ordinary executable assertions still work. |

```bash
nilcompiler --no-pattern-loops --output mixer examples/ownership/branches.ny
nilcompiler --analyze --no-proofs examples/ownership/branches.matrix
```

The diagnostic recovery option `--no-typecheck` cannot override these
restrictions. Proof checking needs a build with Z3. Passing `--proofs`
cannot add a missing solver. [Recording proof evidence](proof-records.md)
requires an explicit `--analyze --proof-record` and is incompatible with
`--no-proofs`. Neither normal compilation nor analysis writes a proof file.

### Source targets

`nilcompiler --print-target` prints the running compiler's system and CPU,
such as `linux/x86_64` or `macos/arm64`. Use a different pair to check
another branch in either language.

```sh
nilcompiler --analyze --cfg-target=macos/arm64 main.matrix
nilcompiler --no-bundle --cfg-target=windows/x64 -o app.nil main.ny
nilbuild test --cfg-feature=large-buffers
```

`--cfg-target=OS/ARCH` selects [conditional source](../language-reference/annotations.md#conditional-source-selection)
for analysis, `--faults`, `--test-list`, loose executable NIL (including
test harnesses) and `--emit-object`.
Use `nilcompiler --list-targets` for the [available object profiles](platform-builds.md).
`nilcompiler --emit-object --cfg-target=ios/arm64 -o app.o main.ny`
selects both the source and the destination ABI. The project equivalents
are documented under [targeted builds](projects.md#check-and-build-for-another-target).
Bundles, JIT, linked native programs and library capsules
use the host target. The assembler accepts an explicit LLVM triple for
existing NIL and cannot reselect source branches.

Repeat `--cfg-feature=NAME` to enable several flags in `nilcompiler`,
`nilbuild` or `niltest`. Use ASCII letters, digits, underscores, dots and
hyphens. The build cache distinguishes feature sets and host targets.
Reordering flags or repeating a name preserves the effective set.

### Output paths

| Option | Current behavior |
| --- | --- |
| `-o`, `--out`, `--output <path>` | Set the output path. |
| `--no-bundle`, `--bundle=false` | Leave generated NIL as a separate file. |
| `--bundle`, `--bundle=true` | Append NIL to `nilinterpreter`, found beside `nilcompiler` first and then on `PATH`. This is the default for the NIL path. |
| `--interpreter <path>` | Select a compatible interpreter executable to embed in a bundle. Requires bundled output; use matching SDK tools. |
| `--bundle-strict-bounds` | Retain strict array bounds in a bundled executable. Requires bundled output; `nilbuild` sets this for projects using edition `2026`. |
| `--emit-binary-nil` | Emit the binary form of NIL. The old `--emit-binary-mil` spelling remains accepted for compatibility. |
| `--emit-library` | Emit a NIL library capsule (v2, or v4 when carrying classes). Requires `--emit-binary-nil --no-bundle`, cannot be combined with `--native`, and expects all explicit inputs to declare one logical module. |
| `--embed-context` | Opt native file output into retaining annotated declaration context. Requires `--native`, not JIT. x86_64 ELF/PE or thin x86_64/arm64 Mach-O; see the container profile and platform evidence below. |
| `--debug-info` | Retain source paths and lexical variable maps in executable NIL for source debugging. Binary output uses v5. Not available with `--native` or `--emit-library`. |

A bundled program needs exactly one generated `main` function with no
parameters. An unspecialized generic or a test-only function cannot supply
the application entry. This check also applies with `--no-typecheck`.
A failed build preserves the previous executable and its `nilbuild` cache
record. For a page without an application entry, use `--analyze` to check
it, `--no-bundle` for loose NIL, or the library flags above for a capsule.
The `--test` harness supplies its own entry. See
[NIL-0051](../design/NIL-0051-bundle-entry.md) for the validation boundary.

For a deterministic compiler/interpreter workflow, request a separate NIL file:

```bash
nilcompiler --no-stdlib --no-bundle --output hello.nil hello.ny
nilinterpreter hello.nil
```

### Optional LLVM path

| Option | Current behavior |
| --- | --- |
| `--list-targets` | Print the target profile inventory and backend availability as JSON. |
| `--emit-object` | Emit a checked target object with `--cfg-target=OS/ARCH` and `-o FILE`. |
| `--general-regs-only` | Restrict an `anomalous/x86_64` object build to general-purpose registers. |
| `--native` | Select the LLVM native backend. Available only in an LLVM-enabled build. |
| `--jit` | Execute using LLVM JIT; meaningful with `--native`. |
| `--unmanaged` | Select manual/unsafe memory mode for LLVM generation instead of its default safe/GC mode. |
| `-l`, `--link <library>` | Add a library for LLVM JIT loading or native linking. Repeat as needed. |

The LLVM backend remains experimental. Configure it with
`-DNIL_ENABLE_LLVM=ON`; LLVM is not required for NIL interpretation. On Linux
and macOS, AOT linking uses CMake's configured C++ compiler driver unless
`-DNIL_NATIVE_LINKER_DRIVER=/path/to/driver` selects another compatible driver.

Safe native mode traces managed allocations at generated function-entry and
control-flow-cycle safepoints, using compiler-published roots. Stale roots can
retain allocations until their function returns. Raw-pointer buffer metadata
still has invocation lifetime, and `--unmanaged` retains manual-memory
semantics. This tracing system is separate from explicit [owned buffers](../advanced/owned-buffers.md), whose checked lexical moves/borrows and deterministic cleanup also operate in unmanaged builds.

### Inputs, library lookup, and diagnostics

| Option | Current behavior |
| --- | --- |
| `--analyze --reflection-primary` | [Reflect the input unit](../analysis-api.md#primary-source-reflection) while checking all imports. |
| `--no-stdlib` | Do not try to add first-party library sources automatically. |
| `-I`, `--sdk`, `--sdk-path <path>` | Add a source or SDK search root for imports and library discovery. An SDK root selects its `nilstd` tree. Repeat as needed. |
| `--no-typecheck` | Continue after type-check diagnostics. Intended for compiler development, not normal builds. |
| `-q`, `--quiet` | Print errors only. |
| `-v` | Verbose diagnostics. |
| `-vv`, `-vvv` | Debug diagnostics. Both currently select the same maximum level. |

`nilcompiler` provides shared, checked NILData conversions:

```text
nilcompiler --to-nildata <input.json>
nilcompiler --to-json <input.nildata>
nilcompiler --import-nydata <legacy-library.nydata>
nilcompiler --import-nydata-compiler <legacy-compiler.nydata>
```

They write a complete converted document to standard output, preserving scalar
types and exact number tokens. Malformed input fails without partial output.
Legacy imports are explicit; `--to-nydata` is retired. See the
[NILData format and API](../standard-library/nildata.md) for grammar, bounds,
array semantics and migration rules.

`nilcompiler --inspect-context <artifact>` is a separate, read-only operation
that prints context JSON from textual/binary NIL or an ELF, PE/COFF or supported
Mach-O artifact containing embedded metadata. It never runs the artifact and
cannot be mixed with compilation options. See
[executable context](../advanced/executable-context.md) for container profiles,
disclosure limits, platform evidence and the standalone assembler/linker workflow.

The compiler does **not** currently implement the older documented flags
`--emit-llvm`, `--emit-obj`, `--ast`, `--tokens`, `--target`, `--sysroot`, or
optimization-level switches such as `-O2`.

## `nilinterpreter`

`nilinterpreter` executes textual or binary NIL. It can also run a compiler-produced
bundle when NIL has been appended to the interpreter executable.

```text
nilinterpreter [--memory-mode=safe|unsafe] [--ai] <program.nil> [-- args...]
```

Accepted memory-mode spellings are `safe`/`gc` and `unsafe`/`manual`; the
current default is manual/unsafe. `--no-ai` explicitly disables AI-control mode.

Each interpreted call owns an operand-stack region: its parameter stores and
operations cannot consume or mutate operands suspended in the caller. Calls
check argument availability before builtin output or interop dispatch. This
also applies to the debugger and embedded VM. Typed NIL functions must return
with exactly zero frame-local values for `void`, or one for a non-void return;
falling through or jumping outside that function without `RET` is an error.
These are operand-count checks, not complete runtime return-type validation.

Void calls leave no result, and `POP` always consumes one value (an empty stack
is an error). Expression statements discard real results only. Explicitly
typed void `INTEROP_CALL` instructions discard optional host status values;
process termination is not a normal return. Recompile older development NIL
that contains a redundant `POP` after a void call. No serialized format changed:
the interpreter now retains the return signature already present in both NIL
formats. Historical functions with an omitted return signature and three-operand
interop instructions retain their untyped behavior; they are not the typed
candidate contract.

`SET_INDEX` consumes its array/pointer, index, and value without producing a
result. Raw NIL `NEW_ARRAY` now creates a zero-initialized heap-backed `array<i64>`,
matching native NIL. Embedded legacy by-value `ArrayValue` writes fail explicitly;
hosts must use a heap-array handle for mutation.

`--ai` enables opt-in local control over a Windows named pipe or Unix socket.
`--ai-wait` pauses before `main`. Pause/resume, single stepping, bounded real
state inspection and restricted same-process execution capture/restore run on
the VM execution thread. Checkpoints initially admit deterministic internal VM
programs only; external/native I/O, boxed/cyclic values and other explicitly
listed resource cases are rejected. This is not code hot reload or arbitrary
process rollback. See [NIL-0006](../design/NIL-0006-ai-module.md) for capabilities,
limits, commands and the exact checkpoint profile.

## `nildebugger`

`nildebugger` loads a NIL program into an interactive debugger:

```text
nildebugger [--memory-mode=<mode>] run <program.nil> [-- <args...>]
nildebugger --json [--memory-mode=<mode>] run <program.nil> [-- <args...>]
nildebugger help
```

The text REPL currently supports:

| Area | Commands |
| --- | --- |
| Execution | `run`, `step`, `next`, `out`, `continue` |
| Breakpoints | `break <file>:<line> [if <condition>]`, `delete`, `enable`, `disable`, `cond`, `breakpoints` |
| Inspection | `print <expr>`, `locals [frame]`, `regs`, `backtrace`, `frame <n>` |
| Watches | `watch <expr>`, `unwatch <id>`, `watches` |
| Session | `help`, `quit` |

`--json` changes stdin/stdout to one JSON object per line for IDE and agent
integration. Its command names are `run`, `step`, `next`, `out`, `continue`,
`break`, `delete`, `enable`, `disable`, `cond`, `list_bps`, `eval`, `locals`,
`regs`, `stack`, `watch`, `unwatch`, `watches`, `frame`, and `quit`. This is a
small JSON Lines protocol, not JSON-RPC or the Debug Adapter Protocol. The
separate `--dap` mode described below provides DAP. Requests
are parsed as complete JSON values, and normal Ny stdout is emitted as framed
`output` events so it cannot corrupt the control stream. Stack and local
inspection read the interpreter's real call frames; `run` always starts a
pristine invocation. Rich arbitrary expression evaluation and process attach
are not implemented.

### Source debugging and VS Code

```bash
nilcompiler --no-bundle --debug-info --output program.nil program.ny
nildebugger --dap
```

`--dap` is a separate Content-Length-framed stdio adapter. The client launches
the compiled NIL file and configures path-qualified breakpoints. It supports
step in/over/out, stack frames, lexically visible named locals (including
shadowing), variable inspection, streamed output, cooperative pause and
termination. Unmapped artifacts explicitly reject source-debug launch.
`--debug-info` retains source paths and is therefore opt-in; binary artifacts
use NIL v5. Source paths are metadata, not authenticated file identities.

Install/build [the VS Code extension](../../vscode/README.md), configure
`ny.sdkPath`, open a saved `.ny`, `.matrix`, or `.mat` file and use F5. The extension compiles with
`--debug-info` into its own temporary directory and starts the SDK's root-level
`nildebugger`; a launch configuration may instead point at precompiled debug
NIL. Pause/terminate take effect between VM instructions, not inside blocking
I/O or a parallel-map join. Interactive stdin, native attach/DWARF, worker
thread stepping and breakpoint hit-count/logpoint support are unavailable.
Binary-only library bodies have no editor-openable source capsule and are
skipped by source stepping; use source-backed `nilstd` imports to debug inside
libraries. A failure in an unmapped function reports its name without inventing
a source path or lexical variable view.

## `nillsp`

`nillsp` communicates over standard input and output using LSP framing:

```text
nillsp
```

It has no command-line transport flags. The server advertises full-text document
synchronization, completion, go-to-definition, hover, and hierarchical document
symbols. Positions and replacement edits use LSP UTF-16 coordinates, including
non-BMP characters. It publishes lightweight structural diagnostics when
documents open or change; these do not replace compiler diagnostics.

Completion uses a tolerant token/declaration index, not a static keyword list.
It understands `fn`/`function`, parameters, local declaration order, lexical
shadowing, branch/loop scopes, module sections, structs/classes, and impl methods
in the requested open document. It excludes comments, strings, other functions'
locals, and unrelated open files. A known annotated or constructor-inferred
receiver offers declared fields and methods; `ref<T>` receivers and the
declaration members of generic types are supported. Hover and definition use
the same scope and receiver lookup. Incomplete functions remain editable.

This is document-local semantic support, not whole-workspace compiler type
inference. Import/namespace resolution, qualified or chained receiver inference,
generic member-type substitution, references,
rename, formatting, and TCP transport remain unimplemented. Unknown receivers
produce no guessed member list. The first-party VS Code integration is available
as source and a locally packaged VSIX (`npm run package` in `vscode`). Matrix
has a separate tolerant declaration index, including document-local inherited
members. See the [extension README](../../vscode/README.md) for the supported
completion and navigation scope of each frontend.

Configure an editor's generic LSP client to launch the absolute `nillsp` path.
Visual Studio Code users can use the first-party integration under
[`vscode`](../../vscode), which also contributes SDK discovery and Ny/Matrix
compile/run tasks.

## Native pipeline commands

`nilassembler` and `nillinker` are always included in a framework build. They expose the
optional LLVM route as separately testable artifact stages; they do not yet
provide separately compiled Ny modules or a frozen cross-target ABI.

### `nilassembler`

```text
nilassembler [-o <output.o>] [--unmanaged] [--embed-context] [--target <triple>] <input.nil>
nilassembler --unmanaged --freestanding --no-red-zone --export <name>
             [--target <triple>] [--code-model <small|large>] [-o <output.o>] <input.nil>
nilassembler --unmanaged --freestanding --no-red-zone --general-regs-only
             --target x86_64-unknown-none-elf --code-model large -o vessel.o leaf.nil
nilassembler --version
```

For [freestanding x86-64 ELF](platform-builds.md#freestanding-integration),
`--general-regs-only` restricts the generated object to general-purpose
registers. Inspect other inputs and the final linked image separately.

The assembler validates a current compiler-emitted textual or binary executable
NIL module and lowers it through the same LLVM backend used by native compiler
routes. Its output is a genuine host relocatable object (`.o` on POSIX and
`.obj` on Windows), not a Ny-specific container. With no `-o`, it replaces the
input suffix with the host object suffix. NIL libraries, legacy binary magic,
missing backend metadata, and malformed input are rejected. The command reports
a capability error when the SDK was built without LLVM. `--target` emits a
position-independent object for another platform, such as
`aarch64-linux-gnu`, when LLVM includes that backend. Linking it needs
that platform's toolchain and a `libnil` built for it; `nillinker` links only
for the host. Safe/runtime-managed
native memory is the default; `--unmanaged` deliberately selects the unchecked
manual-memory lowering used by the compiler's native route.

For a [freestanding program](../advanced/freestanding-targets.md),
`--freestanding` emits a `__ny_entry` wrapper. For x86-64 ELF or macOS Mach-O, use
[`--export <name>`](../advanced/freestanding-targets.md#exporting-one-function)
with `--unmanaged --freestanding --no-red-zone` to emit one callable leaf
instead. Pass the exact qualified name in a standalone textual executable
NIL module. This mode excludes `--embed-context`. The input can omit
`main` and the resulting object requires no runtime hooks. With
[`--target x86_64-apple-macos11`](../advanced/freestanding-targets.md#darwin-x86-64),
`--export reply__result` defines `_reply__result` in the Mach-O object.

Current binary executable NIL v3 preserves struct/enum schemas and function
annotations, flags and declaration lines. Class-bearing v4 adds explicit
ancestry and method metadata. The assembler also accepts legacy
v1 executables only where omitted metadata is unnecessary; schema-dependent
operations and annotated intrinsic wrappers in v1 artifacts fail explicitly.
Recompile those artifacts with the current SDK. See the
[format and compatibility contract](../advanced/nil-format.md).

### `nillinker`

```text
nillinker [-o <output>] [--runtime <archive-or-sdk>]
         [--driver-timeout-ms <milliseconds>] <input.o>...
nillinker --version
```

The linker captures each host ELF, Mach-O, or COFF relocatable object and the
runtime archive as bounded, no-follow regular-file snapshots, validates those
snapshots, and gives only private staged copies to the configured host compiler
driver. Driver invocation uses an argument vector without shell construction.
The command accepts at most 4,096 objects, 512 MiB per object, and 4 GiB across
all objects. The driver defaults to a 300,000 ms deadline; the timeout option
accepts 100 through 3,600,000 ms. At the deadline, the linker terminates the
driver process group on POSIX or its Job Object on Windows and confirms cleanup
within a bounded interval. A driver that exits while an unexpected contained
descendant is still active is also rejected and cleaned up. Failure to confirm cleanup is an
error and never permits publication. The configured driver is a trusted
toolchain component; POSIX descendants that deliberately create a new session
or close the inherited lifetime descriptor are outside that tracking contract.
This is process lifecycle management, not a sandbox. The POSIX leader remains
unreaped until group signaling finishes, preventing numeric PID reuse from
redirecting cleanup to an unrelated process. The caller's prior output remains
untouched unless a complete executable passes validation.

The positively selected Windows MSVC toolchain has one explicit auxiliary
policy: after a successful `cl.exe`/`link.exe` exit, the runner may terminate its
exact adjacent `vctip.exe` telemetry helper. It verifies the complete remaining
Job membership and canonical image paths, uses retained process handles, and
requires every helper handle to signal exit and the Job to become empty before
reporting success. Both confirmations share a 500 ms budget. Cleanup identities
are recorded separately from errors, preserving quiet/JSON output. A different
directory's same-named process, any unknown child, a failed driver, or failed
inspection/cleanup still fails. Generic and fallback drivers remain strict;
there is no process breakaway, and the framework itself makes no automatic
machine-wide telemetry setting or toolchain installation changes. MSVC's
optional uploader lifecycle is also documented in
[Microsoft's BuildXL toolchain model](https://github.com/microsoft/BuildXL/blob/main/Public/Sdk/Experimental/Msvc/VisualCpp/visualCpp.dsc).

Windows command-line arguments are recovered from the native UTF-16 command
line, and linker file operations and driver launch stay in the wide-path domain;
non-ASCII object, runtime, staging, and output paths are part of the component
contract. Native Windows VM tests cover these paths and generated UTF-8 process
manifests, including byte-exact Unicode program arguments through compiler AOT
and standalone object links. This is development validation, not a Windows
release qualification; Linux remains the supported native release host. See
the [Windows development SDK workflow](../getting-started/index.md#windows-development-sdk).

The linker links every input with the matching `nilruntime` archive and
publishes the executable through private same-directory staging.
`--runtime` may name the archive, its `nillib/native` directory, or an SDK root.
Archive preflight validates bounded GNU/COFF/BSD `ar` framing and requires
symbol-index entries for the versioned runtime ABI anchor names to point at
nonempty, non-metadata members. It does not interpret those member payloads as
host objects; the SDK's executable link-and-run smoke provides the semantic
runtime proof. When omitted, the linker searches sealed SDK, build-tree, and
conventional installed `bin`/library layouts, skipping invalid shadow
candidates. The default output is `a.out` (`a.exe` on Windows); a positional
output path is not accepted. Cross-target linking, shared libraries, library
search flags, and NIL-library object generation are not implemented.

## Experimental commands

Experimental tools are included only when configured with
`-DNIL_BUILD_EXPERIMENTAL_TOOLS=ON`. Their interfaces and file formats can change
without compatibility guarantees.

### `nilschema`

```text
nilschema <input-directory> <output-directory>
```

This legacy extractor scans `.ny` files for an uncommented `@schema` marker,
copies matches while preserving relative paths, and writes
`schema_manifest.txt`. It is separate from the AI context extractor.

### `nilagent`

```text
nilagent
```

`nilagent` is an experimental application-control utility. It reads JSON-shaped
commands from stdin and writes responses to stdout; this command surface does
not open a network port or implement authentication. Window control uses
platform-specific backends. Screenshot methods still write placeholders, not
captured images. This utility does not load code revisions.

Local interpreter control now includes explicit `app.pause`, `app.resume`,
`app.step`, `app.state.inspect`, `app.state.snapshot` and `app.state.restore`.
Snapshots/restores require a paused interpreter and the negotiated restricted
same-process checkpoint profile; restore takes the returned string `checkpoint`
ID. For code replacement on POSIX, use the separate [live SDK host](../../hive/README.md#live-edits-and-probes). See
[NIL-0006](../design/NIL-0006-ai-module.md) for the exact boundary.

These interpreter connections use the implemented Windows named-pipe or Unix
socket client and negotiate the server's capabilities. They are distinct from
the utility's incomplete desktop-automation features. See the
[platform support matrix](../platform-support.md) for recorded acceptance.

## Components without shipped commands

- `nilaix` is an experimental source tree, not an SDK command.
- `nypm` is a package-manager proposal; there is no `nypm` executable yet. `nilbuild` resolves source packages from git; see [packages](packages.md).
- The AI context extractor exists as C++ implementation code under
  `nilcompiler/src`, but it is not currently built as a standalone CLI.

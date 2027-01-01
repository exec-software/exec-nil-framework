# NIL Framework

NIL is the compiler, runtime and standard library for **Ny**, **Matrix** and
**Hivemind**. Write a library in any of them and import it from the others:
all three share one type system and one semantic core, and can run on the NIL
virtual machine or compile to native code through LLVM.

[Build the SDK](#build-the-sdk) · [Ny reference](ny/README.md) ·
[Matrix guide](matrix/MATRIX-GUIDE.md) · [Hivemind](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md) ·
[Standard library](docs/standard-library/index.md) ·
[Developer tools](docs/tools/index.md) ·
[Support Execute Software on Ko-fi](https://ko-fi.com/execsoftware)

The SDK also ships [`nilcc`](docs/tools/index.md#nilcc) for C and C++ objects
that link with native NIL programs. It needs an external Clang installation.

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
including a [node profiler](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md#profile-graph-nodes) that ranks
time, calls, logical allocations and faults. Use `nilprofile --by-function`
to compare regenerated functions and `python3 -m hive FILE FUNCTION --find-int N`
to find a constant's current IDs. Use `@fn(defer=True)` for forward helpers
and `writer` for checked records in shared arrays. In a profiled live VM,
`vm.profile(frames=120, group="function", budget_ms=16.67)` reports
percentiles, heap readings, missed frames and changes since the last
accepted edit. Inspect `python3 -m hive FILE FUNCTION --eager-calls`
for calls evaluated before a selection. Use `condition.choose(yes_fn, no_fn)`
when only the chosen arm should run, then compare measured calls with
`vm.profile(group="target")`. For generated graphs, use `trace_origins`
and `--origins MAP` to follow a node back to its builder. Compare costs
by generator line or helper with `group="origin"` or `group="helper"`.
Use `NodeCosts.at(row)` to find the costliest IDs on a generator line
and `NodeCosts.operations(row)` to group work by operation and operator.
For frequently emitted records, `writer(out, shape, short_circuit=True)`
stops at the first failed check before writing any field.
Use `@fn(share_literals=True)` to reuse visible integer and Boolean
operands while keeping explicit tuning points independent. Try
`@loop(hoist_literals=True)` to bind implicit constants before a hot
loop. Replay the same inputs after a live edit and use
`vm.profile(frames=120, paired=True)` to count improvements and
regressions across matching runs. Check `paired.groups.added` and
`paired.groups.saved` to catch work that moves between functions even
when their averages remain unchanged. Use
`vm.profile(frames=1, end_run=n, paired=True)` to inspect the same
retained tick in both generations without rerunning the guest. See the
[Hivemind guide](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md) and the
[NIL binding example](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/samples/nil_interop/README.md), which shows a
handwritten NIL program calling a graph that calls back into NIL.

Use [Hivemind data graphs](docs/design/NIL-0290-data-graphs.md) to
inspect a stored row, export an image or replay two pinned revisions
in one VM. The same checked pixel reader works in Ny, Matrix and
Hivemind. To limit a live buffer to reviewed integer nodes, supply
`integer_limits` when creating it.

Live profiling requires a POSIX host.

### Fill arrays

In Ny, Matrix and Hivemind, use
[`try_fill_range`](docs/design/NIL-0281-checked-fill-sdk.md) for a contiguous
span or [`try_fill_rows`](docs/design/NIL-0284-checked-rows-sdk.md) for a
rectangle in a flat array. Both functions belong to `nil.std.collections`.
A row fill checks the entire selection before writing. Unselected elements
between rows stay untouched.

For image export, [`try_pack_bgr24`](docs/design/NIL-0288-raster-packing-sdk.md)
converts packed i32 pixels to BGR bytes in an existing buffer. Reserve
space for a header with the output offset. A positive integer scale
repeats each pixel horizontally and vertically.

### Run a scratchpad

Keep `main` and named helpers for applications. For a quick calculation
a complete Ny file can be `println(40 + 2)` and a complete Matrix file
can be `say 40 plus 2`. In Hivemind, put `show(42)` inside
`with scratchpad() as pad:` and use `bytes(pad)` as the source.
All three use the ordinary compiler, VM and native backend.
See [scratchpad scope and live state](docs/language-reference/modules.md#scratchpads).
On a POSIX host, pass `stdout_limit=256` to `LiveBuffer` or `LiveSession`
to [read each run's output](docs/design/NIL-0242-live-stdout.md) directly
from its completion event, including after a hot reload.
For previews that run tests separately, set `production=True` on either
client. The [live watcher](docs/design/NIL-0278-production-reload.md)
gets the image and input digests in one checked compile per successful
build. Leave it off to keep checking test bodies during edits.

To [repeat a measurement](docs/design/NIL-0244-live-checkpoints.md), save
`mark = vm.checkpoint("x")` at a completed boundary before the baseline
run. After the edit, `vm.replay(mark)` sets `x` back to its saved value and
runs the new code once in the same VM. Other state continues to advance.
With `profile="counts"` enabled, `vm.profile_frames(group="file", frames=1,
paired=True)` shows [both file rankings](docs/design/NIL-0246-window-totals.md)
for matching runs. Each side reports its exact instruction total.

Set `probe_limit=32` on `LiveSession` or `LiveBuffer` to
[inspect more upstream values](docs/design/NIL-0247-live-probe-limit.md)
on startup and replay. The default is eight nodes and eight edges. Check
`vm.probe["truncated"]` and `vm.probe.get("locals_truncated")` separately
when a probe hits. These bounds are independent of profile rankings.

Use [graph regression](docs/design/NIL-0248-probe-regression.md) to
check what the debugger sees across SDK builds. From `hive/samples/host`,
run the following with the SDK on your path.

```sh
work="$(mktemp -d)"
nilprofile --regress main.ny --state total --save "$work/before.json"
nilprofile --regress main.ny --state total --against "$work/before.json"
```

Use `--project DIR` in place of the entry for Djinn. The program must
execute Hivemind nodes. Each selected site needs a separate run.
Only named globals reset and external effects repeat. Keep detailed
references private. See the [SDK guide](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md#compare-graph-probes)
for function selection and the Python API.

For a Ny or Matrix program, use [source-line regression](docs/design/NIL-0249-line-regression.md).
From `hive/samples/lines`, save a reference and check it again.

```sh
work="$(mktemp -d)"
nilprofile --regress main.ny --lines --state total --save "$work/before.json"
nilprofile --regress main.ny --lines --state total --against "$work/before.json"
```

Use `--project DIR` instead of an entry to run through Djinn. For a
focused check, replace `--lines` on both commands with `--line main.ny:5`.
Line checks compare first-hit local previews, selected globals before
and after execution, stdout and exit status. See the
[Ny and Matrix examples](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md#compare-ny-and-matrix-source-lines)
for path conventions, limits and the Python API.

To [trace one location](docs/design/NIL-0251-frame-traces.md) through
a loop or animation, choose a hit limit and frame count. In
`hive/samples/host`, run the following.

```sh
nilprofile --regress loop.ny --state total --frames 3 --hits 3 --probe accumulator.hvb advance 6
nilprofile --regress loop.ny --state total --frames 3 --hits 3 --line loop.ny:9
```

Both traces count all 15 visits and retain nine observations. A trace
restores named globals at the start, then lets each frame advance.
The [live SDK example](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md#follow-a-loop-across-frames)
shows how to locate a changed input at frame two, hit three.

### Compare every visit

For a change beyond the sampled prefix, use the [streaming checker](docs/design/NIL-0253-visit-diff.md).
From the same directory, record the visible inputs once and check a second run.

```sh
work="$(mktemp -d)"
nilprofile --regress loop.ny --state total --frames 3 --all-visits --line loop.ny:9 --save "$work/visits.json"
nilprofile --regress loop.ny --state total --frames 3 --all-visits --line loop.ny:9 --against "$work/visits.json"
```

The [SDK](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md#compare-every-visit)
checks up to 65,536 visits per frame and rejects incomplete streams.
Keep the fingerprint file private. `--max-differences 1` reports the
first change and still counts all differences. Add `--details` on
comparison to see the changed current inputs.

### Explain a changed input

To [trace a changed value](docs/design/NIL-0255-visit-causes.md)
to its direct caller, include `--explain` on both runs. In a disposable
copy of `hive/samples/host`, record the original program, then change
`then 7` to `then 9` in `loop.ny` before running the comparison.

```sh
work="$(mktemp -d)"
nilprofile --regress loop.ny --state total --frames 3 --all-visits --explain \
  --probe accumulator.hvb advance 6 --save "$work/calls.json"
nilprofile --regress loop.ny --state total --frames 3 --all-visits --explain \
  --probe accumulator.hvb advance 6 --against "$work/calls.json"
```

Expect the path `1 → 5 → 6` at frame 2, visit 3, called from
`loop.ny:9`. With a positional Hivemind caller the
[SDK](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md#explain-a-changed-graph-input)
also checks which node supplied the changed argument.

### Follow a forwarded argument

A helper can receive a different value even when its own call has
the same inputs in the source. Use `--caller-depth 2` with `--explain`
on both commands to trace one wrapper. Depth includes the direct
caller and can range from 1 to 8. The default stays at one.

From the framework checkout, run this example with the packaged SDK.

```sh
export NIL_SDK="$PWD/.execute/djinn-void/packages/nilf-v$(cat VERSION)"
PYTHONPATH="$NIL_SDK/hive.zip" python3 hive/samples/host/forward.py
```

The wrapper forwards the first argument unchanged. On visit 3 of
frame 2, the [nested comparison](docs/design/NIL-0257-forwarded-arguments.md)
follows call 3 in `step` back to `loop.ny:9`. The reported totals stay
the same. The example restores the Ny loop and matches all 15 visits
in the same VM. See the [SDK reference](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md#follow-a-forwarded-argument)
for trace limits and stop reasons.

### Trace arithmetic in a caller

Use `--arithmetic` together with `--explain --caller-depth 2` when
recording and replaying a graph probe. Start with a fresh reference.
Run this variant of the example above to see a helper calculate
its argument.

```sh
PYTHONPATH="$NIL_SDK/hive.zip" python3 hive/samples/host/forward.py --arithmetic
```

On visit 3 of frame 2 the addition in `step` still uses the same two
inputs. Only its second input changed value. The `operands` entry
follows that input through addition 4 and back to line 9 of the Ny
loop. The [SDK guide](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md#trace-arithmetic-in-a-caller)
covers deeper helpers. The [decision](docs/design/NIL-0259-arithmetic-traces.md)
explains how the SDK handles incomplete evidence and private data.

### Trace a completed call

Use `--returns` on both nested graph probe commands when the
calculation runs in a helper that returns before the probe. The
option enables arithmetic and needs a fresh private v5 reference.

```sh
PYTHONPATH="$NIL_SDK/hive.zip" python3 hive/samples/host/forward.py --returns
```

The wrapper calls `combine` twice. On frame 2, visit 3, the first
result changes. Read `returned.site` to find the return instruction
and `returned.operands` to follow the changed bias back to
`loop.ny:9`. Restoring the loop matches all 15 visits without
restarting the VM. See the [SDK guide](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md#trace-a-completed-call)
and [decision](docs/design/NIL-0261-completed-call-traces.md) for
capture limits and incomplete traces.

### Generate Hivemind source in NIL

Choose a [Ny, Matrix or Hivemind author](https://github.com/exec-software/exec-nilf-hive/tree/d5bbe6e695c6131d61d62db944da141f53bbb66a/samples/authoring).
Each program defines `x * k + k` once and saves two graph snapshots.
A Ny caller reaches the generated function through Matrix. Changing one
shared literal moves the result from 12 to 42.

```ny
import nil.std.hive

@kernel(build_adjust)
fn adjust(x: i32, k: i32) -> i32
    return x * k + k
end fn

@kernel(build_cost)
fn cost(x: i32) -> i32
    return adjust(x, 2)
end fn

fn main() -> i32
    let graph = build_cost("relay")
    hive_edit(hive_find_literal(graph, 2), 7)
    println(cost(5))
    println(hive_bytes(graph).len())
    return 0
end fn
```

The original function still returns 12. The second line reports the size
of the edited source. See the [kernel guide](https://github.com/exec-software/exec-nilf-compiler/blob/30f6a7a6c91b6616375bc139a89c9960b36079ca/docs/design/NIL-0271-kernel-builders.md)
for Matrix and Hivemind syntax, allowed operations and the [matched SDK tests](docs/design/NIL-0272-terrain-kernels.md).

The [standard library writer](https://github.com/exec-software/exec-nilf-std/blob/81d35897777f824356a5a156bb3e725f6122e86a/docs/standard-library/hive.md)
runs inside NIL. Use [signature accessors, decorators and cleanup](https://github.com/exec-software/exec-nilf-compiler/blob/30f6a7a6c91b6616375bc139a89c9960b36079ca/docs/design/NIL-0268-checked-authoring.md)
or [capture local values](https://github.com/exec-software/exec-nilf-compiler/blob/30f6a7a6c91b6616375bc139a89c9960b36079ca/docs/design/NIL-0266-local-closures.md)
in any of the three frontends. See the [SDK verification steps](docs/design/NIL-0269-graph-authoring.md).

[Composed kernels](https://github.com/exec-software/exec-nilf-compiler/blob/30f6a7a6c91b6616375bc139a89c9960b36079ca/docs/design/NIL-0274-composed-kernels.md)
share each argument across all its uses in the helper. Use
`hive_graph_of(graph)` to recover the owner and append operations.
Write a private snapshot with `hive_inline`. The
[editor](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/docs/adr/0037-graph-replacement.md)
can replace a whole graph in its original module and check the candidate
before a [live replay](docs/design/NIL-0275-graph-replacement.md).
Use [graph batches](docs/design/NIL-0276-live-graph-batches.md) for related
edits. `live.replace_graphs({"main.hvb": {"blend": palette, "atmosphere": sky}})`
checks both declarations together. Then
`live.restore_graphs(1, {"main.hvb": ["blend"]})` restores just the
first generation's palette and keeps the new sky.

### Edit a counted loop

Run a Ny entry point that calls Hivemind, then Matrix. The SDK
example changes one bound and restores it in the same VM.

```sh
PYTHONPATH="$NIL_SDK/hive.zip" python3 hive/samples/host/counted.py
```

Expect totals of 14, 30 and 14. Use `with span(limit) as i` for
an inline loop or `@span(limit)` for a named body. Each traces one
body. The VM or native program performs the iterations. See the
[authoring guide](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md#counted-loops) and
[decision](docs/design/NIL-0264-graph-spans.md).

### Trace completed call chains

A helper can pass work to a second helper before the probe fires.
To follow both results, add `--returns --return-depth 2` when saving
and comparing a nested graph probe. Keep `--caller-depth 2` or higher
for the live stack. Try it in the SDK with the Ny loop and Hivemind
helpers.

```sh
PYTHONPATH="$NIL_SDK/hive.zip" python3 hive/samples/host/forward.py --chain
```

The bias moves from slot 1 of `combine` to slot 0 of `sum_pair`.
The two `returned` records lead to the changed operand. Follow
`upstream` through call 4 of `step` to line 9 of `loop.ny`.
Depths 2 through 8 use a private v6 reference. See the
[SDK guide](https://github.com/exec-software/exec-nilf-hive/blob/d5bbe6e695c6131d61d62db944da141f53bbb66a/README.md#trace-completed-call-chains)
and [decision](docs/design/NIL-0263-completed-call-chains.md).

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

For the [Linux desktop build](docs/design/NIL-0226-desktop-sdk.md#verification),
enable the host libraries used by the [desktop APIs](nilstd/docs/standard-library/desktop.md).
Keep the application compiler, interpreter, builder and standard library on
the same framework revision. A minimal Djinn bootstrap can omit those libraries.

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

## Develop an application

| Task | Where to start |
| --- | --- |
| Organize a project | [nilbuild](docs/tools/projects.md) reads the entry point, module paths and analysis rules from `nil.project.nildata`. |
| Run a notebook | [nilnotebook](docs/tools/nilnotebook.md) keeps Python, Ny and Matrix values across cells in JupyterLab. Run textual NIL and browse linked Markdown notes alongside them. |
| Work in VS Code | Set `ny.sdkPath` in the [extension](https://github.com/exec-software/exec-nilf-vscode/blob/b322b6305b256528ee6f9c81be3e7f7b563e03c1/README.md) for compiler diagnostics, completion, navigation, tests and debugging. |
| Check a length or offset | [Integer ranges](docs/language-reference/types.md#checked-integer-ranges) reject invalid constants and can generate a constructor returning `Option` for runtime input. Try the [Ny](examples/refinements/object-length.ny) or [Matrix](examples/refinements/object-length.matrix) example. |
| Trace and replace services | [Service reports](docs/tools/testing.md#select-test-providers-and-trace-services) show call paths from programs and tests. Select a checked replacement with `niltest run --provider NAME`. |
| Test all three languages | [niltest](docs/tools/testing.md#generate-and-replay-inputs) runs isolated VM and native tests, generates inputs and replays reduced failures with the same providers. |
| Process structured data | Use [NILData](docs/standard-library/nildata.md), [queries](docs/standard-library/queries.md), [text patterns](docs/standard-library/text-patterns.md) or the [database APIs](docs/standard-library/database.md). |
| Create an interface | Use [desktop widgets](docs/standard-library/ui.md) for forms and controls, [overlapping panels](docs/standard-library/ui.md#overlapping-panels-on-linux) for a Linux workspace, or [the canvas API](docs/standard-library/game.md) for custom drawing and input. |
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
checks the Apple Silicon branch from another host.

### Build for another platform

[Target profiles](docs/tools/platform-builds.md) cover Android, iOS devices
and simulators, Windows, Linux, macOS and Anomalous. Inspect your SDK and
build a relocatable object for the destination toolchain.

```sh
nilcompiler --list-targets
nilbuild check --cfg-target=android/arm64
nilbuild build --target object --cfg-target=android/arm64
```

Object generation needs the corresponding LLVM backend. Supply the
destination runtime, linker and application packaging separately. Use
`--no-bundle` in place of `--target object` for loose NIL. The default
build remains a bundled executable for the current host.

Use the same target for [test discovery and a loose harness](docs/tools/testing.md#discover-tests-for-a-different-destination).
The [iOS example](examples/ios/README.md) calls a mixed Matrix and Ny
calculation from UIKit. For Android APKs and Windows applications, see
[NIL Mobile](https://github.com/exec-software/exec-nilf-mobile).
The [platform support table](docs/platform-support.md#build-targets)
separates object generation, application packaging and execution results.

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

## Platform support and contributions

The [platform matrix](docs/platform-support.md) distinguishes Linux, Windows
and macOS development coverage from the [release profile](docs/release/v1-profile.md).
Sockets and arbitrary random bytes require the interpreter. Native code
supports [byte conversions](docs/standard-library/text-spans.md#byte-values),
but native text cannot contain a zero byte. Keep binary data in `array<u8>`.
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
The SDK combines this license and the Unicode data notice in its root `LICENSE`.
Builds with `NIL_ENABLE_QR_PNG=ON` also include the QR Code generator notice there.
See the third-party notices for the [toolchain](release/THIRD_PARTY_NOTICES.txt)
and [editor extension](https://github.com/exec-software/exec-nilf-vscode/blob/b322b6305b256528ee6f9c81be3e7f7b563e03c1/THIRD_PARTY_NOTICES.txt).

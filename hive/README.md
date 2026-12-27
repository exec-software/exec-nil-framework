# Hivemind Revision 1

Hivemind is a binary source frontend for NIL. A module is a stream of
declarations in a `.hvb` file. A function can contain a graph of numbered
operations or a tree of source constructs. Both use the same checker,
import resolver, VM, debugger and native backend as Ny and Matrix.

The useful unit of work for an agent is often one value, call or diagnostic.
The graph preserves those identities. A client can ask who uses a value,
read a compact slice of a live frame, or insert a computation on one
input without reconstructing the surrounding source. The on-disk file
contains data and operations. The Python API is one optional producer.

`python3 -m hive --version` reports the language revision and graph encoding
as JSON. In Python use `hive.REVISION` and `hive.GRAPH_VERSION`. Revision 1
keeps the existing graph v1 format. The framework and the SDK build have
their own version identifiers.

## Author a function

In a checkout, run Python from the repository root. With an installed SDK,
set `PYTHONPATH` to the full path of its `hive.zip`. The archive contains
the Python API and the compiler's wire table. Python is optional when
compiling existing binary source.

```python
from pathlib import Path
from hive import fn, show, unit

@fn
def polynomial(x):
    return (7*x+3)*x+1

@fn
def main():
    show(polynomial(5))
    return 0

Path("demo.hvb").write_bytes(unit(polynomial, main))
```

With the SDK tools on PATH, the following commands print 191, then inspect
the coefficient and its consumer. The last command checks the edit and
creates a sibling file. Compiling that file gives 241.

```sh
nilcompiler --no-bundle demo.hvb -o demo.nil
nilinterpreter demo.nil
python3 -m hive demo.hvb polynomial 2
python3 -m hive demo.hvb polynomial 2 --int 9 -o changed.hvb
```

A decorated body executes once, at construction time, with symbolic
arguments. Subsequent calls emit NIL calls. Python runs the trusted
builder. NIL runs the resulting program. No Python interpreter, text source
or Python bytecode goes into the application. Unannotated arguments and
value-returning functions default to i32. A missing result defaults to void.
Write a NIL type as a string annotation, for example `x: "i64"` and
`-> "i64"`. Use `@fn(public=True)` for module exports.

Operations on host literals alone fold in Python. Use `current()(6) * 7`
to keep both literals independently editable. Runtime branch and loop
bodies are callbacks to `branch(test, yes, no)` and `loop(body)`.
A symbolic value cannot be a Python condition. `select` takes two already
computed values. Use `choose(test, yes_fn, no_fn)` for lazy evaluation.
Both callbacks are traced, then NIL evaluates only the selected arm.

Use `all_of` and `any_of` for short-circuit conditions. Pass the first
condition as a value and each later condition as a zero-argument builder.
Keep the work you want to skip inside that builder.

```python
from hive import all_of, any_of, fn

@fn
def in_range(x) -> bool:
    return all_of(x != 0, lambda: 100 // x > 1, lambda: x < 30)

@fn
def zero_or_negative_quotient(x) -> bool:
    return any_of(x == 0, lambda: 100 // x < 0)
```

At zero neither division runs. NIL evaluates terms from left to right,
stopping at the first false term for `all_of` or true term for `any_of`.
Python traces all builders once. NIL checks every term, including skipped
ones. A value computed before the helper is already evaluated, even if a
later callback returns it. The same helpers work on `Graph` instances.
They emit ordinary graph v1 choices. Binary graph operators `&&` and `||`
remain invalid because both inputs would already have run.

Use `ret(value)` for an early return in a statement branch or as the last
operation of an `@fn` body. For example, `ret(42)` and `return 42` emit
the same graph. A function whose branches all return a value needs no
extra return. Declare other result types explicitly, such as `-> bool`.
Each arm of a choice must yield one result. Its local IDs stay inside that
arm. Tree builders can use `hive.hvb.forever(*statements)`, `break_()`
and `continue_()` for unconditional loops and loop control.

```python
from hive import alloc, cell, fn, free, ref, show, unit

@fn
def swap(a: ref, b: ref):
    a.v, b.v = b.v, a.v

@fn
def main():
    a, b = cell(3), cell(8)
    swap(a, b)
    p = alloc("i32", 2)
    p[0], p[1] = a.v, b.v
    show(p[0]*10+p[1])
    free(p)
    return 0

program = unit(swap, main)
```

Each `.v` access is a distinct read or write. Passing a cell forwards the
reference. `Graph` exposes the same primitives with explicit handles and
regions. Use `call` for a returned value and `invoke` to discard a result.
The checker rejects a binding of a void call before code generation.

## Structured values and tests

```python
from hive import array, check, choose, fn, record, struct, test, tuple_, unit

@fn
def area(i):
    rows = array(tuple_(3, 4), tuple_(6, 8))

    def product():
        a, b = rows[i].unpack(2)
        point = struct("Point", x=a, y=b)
        return point.field("x") * point.field("y")

    return choose(i == 1, product, lambda: 0)

@test("bounds")
def bounds():
    check(area(1) == 48)
    check(area(20) == 0)

source = unit(record("Point", x="i32", y="i32"), area, bounds)
```

Use `array(kind="i32")` to give an empty array an element type.
`format_text("x=", x, " y=", y)` combines raw spans with runtime values.
The compiler never scans a graph text field for interpolation delimiters.
Call a function by keyword, for example `delta(b=3, a=8)`, or pass type
arguments with `identity.of("i64")(x)` for a function declared with
`@fn(generics=["T"])`. See the points example in `samples/generate.py`.

Each `@test` has an independent ID space and is discoverable by `niltest`.
In the editor, the name of the test above is `test:bounds`. Duplicate
descriptions require disambiguation in source. Normal compilation skips
running tests. Use `niltest run --target all program.hvb` to exercise both
the VM and native routes with a native-capable SDK.

## Memory, faults and native code

```python
from hive import borrow, fn, move, owned, scope, show

@fn
def main():
    p = owned("i32", 1)
    p[0] = 40

    def update():
        view = borrow(p, mutable=True)
        view[0] = view[0] + 2

    scope(update)
    final = move(p)
    show(final[0])
    return 0
```

An owner releases its buffer at scope exit. The checker rejects use of
`p` after the move, reads of `p` during the exclusive borrow, or explicit
`free(final)`. Use `borrow(p)` for a shared read-only view. NIL currently
supports local owned buffers of i32, i64 and u8 elements. Raw pointers
from `alloc` still need `free`.

Use `attempt(body, [("Fault", handle), (None, fallback)], cleanup=finish)`.
The two handlers each receive one value. The catch-all binding is opaque.
`raise_(struct("Fault", code=19))` raises a typed fault, and `rethrow()`
forwards the innermost handled fault. Cleanup also runs across returns.
Use `asm(target, template, *inputs, output=cell_ref)` for the native-only
bounded inline assembly subset. Inputs and the output cell hold i64.
The NIL checker validates the target and instruction template.

## Bytes, markup and structured data

Pass bytes directly, for example `show(Path("message.txt").read_bytes())`.
An embedded quote, backslash or newline needs no source-language escape.
The wire preserves arbitrary bytes, including NUL. Native NIL text still
has a NUL restriction. For binary I/O use the standard library's byte APIs.

The `hive.hvb` module constructs binary syntax trees. For example,
`markup("<p>", ref("message"), "</p>")` uses that module's identifier
constructor. NIL derives text, attribute and URL escaping from the document
structure. The source format stores literal spans separately from holes.
Tree constructors also include `fn`, `named`, `query`, `tuple_`, `unpack`,
`interpolate`, `asm`, `annotation`, and `ensures`. Structural matching has
`match` and `switch` as expressions, `match_stmt` and `switch_stmt` as
statements, and `case`, `pattern`, `guard` and `stop` for their parts
([NIL-0041](../docs/design/NIL-0041-tree-matching-constructors.md)). A match
or switch arm accepts an encoded node or an `Expr`; a host value still needs
`emit`, so a literal label is never guessed at. A switch expression yields
through `stop(value, switch=True)`, and a switch arm's `stop()` leaves the
switch while `break_` still leaves the enclosing loop. Graph v1 has no form
for either construct, so a graph body calls a tree declaration for one.
A single `unit` can contain both tree and graph declarations. See
`samples/generate.py` for a typed fault with a handler and cleanup, and a
complete grid traversal.

## Interoperate

A source import uses the standard NIL module path. For example,
`unit(module("client"), link("geometry"), main)` can call a public function
with `call("geometry::area", width, height)`. Ny and Matrix can import public
functions from Hivemind the same way. The `samples/interop` chain tests all
six directions through independently loaded modules.

For handwritten NIL, `step = nil_import("step", [("x", "i64")], "i64")`
declares a typed callable. Include the declaration in the unit. Supply its
definition at link time. A handwritten consumer imports the graph function
with a bare `@nil_import` and a matching empty signature. From a checkout,
with the tools on PATH, run the two-way example as follows.

```sh
nilcompiler --no-stdlib --no-bundle hive/samples/nil_interop/bridge.hvb -o bridge.nil
nillinker --bind-nil bridge.nil hive/samples/nil_interop/driver.nil.in -o driver.nil
nilinterpreter driver.nil
```

Expected output is 50 and 30000000008 on separate lines. The binder
accepts text or binary executable NIL. Use `--emit-binary-nil` for binary
output. Pass a bound module to `nilassembler` and the ordinary native
linker for native execution. Declare each cross-module call explicitly.
Only the first input can own schemas and test metadata. This is a typed
binding step. It does not promise machine-code inlining. An unbound
import cannot execute on the VM or pass native lowering. The binder verifies
declared signatures. Runtime-selected calls and the types of arbitrary raw
stack values remain backend checks.

## Inspect and change a program

```python
from hive import Binary, Call, Rejected, Source
from hive.debug import probe

src = Source("demo.hvb")
coefficient = src.node("polynomial", 2)
callers = src.users("polynomial", 2)
snapshot = probe("demo.hvb", "polynomial", 3)
try:
    candidate = src.edit("polynomial", {2: 9})
except Rejected as error:
    print(error.diagnostics)
else:
    candidate.save("variant.hvb")
```

`Source` indexes the actual bytes using `nilassembler --hvb-dump`.
A change set supports scalars, `Binary("+", left_id, right_id)` and
`Call("other_target")`. Replacements retain the node ID and may change
encoded length. Checking uses the compiler's raw stdin route and the original
import path. A failed check leaves the file untouched. Saving in place checks
the original snapshot and uses atomic replacement. This is not a lock against
a concurrent writer between the final check and rename. A new sibling name
is created exclusively. The CLI previews changes unless given `-o` or
`--apply`. Use `--raw FILE` for uninterpreted literal data.

`probe` compiles a fresh debug artifact and reads the VM immediately before
the selected instruction. Probe a consumer to see a producer's result.
The same API accepts `source="imported.ny", line=12` or a Matrix path.
A probe runs the program up to the stop, so its earlier side effects happen.
Source mapping uses one-based byte positions for HVB and one-based lines
for Ny and Matrix. Diagnostics instead use zero-based byte offsets.

## Ask for the smallest useful context

With the SDK on PATH and `PYTHONPATH` set, run these from the example root.

```sh
python3 -m hive hive/samples/05-points.hvb main 36 --slice up --limit 8
python3 -m hive hive/samples/05-points.hvb main 9 --slice down --effects
python3 -m hive.debug hive/samples/05-points.hvb --function main --node 36 --slice 8
python3 -m hive hive/samples/04-multiply.hvb main 3 --rewire 1 1
```

The first query traces the operands of the final print. The second follows
consumers of the selected tuple. The third shows the visible live values,
including 48 for node 35. The final command previews a change from 6 × 7
to 6 × 6 by rewiring only the second input of the multiply.

To get oriented in an unfamiliar module, name no function for
`{"functions": [[name, node_count]]}`, or name one for its whole body as
`[id, op, optional_detail]` rows in wire order. A listing reports `total`
and `truncated`, and `--limit` bounds it. The rows carry the same detail a
slice does, so one query shows a function's operators, literals and call
targets without a query for each node.

```sh
python3 -m hive hive/samples/05-points.hvb
python3 -m hive hive/samples/05-points.hvb main --limit 12
python3 -m hive hive/samples/05-points.hvb main --skip 12 --limit 12
```

Page through a module's functions or a function's nodes with `--skip N` and
`--limit N`. Both take nonnegative row counts. Pass `--limit 0` to ask for
just the total. In Python use `source.listing(limit=4)` for the module or
`source.listing("main", skip=12, limit=12)` for a function. On the same
snapshot, advance by the number of rows returned while `truncated` is true.
Node IDs can arrive out of order. Start over after editing the source.

A slice returns `[id, op, optional_detail]` rows and `[from, to, slot]`
edges. Numeric slots index the encoded, nonzero data operands from zero.
Only these slots are editable. The edges `y0` and `y1` connect both arm
yields to a choice. With effects enabled, `e` marks the previous effect.
The label `rN` connects region N's last direct effect to the enclosing
control. Region numbering starts at zero in wire order. Empty regions
reserve an index. The node limit also caps the number of edges separately.
Check `truncated` before assuming a path is complete.

`probe(path, function, key, slice_limit=8, effects=True)` returns this
static neighborhood plus only values visible at the VM stop. Values of
out-of-scope branches can be absent. The probe omits individual values
whose compact escaped JSON exceeds 256 bytes and reports sizes in
`omitted`. This reduces the reply to the caller. The VM still supplies its
frame to the probe. Full debugging remains available without a slice.

For a runtime error at HVB position N, run
`python3 -m hive FILE --line N --slice up --limit 8`. Use `--offset N` for
a zero-based compiler offset. `Source.locate(offset)` returns the innermost
graph instruction, or None for non-graph bytes. The location must refer
to the same source revision.

### Insert code without replacing a function

```python
from hive import Source, format_text

src = Source("hive/samples/04-multiply.hvb")
patched = src.splice("main", 4, 0, lambda x: format_text("value=", x + 1))
patched.save("hive/samples/labelled.hvb")
```

This inserts a computed label before print 4, which now prints `value=43`.
The callback receives the old producer, then any extra IDs supplied after
the callback as symbolic values. `splice` allocates fresh IDs above the
existing maximum. It rebuilds the affected effect links, including nested
region entries. The ordinary decoder and type checker verify the result.
All earlier IDs survive. To redirect an existing edge without inserting
operations, use `src.rewire("main", 3, 1, 1)`.
The Stillwater experiment in `samples/island.py` uses the renderer's
existing distance function to change a single edge shared by terrain
and reflections.

## Profile graph nodes

`nilprofile` runs one trusted program in a separate NIL VM and writes a
ranked JSON report to standard output. It uses the SDK's `hive.zip` and
Python 3.8 or later on PATH. Use a new name for the full capture.

```sh
nilprofile demo.hvb --limit 5 --save run.json
nilprofile --read run.json --sort allocated --limit 5
nilprofile --read run.json --sort errors
nilprofile --read run.json --sort calls
nilprofile --read run.json --by-target
nilprofile --read run.json --function polynomial --sort instructions
```

The first command executes the program. The others only read the
capture. They need no source files or running VM. Pass `-I DIR` for imports,
`--timeout 60` for a deadline in seconds per compile or run (default 180),
and program arguments after `--`. Programs read EOF on standard input.
Their output is discarded, and other effects such as file writes still
occur. Use a private folder for saved profiles. They include file paths,
function names and call targets. They omit application output, arguments,
literal payloads, local values and fault messages. Capture files are
limited to 64 MiB. The tool refuses to overwrite an existing report.

A Hivemind location is `file`, `function`, `id` and `op`. Use the same
function and ID with `python3 -m hive FILE FUNCTION ID --slice up` to
inspect its inputs. Ny and Matrix locations retain their source file and
line. Inline Hivemind keeps the graph file and node ID. Generated work
without a source file appears as `<vm>`. Check `unresolved_graphs` for
graphs that changed during capture or could not be indexed. Use
`--graph-only` to show just resolved nodes.

| Sort key | What the profiler counts |
| --- | --- |
| `time` | Elapsed nanoseconds between VM instruction boundaries. Includes blocking calls, scheduling and instrumentation. Excludes compilation. |
| `instructions` | Executed VM instructions attributed to the site. One graph operation can lower to several instructions. |
| `calls` | VM dispatches of `CALL`, `CALL_METHOD` and `INTEROP_CALL` at the caller, including attempts that fail. Dedicated intrinsics have separate instructions. |
| `allocated`, `objects` | Cumulative logical allocation bytes or object count at the allocating site. |
| `live`, `peak` | Logical bytes still held before teardown or the maximum held. A retained allocation alone does not establish a leak. |
| `errors` | Raise events plus explicit rethrows plus terminal VM errors. One fault can produce several events. |
| `raises`, `rethrows` | Source raises or rethrows separately, including handled faults. |

The default limit is 10 rows. Choose 1 through 128. Memory and error
rankings omit sites with zero activity. `total` counts matching locations,
`truncated` signals more matches and `totals` covers the entire run.
In timed mode, `untimed_instructions` counts the last dispatch when its interval would
also include teardown and writing the memory report. Times are exclusive
to the VM location being executed, so callees get their own time.

Aperture tracks typed arrays, raw buffers and iterator payloads in the
first opted-in VM. Runtime metadata, strings, allocator overhead, parallel
workers and external libraries fall outside that measurement. Check
`memory.site_limit_reached` at 4,096 distinct allocation sites and
`memory.excluded_sessions` for other sessions. When several allocation
kinds share a site and peak at different times, `peak_bytes` is the lower
bound and `peak_upper_bytes` is the upper bound. The overall peak comes
directly from Aperture.

The CLI exits 0 for a successful program and 1 for a nonzero guest exit,
an unhandled fault or a terminal VM error. Either produces a report.
`status` is `completed`, `fault` or `error`, and `exit_code` records the
guest result. Invalid options, compilation failures and capture errors
exit 2 with a diagnostic on standard error. Offline reads preserve the
reported program status.

The Python API returns the complete capture for reuse in memory.

```python
from hive.profile import capture, rank

run = capture("demo.hvb")
slowest = rank(run, sort="time", graph_only=True, limit=3)
allocations = rank(run, sort="allocated", limit=3)
faults = rank(run, sort="errors", limit=3)
```

### Measure work without a clock at every instruction

Use counts-only profiling for repeated edits or CI checks on instruction,
call, allocation and fault counts. The default timed mode remains useful
when a few expensive calls dominate the run.

```sh
nilprofile demo.hvb --counts-only --save work.json
nilprofile --read work.json --sort calls
python3 -m hive.live demo.hvb --counts-only
```

Use `capture("demo.hvb", counts_only=True)` in Python. For live work, set
`profile="counts"` on `LiveBuffer` or `LiveSession`, including Djinn sessions.
Counts-only reports have `timing: false`, omit `ns` everywhere and count
all recorded instructions as untimed. They rank by instruction count by
default. Time rankings and time comparisons require timing in every input.
You can still compare counts with existing timed captures.

### Share aggregate measurements

```sh
nilprofile --read work.json --summary --save totals.json
nilprofile demo.hvb --counts-only --summary
```

The first command works offline. Both commands print a
`nil.profile-summary.v1` object. With `--summary`, the saved JSON contains
the same object. It includes the capture format, completion status, timing
and truncation flags, untimed instruction count and measured totals. It
omits source sites, names, paths, process and run identifiers, guest exit
code and unknown fields. The CLI still exits 1 for a failed guest.
Truncation means the live site limit or an incomplete measurement was
reported, or the standalone memory site limit was reached.

In Python, use `hive.profile.summary(vm.profile)` or
`hive.profile.save_summary("totals.json", vm.profile)`. Keep the full
capture private for analysis. A summary cannot be ranked, filtered or
compared as a full capture. Measurements can still reveal workload size
and behavior. Review them before sharing. Running a program with
`--summary` gives it the same file access as a regular capture.

### Count calls after regenerating a graph

Use `--sort calls` to find hot call sites across languages. Use
`--by-target` to group calls at named Hivemind sites even when regenerating
a function changes its node IDs. The grouping key is the normalized target
spelling in the source. Identically named methods and overloads share a
bucket. Use `--function` to restrict the callers. Group totals include only
named graph calls within the filter. Operations without a target label,
such as a print that lowers to a VM call, appear only in site rankings.

```sh
nilprofile --read after.json --compare before.json --by-target
```

In Python, use `hive.profile.call_targets(after, before=before)` or omit
`before` to rank a single capture. Differences are ordered by magnitude.
The target view requires complete captures with resolved graphs. Older
v1 captures remain readable for the metrics they recorded. Requesting
call counts on such a capture asks for a new measurement.

### Compare live frames

Pass `profile=True` to `LiveBuffer` or `LiveSession` on POSIX, including a
Djinn project session. The VM measures one run at a time. At each
`waiting` event, `vm.profile` holds the complete report for that process,
generation and run. Saving an invalid edit leaves the last report intact.
A new accepted image discards any unfinished interval. A frame that terminates
before reaching a waiting point has no report. Use a standalone capture to
investigate terminal errors, retained memory or peak allocation.

This example assumes the `demo.hvb` from the first section. It warms up
the VM, changes one coefficient and compares the two runs. The result
changes but the number of instructions should remain the same.

```python
from pathlib import Path
from hive import LiveBuffer
from hive.profile import compare, rank, save

with LiveBuffer("demo.hvb", {"demo.hvb": Path("demo.hvb").read_bytes()},
                profile=True) as live:
    live.wait()
    live.vm.rerun()
    before = live.vm.profile
    candidate = live.source("demo.hvb").edit("polynomial", {2: 9})
    live.push("demo.hvb", candidate)
    after = live.vm.profile
    print(rank(after, sort="time", graph_only=True, limit=3))
    print(compare(before, after, sort="instructions"))
    save("before.json", before)
    save("after.json", after)
```

```sh
nilprofile --read after.json --compare before.json --sort instructions --limit 5
nilprofile --read after.json --compare before.json --sort allocated
python3 -m hive.live demo.hvb --profile --limit 5
```

The last command starts a watcher. Its waiting events include a bounded
time ranking. In the Python API, use `rank(vm.profile, sort="errors")` to
find handled raises and rethrows. Live allocation counts include new
logical heap blocks and positive array growth. Retained blocks from an
earlier run incur no new charge. Timing excludes host waits, probes and
control traffic. The last instruction of a normal return is counted but
untimed. A cold start can also include VM entry work and initialization.
Treat timing as instrumented elapsed time. For repeatable comparisons
prefer warm frames and instruction counts.

The live meter tracks at most 16,384 source locations and 1 MiB of distinct
source paths. When `truncated` is true in a full frame, its totals describe
only recorded sites. Comparison requires two complete, resolved captures of
the same kind. It pairs graph nodes by relative file, function and ID,
ignoring byte positions. Use related revisions that preserve IDs. Newly
executed or absent sites count as zero on the missing side. The change
list omits equal costs and sorts by absolute difference. A positive
`delta` means the newer run used more. Top-level values include the whole
run, even with a function filter. Ny, Matrix and generated line locations
contribute to those totals only. Peak comparisons require exact site peaks.

The [Stillwater example](samples/profile_stillwater.py) applies this loop
to a real scene. It writes horizontal spans eight pixels at a time, verifies
the image digest and freezes the edited sources only after the work drops
without additional allocations.

The [Stillwater benchmark](samples/benchmark_stillwater.py) compares the
overhead of timed and counts-only profiling. Pass the bundled Stillwater
`code/terrain` directory and `--repetitions 4`. It warms two live VMs,
alternates their order and checks the rendered image, probe and per-site
counters before reporting wall time and, on Linux, VM CPU time.

## Wire contract

The authoritative opcode list is `nilcompiler/src/hive_opcodes.def` in
the checkout and `hive/hive_opcodes.def` in the SDK archive. IDs are stable.
The root is a sequence of declarations. A short field has tag 01, one byte
of length and the payload. Tag 04 uses a little-endian u32 length. Composite
tree nodes end in 00. Leaves end at the end of their payload. Nested blocks
always have their own opcode. An attempt contains its body, zero or more
distinct handler nodes and an optional cleanup block.

Graph bodies start with 43 01. Each instruction has an opcode, a nonzero
function-local u32 ID and fixed or counted operands. Integers use canonical
unsigned LEB128, with ZigZag for signed i64 constants. F64 is little-endian.
Arguments take IDs 1 through N. Effect 0 denotes entry. Every effectful
operation names its immediate predecessor. `g_binary` accepts the tree
operator bytes except 28 and 30, the short-circuiting `&&` and `||`, which
cannot hold in a graph; `g_select` is the strict form and `g_choose` the
guarding one. Tag `binary` keeps both bytes and its tree semantics. A child
region receives the incoming effect and the enclosing control node becomes
the next effect. Sibling regions cannot use each other's locals. Mutable
cells explicitly carry values across iterations. Each computation lowers to
a single binding.
IDs survive checked edits. Rebuilding a function from scratch can renumber it.
Graph test bodies use the same envelope. In `g_apply` the low flag bits
mean discard result (1), receiver present (2) and per-argument labels (4).
An empty label marks a positional argument. All other bits are reserved.
The new operations extend v1 with unused tags. Older readers reject tags
they do not recognize.

`nilassembler --hvb-check` checks structure. `nilcompiler --analyze` performs
semantic checks. `nilassembler --hvb-roundtrip INPUT -o OUTPUT` canonicalizes
tree forms, including byte literals and short declaration wrappers. It keeps
validated graph bytes intact. Binary source and compiled binary NIL are
different formats.

## Inline graph functions

Ny and Matrix accept the same top-level directive.

```text
inline hive "trail.hvb"
```

The file contains binary function definitions with no module header. The
host owns the names, so Ny can call `centerline(depth)` and Matrix can use
`centerline with depth being depth`. The compiler tracks the fragment as
a source dependency and records its own byte positions in debug information.
Keep the path relative to the host file. Give each included function a fresh
name. Use an import for an independent module. A single file cannot be both
a standalone module and an inline fragment in the same compilation.

## Live edits and probes

Run a development session once on a POSIX host with Python 3 and a matching
NIL SDK. Set `NIL_SDK` to the framework checkout or extracted SDK directory.
For an extracted SDK also set `PYTHONPATH="$NIL_SDK/hive.zip"`. Try the
`demo.hvb` from the first example in two terminals.

```sh
# Terminal 1
python3 -m hive.live demo.hvb --probe polynomial 2 --events session.ndjson

# Terminal 2, after the first waiting event
python3 -m hive demo.hvb polynomial 2 --int 9 --apply
```

The program prints 191, then 241. The watcher checks the entry and its
compiler-reported dependencies, including Ny, Matrix and inline Hivemind.
Each accepted save replaces the checked binary NIL image in the same VM.
If the source fails to compile, the current generation stays active. Save
the repair to try again. By default, an invalid initial program
exits with a diagnostic. Add `--wait-for-fix` to wait for the first valid save. Press Ctrl+C to stop.

For a short program, a normal return parks the VM. The next accepted update
re-enters `main` with fresh locals and the existing globals. Initializers run
once. Normal return still closes invocation resources. A program without
explicit points can also accept compatible edits while running. For a
renderer or service, choose a safe boundary between frames or requests.
Here is a complete cooperative Hivemind program.

```python
from pathlib import Path
from hive import branch, cell, fn, loop, reload_point, ret, show, unit

@fn
def score(frame):
    return frame + 40

@fn
def main():
    count = cell(0)
    def tick():
        generation = reload_point()
        branch(generation == 0, lambda: ret(0))
        count.v = count.v + 1
        show(score(count.v))
    loop(tick)
    return 0

Path("counter.hvb").write_bytes(unit(score, main))
```

Run `python3 -m hive.live counter.hvb --probe score 4`. In a second
terminal run `python3 -m hive counter.hvb score 2 --int 60 --apply`.
The output advances from 41 to 62. The probe shows the inputs available
before the return. The counter lives in the suspended caller.

| Graph API | Ny | Matrix expression |
| --- | --- | --- |
| `reload_point()` | `hotreload.point()` | `hotreload.point with nothing` |
| `reload_version()` | `hotreload.version()` | `hotreload.version with nothing` |
| `live_enabled()` | `hotreload.is_enabled()` | `hotreload.is-enabled with nothing` |
| `reload_run()` | `hotreload.run()` | `hotreload.run with nothing` |

The first point delivers generation 1. Subsequent points wait for a
code update or an explicit rerun. Process one frame per nonzero return,
including consecutive returns with the same generation. A point returns
0 at shutdown. Version and run reads never wait. Both counters are i32.
Ordinary VM and native builds return 0 or false for these operations.
The graph uses effectful opcode `g_live` (0x74) with selectors 0 through 3
in table order. A program containing explicit points must reach one to
apply a mid-run change. Keep them outside critical sections and avoid
blocking calls between a save and the next point.

### Machine interface

The launcher inherits the application's standard streams. It emits JSON
lines to stderr. Use `--events NEW_FILE` for a separate, exclusive mode
0600 log. A session reports `ready`, `waiting`, `applied`, `rejected`,
`probe` and `stopped` with PID and generation. Analysis failures include
up to eight structured diagnostics with byte offsets and, when resolvable,
graph function and node IDs. A probe samples the first execution of the
location in each run. Unreached nodes produce no sample. Use
`--source FILE --probe FUNCTION ID` for an imported graph or inline fragment.
Use `--source FILE --line N` for a one-based Ny or Matrix line. Graph probes
re-resolve the ID on each edit, even if its byte offset changes. `--effects`
includes effect edges and `--limit N` bounds the slice from 1 to 128.
Values are bounded summaries. A probe or event log can contain sensitive
locals, so choose its destination accordingly.

Djinn's `live` command obtains the project's entry and include paths from
`nilbuild describe`. The following example samples a Hivemind function
included in Stillwater's Matrix terrain module.

```sh
.execute/djinn.an live --live-source code/terrain/trail.hvb \
  --live-probe centerline 6 --live-events artifacts/session.ndjson \
  -- --live artifacts/live.tga 37 0 1
```

For text files use `--live-line N`. Use `--live-args` before the separator
when the first application arguments could be mistaken for Djinn options.
The VM API `nil.std.system.process::run_foreground` launches a program with
an argument array, inherits standard streams and returns its exit status.
Djinn uses it to keep the session in the foreground.

### Use a session from Python

`LiveSession` owns one foreground launcher. The same interface runs a source
entry directly or uses the project's own Djinn driver. A private socket
pair carries events and bounded rerun requests. Application output stays
on its own streams. No polling of a log file is required.

From a fresh copy of `hive/samples/host`, run this once with the SDK on
your Python path. The checked-in operation multiplies the delta by 2.

```python
from hive import LiveSession, Source

with LiveSession("main.ny", source="accumulator.hvb", probe=("advance", 6)) as vm:
    vm.wait()
    first = vm.probe
    source = Source("accumulator.hvb")
    frame = vm.apply(source.edit("advance", {3: 100}))
    assert first["pid"] == frame["pid"]
    assert first["values"]["5"] == vm.probe["values"]["1"] == 6
    assert vm.probe["values"]["5"] == 306
    print(frame["generation"], frame["elapsed_ms"])
```

For Stillwater, launch from the application directory. The probe is in the
Hivemind graph included by Matrix. This example leaves the source untouched.

```python
from hive import LiveSession

with LiveSession(project=".", source="code/terrain/trail.hvb",
                 probe=("centerline", 6),
                 args=["--live", "artifacts/live.tga", "37", "0", "1"]) as vm:
    frame = vm.wait()
    print(frame["pid"], vm.probe["nodes"][0])
    # Change only the camera, then inspect the Matrix caller on the next run.
    pan = vm.rerun(args=["--live", "artifacts/live.tga", "37", "-42", "1"])
    assert pan["pid"] == frame["pid"] and pan["generation"] == frame["generation"]
    assert pan["run"] == 2 and vm.probe["root"] == 6
    vm.rerun(source="code/terrain/erosion.matrix", line=17)
    print(vm.run, vm.probe["locals"])
```

### Code generations and reruns

Use the session identity and `(generation, run)` to identify an observation.
A successful code change increments the generation and resets the run to 1.
A rerun executes the loaded code with no compiler call, advances only the
run and rearms the probe. The VM and its globals persist. A parked ordinary
program enters `main` with fresh locals. A cooperative program resumes at
its point with its existing stack, local state and owned resources. Read
arguments **after** the point to see new values. Every rerun executes real
code and may perform I/O or advance state.

* Call `vm.rerun()` after `waiting` to repeat the current invocation.
  Pass `args=[...]` to replace the entire argument vector or `args=[]`
  to clear it. Arguments survive subsequent edits. The limit is 256 values
  and 65,536 bytes including one terminator per value. Strings, path-like
  values and raw bytes are accepted. NUL is reserved. There is no shell.
* To move a probe, pass `source=...` and either `probe=(function, node)`
  or `line=N`. Paths are relative to the launched program's working
  directory and must name a checked dependency. Omitting the source keeps
  the last probe file. Omitting both location options keeps the probe.
  Use `probe=None` to disable sampling. Moving to a different graph position
  can invoke the SDK assembler to index its current source bytes.
* `vm.request_rerun(...)` submits without waiting for the render. Consume
  `rerun`, an optional `probe`, then `waiting`. There is one outstanding
  request per session. Invalid locations or an intervening save can produce
  `rerun_rejected`. The refused request leaves the arguments, probe and
  counters intact. Wait for any competing edit to settle before retrying.
  A timeout stops waiting only. Drain pending events before another request.
* `vm.rerun(..., timeout=120)` is the synchronous version. It returns the
  completed frame and raises `LiveError` on a failed request or if another
  code generation supersedes the requested run.

### Session events and code edits

* `read(0)` is nonblocking. A positive timeout waits for one complete event.
  `wait()` waits for the next completed frame or normal return. Pass a kind
  such as `"probe"` or `"rejected"` to wait for that event. `wait` raises
  `LiveError` on unexpected rejections and exits. Inspect `error.event` for
  the original structured diagnostic. An elapsed deadline raises `TimeoutError`.
* `apply(candidate)` publishes an edited `Source` after a frame boundary.
  It waits for a new frame and checks that the watcher read the exact saved
  bytes. It refuses no-op edits and stale snapshots. Rejected runtime layouts
  leave the proposed file on disk for repair and keep the VM at its previous
  generation. Concurrent edits to many files can exceed the receipt limit.
* `ready` and `applied` report `compile_ms` and `image_bytes`. Changes
  against the accepted revision are listed in `changes`. `digests` records
  SHA-256 receipts for up to 64 paths. `waiting.elapsed_ms` is wall time
  from acknowledgement to the boundary, including application I/O. A normal
  return also supplies `exitCode`. A save with unchanged bytes does not
  re-run an already accepted program.
* `vm.probe` holds the last sample of the current run, or `None`.
  Scalar values are direct. Typed arrays, owned buffers and records expose
  their shape and at most four items or fields. Previews stop at two levels
  and 96 nested values across the probe. Enums report variant and arity,
  and boxed values report type. Look for `truncated` or `unavailable`.
  Moved owners cannot be read. Raw pointer bindings are masked.
* An initial source error is reported as a rejection at generation zero
  before a VM exists. Repair the source normally and wait for `ready`.
  Set `wait_for_fix=False` for an immediate failure. On the command line,
  opt in with `--wait-for-fix` or Djinn's `--live-wait-for-fix`.
* `stop()` requests shutdown. The context manager drains the remaining
  events, waits for the process and closes the channel. `vm.status` holds
  the VM's final exit status. The session has a single event reader.
  Pass file handles, inherited streams or `subprocess.DEVNULL` for I/O.

### Adding live state

Use `state(name, kind, initial)` for a mutable module variable shared by
calls in the same VM. Each read and write participates in the graph's
effect order. For example, this program prints 1, then 2 on a live rerun.

```python
from hive import fn, module, show, state, unit

frames = state("frames", "i64", 0)

@fn
def main():
    frames.v = frames.v + 1
    show(frames.v)
    return 0

program = unit(module("counter"), frames, main)
```

The declaration accepts `i32`, `i64`, `u8`, `f64`, `bool` and `text`.
Text can contain arbitrary bytes in HVB and the VM. The native text ABI
rejects embedded NUL. Graph instructions `get_global` (0x76) and
`set_global` (0x77) refer to a declaration in the same module by its
unqualified name. `Source.node()` reports that name in `target`.

To change a running computation, build a new source snapshot and apply it
once. This example uses the host sample's `advance` function. The return
keeps ID 6 when its first input is replaced with a computation.

```python
visits = state("visits", "i64", 0)

def reward(value):
    visits.v = visits.v + 1
    return value + visits.v

edit = source.with_state(visits).splice("advance", 6, 0, reward)
frame = vm.apply(edit)
```

Run `python3 hive/samples/host/extend.py` with the SDK environment set
to exercise the full example. The first call returns 6. The updated call
returns 13 and a rerun returns 21. Both the host total and the new counter
survive the rerun. Use explicit inputs and outputs for per-instance state
when several instances share a VM. A fresh VM initializes its own globals.

The VM matches storage by qualified name and type across all three frontends.
It stages only new scalar literals, with up to 16 MiB of new text per edit.
It never replays an existing initializer. Changing a default affects future
sessions. The new bindings become visible only after the continuation,
signature and layout checks pass. A compatible new record or enum definition
may accompany an edit. Adding a live aggregate or running a function to
initialize new storage requires a fresh session.

The `applied` event reports state changes when there are globals. The SDK
keeps this receipt in `vm.state` through reruns and rejected edits. Before
the first migration it is `None`. For the host sample the receipt is

```json
{"preserved":1,"added":[{"name":"accumulator::visits","type":"i64"}]}
```

This reports names and types only. The list holds at most 64 descriptors
and omits names longer than 256 bytes. If shortened, `truncated` is true
and `added_count` gives the full count. A rejected storage edit reports
`reason` and, when available, `slot`. Repair the proposed source on disk
to resume from the last accepted state.

### Stream and freeze a project

`LiveBuffer` starts one VM in a disposable project. Supply relative names
and source text, raw bytes or a checked `Source`. The first `wait()` verifies
the compiler's dependency digests and records the first completed frame.
Send a full replacement for one file with `push`, or a group with `push_many`.
The watcher holds off compilation until the whole batch is available. A
changed program still goes through NIL analysis and compilation. The buffer
skips editor debounce, keeps the VM running and leaves the original project
alone. Repeating identical bytes returns the existing frame.

```python
from hive import LiveBuffer

code = "fn main() -> i32\n    return 6\nend fn\n"
with LiveBuffer("main.ny", {"main.ny": code}) as live:
    first = live.wait()
    second = live.push("main.ny", code.replace("6", "42"))
    assert first["pid"] == second["pid"] and second["exitCode"] == 42
    live.restore(first["generation"])
    live.freeze("chosen", snapshot=second["generation"])
```

History consists of immutable **sources** keyed by generation. Only completed
revisions qualify. `live.history` lists the retained IDs, oldest first.
`restore(id)` submits those sources to the same compatibility checks as any
other edit. It retains compatible VM values and cannot undo I/O or roll back
the heap. For example, an older revision that drops a newly added variable
can be frozen even if the VM rejects its restoration. A rejected draft raises
`LiveError`. Repair it with another push or restore a compatible snapshot.

Use `live.source("caption.hvb")` for checked edits and pass the result to
`live.push` without calling `save`. `live.vm` exposes the session. Wait for
an application boundary before pushing. End a one-shot program normally or
use an explicit point in the event loop. A continuously running loop with no
point can still be driven with `LiveSession.ui` after `ready`.

The project file list is fixed at creation. Include any assets and project
manifest to be exported. A batch must change a watched source. SDK files
and external include directories remain external. The default limits are
4,096 files, 32 accepted generations and 64 MiB for source data, sharing
unchanged bytes. Use `history_limit` and `byte_limit` to tune retention.
The newest accepted version must fit alongside the proposed draft.
History is in memory by default. Call `freeze(new_directory, snapshot=id)` for a durable
copy, or omit the ID for the latest accepted version. The destination parent
must exist. Freeze creates a new directory atomically and refuses to overwrite
an existing one. Linux supports this through renameat2. The macOS exclusive
rename path has not been tested.

### Recover a checked source revision

Pass a new path as `journal=` when opening a buffer. Each completed revision
is committed before the waiting call returns. The journal stays in place
when the temporary project goes away. A rerun, repeated bytes or a rejected
draft adds no revision. Here the same edit is used after closing the VM.

```python
from hive import LiveBuffer, LiveJournal

program = "fn main() -> i32\n    return 6\nend fn\n"
path = "trial.hivejournal"
with LiveBuffer("main.ny", {"main.ny": program}, journal=path) as live:
    live.wait()
    live.push("main.ny", program.replace("6", "42"))
    assert live.revision == 2
    live.restore(1)
    assert live.revision == 3

saved = LiveJournal(path)
assert saved.history == (1, 2, 3)
assert saved.files(2)["main.ny"] == program.replace("6", "42").encode()
saved.freeze("answer", snapshot=2)
with saved.resume(snapshot=2) as live:
    first = live.wait()
    assert first["generation"] == 1 and first["exitCode"] == 42
    assert live.revision == 4
```

For an offline inspection, run the following in the same folder. It shows
file names and byte counts for changes since the previous retained revision.
The oldest retained revision lists all its files. Add `--freeze NEW_DIRECTORY`
to export a complete project. Neither operation launches a compiler or VM.

```sh
python3 -m hive.recover trial.hivejournal --snapshot 2
```

* `live.history` and `live.restore()` use this VM's generation numbers.
  `live.revision` is the most recent durable ID and starts as `None`.
  `LiveJournal(path)` reads a consistent, detached view. Its `history`,
  `files`, `freeze` and `resume` use durable IDs. Reopen to see newer edits.
* `resume()` starts a fresh VM, checks the chosen sources again and
  initializes globals from their declarations. Opening the latest revision
  reuses its ID. Reopening an older one appends a new ID after a successful
  frame. A stale reader or a second writer must wait for the current owner
  to close and open a fresh view. Supply SDK, include paths, arguments and
  probe options again if needed.
* The journal uses the buffer's retention limits, counting identical content
  once. The journal supports up to 256 revisions, 256 MiB of retained file
  contents and 1 MiB of project metadata. SQLite storage and temporary
  transaction files need additional disk space. The reader checks source
  digests and revision metadata before exposing any files. If storage fails
  after the VM accepted an edit, fix the storage issue and call `live.wait()`
  to retry that save without another run.
* Use a private local folder with file locking and Python's `sqlite3` module.
  The journal is created with owner-only permissions. It contains the **full
  project mapping** in plaintext, including any assets you supply. Keep it
  out of source control. It records no VM memory, UI events, launch options
  or external files. Keep SQLite companion files alongside it after a crash
  so SQLite can recover an interrupted transaction. Only resume trusted code.

### Compare graph revisions

Compare two files, or select one graph in a saved project. These commands
index the sources with `nilassembler` without compiling or starting a VM.

```sh
python3 -m hive before.hvb --diff after.hvb --limit 8
python3 -m hive.recover trial.hivejournal --snapshot 2 --graph caption.hvb
```

The journal command compares the selected revision (default latest) with
its previous retained revision. Pass `--compare ID` to choose a different
baseline. Both revisions must contain the requested project path. Omit
`--graph` to get just the file summary without needing the assembler.

In Python, call `before.diff(after, limit=8)` on two `Source` objects or
`journal.diff("caption.hvb", before=1, after=2)` on a `LiveJournal`. Omitting
`after` selects the latest revision. The journal CLI puts the report under
`graph`. Each entry in `changes` identifies a function and node ID. A missing
side is `null` for an insertion or removal. Changing the length of a literal
does not mark the enclosing branches or later nodes as edited.

* `changed` compares the complete sources. Check `outside_graph` and
  `reordered` even when `total` is zero. Declarations or sibling order can
  change without changing a node's own operands.
* `total` counts changed nodes. A positive `limit` bounds returned records
  (default 32). Check `truncated` before treating the list as complete.
  Each side shows up to 16 input IDs and adds `input_count` for longer lists.
* Reports show text byte counts and omit literal text and raw assembly.
  `payload_changed` flags a difference when both displayed summaries look
  identical. Names, numeric values and graph connections remain visible.

### Inspect and tune state

At a completed frame request up to 64 exact names with
`vm.inspect_state("stillwater::frames", "relief::ridge_offset")`. The result
maps each name to `type`, `mutable` and `value`. A read leaves the probe,
generation, run and state receipt untouched. Text returns as bytes, including
NUL and non-UTF-8 data. The snapshot has a 64 KiB text budget. Regular
migration receipts and automatic logs do not contain these snapshots.

```python
slot = "relief::ridge_offset"
before = vm.inspect_state(slot)
frame = vm.rerun(updates={slot: 9})
after = vm.inspect_state(slot)
```

Updates apply together before the next run. They can travel with replacement
arguments and a probe change. Only mutable, initialized scalar storage is
writable. Use Python integers in range for `i32`, `i64` and `u8`, finite
floats for `f64`, booleans for `bool`, and bytes or UTF-8 strings for `text`.
The update body fits in 65,536 bytes including names and framing. Use exact
names of at most 256 UTF-8 bytes. A rejected batch changes no values, probe,
arguments or run counter. A new run executes ordinary application code and
can change the values again. The asynchronous equivalents are
`request_inspect_state(*names)` and `request_rerun(updates=...)`. Wait for
`state_snapshot` or `rerun` respectively. Only one request can be outstanding.

### Test a live desktop

On Linux with GTK4 and a display, the attached VM exposes its own
`nil.std.ui` controls. Start the supplied example with
`python3 hive/samples/panel/drive.py --freeze Windfall` from the package root.
The Matrix event loop, Hivemind caption, text field and checkbox all stay
alive while the formatter changes and the previous graph returns.

```python
ui = live.vm.ui
entry = ui.find("entry")
ui.fill(entry, "Zoë")
ui.type(entry, " 雪")
ui.click(ui.find("checkbox", "At sunset"))
ui.click(ui.find("button", "Apply"))
card = ui.wait_for("label", "Greetings from Stillwater at sunset, Zoë 雪!", advance=True)
```

`tree()` returns immutable widget snapshots with parent IDs. Use `find(kind,
text=None)` to require a unique match. Use `read(widget)` for the current
value. Text previews stop at 1,024 bytes in a tree and 65,536 bytes in a
direct read. Truncated views say so. Password text is redacted. Input targets
must be live, visible, enabled controls in the attached session. `fill`
replaces text, `type` appends, `focus` requests focus, `select` picks a list
or drop-down index and `slide` changes a slider. The provider delivers
events through the application's own queue. Ordinary loops keep running.
For a cooperative program, `advance=True` allows `wait_for` to release more
frames. It defaults to false. There is no system-wide input or screen capture.

### Compatibility and trust

An update can change inactive function bodies and compatible continuations.
The VM checks active frames, local bindings, fault dispatch, global storage,
type layouts and existing callable signatures before publishing. An edit
that removes a function or global, changes an ABI or existing storage type,
or switches between implicit and explicit reload points requires a new
session. Incompatible active frames reject the
revision. An ordinary return allows a retry with fresh entry locals. A runtime
error in accepted code can end the session. External side effects cannot be
rolled back.

The launcher and interpreter share an inherited local socket pair. There
is no listening endpoint. Replacement packets carry binary NIL with a
128 MiB image limit. Use trusted projects and SDKs. Live execution has the
same rights as the application. This host is separate from `nilagent`,
`--ai` checkpoints, native code patching and legacy watcher callbacks.

## Verification and scope

Run `ctest --test-dir build -R hive --output-on-failure`. The regression
suite covers raw payloads, malformed input, references, pointers, loops,
functions, generics, tuples, typed faults, classes, traits, dispatch, pattern
matching, switches, queries, markup, properties, inline assembly, debugging,
edits, operator restrictions and interoperation. Target restrictions follow
NIL. In particular, inline assembly requires native execution and properties
require a solver.
The VM and LLVM both accept numeric casts to u16, u32 and u64. Plain
println can display a high-bit u64 as negative. Cast support alone does
not imply general wide unsigned arithmetic, formatting or aggregate layouts.

Graph v1 exposes a subset of the tree operations. Use tree declarations for
constructs such as structural pattern matching, queries and markup. No general-purpose
CFG or arbitrary physical register allocator is exposed. Opaque annotation
payloads, custom property generators,
editor completions for binary documents and exhaustive parity with every
Ny and Matrix feature combination remain outside the verified coverage.

The optional `tests/hive/authoring_cost.py` measures user-authored snippets
with a supplied offline tokenizer and executes both versions. Wire bytes,
authoring tokens, debugging effort and model reasoning are separate costs.

# Testing Ny, Matrix and Hivemind programs

`niltest` discovers tests through the compiler and runs them against the NIL
interpreter, native compilation, or both. Tests can live beside the functions
they exercise. Ny, Matrix and Hivemind share the same test metadata, assertion behavior,
and execution protocol, including in mixed-language import graphs.

Discovery checks the saved source graph without running application code or
global initializers. Each selected test runs in a separate process with fresh
globals. The application entrypoint is not called automatically; a test can call
it explicitly.

## Write tests beside the implementation

In Ny, use a named test block:

```ny
fn echo(input: i32) -> i32
    return input
end fn

@suite("arithmetic")
test "preserves the input"
    assert.equal(echo(7), 7, "echo must preserve its input")
    assert.true(yes)
end test
```

The equivalent Matrix source uses `begin test` and `expect`:

```matrix
book testing.example

echo receives input as number returns number begin paragraph
    give input
end paragraph

note suite "arithmetic"
preserves_the_input begin test
    expect (echo with 7) equals 7
    expect yes
end test
```

`@suite("name")` in Ny and `note suite "name"` in Matrix group tests in reports
and the editor. A suite takes one nonempty text argument. Without an explicit
suite, discovery uses the enclosing module name when one is available.

An ordinary module-level test function takes no arguments, returns
`void`, and has no generic parameters.

```ny
@suite("arithmetic")
@test
fn positive() -> void
    assert.greater_than(2, 1)
end fn
```

```matrix
note suite "arithmetic"
note test
positive begin paragraph
    expect 2 is greater than 1
end paragraph
```

Ny also discovers deterministic `example` blocks and test blocks attached
immediately after a function declaration. An attached block is a separate test
body: it calls the function explicitly and does not receive that function's
parameters or local variables. An attached case beside a generic module
function is discovered once and can call concrete specializations. Tests attached
to methods are currently rejected; write a module-level case that constructs
the receiver explicitly. `@integration` labels a test as an integration
case; it uses the same process isolation and execution rules.

## Generate and replay inputs

For a quick check of an arithmetic rule, give the test two inputs. Save
the following as `addition.ny`.

```ny
@test
@generate(100, 8)
fn undo_addition(x: i64, y: i64) -> void
    assert.equal((x + y) - y, x)
end fn
```

The equivalent Matrix test uses the same two exclusive bounds.

```matrix
book arithmetic
@test
@generate(100, 8)
undo-addition receives x as number, y as number begin paragraph
    expect ((x plus y) minus y) equals x
end paragraph
```

In Hivemind, write a function with typed annotations. Run the Python
author with the SDK's `hive.zip` on `PYTHONPATH` to create `addition.hvb`.

```python
from pathlib import Path
from hive import annotation, check, fn, unit

@fn(annotations=[annotation("test"), annotation("generate", 100, 8)])
def undo_addition(x: "i64", y: "i64") -> "void":
    check((x + y) - y == x)

Path("addition.hvb").write_bytes(unit(undo_addition))
```

The first input runs from 0 through 99 and the second from 0 through 7.
A generated test takes one to eight mandatory, by-value `i64` parameters
(Matrix `number`). Provide one positional decimal bound from 1 through
2147483647 per input. Use one `@generate` on a module-level, non-generic
`@test` function returning `void`. Standalone `property` blocks, `@property`
and generators on blocks remain unsupported.

```sh
niltest list addition.ny --format json
niltest run addition.ny --target all --seed 17 --trials 32
niltest run addition.ny --replay "$token"
```

For a failing example, change the assertion to `assert.less_than(x, 10)`
and run with `--seed 0`. The first input pair is `[44, 7]`. A completed
reduction finds `[10, 0]`. Copy the value after `--replay` into `token`
to repeat just that pair. Restore the correct assertion at the same
location and replay again to check the fix.

Each generated test starts an independent deterministic sequence with
seed 0 by default. Choose a seed from 0 through 4294967295. There are 16
trials by default, configurable from 1 through 256. The first trial is
pseudorandom. The second and third, when requested, cover all zeros and
all upper endpoints. Later trials resume pseudorandom generation. A run
accepts at most 10,000 generated tuples. Ordinary tests still run once per
selected route. A generation option requires at least one generated test.

Each tuple gets a fresh process per route. `--target all` supplies the
same values to the strict VM and the native executable. When both routes
succeed, their stdout and stderr must agree byte for byte. The runner
stops at the first failure of each property and confirms a stable failure
before trying smaller inputs. It keeps the same assertion location and
operation on each failing route, or the exact bytes of the disagreeing
streams. Reduction tries zero then bisects each coordinate. It can miss
a global minimum. It has up to 64 extra attempts within five seconds or
the case deadline, whichever is shorter, and 10,000 retries across the run.
Use `--no-shrink` to keep the first failure without retries.

The VM normally writes a `.nycrash` file on a panic. Generated cases
suppress those files by default because one failed assertion may be
repeated many times. Set `NIL_CRASH_DIR` to an existing directory or
`NIL_CRASH_REPORT=1` to request them. Ordinary cases keep their usual
diagnostics. The runner always captures the failure text.

Discovery entries have `kind` set to `property` and an ordered `bounds`
array. JSON and NILData keep one result per test and route. The `property`
record includes the runner version, seed, zero-based trial, `trialsRun`,
`original`, final `inputs`, `shrinkAttempts`, `reduction` and `replay`.
The streams describe the retained trial and `durationMs` sums child time
for that route. On success the record describes the last tuple.

A replay token records the test ID, ordered bounds, exact values,
target, seed, trial, clock choice and selected providers. Keep the original source paths,
imports and language switches. Replay checks the current ID and bounds,
then runs the supplied values once. Moving a test can change its ID.
Replay does not restore source code, tools, files or other external state.
Omit selection, target, generation, clock and provider options during replay.
You can add `--services` to inspect the current program.

## Select test providers and trace services

Use a named service when a test needs a predictable replacement for a
function. Save this example as `price.ny`.

```ny
@service("shop.price")
fn price(value: i64) -> i64
    return value + 10
end fn

@test_provider("shop.price")
fn fake_price(value: i64) -> i64
    return value + 1
end fn

@test
fn quote() -> void
    println(price(42))
end fn
```

```sh
niltest list price.ny --services
niltest run price.ny --target all
niltest run price.ny --target all --provider shop.price --services
```

The first run prints 52 on each route. The second prints 43. Keep both
declarations in the same file and module. The service may be public. Its
replacement must be private and use a different function name. Match
the parameter names, types and result exactly. Use required scalar or
text parameters passed by value. The result can also be `void`.

Use `note service "shop.price"` and `note test-provider "shop.price"`
before Matrix paragraphs. In Hivemind, pass
`annotation("service", "shop.price")` and
`annotation("test_provider", "shop.price")` to the two functions.

Always call the service by its original name. Calling it inside the
replacement re-enters that replacement. Extract shared behavior into a
helper. The compiler checks the active body against the service's effects
and proof clauses. Run the suite with and without replacements to check
both implementations. An ordinary executable omits the replacement.
A library that embeds source still contains that source.

Each `--provider NAME` selects the replacement for one service throughout
the test build. Supply up to eight distinct names. A name has 1 to 63 ASCII
characters. Start each dot-separated segment with a lowercase letter, then
use lowercase letters, digits or underscores. Use `--clock-ms` for `time.now`.

`--services` asks the compiler for paths from each discovered test to named
services and wall-clock reads. It works with `list`, `run` and project tests.
JSON and NILData include `providers` in sorted order when selected. Each
requested `serviceReport` lists `services` with a name, provider and call
path. A report with `complete` set to false includes reasons and paths in
`unknownCalls`. The report describes possible calls, including initializers.
It cannot establish purity or grant access to host resources.

To inspect a program without executing it, run `nilcompiler --services app.ny`.
The `nil.services.v1` JSON object has `root` set to `main` and a
`serviceReport`. To inspect each test instead, add `--services` to
`nilcompiler --test-list`. Use `--test-provider NAME` with `--test` or
`--test-list` for the same selection as the runner. Each path uses
generated NIL function names and gives one shortest route. Ordinary
intrinsics other than the wall clock do not enter the service list.
Dynamic dispatch or traversal limits make the report incomplete.

## Fix the test clock

Use `niltest run --clock-ms 1710000000123 addition.ny` to hold wall
time at a Unix timestamp in milliseconds. This works with ordinary and
generated tests. The compiler spelling is `--test-clock-ms N` with
`--test` or `--test-list`. Use unsigned decimal digits from zero through
9223372036854775807 without leading zeros. A report stores `clockMs` as
a decimal string so clients retain all 64 bits.

The compiler replaces wall-clock reads in the test module, including
compiled SDK wrappers and Matrix's `now in milliseconds`. Separate builds
can use different times. Sleep, monotonic clocks, test deadlines and
external libraries keep real time. Without this option wall time stays live.
Use private fixtures for external side effects that should reset between trials.

## Inline checks and production builds

A test block inside a function is a lexical check at that point in execution:

```ny
fn echo(input: i32) -> i32
    let observed = input
    test "local invariant"
        assert.equal(observed, input)
    end test
    return observed
end fn
```

```matrix
echo receives input as number returns number begin paragraph
    value observed is input
    local-invariant begin test
        expect observed equals input
    end test
    give observed
end paragraph
```

Inline blocks can access visible parameters and local variables and introduce
their own local scope. They run when a selected test calls the enclosing
function. They are not separately selectable tests and do not cause functions
to run during discovery. An inline block cannot return from its enclosing
function or break or continue an enclosing loop. Loops and nested functions
created inside the block retain their own control-flow boundaries.

Ordinary compilation removes test declarations, attached and inline test blocks,
and functions marked `@test`, `@test_provider` or `@if_test_mode` before type and ownership
checking. Matrix accepts the corresponding `note test` and `note if_test_mode`
annotations. Test-only code still needs valid syntax. `--test` and `--test-list`
check tests and the selected implementations. Both require type checking
and reject library emission.

Assertions outside a test-only region remain runtime checks in production.
Use test blocks for checks that should exist only in test builds.

## Assertions

Ny provides the following checked assertion forms. Each accepts an optional
final text message.

| Form | Supported operands |
| --- | --- |
| `assert.true(condition)`, `assert.false(condition)` | Boolean; `assert.yes` and `assert.no` are aliases. |
| `assert.equal(actual, expected)`, `assert.not_equal(actual, expected)` | Numeric scalars, two Boolean values, or two text values. |
| `assert.greater_than(actual, expected)`, `assert.greater_or_equal(actual, expected)` | Numeric scalars. |
| `assert.less_than(actual, expected)`, `assert.less_or_equal(actual, expected)` | Numeric scalars. |

Numeric scalars here are `u8`, `i32`, `i64`, `f32`, and `f64`. Floating equality
is exact; no tolerance is implied. Arrays, records, classes, and other aggregate
values do not yet have automatic deep-equality assertions. Compare the fields
or elements relevant to the test.

Matrix `expect` accepts a Boolean expression or a supported comparison:

```matrix
expect yes
expect not no
expect actual equals expected
expect "A" does not equal "B"
expect 2 is greater than 1
expect 2 is at least 2
expect 1.5 is less than 2
expect 2 is at most 2.0
```

Operands are evaluated once, in order. Ny's optional message is also evaluated
once, including when the assertion passes. Matrix `expect` does not yet have a
custom-message clause. A failed assertion stops that case
with its source file, line, comparison, actual value, expected value, and
optional message. The runner continues with other selected cases.

### Standard-library helpers

Import `nil.std.testing` with Ny's `import` or Matrix's `read`. It provides
`expect-true`, `expect-false`, `expect-number`, `expect-floating`, `expect-text`,
and `expect-boolean`. Matrix uses these spellings; Ny calls the corresponding
underscore names, such as `expect_number(actual, expected)`.

`require-some<T>(input, message)` and `require-ok<T, E>(input, message)` recover
successful `Option` and `Result` payloads. They return the payload for use in an
ordinary assignment and fail with the supplied text when the value is absent
or an error. They do not invent default values.

```matrix
book testing.recovery

read nil.std.testing
read nil.std.core.option
read nil.std.core.result

recover_values begin test
    value found as Option of number is Option.Some holding 42
    value actual is require-some of number with input being found, message being "expected a value"
    expect actual equals 42

    value outcome as Result of number, text is Result.Ok holding 7
    value answer is require-ok of number, text with input being outcome, message being "expected success"
    expect answer equals 7
end test
```

These helpers are ordinary library calls and remain active outside test blocks.
In Ny their exported names are `require_some` and `require_ok`.

## Discover and run from the command line

Install the SDK tools together or configure explicit executable paths:

```sh
niltest list src/main.matrix
niltest run src/main.matrix
niltest run src/main.matrix --target native
niltest run src/main.matrix --target all --jobs 4
niltest run src/main.matrix --filter arithmetic
niltest run src/main.matrix --test-id ID_FROM_LIST --test-id ANOTHER_ID
niltest run src/main.matrix --timeout 10 --format json
niltest run src/main.matrix --format nildata
```

Both `niltest list` and `niltest run` accept the compiler’s
[language feature switches](index.md#language-feature-switches), as does
`nilbuild test`. The same settings apply during discovery and compilation
on each target. For example, `niltest run --no-proofs src/main.matrix`
rejects proof contracts during discovery. Ordinary test assertions still run
in programs without contracts.

Pass one or more `.ny`, `.matrix`, `.mat` or `.hvb` sources. Discovery includes their
source imports; it does not scan unrelated files in a directory. IDs are opaque
identifiers derived from source identity, location, owner, and name. Obtain them
from discovery and refresh after moving or renaming tests.

`--filter` matches a case-sensitive substring of the test ID, name, or suite.
Repeated `--test-id` arguments select exact IDs. When both options are present,
a case must satisfy both. Unknown IDs are errors. An empty discovery list is
valid, but `run` with no matching tests fails instead of reporting success.

Tool overrides are `--compiler PATH` and `--interpreter PATH`; otherwise tools
resolve beside `niltest`, then on `PATH`. Repeat `--sdk-path PATH` and `-I PATH`
to supply import roots. `--no-stdlib` disables implicit standard-library lookup.
Native execution requires an LLVM-enabled compiler and a working host linker.
Execution supports POSIX hosts and the Windows development target. Native VM
tests cover Windows deadlines, output limits, descendant cleanup, and console
interruption; this does not extend the Linux-only release qualification.

Each requested route compiles once into a fresh owner-only temporary directory:
POSIX mode `0700`, or a verified protected Windows DACL for the effective user.
Use trusted, user-controlled TEMP ancestry on either platform; this does not
protect against administrators or a parent-directory owner replacing paths.
Selected cases then run independently, with standard input closed and captured standard
output and standard error. `--jobs` allows 1–64 concurrent cases, defaulting to
at most four. A failing case does not cancel its siblings. Cancellation stops
new cases and terminates active process groups on POSIX or Job Objects on
Windows. Background descendants in those groups/jobs are cleaned up when a
case finishes.

The default case deadline is 30 seconds. `--timeout` accepts 0.001–3600 seconds.
Discovery and each compilation have a 300-second limit. Capture is bounded to
16 MiB per child and 64 MiB across executed cases; exceeding a limit produces an
error result. This is process isolation, not an operating-system sandbox.

Human output is the default. `--format json` writes one complete report to
standard output, with case output stored in fields rather than mixed into the
protocol. Discovery uses `nil.tests.v1`; execution uses `nil.test.results.v1`.
Execution records include the test metadata, route, status, exit code, signal,
timeout/cancellation flags, duration in milliseconds, and captured output.
Statuses are `passed`, `failed`, `timeout`, `cancelled`, or `error`; infrastructure
errors also appear in `errors`. Results are delivered after the run completes.

NILData reports contain the same data and use the existing bounded codec:
1 MiB, 65,536 values, and 32 nesting levels. Reports exceeding that profile fail
serialization with an explanation; use JSON for larger captured output.

The runner exits `0` when every selected case passes, `1` for failing or timed-out
cases, and `2` for invalid input, selection, or infrastructure errors. Cancellation
returns `128 + signal`. A compiled test harness reserves exit `77` for completed
cases; an application-level `exit(0)` is an incomplete test and fails.

### Compiler interface

Tool authors can use the compiler protocol directly:

```sh
nilcompiler --test-list -I src src/main.matrix
nilcompiler --test --no-bundle --output tests.nil src/main.matrix
nilinterpreter --no-ai tests.nil -- ID_FROM_LIST
nilcompiler --test --native --output tests.native src/main.matrix
./tests.native ID_FROM_LIST
```

`--test-list` emits checked JSON metadata without creating an artifact or running
user code. A harness takes one discovered ID followed by the generated
inputs, if any. A missing or unknown ID, extra arguments, a noncanonical
decimal or an input outside the declared domain returns `2` before user
initialization. Prefer `niltest` for ordinary use so deadlines, capture, result reporting,
and process cleanup are applied consistently.

### Discover tests for a different destination

Use the same selector and source features for discovery and compilation.
For example, an Android builder can produce a portable test harness with

```sh
nilcompiler --cfg-target=android/arm64 --test-list -I src src/main.matrix
nilcompiler --cfg-target=android/arm64 --test --no-bundle -I src -o tests-arm64.nil src/main.matrix
```

Use an ID from this manifest. A compatible interpreter can run portable
tests. Check device services on the destination itself. Foreign test
bundles, JIT and linked native harnesses are refused. Keep the harness
destination separate from all sources and included files.

## Run a project

[Project manifests](projects.md) already identify the source entrypoint, SDK,
and include paths. Use that configuration directly:

```sh
nilbuild test
nilbuild test --target all --jobs 4
nilbuild test --target all --trials 32 --seed 17 --clock-ms 123
nilbuild test --provider shop.price --services
nilbuild test --replay "$token"
nilbuild test --filter arithmetic --timeout 10 --format json
nilbuild test --project path/to/nil.project.nildata --test-id ID_FROM_LIST
```

`nilbuild test` delegates to `niltest run` with the resolved project entry and
import settings, using the project directory as the working directory. It does
not build project-reference executables, use the application build cache, or
publish over the application's VM/native outputs. Each invocation builds fresh
test artifacts. There is no separate manifest test section in this version.
`--tester PATH` overrides the runner; compiler/interpreter and SDK overrides
remain available.

## Visual Studio Code

In a trusted workspace, open a saved Ny/Matrix source or a file in a NIL project
and run **NIL Framework: Discover Tests in Current File or Project**. The Testing
view groups discovered cases by suite and links them to source locations. A
project uses its configured entrypoint and import graph; a standalone source is
its own discovery root. Save dirty Ny/Matrix buffers before discovery.

Run selected cases with the **NIL interpreter** profile, or choose **NIL native**
for native compilation. Running requests a save before invoking the runner.
Refresh discovery after moving or renaming tests. The extension reads compiler
metadata and runner results; it does not infer runnable tests from text patterns.

The extension uses the selected SDK and project import settings.
`ny.testTool.path` overrides `niltest`, and `ny.testing.timeoutSeconds` sets the
case deadline from 1–300 seconds, default 30. The editor additionally bounds each
operation and captures at most 32 MiB of runner output. Case output, failures,
and durations appear in the Testing view.

Coverage collection and test-debug profiles remain future work.
The [developer tooling plan](../developer-tooling.md) describes the broader
compiler and editor work.

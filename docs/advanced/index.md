# Advanced implementation topics

This page describes the current architecture and where experimental work lives.
Ny's long-term systems-language design includes stronger safety, concurrency,
interop, and compile-time facilities, but those goals must not be read as
implemented guarantees.

## Compilation pipeline

`nilcompiler` owns the lexer, parser, AST, type checker, module/import handling,
and code generators. Its primary development path emits Ny Intermediate
Language (NIL), which `nilinterpreter` and `nildebugger` consume.

```text
.ny source
   -> parser and AST
   -> type checker
   -> NIL generator
   -> .nil
   -> nilinterpreter or nildebugger
```

Textual and binary NIL loaders share implementation code under
`nilcompiler/src`. Readers still accept the older `MIL` binary identity for
compatibility, while newly emitted files and public APIs use NIL.

## Optional native backend

The optional LLVM backend implements JIT and native file-output routes:

- `nilcompiler --native` uses LLVM when the SDK was configured with
  `NIL_ENABLE_LLVM=ON` and LLVM was found. `--jit` selects LLVM JIT execution.

Backend feature coverage is not identical. A program succeeding in the interpreter does
not yet guarantee that it succeeds through LLVM, and the converse can also
expose different runtime behavior.

The first-class `nilassembler` and `nillinker` commands expose that LLVM path as
separately testable stages. The assembler strictly loads a compiler-emitted
executable NIL module and emits a genuine host relocatable object. The linker
validates host objects and the runtime from bounded immutable snapshots, then
invokes the configured compiler driver with an argument vector and bounded
process-lifetime cleanup to produce a native executable linked against the
matching SDK runtime archive.
They deliberately do not define another Ny-specific object or executable
container. [Executable binary NIL](nil-format.md) retains schemas and
function annotations in v3, with class ancestry and method metadata added in
class-bearing v4 artifacts. Legacy v1 inputs still fail
explicitly when their omitted metadata is required.

[Freestanding native targets](https://github.com/exec-software/exec-nilf-runtime-freestanding/blob/main/docs/advanced/freestanding-targets.md) records the boundary a
consumer with no C library links against: `nilassembler --freestanding` emits
`__ny_entry()` and no C `main`, `--no-red-zone` and `--emit-llvm` are separate
options answering separate questions, and `nilruntime_freestanding` supplies
the runtime hooks without libc, a kernel or a heap of its own. Memory is the
host's: it installs a region and the runtime bumps through it. Freestanding
targets are a capability and not a qualified release target.

The first [native register assembly](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/advanced/inline-assembly.md) profile has explicit
x86_64 targeting, checked `i64` operands, preserved NIL instructions, and a
bounded straight-line instruction set. It is native-only; interpreter routes
reject it rather than omitting the code. General-purpose inline assembly is
still outside this profile.

The [platform support matrix](../platform-support.md) records Linux and Windows
development acceptance and native Intel/Apple Silicon macOS build and execution
evidence. Native backend availability is separate from complete route parity or
installed SDK qualification.

## Runtime memory modes

`nilinterpreter` currently exposes `--memory-mode=safe` (also `gc`) and
`--memory-mode=unsafe` (also `manual`). Manual/unsafe is the current default.
The LLVM backend also has a manual mode selected by `nilcompiler --unmanaged`.

These runtime/code-generation switches are separate from explicit
[owned scalar buffers](owned-buffers.md): checked local affine moves, lexical
shared/exclusive borrowing and deterministic scope/fault cleanup. This initial
contract is not general ownership of arbitrary aggregates or a complete
Rust-style lifetime system.

Local declarations now have distinct NIL storage identities. Nested locals,
loop bindings, and match payloads may shadow enclosing variables without
changing their values or mutability; disjoint scopes may reuse a name with
different types. Initializers and loop iterables resolve in the enclosing
scope before their new binding is introduced. Duplicate declarations in the
same scope and assignments to immutable bindings are still rejected.

With `--debug-info`, per-instruction source paths and lexical names map these
storage identities back to visible variables; scratch slots remain hidden from
source locals. Without this opt-in metadata, artifact-level inspection still
uses disambiguated `$ny.local.*` and `$ny.temp.*` names.

## Structured parallel execution

[Parallel map](structured-concurrency.md) runs isolated scalar workers on
bounded host threads, copies inputs, preserves output order and joins before
completion or failure. It has VM and LLVM implementations, not a sleep-based
simulation. Shared-memory tasks, captures, channels, asynchronous I/O and
nested parallelism remain outside this contract.

## Interoperability

The compiler and NIL runtime contain interop machinery, and
`nilstd/native` preserves C/C++ shims for selected modules. Interop is
currently component- and platform-specific: there is no frozen Ny ABI, complete
header-generation workflow, or guarantee that every `@interop`/native wrapper
works through every backend.

Native dependencies should be connected through explicit CMake targets and
tested with the backend that will ship them. `nillinker` currently accepts host
objects and the version-matched Ny runtime, but it does not yet implement
library search flags or a frozen general-purpose Ny ABI.

The hosted Linux runtime also implements the opt-in `display.v1.*` provider
contract. An application supplies the absolute path of a trusted native library
to `display.v1.open_session`. Loading a library executes native code with the
application's privileges. The ABI version and required symbols are checked
before opening a session. One execution selects one provider and may reopen
it after closing its session.

A display call returns `Result<i64,text>`. The integer carries a handle,
a requested field or zero for a successful action. Both the VM and LLVM
validate each declaration against the same list in
`nilcompiler/src/display_runtime.hpp`. Handles retain all 64 bits. Narrower
fields are checked before conversion. The external provider owns display
lists, submitted frames and input snapshots. Other hosts report an
unsupported provider through `Result.Error`.

Linux providers may export the following pair of optional ABI v1 functions.
All parameters and results marked as handles use signed 64-bit integers.

| Intrinsic | Provider function |
| --- | --- |
| `display.v1.save_layer(frame)` | `int nd_save_layer(nd_handle frame, nd_handle *out_layer)` |
| `display.v1.begin_layer(output, layer)` | `int nd_begin_layer(nd_handle output, nd_handle layer, nd_handle *out_frame)` |

Saving a layer snapshots the current drawing and leaves the frame open for
more drawing and submission. Beginning a frame from that layer returns a new
frame handle. Submit it through `display.v1.submit_frame` as usual. The provider
owns the saved drawing and validates its lifetime. If either symbol is absent,
both calls return `Result.Error("display: status -5: layer extension unsupported")`.
Ordinary frame drawing remains available, so a caller can redraw the scene.
The Linux test `nil.display-intrinsic-contract` checks base, partial, extended
and incompatible providers without a desktop.

## Debug and automation surfaces

- NIL includes source-line/debug metadata used by `nildebugger`.
- `--debug-info` adds source maps and lexical locals. `nildebugger --dap` and
  VS Code F5 provide source breakpoints, stepping, frames, streamed output and
  cooperative pause through the real interpreter. Native DWARF/attach is
  separate and unavailable.
- `nildebugger --json` exposes debugger operations as strict JSON Lines for tools
  and agents. Its stack, local, and global views come from the interpreter's
  actual runtime state, and program stdout is kept in framed output events.
- Function-level `@ai_context` annotations are retained by the parser; debug
  and test code generation contains metadata-registration hooks.
- [Executable context](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/advanced/executable-context.md) provides read-only JSON
  inspection and opt-in native context embedding in x86_64 ELF/PE and thin
  x86_64/arm64 Mach-O. Both native macOS architectures passed embedding,
  inspection and dead-strip retention checks at `7e53828`; see the
  [recorded platform coverage](../platform-support.md#native-code-and-tools).
- A richer context extractor exists in `nilcompiler/src`, but is not a
  command-line tool.
- `nilinterpreter --ai` provides opt-in local control over Windows named pipes
  and Unix sockets: pause/resume, instruction stepping and bounded inspection
  of the actual VM state. `--ai-wait` starts paused before `main`.
- Paused deterministic VM programs support reusable same-process execution
  snapshots/restores, including frames, values and heap identities. External
  effects, open resources, native/JIT rewind, persistent snapshots and code hot
  reload remain outside the admitted checkpoint profile.
- `nilaix` contains explicit `.nycrash` writers and application integration
  experiments.

See [NIL-0006](../design/NIL-0006-ai-module.md) for the exact implemented control
boundary.

## Experimental language areas

The repository contains parser, compiler, or library work for generics, traits,
structured types, pointers, concurrency, testing constructs, engine/UI code,
and other systems-language features. Support can be partial and backend
dependent. Validate each feature with a focused source fixture and current
compiler diagnostics before depending on it.

The [language reference](../language-reference/lexical-structure.md) records the
language direction; [tests/README.md](../../tests/README.md) explains which
checked-in files are automated tests versus development fixtures.

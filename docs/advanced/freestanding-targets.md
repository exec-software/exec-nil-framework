# Freestanding native targets

A **freestanding** Ny object is one emitted for a target with no C library,
no operating-system services and no host allocator: a kernel, a bootloader, or
a userspace process on a system that supplies its own entry and memory. This
page is the contract such a consumer links against. It exists so that
consuming a Ny object is a matter of reading a document rather than inspecting
the emitted code and implementing what it appears to need.

Freestanding targets are a **capability, not a qualified release target**. The
[v1 release profile](../release/v1-profile.md) excludes them deliberately, and
that exclusion is unchanged by this page. The hook names and signatures below
are version 1 of this boundary, reported by `nyrt_abi_version`; they may change
while the release candidate is open.

## Emitting

```sh
nilcompiler --no-stdlib --no-bundle --unmanaged -o program.nil program.ny
nilassembler --unmanaged --freestanding --no-red-zone -o program.o program.nil
```

| Option | Effect |
| --- | --- |
| `--freestanding` | By default, emits the program entry as `__ny_entry()` and defines no C `main`. |
| `--export <name>` | Emits [one callable function](#exporting-one-function) in place of the program entry. Requires `--unmanaged --freestanding --no-red-zone`. |
| `--target <triple>` | Selects the target. For an x86-64 Mach-O leaf, use [`x86_64-apple-macos11`](#darwin-x86-64). |
| `--no-red-zone` | Marks every generated definition `noredzone`. |
| `--code-model <small\|large>` | The code model generated code assumes. The default keeps the target's own, which on x86-64 is `small`. |
| `--emit-llvm <path>` | Writes the generated LLVM IR, so an attribute that does not survive into an object can still be inspected. |

**Linking x86-64 ELF objects.** The small model materializes every address
as a 32-bit absolute, so an object linked above 4 GiB fails with truncated
relocations rather than misbehaving at run time. A consumer whose kernel places
user code high — above the 512 GiB boundary, for instance, because its own
branch of the page tables occupies the first entry — passes
`--code-model large`. Code and read-only data then arrive in `.ltext` and
`.lrodata`, which a linker script must name, and the object links at any
address. The shipped runtime archive needs no such option: it reaches its own
statics relative to the instruction pointer and imports nothing.

For programs, `--no-red-zone` is separate from `--freestanding`
because they answer different questions: a target whose interrupt entry
switches stacks can keep the red zone in its userspace code, while a
kernel-reentrant one cannot, and that is the consumer's call rather than a
consequence of having no libc.

## Exporting one function

Use `--export` when the host already owns startup and needs to call a single
Ny or Matrix function. This mode supports x86-64 ELF and
[macOS Mach-O](#darwin-x86-64). It emits a relocatable
object with one global function and no undefined symbols. The host can
link it directly without a NIL runtime archive.

Save the following as `reply.ny`. The first example runs on x86-64 Linux.

```ny
module reply

pub fn result(value: i64, carry: i64, slot: ptr<i32>) -> i64
    if carry != 0 then
        slot[0] = value as i32
        return -1
    end if
    return value
end fn
```

Compile to unbundled textual NIL. Give the assembler the exact function
name from the NIL declaration, including the module prefix and both
underscores. The name must start with an ASCII letter and contain only
ASCII letters, digits and underscores.

```sh
nilcompiler --unmanaged --no-stdlib --no-bundle -o reply.nil reply.ny
nilassembler --unmanaged --freestanding --no-red-zone --code-model large \
    --export reply__result -o reply.o reply.nil
nm -g --defined-only reply.o
nm -u reply.o
```

The first `nm` command should list only `reply__result`. The second should
print nothing. To check the calling convention on x86-64 Linux, save this
host as `caller.c`.

```c
#include <stdint.h>

extern int64_t reply__result(int64_t value, int64_t carry, int32_t *slot);

int main(void) {
    int32_t slot = 99;
    if (reply__result(7, 0, &slot) != 7 || slot != 99) return 1;
    if (reply__result(5, 1, &slot) != -1 || slot != 5) return 2;
    return 0;
}
```

```sh
cc caller.c reply.o -o caller && ./caller
```

The caller owns the storage. A zero exit status means the function
preserved the slot on success and stored the error on failure.

Use an `i64` result and at most six parameters of type `i64` or `ptr<i32>`.
The selected function must be a leaf, meaning it makes no calls. It can
use locals, constants, casts, indexed loads and stores, comparisons,
branches, negation, addition, subtraction and multiplication. The
assembler also checks that lowering introduced no calls or imports.

Use a standalone textual executable module. It needs no `main`. Binary
NIL, `--emit-library` output, dependencies, globals and `--embed-context`
are unsupported. If you request `--emit-llvm`, give the IR, input and
object distinct paths.

### Darwin x86-64

Use the same `reply.nil` from the Linux example. Select a Darwin target
when assembling it. The command below can run on Linux with an
LLVM-enabled assembler and the LLVM command-line tools.

```sh
nilassembler --unmanaged --freestanding --no-red-zone --code-model large \
    --target x86_64-apple-macos11 --export reply__result -o reply.macho.o reply.nil
llvm-nm -g --defined-only reply.macho.o
llvm-nm -u reply.macho.o
llvm-readobj --file-header --relocations reply.macho.o
```

The object should be a relocatable x86-64 Mach-O with one global
definition, `_reply__result`, no undefined symbols and no relocations
for this example. Use `reply__result` in both the C declaration and
`--export`. LLVM adds the leading underscore for Mach-O. An assembly
caller references `_reply__result` directly.

`x86_64-apple-darwin` also selects this format. Link with a matching
Mach-O linker and a host that provides startup. The exported leaf has
no unwind metadata. See [NIL-0237](../design/NIL-0237-darwin-freestanding-export.md)
for the validation rules and limits.

## Entry

Without `--export`, a freestanding object exports `__ny_entry` and no `main`:

```c
long __ny_entry(void);   // returns what Ny's main returned
```

It takes no arguments. The host supplies the process or task entry — there is
no C runtime to call `__ny_entry` for it — and interprets the return value.
Argument-vector derivation is not emitted at all for this target, rather than
emitted and fed zeroes, so nothing in the object reaches for an environment
that does not exist.

`__ny_entry` performs, in order:

1. `nyrt_abi_version()`, and `nyrt_fail` if it is not the expected version.
   This happens before any user code runs.
2. `nyrt_context_begin(0, NULL)`.
3. Global initialisation.
4. The program's `main`.
5. `nyrt_context_end()`.
6. Return.

## The hooks a host must satisfy

The program entry requires five hooks. An exported leaf requires none.

```c
uint32_t nyrt_abi_version(void);
void     nyrt_context_begin(int argc, const char *const *argv);
void     nyrt_context_end(void);
void     nyrt_profile_site(const char *file, const char *function, uint64_t line);
void     nyrt_fail(const char *message);   // must not return
```

`nyrt_fail` receives a message describing what went wrong and must not return
into the program: its invariants are already broken. `nyrt_profile_site` is an
attribution point for a hosted capture facility; accepting and ignoring the
call is correct on a target that has none, and keeps generated code identical
across hosted and freestanding builds.

Three more, **only if the program allocates** — if it concatenates a string,
or calls `allocate<T>` for a buffer of its own:

```c
void     *nyrt_alloc(uint64_t size);                              // zeroed, NULL on failure
void     *nyrt_mem_copy(void *destination, const void *source, uint64_t size);
uint64_t  nyrt_str_length(const char *text);
```

These replace `calloc`, `memcpy` and `strlen`. Generated code imports the
allocation hooks on demand and needs no libc symbols for them.

`nyrt_alloc` returns zeroed memory and `NULL` when it cannot satisfy the
request. Generated code checks for `NULL` and reports it through `nyrt_fail`,
so an allocator with nothing to give fails the program rather than being
allowed to lie.

`allocate<T>` and `deallocate` reach the same region (NIL-0040). On a hosted
target they are `calloc` and `free`; under a freestanding entry `allocate<T>`
calls `nyrt_alloc`, which zeroes what it returns, so the contract is the same
one. A freestanding `deallocate` emits no code at all, because a bump region
is released as a whole by `nyrt_context_end` and importing `free` to release
one buffer would reintroduce the libc dependency this target exists without.
One source therefore compiles for both: a program still says `deallocate`,
and the region still returns to empty when the context ends.

The consequence worth knowing: on a freestanding target the unit of release is
the context, not the call. A program that allocates in a loop will exhaust its
region even though it releases each buffer.

One more, **only if the program compares text**:

```c
int32_t   nyrt_str_compare(const char *left, const char *right);
```

This replaces `strcmp`. Only the sign of the result is defined: generated code
compares it against zero and reads nothing else into it. The order is
unsigned-byte lexicographic, which is what a text comparison in Ny means by
it, and native text is NUL-free so the order matches the interpreter's.

A null is not a text value. Rather than read through one, the shipped runtime
orders a null before any non-null and calls two nulls equal, which keeps the
comparison total for inputs generated code should never produce.

Comparison and checked integer-to-Boolean conversion both work without an
allocation region. Generated code that checks an integer Boolean may import
one further hook.

```c
int64_t nyrt_bool_i64(int64_t value);
```

Ny logical expressions using `and` or `or` can reach this hook, as can an
explicit integer cast with `as bool`. The hook returns 0 or 1 unchanged.
Any other integer reaches `nyrt_fail` with the hosted runtime’s diagnostic.
The host's failure reporter may stop execution itself. If it returns, the
runtime stops in place.

## Reaching a symbol the host supplies

A freestanding consumer's own call boundary — its system calls, its trap or
interrupt gate, its rights model — belongs to that consumer, and is usually
unstable while it is being designed. It must not enter the standard library.
What NIL supplies is the ability to reach it:

```ny
@interop("host")
fn anomalous_rite_console_write(message: text) -> i64
end fn
```

`host` is the one library name that names no library. It means the declared Ny
function **is** an external symbol of exactly that name, called with the
platform's ordinary C convention, and whoever links the object defines it. The
object imports that name and nothing else; a declaration nobody calls imports
nothing at all.

The symbol name is the declared name, so it is visible in the source and in
the object's import surface, where a reader and the symbol-surface test can
both see it. Names beginning `nyrt_` or `__ny_` are refused, because the
native runtime ABI is NIL's.

**Nothing checks the host's signature.** No part of the toolchain can see the
definition, so the type profile is deliberately narrow and anything outside it
is refused rather than guessed:

| Ny type | Passed as |
| --- | --- |
| `i64` | a 64-bit integer |
| `f64` | a double |
| `text` | a pointer to NUL-terminated bytes |
| `ptr<T>` | a plain address, argument position only |

A function may return an `i64`, an `f64`, a `text` or no value. **A pointer
may be passed but not returned** (NIL-0040): who owns returned storage, and
for how long, is a decision this profile does not make. A host that must hand
back bytes writes into a buffer the caller passed and returns a length.

Aggregates, structs by value, varargs and anything else are rejected with a
diagnostic naming the profile. Note that `array<T>` is **not** in it, and this
is deliberate rather than pending: a native array is a runtime descriptor
carrying its element kind and stride, so passing one would hand the host an
opaque runtime object rather than bytes and bind it to the runtime ABI. A
program that wants a host to read array contents copies them into a buffer of
its own, which is what `ptr<T>` is for:

```ny
@interop("host")
fn anomalous_probe_take_bytes(data: ptr<u8>, length: i64) -> i64
end fn

fn main() -> i64
    let buffer = allocate<u8>(4)
    buffer[0] = 254
    let answer: i64 = anomalous_probe_take_bytes(buffer, 4)
    deallocate(buffer)
    return answer
end fn
```

The `text` representation is the one a Ny string already has natively; a host
receives the bytes in place and must not assume it may write to them or that
they outlive the call. A `text` is NUL-terminated and so cannot carry a zero
byte — a host routine that must receive arbitrary bytes takes a `ptr<u8>` and
a length.

The caller owns a passed buffer and decides its lifetime. A host must not
retain the address past the call unless the program's own contract says so,
and on a freestanding target the storage lives only as long as the context.

This is native-only. The interpreter refuses a `host` call by name rather than
searching for a library, because a machine that happened to have one would bind
an unrelated symbol.

## The runtime NIL ships

`nilruntime_freestanding` (`libnilruntime_freestanding.a`) implements all
ten hooks with no libc, no kernel and no heap of its own. A consumer may
link it instead of writing the boundary. It does not allocate on its own
behalf, format, read a clock or touch a device.

Memory is the one place where generated code needs something the runtime
cannot invent, and the division is **the host owns the memory, the runtime
owns the mechanism**:

```c
void     nyrt_heap_init(void *base, uint64_t size);  // install a region
uint64_t nyrt_heap_used(void);                       // how much is handed out
uint64_t nyrt_heap_size(void);                       // the installed size
```

The host calls `nyrt_heap_init` with storage it owns; `nyrt_alloc` bumps a
16-byte-aligned pointer through that region and zeroes what it hands out.
There is deliberately no static heap in the runtime, because the size of a
vessel's memory is the vessel's decision and a fixed array would charge every
consumer for it.

Consequences worth knowing before depending on it:

- **There is no free.** A bump region is released as a whole. `nyrt_context_end`
  returns it to empty, which is sound because everything allocated inside it
  came from generated code whose lifetime ended with the context.
- **Ending the context resets the pointer; it does not scrub the bytes.** The
  region belongs to the host, so what is written in it stays the host's to
  read after `__ny_entry` returns. A host that wants the bytes a program
  produced reads them then; a host that wants them gone clears the region
  itself, because only the host knows whether they were sensitive.
- **With no region installed, allocation fails.** `nyrt_alloc` returns `NULL`
  and the program stops through `nyrt_fail`. A program that never allocates
  never needs a region; one that does cannot silently proceed without it.
- **Exhaustion is a failure, not a wait.** A request that does not fit returns
  `NULL`, with the same consequence.
- Calling `nyrt_heap_init` again replaces the region and discards what was
  handed out of the old one.
- **There is no locking.** A region is a single bump pointer, so two
  concurrent allocations race. Nothing freestanding is emitted with threads,
  so this is a limit of the shipped runtime rather than of the contract: a
  host that needs concurrent allocation implements `nyrt_alloc` itself.

Failures are reported through a hook the host may replace:

```c
void __ny_host_fail(const char *message);
```

The archive carries a weak definition that does nothing, so linking it alone
produces a complete program, and a host's own strong definition replaces it. A
host that wants to print, log or panic defines this symbol. Either way
`nyrt_fail` stops the caller afterwards, because the default does nothing and a
host's reporter may return anyway.

It is a weak definition rather than a weak declaration on purpose. A weak
declaration leaves an undefined symbol that generated code calls through a
32-bit PC-relative relocation to an address the linker resolves to zero, which
cannot be represented once the consumer links above 4 GiB — so the link fails
over a symbol nobody intended to use. With a definition the archive imports
nothing at all.

## A minimal host

```c
#include <stdint.h>

extern long __ny_entry(void);
extern void nyrt_heap_init(void *base, uint64_t size);

static unsigned char arena[64 * 1024];   // the vessel's memory, the host's choice

__attribute__((noreturn)) void _start(void) {
  nyrt_heap_init(arena, sizeof arena);
  const long code = __ny_entry();
  my_exit(code);
}
```

Link with no C library at all:

```sh
cc -nostdlib -static -o vessel host.c program.o libnilruntime_freestanding.a
```

If either side still needed libc, this link fails rather than quietly
succeeding against the build host's C library.

## What is checked, and where

The framework checks these parts of the freestanding contract.

- [`nil.freestanding-export`](../../tests/tools/freestanding_export_contract.py)
  inspects each object's symbols and calls two Ny functions and a Matrix
  function from one executable linked above 4 GiB. It also checks that
  rejected exports preserve an existing output.
- `nil.native-symbol-surface` (`tests/tools/native_symbol_surface.py`) reads
  the ELF symbol table directly and pins the import surface: that the
  simple scalar fixture imports only the five core hooks, that an allocating
  freestanding one adds exactly the three allocation hooks and no libc name,
  that a comparing one adds exactly `nyrt_str_compare` where a hosted object
  reaches `strcmp`, that a hosted object is entered through `main` and a
  freestanding one through `__ny_entry` with no `main`, and that `noredzone`
  reaches every generated definition when it is requested.
- `nil.freestanding-runtime`
  (`tests/tools/freestanding_runtime_contract.py`) links object and archive
  with `-nostdlib` and its own `_start` and runs the result, requiring the
  exit status to be what Ny returned. For allocation it installs a region,
  then reads the concatenated bytes back out of that region afterwards, and
  separately requires that the same program with no region installed stops
  through `nyrt_fail` with a message instead of continuing. For comparison it
  checks the answers rather than the link: a comparison that collapsed
  everything to equal would link and satisfy any symbol check, so the program
  distinguishes unequal from equal and requires `"beta"` to order after
  `"alpha"`.
- `nil.freestanding-boolean` runs the [runtime component’s Ny fixture](https://github.com/exec-software/exec-nilf-runtime-freestanding/blob/de33c5e198693c82d6b684343426cbbe8dd77529/tests/boolean.ny)
  on native Linux x86-64 with GCC or an optimized build. It checks
  short-circuit evaluation, integer casts, failure reporting and a high
  fixed link address. See [NIL-0241](../design/NIL-0241-freestanding-boolean-integration.md).

## What this does not provide

- **No qualification.** See the [v1 release profile](../release/v1-profile.md).
  Capability and release qualification are separate decisions.
- **No evidence that any particular kernel boots a Ny vessel.** Everything
  above is checked on a hosted Linux build host by inspecting and running what
  the toolchain produces. Whether a vessel runs under a given operating system
  is testable only in that system's own repository.
- **No system-call bindings.** A consuming operating system's own ABI —
  its call structures, its trap or interrupt gate, its rights model — belongs
  to that system and stays in its repository, particularly while it is
  unstable. What NIL supplies is the capability to express it: freestanding
  objects, exact record layout through
  [owned scalar buffers](owned-buffers.md), the
  [native register assembly](inline-assembly.md) profile, `@interop("host")`
  for reaching a symbol the consumer defines, and no imports a consumer did not
  ask for.
- **No threads, TLS, unwinding or hosted I/O.** None of these are emitted for
  a freestanding target, and none are supplied by the shipped runtime.

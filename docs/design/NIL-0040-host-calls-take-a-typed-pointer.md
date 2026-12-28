# NIL-0040: A host call takes a typed pointer, and freestanding allocation uses the host's region

**Status:** Implemented in the LLVM backend for `ptr<T>` arguments to
`@interop` host symbols, and for `allocate`/`deallocate` under a freestanding
entry. A pointer **result** remains refused; see the limits below.

**Scope:** Shared native lowering of host calls and typed allocation. No change
to the type checker, which already admitted these declarations, to the
interpreter, or to the hosted allocation path.

## Problem

A Ny program could not give a host routine bytes.

The native host-call profile admitted `i64`, `f64` and `text`. A declaration
like `fn take(data: ptr<u8>, length: i64) -> i64` type-checked, appeared in
reflection with its parameter typed `ptr<u8>`, and lowered to NIL as
`INTEROP_CALL host take 2 i64 ptr<u8>,i64`. Only native codegen refused it:

```
[NativeCodegen] host symbol 'take' received an operand of type 'ptr<u8>'
                where 'i64, f64 or text' was required in function 'main'
```

So the capability was reachable in source and in NIL and stopped at the last
step, which is the failure mode this framework keeps finding: a declaration
that looks supported because it compiles.

`text` was not a substitute. It is NUL-terminated, so it cannot carry a zero
byte, and there is no idiomatic way to build arbitrary bytes as one. A program
reading a foreign binary format — the case that raised this — needs to hand a
host routine a buffer with any byte in it.

A second limit sat behind the first and only appears when the object is linked.
`allocate<T>` lowered to `calloc` and `deallocate` to `free` outside the
collected mode, including under `--freestanding`. A freestanding object has no
libc, so a program that allocated at all left `calloc` and `free` undefined.
A host would have to satisfy them with stubs — exactly what a vessel's import
surface is checked to prevent. The capability was therefore unreachable twice:
the buffer could not be passed, and it could not be obtained.

## Decision

**A typed pointer may cross as an argument.** `ptr<T>` is admitted in the
parameter position and lowers to a plain address. With opaque pointers a
`text` and a `ptr<T>` are the same machine type, so no new lowering was needed;
the admission check was the whole restriction.

**Deliberately `ptr<T>` and not `array<T>`.** A native array is a runtime
descriptor that carries its element kind and stride and is traced by the
collector. Passing one would hand the host an opaque runtime object rather
than bytes, and would bind every host routine to the runtime ABI. A pointer is
an address, which is what a host routine can read. A program that wants to
expose array contents copies them into a buffer it owns.

**A freestanding entry allocates from the host's region.** Under
`freestanding_entry`, `allocate<T>` calls `nyrt_alloc` rather than `calloc`,
matching what string concatenation has always done on that target.
`nyrt_alloc` zeroes the block it returns, so the `calloc` contract is
preserved rather than quietly relaxed, and the existing null check reports an
exhausted or absent region through `nyrt_fail` unchanged.

**A freestanding `deallocate` emits nothing.** The region is a bump pointer
released as a whole by `nyrt_context_end`. There is nothing to call, and
importing `free` to call it would defeat the purpose. The instruction is
accepted and lowers to no code, so one source compiles for both targets: a
program still says `deallocate`, and the region still returns to empty when
the context ends.

## Compatibility and limits

**A pointer result is still refused.** Who owns returned storage, and for how
long, is a separate decision this record does not make. A host that must
return bytes writes into a buffer the caller passed and returns a length,
which is the shape the argument widening already supports.

**Nothing changes on a hosted target.** Only the freestanding branch moved;
a hosted object still calls `calloc` and `free`.

**A freestanding `deallocate` does not reuse memory.** A long-running
freestanding program that allocates in a loop will exhaust its region even
though it releases each buffer. That is a property of a bump region and not
new here, but it is now reachable from `allocate` and so worth stating: the
unit of release is the context, not the call.

**This is not a general FFI contract.** The profile is `i64`, `f64`, `text`
and `ptr<T>` in, and `i64`, `f64`, `text` or nothing out. Aggregates, structs
by value and varargs remain outside it.

## Verification

`tests/tools/freestanding_runtime_contract.py` gained a round trip rather than
a compile check: a program allocates a four-byte buffer from the host's region,
writes known bytes into it, hands the host the address and the length, and the
host reads every byte back and returns the count, which the program returns in
turn. Distinct exit codes separate a null pointer, a wrong length and wrong
bytes, so a failure names itself. The suite reports **16 checks passed**.

The linked object's import surface is the other half of the evidence. Before
this change the object of that program needed `calloc` and `free`; it now
needs `nyrt_abi_version`, `nyrt_alloc`, `nyrt_context_begin`,
`nyrt_context_end`, `nyrt_fail`, `nyrt_profile_site` and the host symbol, and
no libc name at all.

# NIL-0048: Growing compact byte arrays

- **Status:** Implemented in the interpreter. Installed SDK qualification is separate.
- **Scope:** Arrays returned by text conversion and file reads in Ny and Matrix.

## Context

A program seeded a binary record with `to_bytes("ACL1")` and appended a
zero to pad it. The interpreter left the array at four bytes. A loop that
stopped when the length reached a target could therefore run forever.
An array literal with the same four bytes grew correctly. The interpreter
stored converted text and file contents as packed bytes, while append
only recognized arrays backed by generic value slots.

## Decision

Identify managed compact arrays by their byte storage and explicit `u8`
element metadata. Keep the existing array handle stable through growth.
Use the appropriate backing vector for append, capacity, indexed operations
and iteration. Canonicalize writes to one byte and read bytes as unsigned.
Charge successful appends to heap accounting and preserve reserved capacity
when copying VM state.

A compact array can grow beyond its original extent. Exclude it from raw
pointer range lookup, just as for an array literal. Raw buffers have no
array element metadata and keep their existing pointer behavior.

## Tradeoffs

Sharing array operations across two representations adds a storage check.
Expanding each file byte into a full VM value would multiply memory use
for large inputs. The packed representation keeps bulk text and file copies
contiguous and preserves their existing size limits. This change requires
no new source syntax, NIL encoding or native runtime entry point.

## Verification

Build `nilcompiler`, `nilinterpreter`, `ny_array_identity_vm_tests` and
`nil_vm_control_checkpoint_tests`, then run the following from the source
root. Enable LLVM to compare the Ny cases with JIT and native execution.

```sh
ctest --test-dir build --output-on-failure -R '^(nil\.(array-identity|vm-control-checkpoints|rooted-file-snapshot-contract)|matrix\.execution)$'
```

[Ny](../../tests/language/text-from-bytes.ny) checks growth from empty
and nonempty text, high bytes, padding, aliases and an adjacent allocation.
[Matrix](../../tests/matrix/execution/byte-access.matrix) checks append and
reserve through aliases. The [snapshot test](../../tests/language/rooted-file-snapshot.ny)
grows an in-memory copy and the host checks the file remains unchanged.

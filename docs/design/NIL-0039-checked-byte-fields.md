# NIL-0039 · Checked text fields in binary records

**Status** Implemented in the source library for Ny and Matrix.

## Context

Length-prefixed records can have zero bytes in the framing and in individual
fields. Interpreter text can represent every byte. Native text uses a zero
terminator. The existing native conversion stops execution when it detects
a zero, so a reader cannot recover by matching on the returned text.

## Decision

Expose `nil.std.text.try_from_bytes` as a shared Ny function returning
`Result<text, text>`. Check the 512 MiB limit and reject zeros before
calling the existing conversion on either runtime. Copy all nonzero bytes
exactly, including partial UTF-8 sequences. Keep `from_bytes` unchanged for
existing callers, including interpreter-only formats.

## Tradeoffs

A successful call scans its input in the library before the bulk copy.
That costs an extra pass, particularly in the interpreter. It permits the
same source implementation to work with older SDKs and keeps checked
results consistent across targets. Callers still own record bounds and
encoding checks.

## Verification

Run the two checked-span route tests and their assembler/linker counterparts,
then the original snapshot contract.

```sh
ctest --test-dir build/cmake --output-on-failure -R 'checked-text-spans|rooted-file-snapshot-contract'
```

The fixtures cover zero at the start, middle and end, empty input, a byte
outside UTF-8, independent storage and successful execution after rejection.
The snapshot contract also checks the original native failure and VM round trip.

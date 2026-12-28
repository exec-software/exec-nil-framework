# Byte conversions after restoring class payloads

An existing application wrapped a receipt containing a class in
`Option.Some`. Its saved NIL started passing verification once the loader
tracked the concrete enum through its record payload. The application then
reached a separate gap in native lowering for `text.from_bytes`. Keep both
the [optional record test](../tests/tools/class_result.py) and the
[conversion routes](../tests/tools/rooted_file_snapshot_contract.py).
Rebuilding only the source would miss compatibility with earlier emitters.

## Copy and representation rules

Use the existing ordinary I/O contract for both conversions. The compiler
checks the exact element type even when LLVM represents two types with the
same pointer. The runtime checks that a byte array belongs to the current
context and limits each copy to 512 MiB. Empty arrays may have no storage.
Always return a fresh array or owned text and preserve non-UTF-8 bytes.

The interpreter can carry all 256 byte values in text. Native text has a
terminator. Scan the complete input before copying so a zero byte causes a
runtime diagnostic without producing a prefix. The reverse conversion must
exclude the terminator. Keep binary data in arrays across native boundaries.

## Evidence to retain

Exercise both native runtime libraries, AOT and JIT, and both NIL encodings.
Test empty input, large arrays, every byte in each supported domain, copies
after mutation, wrong element types and a zero between two nonzero bytes.
Compare output on previously emitted NIL as well as fresh builds.

## Portable fields in binary records · December 27

A length-prefixed settings record can contain zero bytes in its framing
even if all text fields are portable. Decode lengths as bytes and enforce
the format's own limits before converting individual fields. The new
`nil.std.text.try_from_bytes` checks the bulk limit and scans for a zero in
Ny, returning a normal error before the runtime conversion. This works with
the existing VM and native ABI. Keep the unguarded operation for callers
that deliberately store VM-only text containing NUL.

The paired checked-span fixtures exercise empty input, non-UTF-8 bytes,
source mutation, a zero at each position and a successful call after
rejection. The snapshot contract continues to exercise the original
interpreter round trip and the native diagnostic.

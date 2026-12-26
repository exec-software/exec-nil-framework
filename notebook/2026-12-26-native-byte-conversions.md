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

# NIL-0052: Retain the remainder when splitting text by byte

**Status** Implemented in `nil.std.text` for Ny and Matrix.

## Problem

`split_n("abc", "", 2)` returned three fields. The empty-delimiter path
delegated to unlimited `split`, so a caller could receive an entire vector of
single bytes even after requesting just a prefix and a remainder.

## Decision

Use one implementation for both functions. A positive limit permits at most
`max_parts - 1` splits. Append the unconsumed tail as the final field.
For a nonpositive limit, use the byte length as the split budget. Every
split consumes at least one byte, and this avoids subtracting one from the
minimum signed integer.

An empty delimiter separates bytes. Empty input then has zero fields and
consuming the last byte adds no trailing empty field. Nonempty delimiters
retain empty fields, including the field after a trailing delimiter.
[Examples in the text guide](../standard-library/text-spans.md#bounded-splitting)
show both conventions.

## Tradeoffs

The last field may contain more than one byte. Existing code that used a
positive limit but expected every byte separately should call `split`.
A split can fall inside a UTF-8 scalar. This is consistent with the library's
byte offsets and lets callers reconstruct the original bytes exactly.
No runtime call or new text representation is needed.

## Verification

Build the tools with LLVM enabled and run the following from the build directory.

```sh
ctest --output-on-failure -R '^ny[.](routes|tools)[.]split-limits(-matrix)?$|^ny[.]routes[.]text-runtime$'
```

The Ny and Matrix fixtures check one field, a bounded tail, exact and
oversized limits, both signed extremes, empty inputs, repeated and
multibyte delimiters, and a split through a UTF-8 scalar. They check field
counts and reconstruct the original input across interpreter, bundled,
JIT, native and standalone assembler/linker routes.

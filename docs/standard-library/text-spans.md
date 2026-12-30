# Checked text spans

`nil.std.text` provides checked access to text bytes. Both Ny and Matrix use
the same Matrix-authored implementation in `string_checked.matrix`.

| Function | Result |
| --- | --- |
| `try_substring(s: text, start: i64, length: i64) -> Option<text>` | `Some` containing the entire requested byte span, or `None` if any part is outside the text. |
| `try_char_at(s: text, index: i64) -> Option<text>` | `Some` containing one byte at an existing index, or `None`. |

A valid span requires `0 <= start <= s.len()` and
`0 <= length <= s.len() - start`. Bounds are checked at their original `i64`
width before conversion to the text runtime's index type. Validation uses
subtraction after checking the start, so extreme inputs cannot overflow an
addition and appear valid.

Empty spans are valid: `try_substring("", 0, 0)` and
`try_substring("abc", 3, 0)` both return `Some("")`. A negative length, a
start beyond the end even with zero length, or a span extending past the end
returns `None`. `try_char_at("abc", 3)` returns `None` because there is no
byte at the end position. Neither operation changes the source text.

```ny
import nil.std.text

fn main() -> i32
    match try_substring("frame:42", 6, 2)
        Option.Some(value) -> println(value)
        Option.None -> println("missing field")
    end match
    return 0
end fn
```

```matrix
book text-span-example
read everything from nil.std.text

main returns number begin paragraph
    consider try-substring with s being "frame:42", start being 6, length being 2
        when Option.Some holding span then say span
        when Option.None then say "missing field"
    end consider
    give 0
end paragraph
```

Both examples print `42`. Legacy `ny.lang.text` imports remain aliases of the
same module.

These APIs use byte positions, as do the existing text runtime primitives.
They do not validate UTF-8 boundaries or count Unicode scalars or grapheme
clusters. A one-byte result can be part of a multibyte sequence. A zero byte
counts as one byte and can occur anywhere in the span.

The compatibility helpers keep their existing policy: `substring` returns
empty text for an invalid start or nonpositive count and clips an oversized
positive count to the remaining bytes. Its clamp now handles even the maximum
`i64` count without overflow. `char_at` returns empty text for an invalid
index. Use the checked forms when an invalid request must be distinguishable
from an empty result.

Paired Ny/Matrix fixtures cover exact spans, empty results, invalid bounds,
signed extrema, UTF-8 byte positions, aliases, and the compatibility clamp.
They are registered for text/binary NIL, bundles, LLVM JIT/AOT, standalone
assembler/linker execution, and installed source/binary libraries.

## Bounded splitting

Use `split_n(s, delimiter, max_parts)` in Ny or `split-n` in Matrix to
obtain up to a positive number of fields. Any unconsumed bytes belong to
the final field. Zero or a negative limit gives the same result as `split`.

| Call | Fields |
| --- | --- |
| `split_n("a,b,c", ",", 2)` | `["a", "b,c"]` |
| `split_n("abc", "", 1)` | `["abc"]` |
| `split_n("abc", "", 2)` | `["a", "bc"]` |
| `split_n("abc", "", 0)` | `["a", "b", "c"]` |
| `split_n("", "", 2)` | `[]` |
| `split_n("", ",", 2)` | `[""]` |

An empty delimiter separates bytes, so a field can contain only part of
a UTF-8 scalar. Rejoining with the original delimiter reproduces the
input byte for byte. A nonempty delimiter preserves empty fields before,
between and after occurrences.

## Unicode scalars

Import `nil.std.core` in Ny or read it in Matrix. Use `Convert.i32_to_char`
to encode one Unicode scalar as UTF-8 and `Convert.char_to_i32` to decode
exactly one scalar. They work in the interpreter, LLVM JIT and linked programs.

```ny
let symbol = Convert.i32_to_char(128640)
println(symbol)                       # 🚀
println(Convert.char_to_i32(symbol))   # 128640
```

A scalar lies between U+0000 and U+10FFFF, excluding U+D800 through U+DFFF.
On every hosted route, `Convert.i32_to_char(0)` produces one zero byte.
`Convert.char_to_i32` decodes that byte as 0. Empty text has no scalar.

Invalid integers, empty text, malformed UTF-8 and multiple scalars cause a
fatal runtime error. An `attempt` cannot recover from it. A letter followed
by a combining accent counts as two scalars. Check external input before
converting it. For individual bytes use the operations below.

## Byte values

`nil.std.text` measures and slices by byte — `length` of `"café"` is 5.
Use explicit byte operations to inspect or construct raw content.

| Function | Result |
| --- | --- |
| `byte_at(s: text, index: i64) -> i64` | The byte at an index, `0..255`, or minus one when the index is outside the text. |
| `from_byte(code: i64) -> text` | One byte as text; empty text for a code outside `0..255`. |
| `from_bytes(data: array<u8>) -> text` | An independent text copy of every byte, including zero. |
| `try_from_bytes(data: array<u8>) -> Result<text, text>` | Copy NUL-free bytes or return an error for a zero byte or input over 512 MiB. |
| `to_bytes(s: text) -> array<u8>` | A fresh array of exactly `length(s)` bytes, including any trailing zero bytes. |

These operations run in the interpreter, LLVM JIT and native executables.
The bulk conversions accept up to 512 MiB and preserve the original byte
order, even for invalid UTF-8. Empty input gives empty output. Mutating an
array after either conversion leaves the text unchanged. The result of
`to_bytes` supports `push`, `reserve` and `capacity` like a byte array literal.
Aliases see the same length and contents after growth.

`from_byte(0)` in Ny and `from-byte with 0` in Matrix produce a one-byte
text value. In Ny, `length("A\0B")` is 3, `byte_at("A\0B", 2)` is 66 and
`"A\0B" < "A\0C"`. Slicing, concatenation, array and record storage, and
formatted output preserve the zero byte and the bytes that follow it.
Some APIs require NUL-free inputs, including filenames and process arguments.

Use `try_from_bytes` when a record requires a NUL-free text field. Check the
record's declared length first, then pass only the field bytes. A zero in
a length prefix or another field has no bearing on the conversion. Empty
input succeeds. Both the interpreter and native execution return
`Result.Error` for a zero anywhere in the field, without a partial value.
The checked conversion preserves nonzero bytes, including invalid UTF-8.
Validate the encoding separately when the file format requires it.

```ny
match nil::std::text::try_from_bytes(field_bytes)
    Result.Ok(value) -> println(value)
    Result.Error(reason) -> println(reason)
end match
```

```matrix
consider nil.std.text::try-from-bytes with data being field-bytes
    when Result.Ok holding content then say content
    when Result.Error holding reason then say reason
end consider
```

`from_byte(195)` is the single byte `0xC3`, where `convert.i32_to_char(195)` is
the *two* bytes that encode U+00C3. Joining text joins bytes, so a multi-byte
character can be built one byte at a time:

```matrix
read nil.std.text.string_utils

!!! The two bytes that spell "é", built from their values.
value accented is (nil.std.text::from_byte with code being 195)
    plus (nil.std.text::from_byte with code being 169)
```

`byte_at` answers rather than raising when the index is out of range, because
reading past the end is how a scan over bytes discovers it has finished, and a
loop that must check the length separately is a loop that will sometimes
forget to.

`try_char_at` above gives the same byte as a one-byte text wrapped in an
`Option`. Use it when the byte is wanted as text and `byte_at` when it is
wanted as a number.

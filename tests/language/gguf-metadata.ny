import nil.std.core
import nil.std.model.gguf
import nil.std.text

fn require(ok: bool, label: text)
    if not ok then panic(label) end if
end fn

# Emit wire values directly so the fixture does not share the parser's
# fixed-width reads or its byte-order detection.
fn append_word(bytes: array<u8>, bits: i64, width: i32, big: bool)
    let mut index = 0
    while index < width do
        let mut shift = index * 8
        if big then shift = (width - index - 1) * 8 end if
        bytes.push(((bits >> shift) & (255 as i64)) as u8)
        index = index + 1
    end while
end fn

fn append_text(bytes: array<u8>, content: text, big: bool)
    let source = to_bytes(content)
    append_word(bytes, source.len() as i64, 8, big)
    let mut index = 0
    while index < source.len() do
        bytes.push(source[index])
        index = index + 1
    end while
end fn

fn header(version: i64, pairs: i64, big: bool) -> array<u8>
    let bytes: array<u8> = []
    bytes.push(71 as u8)
    bytes.push(71 as u8)
    bytes.push(85 as u8)
    bytes.push(70 as u8)
    append_word(bytes, version, 4, big)
    append_word(bytes, 4294967299 as i64, 8, big)
    append_word(bytes, pairs, 8, big)
    return bytes
end fn

fn key(bytes: array<u8>, name: text, kind: i64, big: bool)
    append_text(bytes, name, big)
    append_word(bytes, kind, 4, big)
end fn

fn take(bytes: array<u8>, count: i32) -> array<u8>
    let output: array<u8> = []
    let mut index = 0
    while index < count do
        output.push(bytes[index])
        index = index + 1
    end while
    return output
end fn

fn expected_report(bytes: array<u8>) -> GgufMetadata
    let output = inspect_metadata(bytes)
    if output.is_error() then panic(output.unwrap_error()) end if
    return output.unwrap()
end fn

fn inspect_model(version: i64, big: bool)
    let bytes = header(version, 7, big)
    key(bytes, "other.context_length", 4, big)
    append_word(bytes, 19, 4, big)
    key(bytes, "gpt-oss.context_length", 10, big)
    append_word(bytes, 4295098368 as i64, 8, big)
    key(bytes, "tokenizer.data", 9, big)
    # Two nested arrays, the first a string vector and the second fixed-width.
    append_word(bytes, 9, 4, big)
    append_word(bytes, 2, 8, big)
    append_word(bytes, 8, 4, big)
    append_word(bytes, 2, 8, big)
    append_text(bytes, "", big)
    append_text(bytes, "α", big)
    append_word(bytes, 6, 4, big)
    append_word(bytes, 2, 8, big)
    append_word(bytes, 0x3f800000, 4, big)
    append_word(bytes, 0x40000000, 4, big)
    key(bytes, "general.architecture", 8, big)
    append_text(bytes, "gpt-oss", big)
    let architecture_end = bytes.len()
    key(bytes, "general.name", 8, big)
    append_text(bytes, "Modèle 🧪", big)
    key(bytes, "general.file_type", 4, big)
    append_word(bytes, 0, 4, big)
    # The last entry and all tensor descriptors may be absent after the
    # selected fields were found.
    let report = expected_report(bytes)
    require(report.required_bytes == 0, "projection finishes before trailing entries")
    require(report.version == (version as i32) and report.big_endian == big, "version and endian")
    require(report.tensor_count == (4294967299 as i64), "wide tensor count")
    require(report.architecture.unwrap() == "gpt-oss", "architecture")
    require(report.name.unwrap() == "Modèle 🧪", "UTF-8 name")
    require(report.context_length.unwrap() == (4295098368 as i64), "early context matches architecture")
    require(report.file_type.unwrap() == 0, "file type zero remains present")
    let partial = expected_report(take(bytes, architecture_end))
    require(partial.architecture.unwrap() == "gpt-oss" and partial.context_length.is_some(), "partial keeps discovered fields")
    require(partial.required_bytes == (architecture_end as i64) + 8 and partial.name.is_none(), "next exact byte")
    let mut count = 0
    while count < bytes.len() do
        let pending = expected_report(take(bytes, count))
        require(pending.required_bytes > (count as i64) and
                pending.required_bytes <= (bytes.len() as i64), "every truncated position needs available metadata")
        count = count + 1
    end while
end fn

fn malformed(bytes: array<u8>, message: text)
    let output = inspect_metadata(bytes)
    require(output.is_error(), "expected an error")
    require(output.unwrap_error() == message, output.unwrap_error())
end fn

fn main() -> i32
    inspect_model(2, false)
    inspect_model(3, false)
    inspect_model(3, true)

    let empty = expected_report(header(2, 0, false))
    require(empty.required_bytes == 0 and empty.name.is_none() and empty.architecture.is_none() and
            empty.file_type.is_none() and empty.context_length.is_none(), "missing metadata is unknown")
    malformed(to_bytes("FU G"), "Expected GGUF magic bytes")
    malformed(header(2, 0, true), "Unsupported GGUF version or byte order")
    malformed(header(1, 0, false), "Unsupported GGUF version or byte order")
    malformed(header(4, 0, false), "Unsupported GGUF version or byte order")
    malformed(header(2, 65537, false), "GGUF metadata has too many entries")
    malformed(header(3, -1, true), "GGUF metadata count or length is outside the supported integer range")

    let oversized = header(3, 1, true)
    key(oversized, "tokenizer.data", 9, true)
    append_word(oversized, 12, 4, true)
    append_word(oversized, 9223372036854775807, 8, true)
    malformed(oversized, "GGUF metadata array exceeds the 32 MiB prefix limit")

    let wide_text = header(3, 1, false)
    key(wide_text, "general.name", 8, false)
    append_word(wide_text, -1, 8, false)
    malformed(wide_text, "GGUF metadata count or length is outside the supported integer range")

    let wide_token = header(3, 1, true)
    key(wide_token, "tokenizer.tokens", 9, true)
    append_word(wide_token, 8, 4, true)
    append_word(wide_token, 1, 8, true)
    append_word(wide_token, 4294967296 as i64, 8, true)
    malformed(wide_token, "GGUF metadata string exceeds the 32 MiB prefix limit")

    let invalid_text = header(3, 1, false)
    key(invalid_text, "general.name", 8, false)
    append_word(invalid_text, 2, 8, false)
    invalid_text.push(192 as u8)
    invalid_text.push(128 as u8)
    malformed(invalid_text, "GGUF projected metadata text contains invalid UTF-8 or NUL")

    let invalid_type = header(3, 1, false)
    key(invalid_type, "extra.item", 9, false)
    append_word(invalid_type, 13, 4, false)
    append_word(invalid_type, 0, 8, false)
    malformed(invalid_type, "GGUF metadata array has an unknown element type")

    let nested = header(3, 1, false)
    key(nested, "extra.item", 9, false)
    let mut depth = 0
    while depth < 16 do
        append_word(nested, 9, 4, false)
        append_word(nested, 1, 8, false)
        depth = depth + 1
    end while
    malformed(nested, "GGUF metadata arrays exceed the nesting limit")

    let excessive = header(3, 1, false)
    key(excessive, "tokenizer.large", 9, false)
    append_word(excessive, 8, 4, false)
    append_word(excessive, 524289, 8, false)
    malformed(excessive, "GGUF metadata exceeds the variable-length item limit")

    let file_type = header(3, 1, true)
    key(file_type, "general.file_type", 5, true)
    append_word(file_type, -1, 4, true)
    malformed(file_type, "GGUF projected metadata integer is negative")

    println("bounded GGUF metadata passed")
    return 0
end fn

module validation.counted_native_text

import nil.std.core
import nil.std.text

let expected: text = "A\0B"

struct Packet
    payload: text
end struct

fn main() -> i32
    let zero = Convert.i32_to_char(0)
    assert_true(zero == from_byte(0) and zero != "", "scalar zero is one byte")
    assert_true(Convert.char_to_i32(zero) == 0, "decode scalar zero")

    let mut bytes: array<u8> = [0 as u8, 65 as u8, 0 as u8, 255 as u8, 0 as u8]
    let copied = from_bytes(bytes)
    bytes[1] = 90 as u8
    assert_true(length(copied) == 5 and byte_at(copied, 1) == 65, "independent text copy")
    let restored = to_bytes(copied)
    assert_true(restored.len() == 5 and restored[3] == (255 as u8), "full byte span")
    assert_true(from_bytes(restored) == copied, "byte round trip")
    assert_true(substring(copied, 0, 3) == "\0A\0", "slice across zeros")
    assert_true(substring(copied, 4, 1) == zero, "trailing zero")
    println("zero and byte spans passed")

    let prefix = "A" + zero
    let before = prefix + "B"
    let after = prefix + "C"
    assert_true(before == expected and before != after, "suffix equality")
    assert_true("A" < prefix and prefix < before and before < after, "prefix and suffix order")
    assert_true(after > before and prefix + from_byte(255) > after, "unsigned byte order")
    let values: array<text> = [before, copied]
    let packet = Packet { payload: values[0] }
    let rendered = $"[{packet.payload}]"
    assert_true(rendered == "[A\0B]" and rendered.len() == 5, "interpolated record")
    assert_true(byte_at(values[1], 4) == 0 and byte_at(values[1], 5) == -1, "last byte vs end")
    println("comparison and stored text passed")
    return 0
end fn

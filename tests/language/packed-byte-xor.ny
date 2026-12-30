module nil.tests.packed_byte_xor

import nil.std.core
import nil.std.collections

fn main() -> i32
    let data: array<u8> = [0 as u8, 128 as u8, 255 as u8, 0 as u8, 17 as u8, 255 as u8, 65 as u8]
    let key: array<u8> = [128 as u8, 0 as u8, 255 as u8]
    let prefix: array<u8> = [0 as u8, 255 as u8]
    let expected: array<u8> = [0 as u8, 255 as u8, 128 as u8, 128 as u8, 0 as u8, 128 as u8, 17 as u8, 0 as u8, 193 as u8]
    let empty: array<u8> = []
    let result = xor_repeating_bytes(data, key, prefix)
    if result.is_error() then return 1 end if
    let mut bytes = result.unwrap()
    if nil.std.collections::length(bytes) != 9 then return 2 end if
    let mut index = 0
    while index < bytes.len() do
        if get_u8(bytes, index) != expected[index] then return 3 end if
        index = index + 1
    end while

    let repeated = xor_repeating_bytes(bytes, key, empty).unwrap()
    if repeated.len() != 9 or repeated[0] != (128 as u8) or repeated[2] != (127 as u8) then return 4 end if
    set_u8(bytes, 0, 51 as u8)
    if bytes[0] != (51 as u8) or prefix[0] != (0 as u8) or data[0] != (0 as u8) or key[0] != (128 as u8) then return 5 end if

    let only_prefix = xor_repeating_bytes(empty, key, prefix).unwrap()
    if only_prefix.len() != 2 or only_prefix[0] != prefix[0] or only_prefix[1] != prefix[1] then return 6 end if
    if xor_repeating_bytes(empty, key, empty).unwrap().len() != 0 then return 7 end if
    if xor_repeating_bytes(empty, empty, prefix).unwrap_error() != "bytes.xor_repeating: key must contain at least one byte" then return 8 end if
    println("packed byte XOR passed")
    return 0
end fn

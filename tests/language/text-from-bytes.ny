module nil.tests.text_from_bytes

import nil.std.text
import nil.std.collections.array
import nil.std.system.std_sys

fn main() -> i32
    # Native text is NUL-free. Exercise every other byte on all routes,
    # and the full range (including embedded NUL) in the interpreter.
    let mut first: i64 = 1
    if nil::std::system::arg_count() == 1 then
        if nil::std::system::arg(0) != "all-bytes" then return 60 end if
        first = 0
    end if
    let mut bytes: array<u8> = []
    let mut index: i64 = first
    while index < 256
        bytes.push(index as u8)
        index = index + 1
    end while
    let text = nil::std::text::from_bytes(bytes)
    if nil::std::text::length(text) != 256 - first then return 61 end if
    bytes[0] = 17
    let mut roundtrip = nil::std::text::to_bytes(text)
    if roundtrip.len() != 256 - first then return 68 end if
    index = 0
    while index < 256 - first
        if nil::std::text::byte_at(text, index) != index + first then return 62 end if
        if roundtrip[index] != ((index + first) as u8) then return 69 end if
        index = index + 1
    end while
    roundtrip[0] = 21
    if nil::std::text::byte_at(text, 0) != first then return 70 end if
    let second = nil::std::text::to_bytes(text)
    if second[0] != (first as u8) then return 71 end if
    let empty: array<u8> = []
    if nil::std::text::from_bytes(empty) != "" then return 63 end if
    if nil::std::text::to_bytes("").len() != 0 then return 72 end if
    # A converted byte array can grow through any alias. Check length after
    # the first append so a regression cannot hang a length-based padding loop.
    let header = nil::std::text::to_bytes("ACL1")
    let alias = header
    let neighbor = nil::std::text::to_bytes("next")
    alias.push(0 as u8)
    if header.len() != 5 or header[4] != (0 as u8) then return 75 end if
    header.reserve(64)
    if alias.capacity() < 64 or alias.len() != 5 then return 76 end if
    index = 5
    while index < 64
        header.push((index + 128) as u8)
        index = index + 1
    end while
    if alias.len() != 64 or alias[63] != (191 as u8) then return 77 end if
    if alias[0] != (65 as u8) or alias[3] != (49 as u8) then return 78 end if
    if nil::std::text::from_bytes(neighbor) != "next" then return 79 end if
    let blank = nil::std::text::to_bytes("")
    blank.push(511 as u8)
    if blank.len() != 1 or blank[0] != (255 as u8) then return 80 end if
    nil::std::collections::set_u8(blank, 0, 65 as u8)
    if nil::std::collections::get_u8(blank, 0) != (65 as u8) then return 82 end if
    if nil::std::text::from_bytes(blank) != "A" then return 81 end if

    let mut large = nil::std::collections::new_u8(1048576, 255 as u8)
    large[524288] = first as u8
    large[1048575] = 128
    let copied = nil::std::text::from_bytes(large)
    if nil::std::text::length(copied) != 1048576 then return 64 end if
    if nil::std::text::byte_at(copied, 0) != 255 then return 65 end if
    if nil::std::text::byte_at(copied, 524288) != first then return 66 end if
    if nil::std::text::byte_at(copied, 1048575) != 128 then return 67 end if
    let decoded = nil::std::text::to_bytes(copied)
    if decoded.len() != 1048576 then return 73 end if
    if decoded[0] != (255 as u8) or decoded[524288] != (first as u8) or decoded[1048575] != (128 as u8) then return 74 end if
    if first == 0 then
        println("all-bytes-ok")
    else
        println("from-bytes-ok")
    end if
    return 0
end fn

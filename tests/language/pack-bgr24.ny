module tests.pack_bgr24

import nil.std.core.*
import nil.std.collections.*
import nil.std.image.raster
import nil.std.text.*

fn main() -> i32
    # 0xffabcdef as a signed i32, and a separate nonzero positive high byte.
    # The fifth pixel is outside the 2 by 2 source window.
    let pixels: array<i32> = [0x123456, -5517841, 0x000180, 0x7fedfe00, 99]
    let compact = to_bytes("<............>")
    let alias = compact
    if not nil::std::image::try_pack_bgr24(pixels, 2, 2, 1, compact, 1) then return 1 end if
    println(Convert.bytes_to_hex(alias))

    # Each rejection would write something other than 0x5a if it started
    # processing the first pixel before validating the complete selection.
    let target = new_u8(48, 90 as u8)
    let maximum: i32 = 2147483647
    if nil::std::image::try_pack_bgr24(pixels, 3, 2, 1, target, 0) then return 2 end if
    if nil::std::image::try_pack_bgr24(pixels, 2, 2, 2, target, 1) then return 3 end if
    if nil::std::image::try_pack_bgr24(pixels, 2, 2, 1, target, -1) then return 4 end if
    if nil::std::image::try_pack_bgr24(pixels, 0, 2, 1, target, 0) then return 5 end if
    if nil::std::image::try_pack_bgr24(pixels, 2, -1, 1, target, 0) then return 6 end if
    if nil::std::image::try_pack_bgr24(pixels, 2, 2, 0, target, 0) then return 7 end if
    if nil::std::image::try_pack_bgr24(pixels, 2, 2, -1, target, 0) then return 8 end if
    if nil::std::image::try_pack_bgr24(pixels, maximum, maximum, maximum, target, 0) then return 9 end if
    if nil::std::image::try_pack_bgr24(pixels, 2, 2, maximum, target, 0) then return 10 end if
    if nil::std::image::try_pack_bgr24(pixels, 1, 1, 1, target, maximum) then return 11 end if
    for item in target
        if item != (90 as u8) then return 12 end if
    end for

    # The scaled image exactly fills an ordinary byte array.
    if not nil::std::image::try_pack_bgr24(pixels, 2, 2, 2, target, 0) then return 13 end if
    println(Convert.bytes_to_hex(target))
    if pixels[1] != -5517841 or pixels[4] != 99 then return 14 end if
    return 0
end fn

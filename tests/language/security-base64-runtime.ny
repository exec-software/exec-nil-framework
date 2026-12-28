module ny.tests.security_base64_runtime

import ny.lang.collections
import ny.lang.core.*
import ny.lang.security.*
import nil.std.text

fn main() -> i32
    let mut data: vec<u8> = vec<u8>.new()
    data.push(0)
    data.push(1)
    data.push(2)
    data.push(253)
    data.push(254)
    data.push(255)
    println(encode(data))
    println(hex_encode(data))

    match decode("AAEC/f7/")
        Result.Error(_) -> return 10
        Result.Ok(decoded) ->
            println(decoded.length())
            println(decoded.items[0])
            println(decoded.items[2])
            println(decoded.items[3])
            println(decoded.items[5])
    end match

    let mut one: vec<u8> = vec<u8>.new()
    one.push(77)
    println(encode(one))
    let mut two: vec<u8> = vec<u8>.new()
    two.push(77)
    two.push(97)
    println(encode(two))

    match decode("")
        Result.Error(_) -> return 11
        Result.Ok(empty) -> println(empty.length())
    end match
    match decode("A===")
        Result.Ok(_) -> return 12
        Result.Error(_) -> println("padding-error")
    end match
    match decode("AB==")
        Result.Ok(_) -> return 13
        Result.Error(_) -> println("pad-bits-error")
    end match
    match decode("AA=A")
        Result.Ok(_) -> return 14
        Result.Error(_) -> println("misplaced-padding-error")
    end match
    match decode("AA?=")
        Result.Ok(_) -> return 15
        Result.Error(_) -> println("alphabet-error")
    end match
    match decode("AAA")
        Result.Ok(_) -> return 16
        Result.Error(_) -> println("length-error")
    end match
    println(nil.std.text::from_bytes(decode_base64_bytes("TQ==").unwrap()))
    println(nil.std.text::from_bytes(decode_base64_bytes("TWE=").unwrap()))
    println(decode_base64_bytes("AB==").is_error())
    println(decode_base64_bytes("AA=A").is_error())
    if decode_base64_bytes("").unwrap().len() != 0 or
       decode_base64_bytes("/+8A").unwrap()[0] != (255 as u8) or
       decode_base64_bytes("/+8A").unwrap()[1] != (239 as u8) or
       decode_base64_bytes("/+8A").unwrap()[2] != (0 as u8) or
       decode_base64_bytes("AAA").unwrap_error() != "Base64 length must be a multiple of four" or
       decode_base64_bytes("AA?=").unwrap_error() != "Base64 contains an invalid character" or
       decode_base64_bytes("AAA=AAAA").unwrap_error() != "Base64 padding is misplaced" or
       decode_base64_bytes("AAB=").unwrap_error() != "Base64 has non-canonical pad bits" then
        return 17
    end if
    if nil.std.text::decode_utf8(decode_base64_bytes("YWJjIM67IPCfp6o=").unwrap(), false).unwrap() != "abc λ 🧪" then
        println("strict UTF-8 decode failed")
    end if
    if nil.std.text::decode_utf8(decode_base64_bytes("AA==").unwrap(), false).is_ok() or
       not nil.std.text::decode_utf8(decode_base64_bytes("AA==").unwrap(), true).is_ok() or
       nil.std.text::decode_utf8(decode_base64_bytes("7aCA").unwrap(), false).is_ok() or
       nil.std.text::decode_utf8(decode_base64_bytes("9JCAgA==").unwrap(), false).is_ok() then
        println("strict UTF-8 decoding policy failed")
    end if
    println(nil.std.text::is_valid_utf8(decode_base64_bytes("YWJjIM67IPCfp6o=").unwrap(), false))
    println(nil.std.text::is_valid_utf8(decode_base64_bytes("AA==").unwrap(), false))
    println(nil.std.text::is_valid_utf8(decode_base64_bytes("AA==").unwrap(), true))
    println(nil.std.text::is_valid_utf8(decode_base64_bytes("7aCA").unwrap(), false))
    println(nil.std.text::is_valid_utf8(decode_base64_bytes("9JCAgA==").unwrap(), false))
    return 0
end fn

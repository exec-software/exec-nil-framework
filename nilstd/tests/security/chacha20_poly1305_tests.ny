@pragma once
# =============================================================================
# ChaCha20-Poly1305 AEAD conformance tests (RFC 8439)
# =============================================================================
#
# Verifies the AEAD construction against RFC 8439 section 2.8.2 and checks
# that decryption recovers the plaintext and rejects a tampered message.
# =============================================================================

module nil.std.security

import nil.std.security
import nil.std.core
import nil.std.collections
import nil.std.text

fn aead_bytes(values: vec<i32>) -> vec<u8>
    let mut out: vec<u8> = vec<u8>.new()
    let mut i: i32 = 0
    while i < values.length() do
        match values.get(i)
            Option.Some(v) -> out.push(v as u8)
            Option.None -> out.push(0 as u8)
        end match
        i = i + 1
    end while
    return out
end fn

fn aead_message(text_value: text) -> vec<u8>
    let mut vals: vec<i32> = vec<i32>.new()
    let mut i: i32 = 0
    while i < text_value.length() do
        vals.push(byte_at(text_value, i) as i32)
        i = i + 1
    end while
    return aead_bytes(vals)
end fn

fn aead_key() -> vec<u8>
    let mut vals: vec<i32> = vec<i32>.new()
    let mut i: i32 = 0
    while i < 32 do
        vals.push(i)
        i = i + 1
    end while
    return aead_bytes(vals)
end fn

# Supplemental case, using the stream cipher example's nonce: 00:00:00:00:00:00:00:4a:00:00:00:00 (0x4a at index 7).
fn aead_nonce() -> vec<u8>
    let mut vals: vec<i32> = vec<i32>.new()
    vals.push(0)
    vals.push(0)
    vals.push(0)
    vals.push(0)
    vals.push(0)
    vals.push(0)
    vals.push(0)
    vals.push(0x4A)
    vals.push(0)
    vals.push(0)
    vals.push(0)
    vals.push(0)
    return aead_bytes(vals)
end fn

fn aead_aad() -> vec<u8>
    let mut vals: vec<i32> = vec<i32>.new()
    vals.push(0x50)
    vals.push(0x51)
    vals.push(0x22)
    vals.push(0x21)
    return aead_bytes(vals)
end fn

# Check that `data[start + i] == expected[i]` for i in 0..count.  Returns false
# on the first mismatch or out-of-range access.  Block-form if so the parser is
# happy inside the loop.
fn aead_check_range(data: vec<u8>, start: i32, expected: vec<i32>, count: i32) -> bool
    let mut i: i32 = 0
    while i < count do
        # Fetch the data byte; a missing byte is a mismatch.
        let mut data_ok = false
        let mut got: u8 = 0 as u8
        match data.get(start + i)
            Option.Some(value) ->
                data_ok = true
                got = value
            Option.None -> data_ok = false
        end match
        if not data_ok then
            return false
        end if
        # Fetch the expected byte; a missing byte is a mismatch.
        let mut exp_ok = false
        let mut exp: i32 = 0
        match expected.get(i)
            Option.Some(value) ->
                exp_ok = true
                exp = value
            Option.None -> exp_ok = false
        end match
        if not exp_ok then
            return false
        end if
        if got != exp as u8 then
            return false
        end if
        i = i + 1
    end while
    return true
end fn


# Keep the original four-byte AAD regression separately. It uses the
# section 2.4.2 stream inputs, not the section 2.8.2 AEAD inputs.
pub fn test_aead_short_aad() -> bool
    let key = aead_key()
    let nonce = aead_nonce()
    let aad = aead_aad()
    let plaintext = aead_message("Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the future, sunscreen would be it.")
    let result = chacha20_poly1305_encrypt(key, nonce, aad, plaintext)
    if result.is_error() then
        println("[FAIL] AEAD short AAD errored: " + result.unwrap_error())
        return false
    end if
    let output = result.unwrap()
    # Expected: ciphertext first 16 = 6e2e359a2568f98041ba0728dd0d6981,
    # tag (last 16) = 62a07efbbd795b9ad3f35d8c94ff9a81.
    let expected_ct_first: vec<i32> = aead_bytes_vec_from(0x6e,0x2e,0x35,0x9a,0x25,0x68,0xf9,0x80,0x41,0xba,0x07,0x28,0xdd,0x0d,0x69,0x81)
    let expected_tag: vec<i32> = aead_bytes_vec_from(0x62,0xa0,0x7e,0xfb,0xbd,0x79,0x5b,0x9a,0xd3,0xf3,0x5d,0x8c,0x94,0xff,0x9a,0x81)
    let mut ok = output.length() == plaintext.length() + 16
    if not aead_check_range(output, 0, expected_ct_first, 16) then
        ok = false
    end if
    let tag_offset = output.length() - 16
    if not aead_check_range(output, tag_offset, expected_tag, 16) then
        ok = false
    end if
    if ok then
        println("[pass] AEAD four-byte AAD regression")
        return true
    else
        println("[FAIL] AEAD four-byte AAD regression")
        return false
    end if
end fn

fn aead_bytes_vec_from(a: i32, b: i32, c: i32, d: i32, e: i32, f: i32, g: i32, h: i32, i_: i32, j: i32, k: i32, l: i32, m: i32, n: i32, o: i32, p: i32) -> vec<i32>
    let mut v: vec<i32> = vec<i32>.new()
    v.push(a)
    v.push(b)
    v.push(c)
    v.push(d)
    v.push(e)
    v.push(f)
    v.push(g)
    v.push(h)
    v.push(i_)
    v.push(j)
    v.push(k)
    v.push(l)
    v.push(m)
    v.push(n)
    v.push(o)
    v.push(p)
    return v
end fn

# https://www.rfc-editor.org/rfc/rfc8439#section-2.8.2
# Exercise the hex boundary used by Matrix with the complete published
# ciphertext and tag. Check decryption of the literal reference too.
pub fn test_aead_rfc8439_282() -> bool
    let mut values: vec<i32> = vec<i32>.new()
    let mut i: i32 = 128
    while i < 160 do
        values.push(i)
        i = i + 1
    end while
    let k = hex_encode(aead_bytes(values))
    let nonce = "070000004041424344454647"
    let aad = "50515253c0c1c2c3c4c5c6c7"
    let message = hex_encode(aead_message("Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the future, sunscreen would be it."))
    let expected = "d31a8d34648e60db7b86afbc53ef7ec2a4aded51296e08fea9e2b5a736ee62d6" +
                   "3dbea45e8ca9671282fafb69da92728b1a71de0a9e060b2905d6a5b67ecd3b36" +
                   "92ddbd7f2d778b8c9803aee328091b58fab324e4fad675945585808b4831d7bc" +
                   "3ff4def08e4b7a9de576d26586cec64b6116" +
                   "1ae10b594f09e26a7e902ecbd0600691"
    let enc = chacha20_poly1305_encrypt_hex(k, nonce, aad, message)
    let dec = chacha20_poly1305_decrypt_hex(k, nonce, aad, expected)
    if enc.is_error() or dec.is_error() then
        println("[FAIL] AEAD RFC 8439 2.8.2 error")
        return false
    end if
    if enc.unwrap() != expected or dec.unwrap() != message then
        println("[FAIL] AEAD RFC 8439 2.8.2 mismatch")
        return false
    end if
    println("[pass] AEAD RFC 8439 2.8.2 complete vector")
    return true
end fn

# Decrypt recovers the plaintext.
pub fn test_aead_round_trip() -> bool
    let key = aead_key()
    let nonce = aead_nonce()
    let aad = aead_aad()
    let plaintext = aead_message("the quick brown fox jumps over the lazy dog")
    let enc = chacha20_poly1305_encrypt(key, nonce, aad, plaintext)
    if enc.is_error() then
        println("[FAIL] AEAD round trip encrypt errored")
        return false
    end if
    let dec = chacha20_poly1305_decrypt(key, nonce, aad, enc.unwrap())
    if dec.is_error() then
        println("[FAIL] AEAD round trip decrypt errored: " + dec.unwrap_error())
        return false
    end if
    let recovered = dec.unwrap()
    let mut ok = recovered.length() == plaintext.length()
    # Compare byte by byte; statement-form match, block-form if.
    let mut i: i32 = 0
    while i < plaintext.length() do
        let mut same = false
        match recovered.get(i)
            Option.Some(got) ->
                match plaintext.get(i)
                    Option.Some(exp) ->
                        if got == exp then
                            same = true
                        end if
                    Option.None -> same = false
                end match
            Option.None -> same = false
        end match
        if not same then
            ok = false
        end if
        i = i + 1
    end while
    if ok then
        println("[pass] AEAD encrypt/decrypt round trip")
        return true
    else
        println("[FAIL] AEAD encrypt/decrypt round trip")
        return false
    end if
end fn

# A tampered ciphertext is rejected.
pub fn test_aead_rejects_tamper() -> bool
    let key = aead_key()
    let nonce = aead_nonce()
    let aad = aead_aad()
    let plaintext = aead_message("attack at dawn")
    let enc = chacha20_poly1305_encrypt(key, nonce, aad, plaintext)
    if enc.is_error() then
        println("[FAIL] AEAD tamper encrypt errored")
        return false
    end if
    let mut tampered = enc.unwrap()
    # Flip a bit in the first ciphertext byte.
    match tampered.get(0)
        Option.Some(b) -> tampered.set(0, b ^ 0x01)
        Option.None -> println("[FAIL] tamper: empty output")
    end match
    let dec = chacha20_poly1305_decrypt(key, nonce, aad, tampered)
    if dec.is_error() then
        println("[pass] AEAD rejects a tampered ciphertext")
        return true
    else
        println("[FAIL] AEAD accepted a tampered ciphertext")
        return false
    end if
end fn

pub fn main() -> i32
    let mut all_ok = true
    if not test_aead_rfc8439_282() then
        all_ok = false
    end if
    if not test_aead_short_aad() then
        all_ok = false
    end if
    if not test_aead_round_trip() then
        all_ok = false
    end if
    if not test_aead_rejects_tamper() then
        all_ok = false
    end if
    if all_ok then
        println("all AEAD tests passed")
        return 0
    else
        println("AEAD tests FAILED")
        return 1
    end if
end fn

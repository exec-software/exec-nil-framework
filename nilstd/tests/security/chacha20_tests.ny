@pragma once
# =============================================================================
# ChaCha20 conformance tests (RFC 8439)
# =============================================================================
#
# These verify the pure-Ny ChaCha20 in nil.std.security against the official
# RFC 8439 test vectors.  They are self-contained: no native dependency, no
# OpenSSL, no experimental module.  If any of these fail, the cipher is wrong.
#
# Vectors used:
#   - RFC 8439 section 2.4.2  (full ChaCha20 encryption, "sunscreen")
# =============================================================================

module nil.std.security

import nil.std.security
import nil.std.core
import nil.std.collections
import nil.std.text

# Build a vec<u8> from a list of byte values (as i32).
fn chacha20_test_bytes(values: vec<i32>) -> vec<u8>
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

# The RFC 8439 2.4.2 key: 00:01:02:...:1f.
fn chacha20_test_key() -> vec<u8>
    let mut vals: vec<i32> = vec<i32>.new()
    let mut i: i32 = 0
    while i < 32 do
        vals.push(i)
        i = i + 1
    end while
    return chacha20_test_bytes(vals)
end fn

# Test: encrypt the RFC 8439 2.4.2 "sunscreen" plaintext and compare all
# 114 ciphertext bytes against the published value.  Returns true on match.
pub fn test_chacha20_rfc8439_242() -> bool
    let key = chacha20_test_key()
    # Nonce 00:00:00:00:00:00:00:4a:00:00:00:00 (0x4a at index 7).
    let mut nonce_vals: vec<i32> = vec<i32>.new()
    nonce_vals.push(0)
    nonce_vals.push(0)
    nonce_vals.push(0)
    nonce_vals.push(0)
    nonce_vals.push(0)
    nonce_vals.push(0)
    nonce_vals.push(0)
    nonce_vals.push(0x4A)
    nonce_vals.push(0)
    nonce_vals.push(0)
    nonce_vals.push(0)
    nonce_vals.push(0)
    let nonce = chacha20_test_bytes(nonce_vals)

    let plaintext_text = "Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the future, sunscreen would be it."
    let mut pt_vals: vec<i32> = vec<i32>.new()
    let mut j: i32 = 0
    while j < plaintext_text.length() do
        pt_vals.push(byte_at(plaintext_text, j) as i32)
        j = j + 1
    end while
    let plaintext = chacha20_test_bytes(pt_vals)

    let ciphertext_result = chacha20_xor(key, nonce, 1 as u32, plaintext)
    if ciphertext_result.is_error() then
        println("[FAIL] ChaCha20 returned an error: " + ciphertext_result.unwrap_error())
        return false
    end if
    # https://www.rfc-editor.org/rfc/rfc8439#section-2.4.2
    let expected = "6e2e359a2568f98041ba0728dd0d6981e97e7aec1d4360c20a27afccfd9fae0b" +
                   "f91b65c5524733ab8f593dabcd62b3571639d624e65152ab8f530c359f0861d8" +
                   "07ca0dbf500d6a6156a38e088a22b65e52bc514d16ccf806818ce91ab7793736" +
                   "5af90bbf74a35be6b40b8eedf2785e42874d"
    let ok = hex_encode(ciphertext_result.unwrap()) == expected
    if ok then
        println("[pass] ChaCha20 RFC 8439 2.4.2 encryption vector")
        return true
    else
        println("[FAIL] ChaCha20 RFC 8439 2.4.2 encryption vector")
        return false
    end if
end fn

# Test: decrypt is the inverse of encrypt (XOR with the same keystream).
pub fn test_chacha20_round_trip() -> bool
    let key = chacha20_test_key()
    let mut nonce_vals: vec<i32> = vec<i32>.new()
    let mut i: i32 = 0
    while i < 12 do
        nonce_vals.push(i as i32)
        i = i + 1
    end while
    let nonce = chacha20_test_bytes(nonce_vals)

    let mut msg_vals: vec<i32> = vec<i32>.new()
    let mut j: i32 = 0
    while j < 200 do
        msg_vals.push((j * 7) % 256)
        j = j + 1
    end while
    let message = chacha20_test_bytes(msg_vals)

    let encrypted_result = chacha20_xor(key, nonce, 1 as u32, message)
    if encrypted_result.is_error() then
        println("[FAIL] ChaCha20 round trip errored: " + encrypted_result.unwrap_error())
        return false
    end if
    let decrypted_result = chacha20_xor(key, nonce, 1 as u32, encrypted_result.unwrap())
    if decrypted_result.is_error() then
        println("[FAIL] ChaCha20 decrypt errored: " + decrypted_result.unwrap_error())
        return false
    end if
    return chacha20_check_round_trip(message, decrypted_result.unwrap())
end fn

fn chacha20_check_round_trip(message: vec<u8>, decrypted: vec<u8>) -> bool
    let mut ok = decrypted.length() == message.length()
    let mut k: i32 = 0
    while k < message.length() do
        match message.get(k)
            Option.Some(exp) ->
                match decrypted.get(k)
                    Option.Some(got) ->
                        if got != exp then
                            ok = false
                        end if
                    Option.None -> ok = false
                end match
            Option.None -> ok = false
        end match
        k = k + 1
    end while

    if ok then
        println("[pass] ChaCha20 encrypt/decrypt round trip")
        return true
    else
        println("[FAIL] ChaCha20 encrypt/decrypt round trip")
        return false
    end if
end fn

# Test: a wrong-sized key or nonce is refused, not silently used.
pub fn test_chacha20_rejects_bad_sizes() -> bool
    let good_key = chacha20_test_key()
    let mut good_nonce: vec<i32> = vec<i32>.new()
    let mut i: i32 = 0
    while i < 12 do
        good_nonce.push(0)
        i = i + 1
    end while
    let nonce = chacha20_test_bytes(good_nonce)
    let mut data: vec<i32> = vec<i32>.new()
    data.push(1)
    data.push(2)
    data.push(3)
    let payload = chacha20_test_bytes(data)

    # A 31-byte key must be refused.
    let mut short_key_vals: vec<i32> = vec<i32>.new()
    let mut j: i32 = 0
    while j < 31 do
        short_key_vals.push(j)
        j = j + 1
    end while
    let short_key = chacha20_test_bytes(short_key_vals)
    let bad_key_rejected = chacha20_xor(short_key, nonce, 1 as u32, payload).is_error()

    # An 11-byte nonce must be refused.
    let mut short_nonce: vec<u8> = vec<u8>.new()
    let mut k: i32 = 0
    while k < 11 do
        short_nonce.push(0)
        k = k + 1
    end while
    let bad_nonce_rejected = chacha20_xor(good_key, short_nonce, 1 as u32, payload).is_error()

    if bad_key_rejected and bad_nonce_rejected then
        println("[pass] ChaCha20 rejects wrong-sized key and nonce")
        return true
    else
        println("[FAIL] ChaCha20 rejected a wrong-sized key or nonce")
        return false
    end if
end fn

pub fn main() -> i32
    let mut all_ok = true
    if not test_chacha20_rfc8439_242() then
        all_ok = false
    end if
    if not test_chacha20_round_trip() then
        all_ok = false
    end if
    if not test_chacha20_rejects_bad_sizes() then
        all_ok = false
    end if
    if all_ok then
        println("all ChaCha20 tests passed")
        return 0
    else
        println("ChaCha20 tests FAILED")
        return 1
    end if
end fn

@pragma once
# =============================================================================
# nil.std.security — ChaCha20-Poly1305 AEAD (RFC 8439)
# =============================================================================
#
# The authenticated-encryption-with-associated-data construction that pairs the
# ChaCha20 stream cipher with the Poly1305 authenticator.  This is the cipher
# suite used by TLS 1.3, WireGuard, and most modern protocols that need both
# confidentiality and integrity in one primitive.
#
# The construction (RFC 8439 section 2.8):
#   1. one-time key  = ChaCha20(key, nonce, counter=0, 64 zero bytes)
#   2. ciphertext    = ChaCha20(key, nonce, counter=1, plaintext)
#   3. mac data      = AAD || pad16 || ciphertext || pad16
#                      || len(AAD) as 8 LE bytes || len(ct) as 8 LE bytes
#   4. tag           = Poly1305(one-time key, mac data)
#   5. output        = ciphertext || tag
#
# Decryption recomputes the tag over the received ciphertext and AAD and
# compares it in constant time; a mismatch means the message was altered.
#
# Reference: RFC 8439, "ChaCha20 and Poly1305 for IETF Protocols", section 2.8.
# =============================================================================

module nil.std.security

import nil.std.core
import nil.std.collections
import nil.std.security

# Append a u64 as eight little-endian bytes.
fn chacha20_poly1305_push_le64(out: vec<u8>, value: u64) -> void
    let mut i: i32 = 0
    while i < 8 do
        out.push(((value >> (i * 8) as u64) & 0xFF as u64) as u8)
        i = i + 1
    end while
end fn

# Append `count` zero bytes (the pad16 alignment).
fn chacha20_poly1305_push_zeros(out: vec<u8>, count: i32) -> void
    let mut i: i32 = 0
    while i < count do
        out.push(0 as u8)
        i = i + 1
    end while
end fn

# The one-time key is 64 bytes; Poly1305 uses the first 32 (r = key[0:16],
# s = key[16:32]).  Extract those 32 bytes.
fn chacha20_poly1305_otk_first32(otk: vec<u8>) -> vec<u8>
    let mut key: vec<u8> = vec<u8>.new()
    let mut i: i32 = 0
    while i < 32 do
        key.push(ct_byte(otk, i))
        i = i + 1
    end while
    return key
end fn


# Encrypt and authenticate.  Returns ciphertext || tag (16 bytes longer than
# the plaintext), or an error when the key or nonce is the wrong size.
pub fn chacha20_poly1305_encrypt(key: vec<u8>, nonce: vec<u8>, aad: vec<u8>, plaintext: vec<u8>) -> Result<vec<u8>, text>
    if key.length() != 32 then
        return Result.Error<vec<u8>, text>("chacha20_poly1305: key must be exactly 32 bytes")
    end if
    if nonce.length() != 12 then
        return Result.Error<vec<u8>, text>("chacha20_poly1305: nonce must be exactly 12 bytes")
    end if

    # 1. One-time key: the first 64 bytes of the counter-0 keystream.
    let mut zeros: vec<u8> = vec<u8>.new()
    chacha20_poly1305_push_zeros(zeros, 64)
    let otk_result = chacha20_keystream(key, nonce, 0 as u32, 64)
    if otk_result.is_error() then
        return Result.Error<vec<u8>, text>(otk_result.unwrap_error())
    end if
    let otk = otk_result.unwrap()

    # 2. Ciphertext: ChaCha20 over the plaintext at counter 1.
    let ct_result = chacha20_xor(key, nonce, 1 as u32, plaintext)
    if ct_result.is_error() then
        return Result.Error<vec<u8>, text>(ct_result.unwrap_error())
    end if
    let ciphertext = ct_result.unwrap()

    # 3. MAC data: AAD || pad16 || ciphertext || pad16 || len(AAD) || len(ct).
    let mut mac_data: vec<u8> = vec<u8>.new()
    let mut i: i32 = 0
    while i < aad.length() do
        mac_data.push(aad_byte(aad, i))
        i = i + 1
    end while
    chacha20_poly1305_push_zeros(mac_data, (16 - (aad.length() % 16)) % 16)
    let mut j: i32 = 0
    while j < ciphertext.length() do
        mac_data.push(ct_byte(ciphertext, j))
        j = j + 1
    end while
    chacha20_poly1305_push_zeros(mac_data, (16 - (ciphertext.length() % 16)) % 16)
    chacha20_poly1305_push_le64(mac_data, (aad.length()) as u64)
    chacha20_poly1305_push_le64(mac_data, (ciphertext.length()) as u64)

    # 4. Tag: Poly1305 over the MAC data with the one-time key.
    let tag_result = poly1305_tag(chacha20_poly1305_otk_first32(otk), mac_data)
    if tag_result.is_error() then
        return Result.Error<vec<u8>, text>(tag_result.unwrap_error())
    end if
    let tag = tag_result.unwrap()

    # 5. Output: ciphertext || tag.
    let mut output: vec<u8> = vec<u8>.new()
    let mut k: i32 = 0
    while k < ciphertext.length() do
        output.push(ct_byte(ciphertext, k))
        k = k + 1
    end while
    let mut t: i32 = 0
    while t < 16 do
        output.push(tag_byte(tag, t))
        t = t + 1
    end while
    return Result.Ok<vec<u8>, text>(output)
end fn

# Byte accessors (avoid repeating the match in every loop).
fn aad_byte(bytes: vec<u8>, index: i32) -> u8
    match bytes.get(index)
        Option.Some(value) -> return value
        Option.None -> return 0 as u8
    end match
end fn

fn ct_byte(bytes: vec<u8>, index: i32) -> u8
    match bytes.get(index)
        Option.Some(value) -> return value
        Option.None -> return 0 as u8
    end match
end fn

fn tag_byte(bytes: vec<u8>, index: i32) -> u8
    match bytes.get(index)
        Option.Some(value) -> return value
        Option.None -> return 0 as u8
    end match
end fn

# Decrypt and verify.  The input is ciphertext || tag (as produced by encrypt).
# Returns the plaintext, or an error when the tag does not match — which means
# the ciphertext or AAD was altered, or the wrong key was used.
#
# The tag comparison is constant-time: it XORs every byte and ORs the results,
# so the time taken does not reveal how many leading bytes matched.  A timing
# leak here would let an attacker forge a tag byte by byte.
pub fn chacha20_poly1305_decrypt(key: vec<u8>, nonce: vec<u8>, aad: vec<u8>, ciphertext_with_tag: vec<u8>) -> Result<vec<u8>, text>
    if key.length() != 32 then
        return Result.Error<vec<u8>, text>("chacha20_poly1305: key must be exactly 32 bytes")
    end if
    if nonce.length() != 12 then
        return Result.Error<vec<u8>, text>("chacha20_poly1305: nonce must be exactly 12 bytes")
    end if
    if ciphertext_with_tag.length() < 16 then
        return Result.Error<vec<u8>, text>("chacha20_poly1305: input is shorter than the 16-byte tag")
    end if

    # Split into ciphertext and the received tag.
    let ct_len = ciphertext_with_tag.length() - 16
    let mut ciphertext: vec<u8> = vec<u8>.new()
    let mut i: i32 = 0
    while i < ct_len do
        ciphertext.push(ct_byte(ciphertext_with_tag, i))
        i = i + 1
    end while
    let mut received_tag: vec<u8> = vec<u8>.new()
    let mut t: i32 = 0
    while t < 16 do
        received_tag.push(ct_byte(ciphertext_with_tag, ct_len + t))
        t = t + 1
    end while

    # Recompute the expected tag over the received ciphertext and AAD.
    let expected_result = chacha20_poly1305_compute_tag(key, nonce, aad, ciphertext)
    if expected_result.is_error() then
        return Result.Error<vec<u8>, text>(expected_result.unwrap_error())
    end if
    let expected_tag = expected_result.unwrap()

    # Constant-time comparison: accumulate the XOR of every byte pair.
    let mut diff: u8 = 0 as u8
    let mut c: i32 = 0
    while c < 16 do
        diff = diff | (tag_byte(expected_tag, c) ^ tag_byte(received_tag, c))
        c = c + 1
    end while
    if diff != 0 as u8 then
        return Result.Error<vec<u8>, text>("chacha20_poly1305: authentication failed — the message was altered or the key is wrong")
    end if

    # The tag is valid: decrypt.
    let plaintext_result = chacha20_xor(key, nonce, 1 as u32, ciphertext)
    if plaintext_result.is_error() then
        return Result.Error<vec<u8>, text>(plaintext_result.unwrap_error())
    end if
    return Result.Ok<vec<u8>, text>(plaintext_result.unwrap())
end fn

# Compute the Poly1305 tag over (AAD || pad || ct || pad || lengths) under the
# one-time key derived from the counter-0 ChaCha20 block.  Shared by encrypt
# and decrypt so the two can never drift apart.
fn chacha20_poly1305_compute_tag(key: vec<u8>, nonce: vec<u8>, aad: vec<u8>, ciphertext: vec<u8>) -> Result<vec<u8>, text>
    let mut zeros: vec<u8> = vec<u8>.new()
    chacha20_poly1305_push_zeros(zeros, 64)
    let otk_result = chacha20_keystream(key, nonce, 0 as u32, 64)
    if otk_result.is_error() then
        return Result.Error<vec<u8>, text>(otk_result.unwrap_error())
    end if
    let otk = otk_result.unwrap()

    let mut mac_data: vec<u8> = vec<u8>.new()
    let mut i: i32 = 0
    while i < aad.length() do
        mac_data.push(aad_byte(aad, i))
        i = i + 1
    end while
    chacha20_poly1305_push_zeros(mac_data, (16 - (aad.length() % 16)) % 16)
    let mut j: i32 = 0
    while j < ciphertext.length() do
        mac_data.push(ct_byte(ciphertext, j))
        j = j + 1
    end while
    chacha20_poly1305_push_zeros(mac_data, (16 - (ciphertext.length() % 16)) % 16)
    chacha20_poly1305_push_le64(mac_data, (aad.length()) as u64)
    chacha20_poly1305_push_le64(mac_data, (ciphertext.length()) as u64)

    return poly1305_tag(chacha20_poly1305_otk_first32(otk), mac_data)
end fn

# =============================================================================
# Hex interfaces, for callers that cannot carry byte vectors
# =============================================================================
#
# Matrix — the prose surface that shares this semantic core — cannot carry an Ny
# generic across a function boundary: a Matrix paragraph cannot name a vec<u8>,
# pass one, or take one back.  The nil-web authors hit exactly this and worked
# around it by re-implementing over array-of-text, which Matrix owns.  Re-
# implementing ChaCha20-Poly1305 in Matrix would be both absurd and unsafe, so
# instead the byte-level work stays here, in verified Ny, and these wrappers
# speak the hex text Matrix can carry.
#
# Every argument and every result is lowercase hex.  A wrapper hex-decodes its
# inputs, calls the verified vec<u8> primitive above unchanged, and hex-encodes
# the result.  The cryptography is not reimplemented or touched; these are thin
# bridges, and the primitives they call are the ones the RFC vectors check.

# Decode a hex string into a vec<u8>, or an error.
fn chacha20_poly1305_hex_to_vec(hex_text: text) -> Result<vec<u8>, text>
    let decoded = kdf_hex_decode(hex_text)
    if decoded.is_error() then
        return Result.Error<vec<u8>, text>(decoded.unwrap_error())
    end if
    return Result.Ok<vec<u8>, text>(vec_from(decoded.unwrap()))
end fn

# Encrypt and authenticate, hex in and hex out.  key, nonce, aad and plaintext
# are lowercase hex; the result is the ciphertext-with-tag as lowercase hex, or
# an error.  See chacha20_poly1305_encrypt for the construction itself.
pub fn chacha20_poly1305_encrypt_hex(key_hex: text, nonce_hex: text, aad_hex: text, plaintext_hex: text) -> Result<text, text>
    let key_result = chacha20_poly1305_hex_to_vec(key_hex)
    if key_result.is_error() then
        return Result.Error<text, text>(key_result.unwrap_error())
    end if
    let nonce_result = chacha20_poly1305_hex_to_vec(nonce_hex)
    if nonce_result.is_error() then
        return Result.Error<text, text>(nonce_result.unwrap_error())
    end if
    let aad_result = chacha20_poly1305_hex_to_vec(aad_hex)
    if aad_result.is_error() then
        return Result.Error<text, text>(aad_result.unwrap_error())
    end if
    let plaintext_result = chacha20_poly1305_hex_to_vec(plaintext_hex)
    if plaintext_result.is_error() then
        return Result.Error<text, text>(plaintext_result.unwrap_error())
    end if
    let encrypted = chacha20_poly1305_encrypt(key_result.unwrap(), nonce_result.unwrap(), aad_result.unwrap(), plaintext_result.unwrap())
    if encrypted.is_error() then
        return Result.Error<text, text>(encrypted.unwrap_error())
    end if
    return Result.Ok<text, text>(hex_encode(encrypted.unwrap()))
end fn

# Decrypt and verify, hex in and hex out.  key, nonce, aad and ciphertext-with-
# tag are lowercase hex; the result is the plaintext as lowercase hex, or an
# error when the tag does not verify.  See chacha20_poly1305_decrypt.
pub fn chacha20_poly1305_decrypt_hex(key_hex: text, nonce_hex: text, aad_hex: text, ciphertext_hex: text) -> Result<text, text>
    let key_result = chacha20_poly1305_hex_to_vec(key_hex)
    if key_result.is_error() then
        return Result.Error<text, text>(key_result.unwrap_error())
    end if
    let nonce_result = chacha20_poly1305_hex_to_vec(nonce_hex)
    if nonce_result.is_error() then
        return Result.Error<text, text>(nonce_result.unwrap_error())
    end if
    let aad_result = chacha20_poly1305_hex_to_vec(aad_hex)
    if aad_result.is_error() then
        return Result.Error<text, text>(aad_result.unwrap_error())
    end if
    let ciphertext_result = chacha20_poly1305_hex_to_vec(ciphertext_hex)
    if ciphertext_result.is_error() then
        return Result.Error<text, text>(ciphertext_result.unwrap_error())
    end if
    let decrypted = chacha20_poly1305_decrypt(key_result.unwrap(), nonce_result.unwrap(), aad_result.unwrap(), ciphertext_result.unwrap())
    if decrypted.is_error() then
        return Result.Error<text, text>(decrypted.unwrap_error())
    end if
    return Result.Ok<text, text>(hex_encode(decrypted.unwrap()))
end fn

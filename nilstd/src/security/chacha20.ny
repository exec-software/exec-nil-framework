@pragma once

# =============================================================================
# nil.std.security — ChaCha20 stream cipher (RFC 8439)
# =============================================================================
#
# A pure-Ny ChaCha20 implementation.  No native dependency: the whole cipher is
# expressed over u32 words with wrap-around addition, XOR, and rotate — exactly
# the surface Anomalous decision 0180 admitted.  That is the point: a cipher you can read,
# audit, and run in the embedded VM without shipping a native shim.
#
# ChaCha20 is a stream cipher.  It generates a keystream from a 256-bit key, a
# 96-bit nonce, and a 32-bit counter, then XORs the keystream with the
# plaintext.  Encryption and decryption are the same operation.  It provides
# confidentiality only — there is no authentication here.  Pair it with Poly1305
# for authenticated encryption.
#
# Reference: RFC 8439, "ChaCha20 and Poly1305 for IETF Protocols".
# =============================================================================

module nil.std.security

import nil.std.core
import nil.std.collections

# The ChaCha20 constant, expanded to four 32-bit words: "expand 32-byte k".
const CHACHA20_SIGMA_0: u32 = 0x61707865 as u32
const CHACHA20_SIGMA_1: u32 = 0x3320646E as u32
const CHACHA20_SIGMA_2: u32 = 0x79622D32 as u32
const CHACHA20_SIGMA_3: u32 = 0x6B206574 as u32

# A byte at an index, or zero when the index is past the end.
fn chacha20_byte_at(bytes: vec<u8>, index: i32) -> u8
    match bytes.get(index)
        Option.Some(value) -> return value
        Option.None -> return 0 as u8
    end match
end fn

# Read four little-endian u32 words from a byte slice at offset.
fn chacha20_load_word_le(bytes: vec<u8>, offset: i32) -> u32
    let b0 = chacha20_byte_at(bytes, offset)
    let b1 = chacha20_byte_at(bytes, offset + 1)
    let b2 = chacha20_byte_at(bytes, offset + 2)
    let b3 = chacha20_byte_at(bytes, offset + 3)
    return (b0 as u32) | ((b1 as u32) << 8 as u32) |
           ((b2 as u32) << 16 as u32) | ((b3 as u32) << 24 as u32)
end fn

# Rotate a 32-bit word left by n (0..31).  Ny has no rotate operator, so this
# is the primitive the quarter round is built on.
fn chacha20_rotl(value: u32, n: u32) -> u32
    let count = n & 31 as u32
    if count == 0 as u32 then
        return value
    end if
    let left = value << count as u32
    let right = value >> (32 as u32 - count) as u32
    return left | right as u32
end fn

# The quarter round: a+d, c ^= a, rotate c left 16;  b+c, a ^= b, rotate a
# left 12;  d+a, c ^= d, rotate c left 8;  b+d, a ^= b, rotate a left 7.
# Returns the four updated words as a tuple.
fn chacha20_quarter_round(a: u32, b: u32, c: u32, d: u32) -> tuple<u32, u32, u32, u32>
    # a += b; d ^= a; d <<<= 16
    let a1 = a + b as u32
    let d1 = chacha20_rotl(d ^ a1 as u32, 16 as u32)
    # c += d; b ^= c; b <<<= 12
    let c1 = c + d1 as u32
    let b1 = chacha20_rotl(b ^ c1 as u32, 12 as u32)
    # a += b; d ^= a; d <<<= 8
    let a2 = a1 + b1 as u32
    let d2 = chacha20_rotl(d1 ^ a2 as u32, 8 as u32)
    # c += d; b ^= c; b <<<= 7
    let c2 = c1 + d2 as u32
    let b2 = chacha20_rotl(b1 ^ c2 as u32, 7 as u32)
    return (a2, b2, c2, d2)
end fn

# One ChaCha20 block: produce 64 keystream bytes from state.  state is the
# 16-word input (sigma, key, counter, nonce); this runs 20 rounds (10 double
# rounds of column + diagonal quarter rounds), adds the input back, and emits
# the result as little-endian bytes.
fn chacha20_block(key: vec<u8>, counter: u32, nonce: vec<u8>) -> vec<u8>
    # State initialization: constants, key (8 words), counter, nonce (3 words).
    let mut s0: u32 = CHACHA20_SIGMA_0
    let mut s1: u32 = CHACHA20_SIGMA_1
    let mut s2: u32 = CHACHA20_SIGMA_2
    let mut s3: u32 = CHACHA20_SIGMA_3
    let mut s4: u32 = chacha20_load_word_le(key, 0)
    let mut s5: u32 = chacha20_load_word_le(key, 4)
    let mut s6: u32 = chacha20_load_word_le(key, 8)
    let mut s7: u32 = chacha20_load_word_le(key, 12)
    let mut s8: u32 = chacha20_load_word_le(key, 16)
    let mut s9: u32 = chacha20_load_word_le(key, 20)
    let mut s10: u32 = chacha20_load_word_le(key, 24)
    let mut s11: u32 = chacha20_load_word_le(key, 28)
    let mut s12: u32 = counter
    let mut s13: u32 = chacha20_load_word_le(nonce, 0)
    let mut s14: u32 = chacha20_load_word_le(nonce, 4)
    let mut s15: u32 = chacha20_load_word_le(nonce, 8)

    # 20 rounds = 10 iterations of (column round, diagonal round).
    let mut round: i32 = 0
    while round < 10 do
        # Column rounds: (0,4,8,12) (1,5,9,13) (2,6,10,14) (3,7,11,15)
        let c0 = chacha20_quarter_round(s0, s4, s8, s12)
        s0 = c0.0
        s4 = c0.1
        s8 = c0.2
        s12 = c0.3
        let c1 = chacha20_quarter_round(s1, s5, s9, s13)
        s1 = c1.0
        s5 = c1.1
        s9 = c1.2
        s13 = c1.3
        let c2 = chacha20_quarter_round(s2, s6, s10, s14)
        s2 = c2.0
        s6 = c2.1
        s10 = c2.2
        s14 = c2.3
        let c3 = chacha20_quarter_round(s3, s7, s11, s15)
        s3 = c3.0
        s7 = c3.1
        s11 = c3.2
        s15 = c3.3
        # Diagonal rounds: (0,5,10,15) (1,6,11,12) (2,7,8,13) (3,4,9,14)
        let d0 = chacha20_quarter_round(s0, s5, s10, s15)
        s0 = d0.0
        s5 = d0.1
        s10 = d0.2
        s15 = d0.3
        let d1 = chacha20_quarter_round(s1, s6, s11, s12)
        s1 = d1.0
        s6 = d1.1
        s11 = d1.2
        s12 = d1.3
        let d2 = chacha20_quarter_round(s2, s7, s8, s13)
        s2 = d2.0
        s7 = d2.1
        s8 = d2.2
        s13 = d2.3
        let d3 = chacha20_quarter_round(s3, s4, s9, s14)
        s3 = d3.0
        s4 = d3.1
        s9 = d3.2
        s14 = d3.3
        round = round + 1
    end while

    # Add the original state back (feed-forward), then serialize little-endian.
    let mut out: vec<u8> = vec<u8>.new()
    chacha20_store_word(out, s0 + CHACHA20_SIGMA_0 as u32)
    chacha20_store_word(out, s1 + CHACHA20_SIGMA_1 as u32)
    chacha20_store_word(out, s2 + CHACHA20_SIGMA_2 as u32)
    chacha20_store_word(out, s3 + CHACHA20_SIGMA_3 as u32)
    chacha20_store_word(out, s4 + chacha20_load_word_le(key, 0))
    chacha20_store_word(out, s5 + chacha20_load_word_le(key, 4))
    chacha20_store_word(out, s6 + chacha20_load_word_le(key, 8))
    chacha20_store_word(out, s7 + chacha20_load_word_le(key, 12))
    chacha20_store_word(out, s8 + chacha20_load_word_le(key, 16))
    chacha20_store_word(out, s9 + chacha20_load_word_le(key, 20))
    chacha20_store_word(out, s10 + chacha20_load_word_le(key, 24))
    chacha20_store_word(out, s11 + chacha20_load_word_le(key, 28))
    chacha20_store_word(out, s12 + counter)
    chacha20_store_word(out, s13 + chacha20_load_word_le(nonce, 0))
    chacha20_store_word(out, s14 + chacha20_load_word_le(nonce, 4))
    chacha20_store_word(out, s15 + chacha20_load_word_le(nonce, 8))
    return out
end fn

# Append a u32 as four little-endian bytes.
fn chacha20_store_word(out: vec<u8>, value: u32) -> void
    out.push((value & 0xFF as u32) as u8)
    out.push(((value >> 8 as u32) & 0xFF as u32) as u8)
    out.push(((value >> 16 as u32) & 0xFF as u32) as u8)
    out.push(((value >> 24 as u32) & 0xFF as u32) as u8)
end fn

# ChaCha20 uses a 256-bit key and a 96-bit nonce.  These are the only valid
# sizes; anything else is a programming error, not something to paper over.
const CHACHA20_KEY_LEN: i32 = 32
const CHACHA20_NONCE_LEN: i32 = 12

# Validate the key and nonce.  Returns an error text when either is the wrong
# size, or an empty text when both are valid.  A wrong-sized key or nonce would
# otherwise read past the end of the byte slice and silently produce keystream
# from zero-filled padding — which looks like it works and is not.
fn chacha20_validate(key: vec<u8>, nonce: vec<u8>) -> text
    if key.length() != CHACHA20_KEY_LEN then
        return "chacha20: key must be exactly 32 bytes"
    end if
    if nonce.length() != CHACHA20_NONCE_LEN then
        return "chacha20: nonce must be exactly 12 bytes"
    end if
    return ""
end fn

# Generate len bytes of keystream from key/nonce/counter.  counter is the
# starting block counter; it increments once per 64-byte block.  The counter is
# a 32-bit word, so a single (key, nonce) pair is limited to 2^32 blocks
# (256 GiB); this function refuses to wrap it, because wrapping would reuse the
# keystream and break the cipher outright.
pub fn chacha20_keystream(key: vec<u8>, nonce: vec<u8>, counter: u32, len: i32) -> Result<vec<u8>, text>
    let invalid = chacha20_validate(key, nonce)
    if invalid != "" then
        return Result.Error<vec<u8>, text>(invalid)
    end if
    if len < 0 then
        return Result.Error<vec<u8>, text>("chacha20: keystream length must not be negative")
    end if
    # The last block index this call will reach.  If starting at `counter` and
    # producing `len` bytes would push the counter past 2^32-1, refuse.
    let blocks_needed = (len + 63) / 64
    if blocks_needed > 0 then
        let last_block = counter + (blocks_needed - 1) as u32
        if last_block < counter then
            # the addition wrapped past 2^32
            return Result.Error<vec<u8>, text>("chacha20: block counter would overflow; use a fresh nonce")
        end if
    end if
    let mut out: vec<u8> = vec<u8>.new()
    let mut produced: i32 = 0
    let mut block_counter = counter
    while produced < len do
        let block = chacha20_block(key, block_counter, nonce)
        let mut i: i32 = 0
        let mut done = false
        while i < 64 do
            if produced >= len then
                done = true
                i = 64
            else
                let ks_byte = chacha20_byte_at(block, i)
                out.push(ks_byte)
                produced = produced + 1
                i = i + 1
            end if
        end while
        if done then
            produced = len
        end if
        block_counter = block_counter + 1 as u32
    end while
    return Result.Ok<vec<u8>, text>(out)
end fn

# Encrypt or decrypt (the same operation) data with key and nonce.  The counter
# starts at the given value (commonly 1 for a message nonce at 0).  Returns an
# error when the key or nonce is the wrong size, or the counter would overflow.
pub fn chacha20_xor(key: vec<u8>, nonce: vec<u8>, counter: u32, data: vec<u8>) -> Result<vec<u8>, text>
    let keystream_result = chacha20_keystream(key, nonce, counter, data.length())
    if keystream_result.is_error() then
        return Result.Error<vec<u8>, text>(keystream_result.unwrap_error())
    end if
    let keystream = keystream_result.unwrap()
    let mut out: vec<u8> = vec<u8>.new()
    let mut i: i32 = 0
    while i < data.length() do
        let d = chacha20_byte_at(data, i)
        let k = chacha20_byte_at(keystream, i)
        out.push(d ^ k as u8)
        i = i + 1
    end while
    return Result.Ok<vec<u8>, text>(out)
end fn

@pragma once
# =============================================================================
# nil.std.security — Key derivation functions (HMAC, PBKDF2, HKDF) over SHA-256
# =============================================================================
#
# The key-derivation layer the vault and warehouse key story is built on
# (exec-startkit decision record 0005): a passphrase-wrapped root key needs
# PBKDF2 to turn a passphrase into an unwrap key, and per-database keys need
# HKDF to derive from the root key.  Both rest on HMAC-SHA256.
#
# Pure Ny, built on the sha256_hex intrinsic in nil.std.io.  No native
# dependency beyond SHA-256 itself.  Everything is expressed in lowercase hex,
# because that is what sha256_hex returns and what the vault stores; a hex
# decoder turns stored hex back into bytes when a function needs bytes.
#
# Verified against the published vectors:
#   - HMAC-SHA256 against RFC 4231 test cases 1 and 2
#   - PBKDF2-HMAC-SHA256 against the hashlib reference
#   - HKDF-SHA256 against RFC 5869 test case 1
#
# Reference: RFC 2104 (HMAC), RFC 8018 (PBKDF2), RFC 5869 (HKDF).
# =============================================================================

module nil.std.security

import nil.std.core
import nil.std.collections
import nil.std.text
import nil.std.io

# The SHA-256 block size in bytes.  HMAC pads the key to this length.
const KDF_SHA256_BLOCK: i32 = 64

# The lowercase hex alphabet, indexed by nibble value 0..15.
const KDF_HEX_ALPHABET: text = "0123456789abcdef"

# --- hex helpers -------------------------------------------------------------

# The nibble value of one hex character, or -1 when it is not a hex digit.
fn kdf_hex_nibble(c: text) -> i32
    let mut i: i32 = 0
    while i < 16 do
        if KDF_HEX_ALPHABET.substring(i, 1) == c then
            return i
        end if
        i = i + 1
    end while
    return -1
end fn

# Decode a lowercase hex string into bytes.  An odd-length or non-hex string is
# an error; the caller decides what a malformed stored key means.
pub fn kdf_hex_decode(hex_text: text) -> Result<array<u8>, text>
    let len = hex_text.length()
    if len % 2 != 0 then
        return Result.Error<array<u8>, text>("kdf: hex string has odd length")
    end if
    let byte_count = (len / 2) as i32
    let mut out = new_u8(byte_count, 0 as u8)
    let mut i: i32 = 0
    while i < byte_count do
        let hi_c = hex_text.substring(i * 2, 1)
        let lo_c = hex_text.substring(i * 2 + 1, 1)
        let hi = kdf_hex_nibble(hi_c)
        let lo = kdf_hex_nibble(lo_c)
        if hi < 0 or lo < 0 then
            return Result.Error<array<u8>, text>("kdf: invalid hex character")
        end if
        set_u8(out, i, ((hi * 16 + lo) as u8))
        i = i + 1
    end while
    return Result.Ok<array<u8>, text>(out)
end fn

# Encode bytes as lowercase hex.  (nil.std.security already has hex_encode for
# vec<u8>; this is the array<u8> form the KDF works in.)
fn kdf_hex_encode(data: array<u8>) -> text
    let mut out = ""
    let mut i: i32 = 0
    let len = nil::std::collections::length(data)
    while i < len do
        let b = get_u8(data, i) as i32
        out = out + KDF_HEX_ALPHABET.substring(b / 16, 1)
        out = out + KDF_HEX_ALPHABET.substring(b % 16, 1)
        i = i + 1
    end while
    return out
end fn

# --- HMAC-SHA256 (RFC 2104) --------------------------------------------------

# XOR two equal-length byte arrays, returning a new array.
fn kdf_xor(a: array<u8>, b: array<u8>) -> array<u8>
    let len = nil::std::collections::length(a)
    let mut out = new_u8(len, 0 as u8)
    let mut i: i32 = 0
    while i < len do
        set_u8(out, i, get_u8(a, i) ^ get_u8(b, i))
        i = i + 1
    end while
    return out
end fn

# Concatenate two byte arrays.
fn kdf_concat(a: array<u8>, b: array<u8>) -> array<u8>
    let la = nil::std::collections::length(a)
    let lb = nil::std::collections::length(b)
    let mut out = new_u8(la + lb, 0 as u8)
    let mut i: i32 = 0
    while i < la do
        set_u8(out, i, get_u8(a, i))
        i = i + 1
    end while
    let mut j: i32 = 0
    while j < lb do
        set_u8(out, la + j, get_u8(b, j))
        j = j + 1
    end while
    return out
end fn

# SHA-256 of a byte array, as a hex string.
fn kdf_sha256_hex_bytes(data: array<u8>) -> text
    let h = sha256_hex(data)
    if h.is_ok() then
        return h.unwrap()
    end if
    return ""
end fn

# Prepare the HMAC key: if it is longer than the block size, hash it down; then
# left-pad with zeros to exactly the block size.  Returns the padded key bytes.
fn kdf_hmac_pad_key(key: array<u8>) -> array<u8>
    let mut k = key
    if nil::std::collections::length(k) > KDF_SHA256_BLOCK then
        # Hash the long key down to 32 bytes, then back to an array.
        let hashed_hex = kdf_sha256_hex_bytes(k)
        let decoded = kdf_hex_decode(hashed_hex)
        if decoded.is_ok() then
            k = decoded.unwrap()
        end if
    end if
    let mut padded = new_u8(KDF_SHA256_BLOCK, 0 as u8)
    let kl = nil::std::collections::length(k)
    let mut i: i32 = 0
    while i < kl do
        set_u8(padded, i, get_u8(k, i))
        i = i + 1
    end while
    return padded
end fn

# HMAC-SHA256(key, message), both given as byte arrays, returned as a hex
# string.  HMAC(k, m) = H((k' ^ opad) || H((k' ^ ipad) || m)), where k' is the
# block-padded key, ipad = 0x36 repeated, opad = 0x5c repeated.
pub fn kdf_hmac_sha256_hex(key: array<u8>, message: array<u8>) -> text
    let padded = kdf_hmac_pad_key(key)
    # Build the ipad and opad blocks.
    let mut ipad_block = new_u8(KDF_SHA256_BLOCK, 0 as u8)
    let mut opad_block = new_u8(KDF_SHA256_BLOCK, 0 as u8)
    let mut i: i32 = 0
    while i < KDF_SHA256_BLOCK do
        set_u8(ipad_block, i, get_u8(padded, i) ^ (0x36 as u8))
        set_u8(opad_block, i, get_u8(padded, i) ^ (0x5c as u8))
        i = i + 1
    end while
    # Inner: H(ipad_block || message)
    let inner_input = kdf_concat(ipad_block, message)
    let inner_hex = kdf_sha256_hex_bytes(inner_input)
    let inner = kdf_hex_decode(inner_hex)
    if inner.is_error() then
        return ""
    end if
    # Outer: H(opad_block || inner)
    let outer_input = kdf_concat(opad_block, inner.unwrap())
    return kdf_sha256_hex_bytes(outer_input)
end fn


# The precomputed HMAC key schedule: the ipad and opad blocks derived from the
# block-padded key.  Computing these once and reusing them across many HMACs
# with the same key is the difference between a usable and an unusable PBKDF2
# in the interpreted VM — the pad-key rebuild and the ipad/opad XOR were the
# dominant per-iteration cost.
fn kdf_hmac_key_schedule(key: array<u8>) -> tuple<array<u8>, array<u8>>
    let padded = kdf_hmac_pad_key(key)
    let mut ipad_block = new_u8(KDF_SHA256_BLOCK, 0 as u8)
    let mut opad_block = new_u8(KDF_SHA256_BLOCK, 0 as u8)
    let mut i: i32 = 0
    while i < KDF_SHA256_BLOCK do
        set_u8(ipad_block, i, get_u8(padded, i) ^ (0x36 as u8))
        set_u8(opad_block, i, get_u8(padded, i) ^ (0x5c as u8))
        i = i + 1
    end while
    return (ipad_block, opad_block)
end fn

# HMAC-SHA256 with a precomputed key schedule.  Same result as kdf_hmac_sha256_hex
# for the same key and message, but the key schedule is passed in rather than
# rebuilt.  Returns the tag as a hex string.
fn kdf_hmac_with_schedule(ipad_block: array<u8>, opad_block: array<u8>, message: array<u8>) -> text
    let inner_input = kdf_concat(ipad_block, message)
    let inner_hex = kdf_sha256_hex_bytes(inner_input)
    let inner = kdf_hex_decode(inner_hex)
    if inner.is_error() then
        return ""
    end if
    let outer_input = kdf_concat(opad_block, inner.unwrap())
    return kdf_sha256_hex_bytes(outer_input)
end fn

# HMAC-SHA256 where the key and message are hex strings (the form the vault and
# the KDF callers use).  Returns the tag as a hex string.
pub fn kdf_hmac_sha256_hex_hex(key_hex: text, message_hex: text) -> text
    let key = kdf_hex_decode(key_hex)
    if key.is_error() then
        return ""
    end if
    let message = kdf_hex_decode(message_hex)
    if message.is_error() then
        return ""
    end if
    return kdf_hmac_sha256_hex(key.unwrap(), message.unwrap())
end fn

# --- PBKDF2-HMAC-SHA256 (RFC 8018) -------------------------------------------

# PBKDF2-HMAC-SHA256(passphrase, salt, iterations, key_length_bytes), all the
# passphrase and salt given as hex, the result as hex.  This turns a passphrase
# into the key that unwraps the vault's root key (exec-startkit decision
# record 0005).
#
#   F(P, S, c, dkLen) = T1 || T2 || ... || TdkLen/hlen
#   Ti = U1 ^ U2 ^ ... ^ Uc,  U1 = PRF(P, S || INT(i)),  U2 = PRF(P, U1), ...
#
# Iterations are bounded: a caller cannot ask for a million rounds and hang the
# tool.  The ceiling is high enough for a real passphrase schedule and low
# enough that a typo cannot wedge a build.
const KDF_PBKDF2_MAX_ITERATIONS: i32 = 1000000

pub fn kdf_pbkdf2_sha256_hex(passphrase_hex: text, salt_hex: text, iterations: i32, key_length: i32) -> Result<text, text>
    if iterations < 1 then
        return Result.Error<text, text>("kdf: pbkdf2 iterations must be at least 1")
    end if
    if iterations > KDF_PBKDF2_MAX_ITERATIONS then
        return Result.Error<text, text>("kdf: pbkdf2 iterations exceed the ceiling")
    end if
    if key_length < 1 then
        return Result.Error<text, text>("kdf: pbkdf2 key length must be at least 1")
    end if
    let passphrase = kdf_hex_decode(passphrase_hex)
    if passphrase.is_error() then
        return Result.Error<text, text>("kdf: pbkdf2 passphrase is not valid hex")
    end if
    let salt = kdf_hex_decode(salt_hex)
    if salt.is_error() then
        return Result.Error<text, text>("kdf: pbkdf2 salt is not valid hex")
    end if
    let p = passphrase.unwrap()
    let s = salt.unwrap()

    # The HMAC key schedule depends only on the passphrase, which is fixed for
    # the whole derivation.  Computing it once — rather than per iteration — is
    # the optimisation that makes PBKDF2 usable in the interpreted VM: the pad-
    # key rebuild and the ipad/opad XOR were the dominant per-iteration cost.
    let schedule = kdf_hmac_key_schedule(p)
    let ipad_block = schedule.0
    let opad_block = schedule.1

    # SHA-256 output is 32 bytes = 64 hex characters per block.
    let hlen = 32
    let blocks_needed = (key_length + hlen - 1) / hlen
    let mut okm_hex = ""
    let mut block_index: i32 = 1
    while block_index <= blocks_needed do
        # U1 = PRF(P, S || INT(block_index))
        let mut be = new_u8(4, 0 as u8)
        set_u8(be, 0, ((block_index >> 24) as u8))
        set_u8(be, 1, ((block_index >> 16) as u8))
        set_u8(be, 2, ((block_index >> 8) as u8))
        set_u8(be, 3, (block_index as u8))
        let block_input = kdf_concat(s, be)
        let mut u_hex = kdf_hmac_with_schedule(ipad_block, opad_block, block_input)
        let mut u = kdf_hex_decode(u_hex)
        if u.is_error() then
            return Result.Error<text, text>("kdf: pbkdf2 internal hex failure")
        end if
        # T = U1 ^ U2 ^ ... ^ Uc
        let mut t = u.unwrap()
        let mut iter: i32 = 1
        while iter < iterations do
            let u_bytes = kdf_hex_decode(u_hex)
            if u_bytes.is_error() then
                return Result.Error<text, text>("kdf: pbkdf2 internal hex failure")
            end if
            let next_hex = kdf_hmac_with_schedule(ipad_block, opad_block, u_bytes.unwrap())
            let next = kdf_hex_decode(next_hex)
            if next.is_error() then
                return Result.Error<text, text>("kdf: pbkdf2 internal hex failure")
            end if
            u_hex = next_hex
            t = kdf_xor(t, next.unwrap())
            iter = iter + 1
        end while
        okm_hex = okm_hex + kdf_hex_encode(t)
        block_index = block_index + 1
    end while
    # Trim to the requested key length (in hex characters: 2 per byte).
    let hex_len = key_length * 2
    if okm_hex.length() > hex_len then
        okm_hex = okm_hex.substring(0, hex_len)
    end if
    return Result.Ok<text, text>(okm_hex)
end fn

# --- HKDF-SHA256 (RFC 5869) --------------------------------------------------

# HKDF-Extract(salt, ikm) -> pseudorandom key (PRK), as hex.
#   PRK = HMAC-Hash(salt, ikm)
pub fn kdf_hkdf_extract_hex(salt_hex: text, ikm_hex: text) -> text
    # RFC 5869: if salt is not provided, it is a string of HashLen zeros.
    let mut salt = salt_hex
    if salt.length() == 0 then
        salt = ""
        let mut i: i32 = 0
        while i < 64 do
            salt = salt + "0"
            i = i + 1
        end while
    end if
    return kdf_hmac_sha256_hex_hex(salt, ikm_hex)
end fn

# HKDF-Expand(prk, info, length) -> output key material, as hex.
#   T(0) = empty; T(i) = HMAC-Hash(prk, T(i-1) || info || INT(i))
pub fn kdf_hkdf_expand_hex(prk_hex: text, info_hex: text, length: i32) -> Result<text, text>
    if length < 1 then
        return Result.Error<text, text>("kdf: hkdf expand length must be at least 1")
    end if
    # HashLen = 32 bytes = 64 hex chars; maximum output is 255*32 bytes.
    if length > 255 * 32 then
        return Result.Error<text, text>("kdf: hkdf expand length exceeds 255*HashLen")
    end if
    let prk = kdf_hex_decode(prk_hex)
    if prk.is_error() then
        return Result.Error<text, text>("kdf: hkdf prk is not valid hex")
    end if
    let info = kdf_hex_decode(info_hex)
    if info.is_error() then
        return Result.Error<text, text>("kdf: hkdf info is not valid hex")
    end if
    let mut okm_hex = ""
    let mut t_hex = ""
    let mut counter: i32 = 1
    let mut remaining = length
    while remaining > 0 do
        # T(i) = HMAC(prk, T(i-1) || info || INT(counter))
        let counter_bytes = new_u8(1, counter as u8)
        let mut material = kdf_concat(kdf_hex_decode(t_hex).unwrap_or(empty_array()), info.unwrap())
        material = kdf_concat(material, counter_bytes)
        let t = kdf_hmac_sha256_hex(prk.unwrap(), material)
        okm_hex = okm_hex + t
        t_hex = t
        counter = counter + 1
        remaining = remaining - 32
    end while
    let hex_len = length * 2
    if okm_hex.length() > hex_len then
        okm_hex = okm_hex.substring(0, hex_len)
    end if
    return Result.Ok<text, text>(okm_hex)
end fn

# An empty byte array, for the first HKDF expand iteration (T(0) = empty).
fn empty_array() -> array<u8>
    return new_u8(0, 0 as u8)
end fn

# HKDF(salt, ikm, info, length) -> output key material, as hex.  Extract then
# expand, the two-step construction of RFC 5869.  This derives a per-database
# key from the root key (exec-startkit decision record 0005).
pub fn kdf_hkdf_hex(salt_hex: text, ikm_hex: text, info_hex: text, length: i32) -> Result<text, text>
    let prk = kdf_hkdf_extract_hex(salt_hex, ikm_hex)
    return kdf_hkdf_expand_hex(prk, info_hex, length)
end fn

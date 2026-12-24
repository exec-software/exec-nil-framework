@pragma once
# =============================================================================
# nil.std.security — Poly1305 message authentication code (RFC 8439)
# =============================================================================
#
# A pure-Ny Poly1305.  No native dependency.  Poly1305 is a one-time-message
# authenticator: given a 32-byte one-time key and a message, it produces a
# 16-byte tag.  It is usually paired with ChaCha20 as a combined AEAD, where
# ChaCha20 generates the one-time key from a counter-0 block and Poly1305
# authenticates the ciphertext.
#
# The arithmetic is modular over p = 2^130 - 5.  Ny has no 128- or 130-bit
# integer, so the accumulator is held as five 26-bit limbs (base 2^26, 5 x 26 =
# 130 bits).  Every partial product of two 26-bit limbs fits comfortably in a
# u64, so the schoolbook multiply and the carry propagation stay in range.
# This is the same limb strategy the reference C implementations use.
#
# The algorithm, per RFC 8439 section 2.5:
#   r = key[0:16] (clamped), s = key[16:32]
#   acc = 0
#   for each 16-byte block:  acc = (acc + n) * r  mod p,  n = block + 2^(8*len)
#   tag = (acc + s) mod 2^128
#
# Reference: RFC 8439, "ChaCha20 and Poly1305 for IETF Protocols", section 2.5.
# =============================================================================

module nil.std.security

import nil.std.core
import nil.std.collections

# A 26-bit limb mask.  Each limb holds a value in [0, 2^26).
const POLY1305_LIMB_MASK: u64 = 0x3FFFFFF as u64

# Read a byte at an index, or zero when past the end.
fn poly1305_byte_at(bytes: vec<u8>, index: i32) -> u8
    match bytes.get(index)
        Option.Some(value) -> return value
        Option.None -> return 0 as u8
    end match
end fn

# Read limb i of a limb vector, or zero when out of range.
fn poly1305_limb(limbs: vec<u64>, index: i32) -> u64
    match limbs.get(index)
        Option.Some(value) -> return value
        Option.None -> return 0 as u64
    end match
end fn

# Load up to 8 little-endian bytes into a u64 (bits 0..63).
fn poly1305_load_le64(bytes: vec<u8>, offset: i32, count: i32) -> u64
    let mut value: u64 = 0 as u64
    let mut shift: u64 = 0 as u64
    let mut i: i32 = 0
    while i < count do
        let b = poly1305_byte_at(bytes, offset + i)
        value = value | ((b as u64) << shift)
        shift = shift + 8 as u64
        i = i + 1
    end while
    return value
end fn

# Split a 128-bit little-endian value (lo = bits 0..63, hi = bits 64..127) into
# five 26-bit limbs.  Used to load r and s.
fn poly1305_split128_to_limbs(lo: u64, hi: u64) -> vec<u64>
    let mut limbs: vec<u64> = vec<u64>.new()
    limbs.push(lo & POLY1305_LIMB_MASK)
    limbs.push((lo >> 26 as u64) & POLY1305_LIMB_MASK)
    limbs.push(((lo >> 52 as u64) | (hi << 12 as u64)) & POLY1305_LIMB_MASK)
    limbs.push((hi >> 14 as u64) & POLY1305_LIMB_MASK)
    limbs.push((hi >> 40 as u64) & POLY1305_LIMB_MASK)
    return limbs
end fn

# Load a message block (up to 17 bytes) plus its 2^(8*len) high bit into six
# 26-bit limbs (156 bits, enough for a 17-byte block's 137-bit value).  The
# block bytes are little-endian; the high bit is set at position 8*len.
fn poly1305_block_to_limbs(block: vec<u8>, length: i32) -> vec<u64>
    # Read the block bytes into lo (bits 0..63) and hi (bits 64..127), plus a
    # third u64 for bits 128..136 (only a 17-byte block reaches there).
    let lo = poly1305_load_le64(block, 0, 8)
    let mid_count = length - 8
    let mid = if mid_count > 0 then poly1305_load_le64(block, 8, 8) else 0
    # bits 128..136: for a 17-byte block, bytes 16 is at bit 128.
    let top = if length > 16 then (poly1305_byte_at(block, 16) as u64) else 0
    # Set the high bit at position 8*length.
    let bit = (length * 8) as u64
    let mut n_lo = lo
    let mut n_mid = mid
    let mut n_top = top
    if bit < 64 as u64 then
        n_lo = n_lo | ((1 as u64) << bit)
    elseif bit < 128 as u64 then
        n_mid = n_mid | ((1 as u64) << (bit - 64 as u64))
    else
        # bit >= 128: a 16-byte block sets bit 128 (n_top bit 0); a 17-byte
        # block sets bit 136 (n_top bit 8).  n_top holds bits 128..135, so the
        # position within n_top is bit - 128.
        n_top = n_top | ((1 as u64) << (bit - 128 as u64))
    end if
    # Decompose (n_top, n_mid, n_lo) into six 26-bit limbs.
    let mut limbs: vec<u64> = vec<u64>.new()
    limbs.push(n_lo & POLY1305_LIMB_MASK)
    limbs.push((n_lo >> 26 as u64) & POLY1305_LIMB_MASK)
    limbs.push(((n_lo >> 52 as u64) | (n_mid << 12 as u64)) & POLY1305_LIMB_MASK)
    limbs.push((n_mid >> 14 as u64) & POLY1305_LIMB_MASK)
    limbs.push(((n_mid >> 40 as u64) | (n_top << 24 as u64)) & POLY1305_LIMB_MASK)
    limbs.push(n_top >> 2 as u64)
    return limbs
end fn

# =============================================================================
# Accumulator arithmetic over five 26-bit limbs (mod p = 2^130 - 5)
# =============================================================================
#
# The accumulator is a vec<u64> of five limbs, each in [0, 2^26), and always
# reduced to be < p after every step.  A 26-bit times a 26-bit is at most 2^52;
# summing five of those for one output limb stays below 2^55, safely inside a
# u64, so no intermediate overflows.

# Add a six-limb block to the five-limb accumulator, exactly (no reduction),
# producing a six-limb sum.  The sum is at most 2^131 for our block sizes, which
# fits in six 26-bit limbs (156 bits).
fn poly1305_add_exact(acc: vec<u64>, block: vec<u64>) -> vec<u64>
    let mut carry: u64 = 0 as u64
    let mut result: vec<u64> = vec<u64>.new()
    let mut i: i32 = 0
    while i < 6 do
        let s = poly1305_limb(acc, i) + poly1305_limb(block, i) + carry
        result.push(s & POLY1305_LIMB_MASK)
        carry = s >> 26 as u64
        i = i + 1
    end while
    return result
end fn

# Reduce a six-limb value modulo p = 2^130 - 5 to five limbs < p.
#
# Limb 5 weighs 2^130, and 2^130 ≡ 5 (mod p), so limb 5 contributes 5 * limb5
# to limb 0.  Any carry out of limb 4 also weighs 2^130 and folds the same way.
# The fold can push limb 0 past 2^26, so we re-carry and, in the rare case of
# another overflow past limb 4, fold once more.
fn poly1305_reduce_mod_p(t: vec<u64>) -> vec<u64>
    let mut carry: u64 = 0 as u64
    let mut result: vec<u64> = vec<u64>.new()
    let mut i: i32 = 0
    while i < 5 do
        let s = poly1305_limb(t, i) + carry
        result.push(s & POLY1305_LIMB_MASK)
        carry = s >> 26 as u64
        i = i + 1
    end while
    # Fold the weight-2^130 parts (carry out of limb 4, and limb 5) into limb 0.
    let fold = carry + poly1305_limb(t, 5) * (5 as u64)
    let s0 = poly1305_limb(result, 0) + fold
    result.set(0, s0 & POLY1305_LIMB_MASK)
    let mut c: u64 = s0 >> 26 as u64
    # Propagate any carry upward through limbs 1..4.
    let mut idx: i32 = 1
    while c > 0 as u64 and idx < 5 do
        let s = poly1305_limb(result, idx) + c
        result.set(idx, s & POLY1305_LIMB_MASK)
        c = s >> 26 as u64
        idx = idx + 1
    end while
    # If we overflowed past limb 4, that weight is 2^130 ≡ 5; fold into limb 0.
    if c > 0 as u64 then
        let s0b = poly1305_limb(result, 0) + c * (5 as u64)
        result.set(0, s0b & POLY1305_LIMB_MASK)
        let c2 = s0b >> 26 as u64
        if c2 > 0 as u64 then
            let s1 = poly1305_limb(result, 1) + c2
            result.set(1, s1 & POLY1305_LIMB_MASK)
        end if
    end if
    return result
end fn

# Multiply the five-limb accumulator by the five-limb r, modulo p, returning
# five limbs < p.  Schoolbook multiply into ten product limbs, carry-propagate
# to eleven, then fold the high limbs back with the 2^130 ≡ 5 rule.
fn poly1305_mul_r_reduce(acc: vec<u64>, r: vec<u64>) -> vec<u64>
    # product[k] = sum over i+j==k of acc[i]*r[j], for k in 0..9.
    let mut product: vec<u64> = vec<u64>.new()
    let mut k: i32 = 0
    while k < 10 do
        let mut sum: u64 = 0 as u64
        let mut i: i32 = 0
        while i < 5 do
            let j = k - i
            if j >= 0 and j < 5 then
                sum = sum + poly1305_limb(acc, i) * poly1305_limb(r, j)
            end if
            i = i + 1
        end while
        product.push(sum)
        k = k + 1
    end while

    # Carry-propagate the ten product limbs into eleven normalized limbs.
    let mut wide: vec<u64> = vec<u64>.new()
    let mut carry: u64 = 0 as u64
    let mut idx: i32 = 0
    while idx < 10 do
        let value = poly1305_limb(product, idx) + carry
        wide.push(value & POLY1305_LIMB_MASK)
        carry = value >> 26 as u64
        idx = idx + 1
    end while
    wide.push(carry)  # limb 10

    # Fold limbs 5..10 into limbs 0..4.  Limb 5+k weighs 2^(26*(5+k)) ≡ 5 *
    # 2^(26*k), so it contributes 5 * wide[5+k] to limb k.  Limb 10 weighs
    # 2^260 = (2^130)^2 ≡ 5^2 = 25, so it contributes 25 * wide[10] to limb 0.
    let mut folded: vec<u64> = vec<u64>.new()
    let mut m: i32 = 0
    while m < 5 do
        let mut extra = poly1305_limb(wide, m + 5) * (5 as u64)
        if m == 0 then
            extra = extra + poly1305_limb(wide, 10) * (25 as u64)
        end if
        folded.push(poly1305_limb(wide, m) + extra)
        m = m + 1
    end while

    # Carry-propagate the five folded limbs (each may exceed 2^26) into five.
    let mut result: vec<u64> = vec<u64>.new()
    let mut carry2: u64 = 0 as u64
    let mut n: i32 = 0
    while n < 5 do
        let value = poly1305_limb(folded, n) + carry2
        result.push(value & POLY1305_LIMB_MASK)
        carry2 = value >> 26 as u64
        n = n + 1
    end while
    # The final carry weighs 2^130 ≡ 5; fold 5 * carry2 into limb 0 and re-carry.
    if carry2 > 0 as u64 then
        let l0 = poly1305_limb(result, 0) + carry2 * (5 as u64)
        result.set(0, l0 & POLY1305_LIMB_MASK)
        let over = l0 >> 26 as u64
        if over > 0 as u64 then
            let l1 = poly1305_limb(result, 1) + over
            result.set(1, l1 & POLY1305_LIMB_MASK)
            let over2 = l1 >> 26 as u64
            if over2 > 0 as u64 then
                let l2 = poly1305_limb(result, 2) + over2
                result.set(2, l2 & POLY1305_LIMB_MASK)
            end if
        end if
    end if
    return result
end fn

# =============================================================================
# The Poly1305 tag
# =============================================================================

# Compute the 16-byte Poly1305 tag for a message under a 32-byte one-time key.
#
# key must be exactly 32 bytes: the first 16 are r (clamped per RFC 8439), the
# last 16 are s.  Returns Result.Error when the key is the wrong size.
#
# The accumulator is reduced modulo p after every block, so it never grows past
# five limbs.  The final tag is (acc + s) mod 2^128 — a plain 128-bit
# truncation, NOT a further reduction modulo p.  (Reducing mod p here would fold
# bits at or above 2^130 with the *5 rule and corrupt the top of the tag.)
pub fn poly1305_tag(key: vec<u8>, message: vec<u8>) -> Result<vec<u8>, text>
    if key.length() != 32 then
        return Result.Error<vec<u8>, text>("poly1305: key must be exactly 32 bytes")
    end if

    # r = key[0:16], clamped.  s = key[16:32].
    let r_lo = poly1305_load_le64(key, 0, 8)
    let r_hi = poly1305_load_le64(key, 8, 8)
    # Clamp: clear the top 2 bits of bytes 3,7,11,15 and the bottom 2 bits of
    # the 4-bit groups, per RFC 8439 section 2.5.  Mask 0x0ffffffc0ffffffc on
    # the low half, 0x0ffffffc0fffffff on the high half.
    let r_clamped_lo = r_lo & (0xffffffc0fffffff as u64)
    let r_clamped_hi = r_hi & (0xffffffc0ffffffc as u64)
    let r = poly1305_split128_to_limbs(r_clamped_lo, r_clamped_hi)

    let s_lo = poly1305_load_le64(key, 16, 8)
    let s_hi = poly1305_load_le64(key, 24, 8)

    # The accumulator starts at zero: five zero limbs.
    let mut acc: vec<u64> = vec<u64>.new()
    acc.push(0 as u64)
    acc.push(0 as u64)
    acc.push(0 as u64)
    acc.push(0 as u64)
    acc.push(0 as u64)

    # Process the message in 16-byte blocks.
    let mut offset: i32 = 0
    while offset < message.length() do
        let remaining = message.length() - offset
        let block_len = if remaining < 16 then remaining else 16
        # Extract this block into its own vec<u8>.
        let mut block: vec<u8> = vec<u8>.new()
        let mut bi: i32 = 0
        while bi < block_len do
            block.push(poly1305_byte_at(message, offset + bi))
            bi = bi + 1
        end while
        let block_limbs = poly1305_block_to_limbs(block, block_len)
        let sum = poly1305_add_exact(acc, block_limbs)
        acc = poly1305_reduce_mod_p(sum)
        acc = poly1305_mul_r_reduce(acc, r)
        offset = offset + block_len
    end while

    # Finalize: tag = (acc + s) mod 2^128.  Add s into the accumulator (it is
    # at most 2^130 + 2^128, six limbs), then take the low 128 bits.
    let s_limbs = poly1305_split128_to_limbs(s_lo, s_hi)
    # Widen s to six limbs for the exact add.
    let mut s_six: vec<u64> = vec<u64>.new()
    let mut si: i32 = 0
    while si < 6 do
        s_six.push(poly1305_limb(s_limbs, si))
        si = si + 1
    end while
    let total = poly1305_add_exact(acc, s_six)
    # Reassemble the low 128 bits of `total` (limbs 0..4, but only bits 0..127)
    # and serialize as sixteen little-endian bytes.
    let mut tag: vec<u8> = vec<u8>.new()
    # limb 0 holds bits 0..25, limb 1 bits 26..51, limb 2 bits 52..77,
    # limb 3 bits 78..103, limb 4 bits 104..129.  We need bits 0..127.
    let l0 = poly1305_limb(total, 0)
    let l1 = poly1305_limb(total, 1)
    let l2 = poly1305_limb(total, 2)
    let l3 = poly1305_limb(total, 3)
    let l4 = poly1305_limb(total, 4)
    # Rebuild the low 128 bits as (lo, hi) u64 pair, then serialize.
    # bits 0..63 = l0 | (l1 << 26) | (l2 << 52)  [l2 contributes bits 52..63]
    # bits 64..127 = (l2 >> 12) | (l3 << 14) | (l4 << 40)  [l4 contributes bits 104..127]
    let out_lo = l0 | (l1 << 26 as u64) | (l2 << 52 as u64)
    let out_hi = (l2 >> 12 as u64) | (l3 << 14 as u64) | (l4 << 40 as u64)
    # Serialize out_lo then out_hi as little-endian bytes.
    let mut b: i32 = 0
    while b < 8 do
        tag.push((out_lo >> ((b * 8) as u64) & (0xFF as u64)) as u8)
        b = b + 1
    end while
    let mut b2: i32 = 0
    while b2 < 8 do
        tag.push((out_hi >> ((b2 * 8) as u64) & (0xFF as u64)) as u8)
        b2 = b2 + 1
    end while
    return Result.Ok<vec<u8>, text>(tag)
end fn


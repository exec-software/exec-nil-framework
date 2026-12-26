@pragma once
# =============================================================================
# ny.lang.security — Security Encoding Package
# =============================================================================
# Portable binary-to-text encoding APIs.
#
# Provides:
#   - Base64: portable encode and strict decode (base64.ny)
#   - Hex: portable lowercase encoding (encoding.ny)
#   - Random: cryptographically secure bytes, hex and bounded draws from the
#     operating system (random.ny). The only unpredictable source in the
#     standard library; nil.std.math is MINSTD and is not one.
#   - Keyring: key material handling (keyring.ny)
#   - ChaCha20: the RFC 8439 stream cipher, in pure Ny (chacha20.ny)
#   - Poly1305: the RFC 8439 one-time MAC, in pure Ny (poly1305.ny)
#   - ChaCha20-Poly1305: the RFC 8439 AEAD construction, in pure Ny
#     (chacha20_poly1305.ny)
#
# The three crypto primitives are checked against the vectors published in
# RFC 8439 by the `nil.crypto-vectors` test, not only against their own round
# trips. That distinction is load-bearing: the AEAD once round-tripped
# perfectly while disagreeing with every other implementation, because
# encrypt and decrypt shared one wrong mac_data construction. A round trip
# cannot see that; a published vector can.
#
# This header said "unbuilt hash and crypto design declarations are preserved
# under experimental/" while chacha20.ny, poly1305.ny, chacha20_poly1305.ny
# and keyring.ny sat beside it and were imported below. Unbuilt hash
# declarations do remain under experimental/, and their native shims are not
# ABI-safe Ny providers and do not enter nilstd or nillib.
#
# Cross-refs:
#   ny.lang.core — Result<T,E>, byte/u8 types
#   ny.lang.collections — vector-backed encoded byte values
# =============================================================================

package nil.std.security

import nil.std.security.base64
import nil.std.security.encoding
import nil.std.security.random

import nil.std.security.keyring
import nil.std.security.chacha20
import nil.std.security.poly1305
import nil.std.security.chacha20_poly1305
import nil.std.security.kdf

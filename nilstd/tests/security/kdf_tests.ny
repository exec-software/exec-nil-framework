@pragma once
# =============================================================================
# KDF conformance tests (HMAC-SHA256, PBKDF2, HKDF)
# =============================================================================
#
# Verifies the pure-Ny key-derivation layer in nil.std.security against the
# published vectors: HMAC-SHA256 (RFC 4231), PBKDF2-HMAC-SHA256 (hashlib
# reference), HKDF-SHA256 (RFC 5869).  Self-contained; no native dependency.
# =============================================================================

module nil.std.security

import nil.std.security
import nil.std.core
import nil.std.collections
import nil.std.text

# HMAC-SHA256, RFC 4231 test case 1: key = 0x0b x 20, data = "Hi There".
pub fn test_kdf_hmac_rfc4231_1() -> bool
    let key = kdf_hex_decode("0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b")
    if key.is_error() then
        println("[FAIL] kdf hmac1 key decode")
        return false
    end if
    let msg = kdf_hex_decode("4869205468657265")
    if msg.is_error() then
        println("[FAIL] kdf hmac1 msg decode")
        return false
    end if
    let tag = kdf_hmac_sha256_hex(key.unwrap(), msg.unwrap())
    let expected = "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7"
    if tag == expected then
        println("[pass] HMAC-SHA256 RFC 4231 case 1")
        return true
    else
        println("[FAIL] HMAC-SHA256 RFC 4231 case 1: " + tag)
        return false
    end if
end fn

# HMAC-SHA256, RFC 4231 test case 2: key = "Jefe", data = "what do ya want for nothing?".
pub fn test_kdf_hmac_rfc4231_2() -> bool
    let tag = kdf_hmac_sha256_hex_hex("4a656665", "7768617420646f2079612077616e7420666f72206e6f7468696e673f")
    let expected = "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"
    if tag == expected then
        println("[pass] HMAC-SHA256 RFC 4231 case 2")
        return true
    else
        println("[FAIL] HMAC-SHA256 RFC 4231 case 2: " + tag)
        return false
    end if
end fn

# RFC 4231 section 4.7 uses a 131-byte key. Retain the previous
# 80-byte hashlib case as a separate regression on the same message.
pub fn test_kdf_hmac_long_key() -> bool
    let mut key_hex = ""
    let mut i: i32 = 0
    while i < 80 do
        key_hex = key_hex + "aa"
        i = i + 1
    end while
    let msg_hex = "54657374205573696e67204c6172676572205468616e20426c6f636b2d53697a65204b6579202d2048617368204b6579204669727374"
    if kdf_hmac_sha256_hex_hex(key_hex, msg_hex) != "6953025ed96f0c09f80a96f78e6538dbe2e7b820e3dd970e7ddd39091b32352f" then
        println("[FAIL] HMAC-SHA256 80-byte regression")
        return false
    end if
    while i < 131 do
        key_hex = key_hex + "aa"
        i = i + 1
    end while
    let tag = kdf_hmac_sha256_hex_hex(key_hex, msg_hex)
    let expected = "60e431591ee0b67f0d8a26aacbf5b77f8e0bc6213728c5140546040f0ee37f54"
    if tag == expected then
        println("[pass] HMAC-SHA256 RFC 4231 case 6 (long key)")
        return true
    else
        println("[FAIL] HMAC-SHA256 RFC 4231 case 6: " + tag)
        return false
    end if
end fn

# RFC 7914 section 11, first PBKDF2-HMAC-SHA256 example (two output blocks).
pub fn test_kdf_pbkdf2_v1() -> bool
    let result = kdf_pbkdf2_sha256_hex("706173737764", "73616c74", 1, 64)
    if result.is_error() then
        println("[FAIL] kdf pbkdf2 v1 errored: " + result.unwrap_error())
        return false
    end if
    let expected = "55ac046e56e3089fec1691c22544b605f94185216dde0465e68b9d57c20dacbc" +
                   "49ca9cccf179b645991664b39d77ef317c71b845b1e30bd509112041d3a19783"
    if result.unwrap() == expected then
        println("[pass] PBKDF2-HMAC-SHA256 RFC 7914 section 11")
        return true
    else
        println("[FAIL] PBKDF2 v1: " + result.unwrap())
        return false
    end if
end fn

# HKDF-SHA256, RFC 5869 test case 1: extract then expand.
pub fn test_kdf_hkdf_rfc5869_1() -> bool
    let ikm = "0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b"
    let salt = "000102030405060708090a0b0c"
    let info = "f0f1f2f3f4f5f6f7f8f9"
    # Keep the original incremental input as a supplemental, non-RFC case.
    let supplemental = kdf_hkdf_hex(salt, "000102030405060708090a0b0c0d0e0f101112131415", info, 42)
    if supplemental.is_error() then
        println("[FAIL] HKDF incremental input errored")
        return false
    end if
    if supplemental.unwrap() != "17549b357089ac14572d4466381640cc27d6e2d88e06c83266de68c60ad55bfa1a68a49ea9c028819fce" then
        println("[FAIL] HKDF incremental input regression")
        return false
    end if
    # Extract: PRK
    let prk = kdf_hkdf_extract_hex(salt, ikm)
    let prk_expected = "077709362c2e32df0ddc3f0dc47bba6390b6c73bb50f9c3122ec844ad7c2b3e5"
    if prk != prk_expected then
        println("[FAIL] HKDF extract: " + prk)
        return false
    end if
    # Expand: 42 bytes
    let okm_result = kdf_hkdf_expand_hex(prk, info, 42)
    if okm_result.is_error() then
        println("[FAIL] HKDF expand errored: " + okm_result.unwrap_error())
        return false
    end if
    let okm_expected = "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865"
    if okm_result.unwrap() == okm_expected then
        println("[pass] HKDF-SHA256 RFC 5869 case 1")
        return true
    else
        println("[FAIL] HKDF expand: " + okm_result.unwrap())
        return false
    end if
end fn

pub fn test_kdf_stress_hmac_0() -> bool
    let tag = kdf_hmac_sha256_hex_hex("33992d3a3f22c21640ba6287afb38916f09f7d336bb89c9637cae6c95fd263dcae362676a92dd9915615f2b787adc6167850670a448e016c345cfdee88147684", "e6329b76fa0d5b2137f3ebb729bfca7198ecfb2df180a92d091c052b79afd16b14ef6ca116244f9e01615422856733e6c9f9")
    if tag == "f8709312359afc3d6f6f2368e89f1c4e28420163c4d709623e341976f5a18fb0" then
        return true
    else
        println("[FAIL] kdf hmac stress 0: " + tag)
        return false
    end if
end fn

pub fn test_kdf_stress_hmac_1() -> bool
    let tag = kdf_hmac_sha256_hex_hex("71", "41")
    if tag == "1c20f7bab5356397d44d010d0c182bd4476cdfab8651a82abcbb5fb85553c7eb" then
        return true
    else
        println("[FAIL] kdf hmac stress 1: " + tag)
        return false
    end if
end fn

pub fn test_kdf_stress_hmac_2() -> bool
    let tag = kdf_hmac_sha256_hex_hex("d3c3205af0b179ec0e21bdddb799c7bf269bf0681f181e244b2cfd2d6825ec35e18f51c57fcc3bd8411edbd25c2fad1280490295d50c5637606656d2cf66626ad05e88172ee109ec5fb8db66c5713a4f", "daa739a7b84f1bdfb0b85037c3cfb6acb63f624b70c0f514e1706bf6e84111804be8afdf52c97a8820eee5416ee14a68f7a8")
    if tag == "1b14496941dd84c9b46b73c1cfdb2fd88ae00b71c0c4ad372b32041857dfe584" then
        return true
    else
        println("[FAIL] kdf hmac stress 2: " + tag)
        return false
    end if
end fn

pub fn test_kdf_stress_hmac_3() -> bool
    let tag = kdf_hmac_sha256_hex_hex("4861adad9adcfc9eaab670316156e3325801aa5ab14bf6d931e4aaaa2bcaa342a86abec0ddb43b68dcdc58a866001c80883300854ff3acfabffd2a82c8ce71ee3443bfd9bd6a778f87a09ec4a1d4c39b", "c4")
    if tag == "eb97aa646bd1e4a6315521dff0d21d1e81e1b58796807cd6b4aa679b4203b727" then
        return true
    else
        println("[FAIL] kdf hmac stress 3: " + tag)
        return false
    end if
end fn

pub fn test_kdf_stress_hmac_4() -> bool
    let tag = kdf_hmac_sha256_hex_hex("bd05ff1ace4e139408f60e6a4c5ef88ea0f2b596934b31c119fdddcb6566ca2c", "43")
    if tag == "e7aa44b990a074de8bb3fc7e89170377881b7948e27afb28fc8e0cb9d4b9754e" then
        return true
    else
        println("[FAIL] kdf hmac stress 4: " + tag)
        return false
    end if
end fn

pub fn test_kdf_stress_hmac_5() -> bool
    let tag = kdf_hmac_sha256_hex_hex("20e021e672ded9b1b3636b8ff4b72d5c4035467692d8e3b3612fd3e9efff7a92e4a0e3ea79aa2bfa13883dff7585031d54cb7e1255a7bb0191ae8846a2039551", "69422a2296eb0c65090c57823a8ec14a")
    if tag == "56338301db91d1c24796d1b1fff4f320348e42b539b2f48bf51a42bc7b0af60d" then
        return true
    else
        println("[FAIL] kdf hmac stress 5: " + tag)
        return false
    end if
end fn

pub fn test_kdf_stress_hmac_6() -> bool
    let tag = kdf_hmac_sha256_hex_hex("0eb2c66a3ace301d7c2b4546a85d128f", "eb32c68f2cb35aa7f5d08814bead1db920d323268b1608c283a5612a5adec8b73b9d9bc2f79c2957c50de457cfa06f304e2d")
    if tag == "5e61a7b1b63c190494bd04c9baca205a5eaeca5d54a30a65364dd5345a861c84" then
        return true
    else
        println("[FAIL] kdf hmac stress 6: " + tag)
        return false
    end if
end fn

pub fn test_kdf_stress_hmac_7() -> bool
    let tag = kdf_hmac_sha256_hex_hex("7f", "a4")
    if tag == "fac8671034002db899512ec2c82a221017d8e1a23da8d3c061215614de56d65f" then
        return true
    else
        println("[FAIL] kdf hmac stress 7: " + tag)
        return false
    end if
end fn

pub fn test_kdf_stress_pbkdf2_8() -> bool
    let r = kdf_pbkdf2_sha256_hex("bbee033b60eaaecb18c8cbfd3c9171bbca9adfe314e0d129e0e3d62ac6715f40", "960b9565054cf22821f102e149cf8e4b", 100, 16)
    if r.is_error() then
        println("[FAIL] kdf pbkdf2 stress 8 errored")
        return false
    end if
    if r.unwrap() == "bf5863934a75803e67fad6eeeac653de" then
        return true
    else
        println("[FAIL] kdf pbkdf2 stress 8: " + r.unwrap())
        return false
    end if
end fn

pub fn test_kdf_stress_pbkdf2_9() -> bool
    let r = kdf_pbkdf2_sha256_hex("6dcd120a5a299bae51d855a953ced4f7", "60d0459c3a8c26b1", 1, 32)
    if r.is_error() then
        println("[FAIL] kdf pbkdf2 stress 9 errored")
        return false
    end if
    if r.unwrap() == "c8da991e55fc9010f24cb7fe5d5f62e5150fc22b12545087c74447a7229c64db" then
        return true
    else
        println("[FAIL] kdf pbkdf2 stress 9: " + r.unwrap())
        return false
    end if
end fn

pub fn test_kdf_stress_pbkdf2_10() -> bool
    let r = kdf_pbkdf2_sha256_hex("666b83b7e6c63a2c8668fd0d363da54229d791186f0190f107d63321e6f42ea1", "0ffde1412e94c36e2600eea4098065ef", 1000, 16)
    if r.is_error() then
        println("[FAIL] kdf pbkdf2 stress 10 errored")
        return false
    end if
    if r.unwrap() == "b2d751577b80f41563983449a9fdb3bf" then
        return true
    else
        println("[FAIL] kdf pbkdf2 stress 10: " + r.unwrap())
        return false
    end if
end fn

pub fn test_kdf_stress_pbkdf2_11() -> bool
    let r = kdf_pbkdf2_sha256_hex("963b576f", "7aea9c175e80283b", 1000, 16)
    if r.is_error() then
        println("[FAIL] kdf pbkdf2 stress 11 errored")
        return false
    end if
    if r.unwrap() == "1fd86a5c2f9075250ad0ce8e9dd40a28" then
        return true
    else
        println("[FAIL] kdf pbkdf2 stress 11: " + r.unwrap())
        return false
    end if
end fn

pub fn main() -> i32
    let mut all_ok = true
    if not test_kdf_hmac_rfc4231_1() then
        all_ok = false
    end if
    if not test_kdf_hmac_rfc4231_2() then
        all_ok = false
    end if
    if not test_kdf_hmac_long_key() then
        all_ok = false
    end if
    if not test_kdf_pbkdf2_v1() then
        all_ok = false
    end if
    if not test_kdf_hkdf_rfc5869_1() then
        all_ok = false
    end if
    if not test_kdf_stress_hmac_0() then
        all_ok = false
    end if
    if not test_kdf_stress_hmac_1() then
        all_ok = false
    end if
    if not test_kdf_stress_hmac_2() then
        all_ok = false
    end if
    if not test_kdf_stress_hmac_3() then
        all_ok = false
    end if
    if not test_kdf_stress_hmac_4() then
        all_ok = false
    end if
    if not test_kdf_stress_hmac_5() then
        all_ok = false
    end if
    if not test_kdf_stress_hmac_6() then
        all_ok = false
    end if
    if not test_kdf_stress_hmac_7() then
        all_ok = false
    end if
    if not test_kdf_stress_pbkdf2_8() then
        all_ok = false
    end if
    if not test_kdf_stress_pbkdf2_9() then
        all_ok = false
    end if
    if not test_kdf_stress_pbkdf2_10() then
        all_ok = false
    end if
    if not test_kdf_stress_pbkdf2_11() then
        all_ok = false
    end if
    if all_ok then
        println("all KDF tests passed")
        return 0
    else
        println("KDF tests FAILED")
        return 1
    end if
end fn

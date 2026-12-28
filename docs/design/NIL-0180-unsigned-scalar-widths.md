# NIL-0180: Unsigned scalar widths are first-class

**Status:** Implemented for `u8`, `u16`, `u32` and `u64` across the type
checker, VM and LLVM backend. Text formatting of a `u64` at or above 2^63 is
a known limit, recorded below.

**Scope:** Shared Ny/Matrix/Hivemind scalar semantics: the cast contract, the
arithmetic promotion ladder, and the widths the dynamic-type whitelist admits.
No change to literal inference, which stays with
[NIL-0007](NIL-0007-integer-literal-widths.md).

## Problem

The scalar type registry already named `u16`, `u32` and `u64`, but gated them
out of casts, promotion, arithmetic and text conversion. They were declared
and unreachable: a program could write the type and not use it.

That gap had a concrete cost. Cryptographic constructions are specified over
fixed-width unsigned words — ChaCha20 over `u32` with wrap-around addition,
SHA-2 over `u32` and `u64`, Poly1305 over masked limbs. Without usable
unsigned widths, every such implementation had to emulate the arithmetic on
`i64` with hand-written masking, or ship a native dependency for what is
otherwise expressible in the language. Both answers put the cipher somewhere
a reader cannot audit it.

## Decision

**The unsigned widths are supported cast targets, and a cast retains the low
N bits.** A value at or above the width wraps. It is not rejected, and it is
not sign-extended. `(-1) as u32` is `4294967295`; `300 as u8` is `44`.

**Arithmetic promotion follows one total ladder.** From widest to narrowest:

    f64  >  u64  >  i64  >  u32  >  i32  >  u16  >  u8

`f64` dominates. Otherwise the result is the widest signed type that can
represent both operands, and failing that the widest unsigned type. `u64` has
no wider signed type, so a `u64` operand forces `u64` rather than silently
narrowing to `i64`. The ladder is symmetric: branch order in a conditional
never decides the result's physical width. The implementation is
`promoted_scalar_join` in [the type checker](../../nilcompiler/src/type_checker.cpp).

**Arithmetic wraps at the declared width.** `65535 as u16` plus `1` is `0`.
`4294967295 as u32` plus `1` is `0`. `4000000000 as u32` plus `1000000000` is
`705032704`. This is the behaviour fixed-width cryptographic arithmetic
depends on, and the reason the rule is stated rather than inherited.

**The remaining widths stay refused.** `i8`, `i16`, `isize`, `usize`, `char`
and `f32` are not cast targets, and the refusal names the pair:
`Unsupported scalar cast from 'i32' to 'f32'`. Admitting them is a separate
decision; each needs its own answer for storage layout and ABI, and this
record does not pre-empt them.

## Compatibility and limits

Casting is not general wide-unsigned support. In particular:

- **A `u64` at or above 2^63 does not print its true magnitude.** The value
  arrives at `println` as a negative signed word, so `(-1) as u64` displays
  as `-1` rather than `18446744073709551615`. Arithmetic and casts on that
  value are correct; only its text form is wrong. Code that must display a
  high-bit `u64` should format it explicitly.
- Aggregate layouts, formatting helpers and conversion routines were not
  widened as a class. A width works where this record and its tests say so.
- `nilstd`'s own users of this surface are
  [ChaCha20](../../nilstd/src/security/chacha20.ny) and the
  [key-derivation layer](../../nilstd/src/security/kdf.ny), both pure Ny with
  no native cipher dependency. They are the practical evidence that the
  surface is sufficient, and the first thing to re-run when it changes.

## Verification

`ny.scalar-contract`, `ny.cast-contract`, `ny.tools.scalar-cast-contract`,
`ny.tools.scalar-arithmetic-contract`, `ny.tools.cast-identity-contract`,
`ny.tools.scalar-array-parity` and the matching `ny.routes.*` cases pin the
cast contract, the wrap behaviour and the refusal list across the source, NIL,
bundle and native boundaries. The crypto vector suites exercise the same
widths end to end against published test vectors.

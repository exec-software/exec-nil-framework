# NIL-0049: Unsigned scalar execution in Ny and Matrix

**Status** Implemented for scalar operations in the interpreter and LLVM.

## Problem

Ny could emit an unsigned cast that the native assembler rejected. This
stopped the standard library's hex formatting tests in both languages.
Unsigned words above the signed maximum also printed as negative values,
and division, comparisons and conversions could interpret the high bit as
a sign. Matrix exposed only the byte width.

## Decision

Keep the existing word representation and typed NIL instructions. Ny spells
the widths `u8`, `u16`, `u32` and `u64`. Matrix uses `override byte`,
`override unsigned short`, `override unsigned integer` and
`override unsigned long`. A bare `override unsigned` has no implied width.

Use one promotion order for arithmetic, comparisons and expression joins.
The first applicable type wins in the order `f64`, `f32`, `u64`, `i64`,
`u32`, `i32`, `u16`, `u8`. Shifts retain the left operand's width. Check
the full count before shifting. Unsigned right shift inserts zeroes.
Integer narrowing keeps the low bits. Division and remainder interpret
both operands at the resolved width and reject a zero divisor.

For ordered comparisons, flipping the high bit of both 64-bit words maps
unsigned order onto the existing signed comparison. To round a high
unsigned word to floating point, halve it, retain any discarded low bit
in the new low bit and scale the rounded result by two. This preserves
ties-to-even, including the first representable step above 2^63. Apply the
conversion before joining expression branches. Use typed `TO_STRING` for
unsigned text, including `println` of a full-width word.

## Tradeoffs

This keeps the NIL encoding stable and adds a few instructions for 64-bit
conversions. Native output that formats a full word needs the matching
runtime's `nyrt_text_u64` helper. Rebuild the tools and runtime together.
Already compiled expressions need recompiling to receive the new lowering.

[NIL-0235](NIL-0235-unsigned-array-routes.md) adds array storage for `u64`.
The pointer and foreign calling contracts are unchanged.
The existing checked floating-to-integer conversion still
requires a finite input in the signed 64-bit interval before narrowing.
Signed 8-bit and 16-bit casts remain unsupported.

## Verification

Build the compiler, interpreter, native runtime, assembler and linker with
LLVM enabled. Run the following in the build directory.

```sh
ctest --output-on-failure -R '^(ny[.]((routes|tools)[.]unsigned-scalars|routes[.](secure-hex|scalar-cast-u64)|scalar-contract)|native[.](shared-)?runtime-abi)'
```

The [Ny](../../tests/language/unsigned-scalars.ny) and
[Matrix](../../tests/language/unsigned-scalars-matrix.matrix) fixtures check
wrapping, shifts, division, remainder, high-bit comparisons, rounding and
decimal formatting. The Ny cases also cover `if`, `match` and `switch`
joins. Compare loose and bundled text and binary NIL, JIT, native executables
and the standalone assembler and linker. The
[scalar contract](../../tests/tools/scalar_contract.py) checks invalid counts,
zero divisors, unsupported widths and preservation of earlier output.

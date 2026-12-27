# NIL-0184: Qualify unsigned and signed cast behavior by execution route

- **Status:** Implemented in the route tests

## Context

NIL-0180 introduced unsigned casts in the type checker and virtual
machine. Two interpreter fixtures still expected the previous list of
supported types. One also treated a successful `u64` cast as an error.
The [loader tests](../../tests/nil_loader_tests.cpp) and the
[scalar contract](../../tests/tools/scalar_contract.py) already distinguish
unsigned conversion from rejection of unsupported signed widths.

## Decision

Exercise the following cases through textual NIL, binary NIL and both
interpreter bundle formats.

- Compile the [unsigned case](../../tests/language/scalar-cast-u64-interpreter.ny)
  with type checking enabled. Casting 4,294,967,297 to `u64` preserves the
  bit above the low 32 bits. Casting −1 to `u64` retains all 64 bits.
  Typed interpolation renders the unsigned magnitude 18,446,744,073,709,551,615.
  Casting that word back to `i64` yields −1. Require exit status zero,
  [exact output](../../tests/language/scalar-cast-u64-interpreter.stdout)
  and empty standard error.
- Use `--no-typecheck` for the
  [unsupported signed case](../../tests/language/scalar-cast-unsupported-i16.ny)
  so it reaches the virtual machine. Require exit status one, no standard
  output and the [exact diagnostic](../../tests/language/scalar-cast-unsupported-i16.runtime.stderr).
  Its supported-target list includes `u16`, `u32` and `u64`.

## Scope

This decision updates regression coverage. The scalar contract continues
to require rejection of `i16` during ordinary type checking. It also
checks that native lowering rejects unsupported casts, including `u64`,
while preserving an existing output file. Native support needs separate
qualification.

## Verification

Configure the framework with testing enabled, build the tools and run
`ctest --test-dir build --output-on-failure -R 'scalar-cast|scalar-contract'`.
The two interpreter fixtures preserve different exit codes and diagnostics.
The native rejection checks remain in the scalar contract.

# Ny examples

Ny is early-stage, and examples can become stale as the parser and backends
converge. This page therefore starts with the same minimal program used by the
CTest smoke path instead of presenting unverified standard-library APIs as
working examples.

## Hello from Ny

```ny
fn main() -> i32
    println("Hello from Ny")
    return 0
end fn
```

From the repository root, after running `./scripts/build-sdk.sh`:

```bash
sdk/nilcompiler --no-stdlib --no-bundle \
  --output hello.nil tests/smoke/hello.ny
sdk/nilinterpreter hello.nil
```

Expected program output:

```text
Hello from Ny
```

The checked-in source is [`tests/smoke/hello.ny`](../tests/smoke/hello.ny).

## Iterator items and default methods

The [Ny](traits/iterator.ny) and [Matrix](traits/iterator.matrix) programs
print the times a flashing beacon is on. The timeline yields milliseconds
and the beacon yields booleans. Both use the same [trait](../docs/language-reference/traits.md)
method `take` to read the current item and advance. The timeline overrides
the default stride of one with a 250 ms interval. Six samples starting at
125 ms print `125`, `625` and `1125` on separate lines.

## Shipping costs and effect limits

The [Ny](effects/shipping.ny) and [Matrix](effects/shipping.matrix)
examples calculate shipping charges in cents. An extra gram over the first
kilogram changes the charge from `500` to `625`. A reporting function
can print the quote. The calculator and its helpers cannot. Add a print
inside the helper to see the [effect checker](../docs/language-reference/effects.md)
trace the call from the calculator.

## Owned audio frames

The [Ny](ownership/branches.ny) and [Matrix](ownership/branches.matrix)
programs downmix a pair of samples. Bypass moves the frame and returns
the left sample (`20`). Mixing uses an exclusive view, then reads the
average (`30`) through a shared view. Only the second path reaches that
last borrow. Try `--no-branch-ownership` to see why the earlier rule
rejected the final read.

## Checked properties and calls

- **Seat reservations** in [Ny](proofs/reservations.ny) and
  [Matrix](proofs/reservations.matrix) check the same five guarantees, then
  exercise valid and oversized bookings.
- **Packet lengths** in [Ny](proofs/calls.ny) and [Matrix](proofs/calls.matrix)
  show how a caller proves two input requirements before subtracting a header.
  A 1,500-byte packet with a 20-byte header yields 1,480 payload bytes.
  A negative or oversized header yields zero.
- **Negative readings** in [Ny](proofs/scan.ny) and [Matrix](proofs/scan.matrix)
  scan for the first negative number. The compiler proves that each read is
  in bounds and the result is either the array length or the index of a
  negative number. The example tests which match comes first with two
  negative readings. That ordering is outside the proof. The three cases
  print indices `2`, `3` and `0` for a match, no match and an empty array.

See [compile-time properties](../docs/language-reference/properties.md)
for the Z3 build option and the commands to run the examples.

## Mixed-language project

[`projects/hello-mixed`](projects/hello-mixed/nil.project.nildata) contains a
Matrix entrypoint importing a Ny module. From the repository root with a built
SDK:

```sh
sdk/nilbuild run --project examples/projects/hello-mixed/nil.project.nildata
sdk/nilbuild run --project examples/projects/hello-mixed/nil.project.nildata --target native
```

Both print `Hello from Ny and Matrix`. See the
[project guide](../docs/tools/projects.md) for the manifest and analyzer policy.

## Function keyword fixture

The parser accepts both short and long function keywords in the development
fixture:

```ny
fn short_form()
    println("short form")
end fn

function long_form()
    println("long form")
end function
```

See [`tests/language/function-keywords.ny`](../tests/language/function-keywords.ny).
Files in `tests/language` are regression inputs, not a language-conformance
promise; some exercise parser/compiler behavior without being registered as
runtime tests.

## Application conformance suite

[`applications/`](applications/README.md) contains eight deterministic,
production-shaped programs covering control flow, recursion, arrays, structs,
traits, enums, generics, modules, manual memory, and `@ai_context` metadata.
Each application has exact output and exit contracts and runs through the
textual and binary interpreter paths, both bundle formats, LLVM JIT, and LLVM
AOT. Known native-backend gaps are explicit XFAILs rather than silent success.

## Larger experimental programs

`nilaix/examples` and the first-party trees under `packages` contain
larger UI, IDE, engine, and integration experiments. They are useful design and
compiler-development material, but they are not curated, supported examples and
may require native dependencies or unfinished language features.

For syntax beyond the smoke fixtures, consult the
[language reference](../docs/language-reference/lexical-structure.md) together
with current tests and compiler diagnostics. The reference includes intended
syntax that may not be implemented uniformly across all backends.

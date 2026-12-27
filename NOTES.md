# NIL Framework engineering notes

Ny and Matrix compile to one typed tree and stack-based NIL. A Matrix book
and a Ny module can appear in the same program. Both use the standard library,
`nilinterpreter` and the LLVM backend. The [notebook](notebook/README.md)
connects the implementation history to each component.

## Reading Matrix alongside Ny

A book name identifies a module below an include root. Dots become `::` in
NIL storage names and a hyphen in an identifier becomes an underscore. Matrix
folds ASCII case in its own references. Use the declaring spelling for Ny names
and for member access. To avoid a reserved word, prefer a descriptive compound
such as `read-file`. A value and its type cannot share a case-folded name.

A declaration follows `<modifiers> <name> <clauses> begin <kind> … end <kind>`.
Paragraphs, records, choices, classes, contracts, implementations, extensions
and tests share this structure. Arguments are checked by name before positional
lowering. Zero-argument calls use `with nothing`. A `say` statement takes one
value. Use `!!!` for line comments and `the length of values` or
`append x to values` for the compiler’s positional built-ins.

## Types, ownership and execution

- Use `number`, `floating`, `text`, `boolean` and `nothing` for ordinary
  declarations. Select a machine representation explicitly, as in
  `override integer` (i32), `override long` (i64), `override byte` (wrapping
  u8) or `override double` (f64). A conversion uses `becomes`. Give array
  literals an explicit element type when the inferred integer width differs
  from the destination. The entry paragraph returns `number` through the
  32-bit process entry contract.
- Allocation, borrowing and moving are statements. A loan is lexical and
  an exclusive writer excludes other loans. Owners and views have local
  scope. Raw pointer allocations need explicit release.
- A handler matches the exact concrete record, including module and generic
  arguments. An opaque catch-all binding can be re-raised. Cleanup runs on
  ordinary exits and can replace a pending transfer. Runtime safety failures
  remain fatal. See the [fault contract](notebook/design/fault-execution-contract.md).
- `apply W across I` is bounded fork/join. The recorded profile permits at
  most 1,048,576 inputs and requires a declared scalar-to-scalar worker.
  Validation covers emitted NIL. Global state, reference-bearing values,
  nested application, foreign calls, I/O, timing and fault propagation fall
  outside that worker profile.

## Reading older claims

The original notes predate several language changes. Later checkpoints added
[reference arrays and binary32](notebook/2026-11-26-language-library-hardening.md)
and [associated types and default methods](notebook/2026-12-21-rattle-and-nil.md).
For current syntax and limits, consult the [Matrix guide](matrix/README.md) and
[language reference](docs/README.md). A successful interpreter test
does not establish native support for indirect calls. Inline assembly has a
separate target-specific contract.

[Standard library implementation notes](https://github.com/exec-software/exec-nilf-std/blob/main/NOTES.md) ·
[Architecture decisions](docs/design/README.md)

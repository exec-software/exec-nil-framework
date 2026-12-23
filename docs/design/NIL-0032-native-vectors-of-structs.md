# NIL-0032: A vector of structs on the native route

- **Status:** Proposed; nothing shipped. The interpreted route already runs
  the programs below unchanged, so this is a backend capability rather than a
  language change.
- **Scope:** LLVM backend native struct layout, `nil.std.collections.vec`
- **Date:** 2026-12-22
- **Found by:** building `framework/nilcheck` in Ny and Matrix

## The gap

`vec<T>` does not lower through the LLVM backend when `T` is a struct. Any
struct, not a particular one:

```ny
struct Plain
    a: i32
    b: text
end struct

fn main() -> i32
    let mut v = vec_new<Plain>()
    v = vec_push(v, Plain { a: 1, b: "x" })
    println(vec_length(v))
    return 0
end fn
```

```
[NativeCodegen] native struct schema 'nil::std::collections::vec<vecstruct::Plain>'
field 'items' of type 'array<vecstruct::Plain>' has an unsupported native handle
layout
nilassembler: native lowering failed
```

The same program runs interpreted and prints `1`.

This was first met as `vec<Finding>` where `Finding` is a Matrix record, which
made it look like a cross-language problem. It is not. A two-field Ny struct
fails identically, so the boundary is `array<Struct>` inside `vec`, and the
language of the declaration is irrelevant.

## Why it matters more than it looks

`vec<T>` is the standard growable collection and a struct is the standard
aggregate. Together they are what an ordinary program is made of. The
restriction therefore does not bite at an exotic boundary; it bites at the
first function that wants to return a list of records, which in a tool that
reports findings is the main data path.

It is also not a restriction a program can work around locally. The
workarounds available are:

- Flatten the struct into parallel `vec`s of scalars. This is what the Lambda
  lattice does, for a different reason, and it is a real cost: the compiler
  stops checking that the columns agree. `check`-style validation then has to
  be written by hand.
- Flatten the records into one delimited `text`. Only correct when no field can
  contain the delimiter -- fine for a list of rule identifiers, wrong for a
  list of file paths.
- Keep the data out of any struct and recompute it where it is used. This is
  what `nilcheck` does for its path arguments; it works because argv is cheap
  to re-read, and would not work for anything expensive.
- Give up the native route.

Three of those four change the program's design to suit the backend.

## What is already supported

The refusal names the accepted field types: `i32`, `i64`, `bool`, `u8`, `f64`,
known enums, acyclic structs, `text`, scalar arrays, and
`ptr<i32/i64/bool/u8>`. So a struct may contain a struct, and a `vec` may
contain a scalar -- it is only the composition of the two that is refused.

That is the shape of the fix: the element type is already expressible as a
native struct, and `vec` already lowers. What is missing is a layout for an
array of them and the indexing arithmetic over it.

## Relationship to other records

This is the same family as NIL-0028 (`ptr<Struct>` and `array<Struct>` at
native boundaries) and is probably the same underlying work: both need a
settled native layout for an array of structs. NIL-0028 asks for it at a
foreign boundary, where the layout has to match a C ABI. This one asks for it
behind `vec`, where the layout is entirely the implementation's own choice and
no external party has to agree to it -- which suggests it is the easier half
and could land first.

## Suggested shape

Lower `array<Struct>` as a contiguous block of the already-supported native
struct layout, with `vec`'s existing length and capacity header unchanged.
Element access becomes a scaled index rather than a handle lookup. A struct
holding `text` already holds a pointer natively, so a struct array containing
`text` needs nothing further.

No syntax changes, and nothing to decide about keyword reuse: the declarations
above already compile and already run on the primary route. This is a backend
capability, so it does not need a language level under NIL-0030.

## Status of the thing that found it

`framework/nilcheck` builds and runs interpreted, which is the primary route,
and its native build stops here. It is not worked around in that tool: the
tool's README says plainly which route works and quotes this refusal, rather
than reshaping the reporting pipeline into parallel arrays to satisfy a
backend limitation that is expected to lift.

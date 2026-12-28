# NIL-0034: A vector field whose element is not a scalar, on the native route

- **Status** The original populated text and record field cases now pass on
  Linux x86-64. The measurements below describe the December 22 baseline.
- **Scope:** LLVM backend native struct layout, `nil.std.collections.vec`
- **Date:** 2026-12-22
- **Found by:** building `framework/nilcheck` in Ny and Matrix

## Current decision and verification

Keep the ordinary `vec<T>` layout and the existing collection API. Retain a
[regression with both fields](../../tests/language/vector-fields.ny) in the
route suite. It checks both lengths, the stored string and both fields of the
stored record. A length-only assertion could miss an element access failure.
This fixture establishes the supported example. It makes no guarantee about
a C ABI, arbitrary recursive elements or all of `nilcheck`.

Run `ctest --test-dir <build> -R '^ny[.]routes[.]vector-fields$' --output-on-failure`
with LLVM enabled for text and binary NIL, both bundles, JIT and native output.

## Original observations

A `vec<T>` **struct field** does not lower through the LLVM backend unless `T`
is a scalar. First met with `T` a struct, which is how this record was
originally written; it is broader than that, and the boundary turns out to sit
somewhere more useful than "structs".

Three measurements fix it exactly:

| Shape | Native |
| --- | --- |
| `vec<i32>` as a struct field | **lowers** — `array<i32>` is a scalar array |
| `vec<text>` as a struct field | **refused** |
| `vec<Struct>` as a struct field, or behind `vec`'s own `items` | **refused** |
| `vec<text>` as a parameter, local or return | **lowers, and runs** |

So it is not about structs and it is not about `vec`. It is about a struct
*field* whose type is a vector of anything the native field rule does not
already accept -- and that rule accepts scalars, `text` itself, and scalar
arrays, but not a vector of `text`.

The last row matters as much as the others: the same `vec<text>` that is
refused as a field is fine as a parameter and a return value, verified by
running a program that builds one, passes it, searches it and answers from it
on both routes with identical output. Whatever the field rule is protecting,
the value itself is representable.

### The original case

With `T` a struct:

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
fails identically, so the language of the declaration is irrelevant.

And with `T` as `text`, which is no struct at all:

```ny
struct Holder
    numbers: vec<i32>   # fine
    names: vec<text>    # refused
end struct
```

```
[NativeCodegen] native struct schema 'vectextfield::Holder' field 'names' has
unsupported or opaque type 'nil::std::collections::vec<String>'
```

A struct may therefore hold a vector of numbers and not a vector of names,
which is a line that falls in an awkward place: an arena of parallel integer
columns is expressible and the same arena with one column of identifiers is
not.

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

Lambda now carries a fifth, forced by the `vec<text>` row above: identity is
kept **outside** the document struct and passed alongside it, because a
`vec<text>` column cannot be a field while a `vec<text>` parameter can. That is
recorded in another repository -- exec-lambda, as
`docs/adr/0007-identity-travels-beside-the-lattice.md` -- and it is a backend
limitation wearing the costume of an architectural decision.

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

## Original nilcheck observation

`framework/nilcheck` builds and runs interpreted, which is the primary route,
and its native build stops here. It is not worked around in that tool: the
tool's README says plainly which route works and quotes this refusal, rather
than reshaping the reporting pipeline into parallel arrays to satisfy a
backend limitation that is expected to lift.

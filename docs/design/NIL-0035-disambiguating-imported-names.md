# NIL-0035: Disambiguating a name two modules both export

- **Status:** Proposed; nothing shipped. No program that compiles today would
  change, because such a program necessarily avoids the collision already.
- **Scope:** Name resolution for qualified calls and namespace aliases,
  collision diagnostics
- **Date:** 2026-12-22
- **Found by:** building `framework/nilcheck`, three times in one tool

## The gap

When two imported modules export the same name, the collision cannot be
resolved. There is no spelling that reaches the shadowed one.

```ny
import nil.std.collections   # length<T>(array<T>) -> i32
import nil.std.text          # length(text) -> i64

let width = length(line)
```

```
error: Could not infer generic type 'T' for function 'nil::std::collections::length'
```

The generic one wins, and then fails to infer, so the error does not even name
the real problem. A reader sees an inference failure and goes looking for a
missing type annotation that would not have helped.

Qualifying does not work. `nil.std.text.length(line)` is rejected:

```
error: unresolved variable 'nil' has no exact global storage identity
  = help: declare it locally or qualify a declared module global; enable type
    checking for imports
```

A namespace alias does not work either. `namespace t = nil.std.text` then
`t.length(line)` fails the same way, although the alias *does* resolve types:
`t.SomeRecord` is accepted as a type annotation while `t.some_function()` is
not. So the alias is half a feature, and the half that exists is the half that
was not needed.

## How often it comes up

Three times while writing one tool of about a thousand lines:

| Collision | Modules | Worked around with |
| --- | --- | --- |
| `length` | `collections`, `text` | the built-in method `s.len()` |
| `length` | `collections`, `text` | `replace_first` instead of `substring` |
| `size` | `io` (a file's size), `nildata` (a value's size) | walking `array_get` until `None` |

Each workaround is a different shape, which is the tell: there is no general
answer, so every collision is solved again from scratch.

The `s.len()` escape exists only because `text` has built-in methods. A
collision between two ordinary library modules has no equivalent, and
`nil.std.io.size` against `nil.std.nildata.size` is exactly that: both are
ordinary `pub fn`, neither is reachable when both are imported, and the
workaround cost a loop where a length would have done.

## Why the obvious answer is not enough

Selective import -- `import nil.std.text.{length}` -- picks a winner, but the
collisions above are between two modules a program needs *both* of. Picking
one just moves which call site breaks.

## Suggested shape

Make a qualified call resolve, with the same spelling that already resolves a
type:

```ny
namespace t = nil.std.text
let width = t.length(line)
```

The alias already carries the module identity -- it resolves `t.SomeRecord` --
so the information needed is present and the lookup is the part that is
missing. Making a call use the same path as a type would close this without
new syntax, without a keyword, and without changing any program that compiles
today, because every such program necessarily avoids the collision already.

A second, smaller improvement regardless of the above: when a name resolves to
one of several candidates, say so. The current message reports the consequence
("could not infer T") rather than the cause, and in the `size` case reports a
type mismatch against the wrong module's signature. Naming both candidates
would have turned three debugging sessions into three readings.

## Note on the standard library

`length` and `size` colliding is not itself a bug in those modules; the names
are right for each of them. Renaming either would be the wrong fix, and this
record does not propose one. `nilcheck`'s own `nil.std.io` additions were
named `directory_exists` and `create_directory_all` rather than `exists` and
`create_all` precisely because `nil.std.io` is one book and `exists` was
taken -- within one book a collision is at least a compile error at the
declaration. Across two imported books it is not.

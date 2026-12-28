# NIL-0035: Disambiguating a name two modules both export

- **Status:** Implemented for imported free functions in Ny and Matrix
- **Scope:** Function calls, function values and completion in both frontends
- **Date:** 2026-12-22, updated 2026-12-27
- **Found by:** building `framework/nilcheck`

## Problem

`nilcheck` needed both `nil.std.collections.length` and `nil.std.text.length`.
The checker could pick the generic collection function for a text argument
and report that it could not infer `T`. The same problem affected `size`
from `nil.std.io` and `nil.std.nildata`. Two functions with compatible
signatures were harder to spot because calling the wrong one could succeed.
Ordinary imports used the first match in a map. Two selective imports of
the same name overwrote one another.

## Decision

Resolve an unqualified function at its use. Lexical bindings and declarations
in the current module keep precedence. A selector for that name takes
precedence over whole-module and wildcard imports. Check all relevant
imports in the calling module, filter out inaccessible functions and follow
public re-exports back to the original declaration. Repeated paths to one
function count once.

When two distinct visible functions remain, report their qualified names
in stable order and suggest qualification or a single selector. Do this
before generic inference, including for function values and parallel workers.
The editor omits the ambiguous bare completion. Even `--no-typecheck` must
refuse to emit a program with an arbitrary target.

Importing both modules is fine. Existing syntax can name both functions in
one program. For example, Ny accepts these declarations and calls.

```ny
import nil.std.collections
import nil.std.text
namespace t = nil.std.text

fn main() -> i32
    println(t.length("hello"))
    println(nil::std::text::length("ok"))
    return 0
end fn
```

In Matrix, `read nil.std.text as words` makes the qualified spelling
`say words::length with "hello"` available. To choose a default for the
bare name, use `import nil.std.text::{length}` in Ny or
`read length from nil.std.text` in Matrix.

## Tradeoffs

Some programs that silently depended on import order now need to identify
the intended function. Identical signatures still require a choice. This
keeps name resolution independent of argument inference and introduces no
new overload rules. Globals, types and methods keep their own lookup rules.

For the existing library and tool callers, preserve the targets in their
previously emitted NIL. The byte-array helpers in `nil.std.security` use
`nil::std::collections::length`. The NILMarkup parser and the `nilcheck`
file walker use `nil::std::io::ends_with`.

## Verification

Run `ctest --test-dir build --output-on-failure -R '^(nil\.(imported-functions|module-alias|public-exports)|ny\.routes\.module-local-call-resolution)$'`.
The imported-function contract checks source and precompiled libraries,
reverses import order for both languages,
checks private functions, selectors, local shadowing, re-exports, completion
and the standard library collision, and runs qualified calls through the
interpreter, bundled executables and LLVM builds when enabled.

# Modules

Modules organize code into reusable units with their own namespace.

## Module Declaration

### Basic Module
```ny
module math.utils

# Functions in this module
pub fn add(a: i32, b: i32) -> i32
    return a + b
end fn

pub fn subtract(a: i32, b: i32) -> i32
    return a - b
end fn
```

### Private Functions
```ny
module secrets

fn internal_helper()
    # Only accessible within this module
    return
end fn

pub fn public_function()
    internal_helper()
    return
end fn
```

## Importing Modules

### When two modules export the same function

A local binding or a declaration in the current module takes precedence.
A named import selects a function ahead of whole-module and wildcard
imports. If two visible declarations still compete, the diagnostic lists
their qualified names when the function is used. Changing import order
has no effect. Several re-exports of the same declaration count once.

For example, use `nil::std::text::length("hello")` or select the bare name
with `import nil.std.text::{length}`. Matrix can use
`read length from nil.std.text`. See [NIL-0035](../design/NIL-0035-disambiguating-imported-names.md)
for aliases and mixed imports.

### Full Import
```ny
import math.utils

let result = math::utils::add(1, 2)
```

### Selective Import
```ny
import math.utils.{add, subtract}

let result = add(1, 2)
```

### Alias Import
```ny
import math.utils
namespace mu = math.utils

let result = mu::add(1, 2)
```

The alias is local to its declaring module and retains the original function's
identity, visibility, parameter types and generic arguments. It can name a
direct call or a function value. A Ny `namespace` alias does not load a module
by itself; keep the accompanying `import`. Matrix's `read math.utils as mu`
both loads the module and declares the alias. Source and binary libraries use
the same resolution rules, including legacy `ny.lang.*` standard-library names.

### Using Module Contents
```ny
use math.utils

# Can now use add directly
let result = add(1, 2)
```

## Qualified module names

```ny
module outer.inner

pub fn nested_function() -> i32
    return 42
end fn
```

## Module File Organization

Use an explicit module declaration for stable namespace identity. Source paths
help import discovery, but must not be confused with a variable's storage name.
A conventional layout is:

```
src/
├── main.ny           # module main
├── math.ny           # module math
└── math/
    ├── ops.ny        # module math.ops
    └── helpers.ny    # module math.helpers
```

## Package Declaration

A package groups related modules:

```ny
package my.application

pub use math.utils
pub use math.ops
```

## Re-exports

A module can expose selected public names and give a type a new public name.
For example, a delivery library could expose a generic record and a function
from its implementation module.

```ny
module delivery
pub use warehouse.{Parcel, select}
pub type Packet<T> = warehouse::Parcel<T>
```

A consumer can import just the entry point.

```ny
import delivery
let a = Packet<i32> { item: 42 }
let b: delivery::Parcel<i32> = a
println(delivery::select(b.item))
```

The equivalent Matrix library uses the same declarations.

```matrix
book delivery
cite Parcel, select from warehouse
public Packet of type T means warehouse::Parcel of T
```

| Intent | Ny | Matrix |
| --- | --- | --- |
| Forward all public names | `pub use warehouse` or `pub use warehouse::*` | `cite everything from warehouse` |
| Forward specific names | `pub use warehouse.{Parcel, select}` | `cite Parcel, select from warehouse` |
| Export a type under another name | `pub type Count = i64` | `public Count means number` |
| Import a public alias only | `import delivery::{Packet}` | `read Packet from delivery` |

A public alias is transparent. It preserves the original type, its fields,
and its generic constraints. It cannot expose a private record. For a new
nominal type, declare a record instead. A namespace alias such as
`namespace api = delivery` remains local. Use `api::Packet<i32>` to refer to
the public type through that alias.

Re-exports compose across modules. Reaching the same declaration along two
paths preserves one global variable or function. If different declarations
would share an exported name, select one explicitly. A private import remains
local. Use the declared module name for the export path. When distributing
binary libraries, include the libraries that supply the forwarded names.

For a standard example, `import prelude` in Ny or `read prelude` in Matrix
exposes the public declarations of `nil.std.core`, including `Option`, `Result`
and the generic alias `IoResult`. The compiler inserts no implicit imports.

## Visibility Modifiers

| Modifier | Description |
|----------|-------------|
| `pub` | Public - accessible from anywhere |
| `pub(crate)` | Parsed visibility form; crate-wide release guarantees are not established |
| (none) | Private - only within module |

## Module Initialization

Module-level variable initializers run in declaration order in the assembled
program. Imported modules cannot contain scratchpad statements.
An explicitly typed forward global can type-check, but reading it
before its initializer runs fails at runtime rather than returning an invented
zero value.

```ny
module initializer

let seed: i32 = 40
let answer: i32 = seed + 2

pub fn get_value() -> i32
    return answer
end fn
```

## Scratchpads

Use an explicit `main` for regular programs. For a small experiment,
put executable statements directly in one Ny or Matrix input file.
The ordinary compiler and build commands work unchanged. Each example
below prints `42` on a fresh run.

```ny
let mut visits: i32 = 40
visits = visits + 1
let answer = visits + 1
println(answer)
```

```matrix
variable visits is 40
set visits to visits plus 1
value answer is visits plus 1
say answer
```

The first assignment runs before `answer` is computed. Both names are
module globals available to helpers. Bindings inside blocks remain local.
The usual type, visibility and mutation rules apply. A declaration alone
does not create an entry. A scratch page can omit the Matrix book header.
Put any module header first.

In Hivemind, pass module state, imports and helper declarations to the
SDK builder. The block traces graph operations. A successful block
produces ordinary binary source, ready to compile or pass to `LiveBuffer`.

```python
from hive import scratchpad, show, state

visits = state("visits", "i32", 40)
with scratchpad(visits) as pad:
    visits.v = visits.v + 1
    show(visits.v + 1)
source = bytes(pad)
```

All three forms supply a zero-argument `main` returning `i32`. Falling
through returns zero. Use `return 7`, `give 7` or `ret(7)` for an explicit
status. A program can have only one entry. The compiler rejects loose
statements in imported pages or library builds and diagnoses competing
entries with `NIL0005`. Put reusable declarations in a separate module.

On a live rerun these examples print `43`. The initial `visits` binding
is created at startup. Compatible module state survives edits. Ny and
Matrix initializers after the first executable statement run whenever
execution reaches them, so `answer` is recomputed. Freezing a live
buffer saves the accepted source. Running it in a new VM starts at `40`.

On a POSIX live host, pass `stdout_limit=256` to `LiveBuffer` to read
the printed result directly from `frame = live.wait()`. Check
`frame["stdout_truncated"]` before decoding `frame["stdout"]`.
`frame["stdout_bytes"]` is the full byte count for that interval.
A rerun returns a new frame with its own output. See
[live output capture](../design/NIL-0242-live-stdout.md).

## Module globals

Globals belong to their declared module. Same-spelled globals in different
modules have distinct `module::name` storage identities through textual and
binary NIL, interpreter/bundles, and native compilation. Use `pub` to expose
them and `::` for an explicit qualified reference:

```ny
module settings
pub let mut level: i32 = 1

module client
let level: i32 = 99

fn main() -> i32
    settings::level = 3
    println(settings::level)
    println(level)
    return 0
end fn
```

Named/glob imports and namespace aliases resolve to the same declared storage.
Lexical locals shadow those names. Two imports exposing different globals with
the same name are ambiguous unless qualified; private globals and immutable
assignments reject. A duplicate declaration in the same module also rejects.
Generic functions and methods retain their declaring module when specialized.

Aggregate globals still use the interpreted representation only. These namespace
rules do not establish native separate compilation or a stable foreign ABI.

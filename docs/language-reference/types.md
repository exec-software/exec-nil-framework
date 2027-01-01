# Types

Ny checks source types before generating NIL. Type names recognized by the
parser are not, by themselves, a promise that every execution route implements
their storage, arithmetic, or foreign ABI. This page describes the current
scalar contract; the release profile remains a separate qualification decision.

## Scalar values

| Type | Current scalar contract |
| --- | --- |
| `i32` / `int` | Signed 32-bit integer |
| `i64` | Signed 64-bit integer |
| `u8` | Unsigned byte |
| `u16`, `u32`, `u64` | Unsigned 16-, 32- and 64-bit integers |
| `f32` | IEEE binary32 floating point, rounded at typed boundaries and after each operation |
| `f64` | Double-precision floating point |
| `bool` / `boolean` / `flag` | `true` / `yes` or `false` / `no`; not an arithmetic operand |
| `anything` | Initialized dynamic value with a checked concrete type |
| `text` / `String` | Text value; not an integer or pointer |
| `void` | No result from a function |

The VM and the LLVM backend both support explicit numeric casts to `u16`,
`u32`, `u64` and `f32`. A word above the signed maximum prints as the
unsigned value it holds, so `println((-1) as u64)` prints
`18446744073709551615`; see [NIL-0049](../design/NIL-0049-unsigned-scalars.md).
Native arithmetic for the wider unsigned types remains unsupported, and a
cast to `i8` or `i16` fails
during type checking. Do not read a spelling's acceptance in a declaration as
evidence of supported arithmetic or layout: `char`, storage, general
references and foreign layouts each need independent qualification.

Decimal integer literals infer `i32` when representable, otherwise `i64`.
Negated literal boundaries include `-2147483648` (`i32`) and
`-9223372036854775808` (`i64`). Values outside signed 64-bit range are source
errors. Floating literals infer `f64`.

Hexadecimal values through `0xFFFFFFFF` retain `i32` mask semantics; larger
supported values infer `i64`. Positive values above `0x7FFFFFFFFFFFFFFF` are
rejected; negated `0x8000000000000000` can represent the signed minimum.
Use explicit types or casts when width matters:

```ny
let count: i64 = 10000000000
let byte: u8 = 255 as u8
let fraction: f64 = 0.5
```

An outer `i64` destination or parameter does not widen arithmetic inside its
initializer or argument. Bind or cast an operand before that arithmetic:
`(2147483647 as i64) + 1` is `2147483648`, while `2147483647 + 1` wraps at
`i32` before assignment. See [NIL-0007](../design/NIL-0007-integer-literal-widths.md)
for literal ranges, hexadecimal compatibility and the boundary between literal
inference and contextual typing.

### Arithmetic and conversions

Integer addition, subtraction, multiplication, and unary negation wrap at the
resolved width. Mixed arithmetic promotes in the order `f64`, `f32`, `u64`, `i64`,
`u32`, `i32`, `u16`, `u8`. Shifts use the left operand's width and reject negative counts or counts
greater than or equal to that width. Signed right shifts preserve the sign;
unsigned right shifts insert zeroes. Bitwise operators require integer operands.

Integer division truncates toward zero. Division and remainder reject zero
divisors and signed minimum divided by minus one. These checks prevent host
undefined behavior; they are not recoverable Ny exceptions.

`as` supports scalar targets `bool`, `i32`, `i64`, `u8`, `u16`, `u32`, `u64`, `f32`
and `f64`. See [NIL-0049](../design/NIL-0049-unsigned-scalars.md) for the
scalar execution contract and its limits. Converting an unsigned integer
to `text` preserves all decimal digits. For example, `((-1) as u64) as text`
produces `"18446744073709551615"`.

- Numeric-to-boolean conversion accepts only `0` and `1` (including `0.0`,
  `-0.0`, and `1.0`). Other numbers, NaN, and infinity are errors.
- Integer narrowing keeps the low bits. `i32` interprets them as signed.
  Unsigned casts retain the low 8, 16, 32 or 64 bits of the integer word.
  For example, `(-1) as u32` gives `4294967295`.
- Floating-to-integer conversion first requires a finite value in
  `[-2^63, 2^63)`, truncates toward zero to `i64`, then narrows if requested.
  Out-of-range values and NaN fail; they are not silently clamped.

`f32` conversion rounds to nearest, ties to even. Widening to `f64` is exact;
narrowing overflow produces signed infinity, and underflow preserves signed zero.
NaNs are canonicalized without preserving payload or sign. Integer-to-`f32`
conversion rounds directly, avoiding an intermediate `f64` rounding. Typed
initializers, assignments, arguments, returns and array/aggregate stores apply
the destination conversion. Arithmetic first converts operands to the promoted
type, then rounds each `f32` result; an outer `f64` destination cannot recover
precision already lost in an inner `f32` expression. Division and remainder by
zero retain the existing runtime error contract.

Native arrays physically store four bytes per `f32` element. Interpreter arrays,
ordinary calls and aggregate fields use a widened carrier containing the exact
binary32 value; this is not a foreign C `float` ABI. Raw `ptr<f32>`, scalar
binding references, parallel-map workers and expanded query profiles remain
separate unsupported boundaries.
Matrix spells this width `override single`; its default `floating` remains `f64`.
The paired scalar/array `f32` fixtures specify these behaviors across execution
routes, including generic calls, dynamic boxes and signed-zero preservation.

See the executable `scalar-arithmetic-contract.ny` and
`scalar-cast-contract.ny` fixtures in `tests/language/` for boundary examples.

The interpreted routes also support explicit text conversions:

- Text to integer requires a complete signed decimal `i64`, then applies the
  same narrowing rules for `i32` and unsigned targets.
- Text to `f64` requires a complete finite number. Whitespace, trailing junk,
  overflow, and nonfinite values are rejected. Text to `f32` uses that finite
  binary64 parser, then applies binary32 rounding; it may overflow to infinity
  at the narrower width.
- Text to `bool` accepts case-insensitive `true`, `1`, `yes`, `on`, `false`,
  `0`, `no`, or `off`; other text is an error, not truthiness.
- Scalar to text retains decimal integer formatting, `0`/`1` for booleans,
  and six fractional digits for `f32` and `f64`.

Native ordinary `as` supports the same text-to-boolean spellings and rejects
unrecognized text. Other text/scalar casts remain unavailable on the native
route and are rejected explicitly. Exact, statically checked identity casts
preserve values such as
`ptr<i32>` or a concrete struct; they do not reinterpret storage. Changing a
pointer element type, converting integers to pointers, changing nominal types,
or erasing/recovering types through `any` is rejected.

## Dynamic values

Use `anything` when a binding must hold different concrete types at runtime:

```ny
import nil.std.core.*

let mut value: anything = 42
let original = value
value = "ready"
let label: Option<text> = try_as<text>(value)
let count: i32 = original as i32
```

The equivalent Matrix declaration is `variable value as anything is 42`.
`anything-is of text with value` checks its type, and `value becomes text`
extracts it. Extraction requires the exact canonical type; it does not convert
between text and numbers. Use the conversion library after extraction when that
is needed. A checked extraction reports both types on mismatch; `try-as` returns
`Option.None` instead.

An `anything` declaration requires an initial value. Use `Option<anything>` for
an absent value. Ownership and borrowed-reference restrictions remain enforced;
boxing a raw pointer does not make its lifetime automatic. Static type aliases
and inferred bindings still have one compile-time type.

See [NIL-0023](../design/NIL-0023-dynamic-values-and-booleans.md) for the storage
contract and current backend limits.

## Arrays and pointers

The current array literal is a dynamic `array<T>`, not `array<T, N>`:

```ny
let values: array<i32> = [1, 2, 3]
println(values[0])
values[1] = 7
```

Inferred integer arrays containing both `i32` and `i64` elements use `i64`
regardless of element order. For example, `[1, 2147483648]` and
`[2147483648, 1]` both infer `array<i64>`. This also applies to typed variable
elements. Array types remain invariant: an `array<i64>` cannot be passed as
`array<i32>` through an implicit element conversion.

`values.capacity()` returns the number of reserved element slots as `i32`.
`values.reserve(minimum)` accepts an `i32`, `i64` or `u8` minimum from zero
through 2,147,483,647. Reservation does not construct elements, change `len()`
or replace the shared array handle; aliases observe the same capacity. The
runtime may reserve more than requested. A smaller request does not shrink
storage. Invalid ranges and allocation failures fail without changing existing
contents. These methods are available on interpreted arrays and on the native
array element layouts listed below.

Typed pointers use `ptr<T>`. Allocation and deallocation are explicit:

```ny
let values = allocate<i32>(2)
values[0] = 40
values[1] = 2
println(values[0] + values[1])
deallocate(values)
```

Do not infer an ownership or borrowing guarantee from this syntax. Pointer,
array, tuple, and native-call layouts have narrower contracts than a general
C-compatible ABI. Standard-library collections are separate APIs, not an
implied built-in map literal or interchangeable `vec<T>` syntax.

Native array elements include `i32`, `i64`, `u8`, `bool`, `f32`, `f64`, NUL-free text,
`anything`, supported structural tuples, concrete non-class records, enum values
and finite nested arrays, classes and exact `ref<Record>` / `ref<Class>`
handles. Element types remain exact and invariant, including nominal generic
arguments and nested array rank. Scalar out-of-range reads keep their defaults;
tuple, record, class, reference, enum, nested-array and `anything` reads fail
when out of bounds or uninitialized. Valid-value out-of-range writes do nothing.
`push` requires a compatible element and preserves aliases when the descriptor
grows. Use an explicit cast before pushing an integer into `array<f64>`;
storage does not reinterpret its bits.

Tuple slots remain immutable, while record elements retain shared mutable
identity. Enum values retain their variant when a slot is replaced; contained
record/array handles remain shared. Nested arrays may be jagged and share child
handles, including after an outer slot is replaced. Empty nested literals take
their type from a checked destination. See the [tuple reference](tuples.md) and
[checked arrays](../standard-library/index.md#checked-arrays). Fresh class-array
literals can insert checked element upcasts to their declared ancestor type;
existing `array<Derived>` values cannot become `array<Base>`, and
`ref<Derived>` cannot become `ref<Base>`. Reference elements alias objects, not
variable binding cells. Raw `ptr<f32>`/`ptr<f64>`/`ptr<text>` remain
outside this native subset.

## Checked integer ranges

If an object can hold at most 4096 bytes, represent its length with a
distinct record. Both endpoints are inclusive. A function that takes
`ObjectLength` can rely on this check at construction.

```ny
import nil.std.core

@range(0, 4096, "try_length")
struct ObjectLength
    amount: i64
end struct

fn inspect_size(candidate: i64) -> void
    match try_length(candidate)
        Option.Some(length) -> println(length.amount)
        Option.None -> println("outside range")
    end match
end fn

fn main() -> i32
    let empty = ObjectLength { amount: 0 }
    println(empty.amount)
    inspect_size(-1)
    inspect_size(4096)
    inspect_size(4097)
    return 0
end fn
```

This prints `0`, `outside range`, `4096` and `outside range` on separate
lines. The compiler accepts `ObjectLength(4096)` and rejects
`ObjectLength(4097)` before execution. The same checks apply through a
type alias. A different record with the same bounds is a different type.

The third argument generates `try_length(candidate: i64) -> Option<ObjectLength>`.
It has the record's visibility and evaluates the argument once. Import
`nil.std.core` or `nil.std.core.option` for Option. Choose a non-reserved
name starting with a lowercase ASCII letter, followed by lowercase letters,
digits or underscores, up to 63 characters total. Omit the name for
literal-only construction, which has no standard library dependency.

In Matrix, use a record with one `number` field. A Matrix consumer can also
read the public record and helper from a Ny module.

```matrix
book sizes
read everything from nil.std.core

note range with 0, 4096, "try_length"
public ObjectLength begin record
    field amount as number
end record

inspect-size receives candidate as number begin paragraph
    consider try_length with candidate
        when Option.Some holding size then say size.amount
        when Option.None then say "outside range"
    end consider
end paragraph
```

Hivemind authors can attach the same metadata to a record in a unit
that imports `nil.std.core`.

```python
from hive import annotation, record
from hive.hvb import decorate

length = decorate(record("ObjectLength", amount="i64"),
                  annotation("range", 0, 4096, "try_length"))
```

Use one range per non-generic, module-level record with exactly one
`i64` field. Bounds are signed decimal integers. Direct construction
accepts a decimal integer literal or an immutable local initialized
from a known integer constant. Use the helper for a calculation, a
function parameter or data read from a file. Reading the field gives
an ordinary integer. To change the length, replace the whole record
with another checked value. Field writes and uninitialized storage
are rejected.

These checks run by default without a proof solver. The
[compiler switch](../tools/index.md#language-feature-switches)
`--no-refinements` rejects range declarations, including imported
ones. This feature covers closed integer intervals. Use
[proof contracts](properties.md) for relationships between values.

## Structs and generic enums

Struct literals use braces and named fields:

```ny
struct Point
    x: i64
    y: i64
end struct

fn main() -> i32
    let point = Point { x: 1, y: 2 }
    println(point.x)
    return 0
end fn
```

Field default initializers in struct or class declarations are not implemented
and are rejected. Initialize fields explicitly in construction expressions;
a declaration such as `value: i32 = 37` must not be mistaken for a working
default.

Native nested structs and `ref<Struct>` use the same shared object-handle
behavior as the interpreter. Updating an object through a field or reference
is visible through its other aliases. This is not by-value C struct layout,
automatic ownership, or Rust-style borrowing. Finite recursive nominal schemas
use these same handles. Construct valid values through empty arrays or terminating
enum variants before adding back-references; a required field cannot be read or
escape construction while uninitialized. Native collection follows reachable
cycles. This does not expand the checkpoint contract for direct cyclic aggregates.
Outside an explicit binding-reference call argument, source
`ref value` accepts only a local or
parameter with a nominal struct/class type (including a concrete generic
struct). It creates an alias to that object, not to the variable's storage:
rebinding the original local does not redirect an existing reference.

Use `alias.field` and `alias.method()` directly. Explicit `*alias` reads/writes
are rejected for `ref<T>`; dereference syntax belongs to raw `ptr<T>` operations.
General scalar, array, enum, function, raw-pointer, erased `any`, nested-reference,
global and temporary/field-expression reference creation fail semantic
checking. Emitted reference operations still require proof with `--no-typecheck`;
diagnostic continuation cannot generate the unsupported operation. Uninstantiated
generic bodies may not reach generation. Declaration-only `ref<T>` types and
generic constraints do not imply an executable borrow/lifetime contract.

[Reference parameters](functions.md#reference-parameters) provide a separate
scalar/text calling convention: `fn update(ref amount: i64)` accepts an explicit
`update(ref total)` argument naming an exactly typed mutable local or parameter.
The callee reads and writes the caller's binding, and can forward it during the
synchronous call. This mode does not introduce first-class `ref<i64>` values:
the reference cannot be stored, returned, or captured. Existing `ref<Struct>`
object identity and rebinding behavior are unchanged.

`reference` is an alias for `ref` in Ny, including `reference<Struct>` types,
`reference value` expressions, and reference parameter declarations. Matrix
likewise accepts `ref` for `reference`, retaining its `ref to Record` type and
`ref to value` expression grammar.

### Classes

Non-generic concrete classes support instance methods, inherited fields and
methods, and checked overrides on the interpreted and native routes:

```ny
class Counter
    value: i32
    pub virtual fn read(self) -> i32
        return self.value
    end fn
end class

class OffsetCounter inherits Counter
    offset: i32
    pub override fn read(self) -> i32
        return self.value + self.offset
    end fn
end class

fn main() -> i32
    let counter = OffsetCounter { value: 40, offset: 2 }
    println(counter.read())
    return 0
end fn
```

Every construction must initialize every inherited and local field exactly
once with a compatible type. Fields currently have public access; method
visibility is separate: `pub` methods may be called by consumers, while
unmarked methods may only be called from the declaring class. Calls require
an explicit first `self` parameter and validate argument count and types.
An explicit `self: ref<Self>` requires a matching reference receiver.
Scalar method arguments retain the declared parameter representation, including
signed 32-bit narrowing for `i32`. Use explicit casts for integer arguments to
`f64` or `u8`; class calls do not add implicit conversions to the source type
compatibility rules. Handles and text are not implicitly converted to scalar
arguments. Variadic class method execution is rejected.

Plain class values support checked ancestor views at explicit typed boundaries.
An ancestor view preserves dynamic identity and shared field storage. Virtual
calls, including calls on `self` inside an inherited helper, select the dynamic
override. Nonvirtual methods retain their declaring-owner body and scope.
Methods can alias, pass or return `self` according to its owner type. See
[classes and dispatch](classes.md) for the exact conversion and receiver rules.

Module-qualified class names remain distinct in textual and binary NIL.
Inheritance cycles, duplicate or ambiguous fields, ambiguous inherited
methods, incompatible overrides, reduced public visibility, and hiding a
non-virtual inherited method are rejected. These checks do not establish a
foreign virtual-table ABI, ownership/borrowing guarantees, or automatic destructors.

Abstract obligations use the nearest declaration: an abstract override removes
an older concrete implementation, and a concrete descendant must supply a new
matching implementation. A class with its own abstract method must also be
declared `abstract`. An abstract class may define a concrete helper that calls
an abstract method on `self`. Concrete helpers are emitted once for their
declaring owner; abstract method declarations have no executable body.
Abstract-typed values may be passed and stored, and their virtual calls require
an actual concrete implementation. Abstract construction remains rejected.

Enums can carry typed payloads. A binding such as `let op = Op.Two("a", 42)`
retains its enum type without an explicit annotation. The checker can infer
generic arguments from matching payloads. Supply a concrete destination type
when a variant provides too little information. See [NIL-0036](../design/NIL-0036-multi-payload-variant-patterns.md)
for a complete example. Match arms use `->`.
A flat pattern such as `Message.Tagged(value, tag)` binds each payload in order;
use `_` to discard a field. Pattern arity must match the variant. One tuple
payload is distinct from several payload fields. Nested constructor and literal
payload patterns are not yet lowered.

For example:

```ny
enum Option<T>
    Some(T)
    None
end enum

fn main() -> i32
    let value: Option<i32> = Option.Some(42)
    match value
        Option.Some(payload) -> println(payload)
        Option.None -> println("no value")
    end match
    return 0
end fn
```

The standard library provides `Option<T>` and `Result<T, E>` through its core
modules. `Result` uses `Ok(value)` and `Error(error)` variants. Import those
declarations instead of redeclaring them in an application. Concrete generic
payload and field types are preserved in current textual and binary NIL; see
[the NIL format contract](../advanced/nil-format.md).

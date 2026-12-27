# Functions

This page describes the function surface that is executable today. Proposed
features are marked explicitly; syntax acceptance alone is not treated as a
runtime guarantee.

## Declarations

`fn` and `function` are accepted declaration keywords. `fun` is retained as a
legacy spelling.

```ny
fn greet(name: text) -> text
    return "Hello, " + name
end fn

fn announce(message: text)
    println(message)
end fn
```

Use explicit `return` for a non-void function. Expression statements discard
their values, including the final expression in a function body. Reaching the
end of a non-void function without returning fails; it does not supply an
implicit result. Void calls and assignments produce no placeholder value.
The arrow-body shorthand `fn square(x) -> i32 => x * x` is not implemented.

## Effect limits

Use [`@effects(none)` or `@effects(output)`](effects.md) above a scalar
function to restrict operations in its body and direct callees. An unannotated
helper is checked under the limit of the caller that uses it. A declaration
can also carry a property when the body fits both checks.

## Compile-time properties

Use [checked properties](properties.md) to prove facts about pure functions
with scalar results. Place input requirements after the signature and before
any result claims. Each kind of clause can stand alone.

| Clause | Ny | Matrix |
| --- | --- | --- |
| Input required at every call | `where (condition)` | `requires condition` |
| Result guarantee | `assert property(r, claim)` | `giving r always claim` |
| Guard on one guarantee | `when condition` | `provided condition` |

The compiler checks requirements in order. A later requirement can rely on
an earlier one. A guard limits one result claim and imposes no caller duty.

Checked functions can call other checked functions directly. The compiler
uses the callee's body to prove the caller's result. Outside a checked
function, a call to a helper with input requirements needs arguments the
compiler can prove from literals alone. For runtime inputs, use a checked
wrapper that handles every value, as in the packet examples in
[Ny](../../examples/proofs/calls.ny) and [Matrix](../../examples/proofs/calls.matrix).

A checked function can also take a read-only `array<i64>` parameter
(`array of number` in Matrix). The compiler reasons about its length and
indexed reads. To verify a scan, put [loop invariants](statements.md#loop-invariants)
inside a top-level `while` in a function with at least one input requirement
or result claim.

## Parameters

Required positional parameters and ordinary recursion work across textual NIL,
binary NIL, both bundle formats, LLVM JIT, and LLVM AOT for the verified type
subset.

```ny
fn factorial(value: i32) -> i32
    if value <= 1 then
        return 1
    end if
    return value * factorial(value - 1)
end fn
```

Supported native function boundaries include `i32`, `i64`, `u8`, `bool`,
`f32`, `f64`, text, named/concrete generic enums, validated struct/class handles
and arrays of the [supported element types](types.md#arrays-and-pointers).
Raw pointer support remains limited to `ptr<i32/i64/u8/bool>`. Generic struct
schemas are materialized for supported field layouts, including nested object
handles and exact `ref<Struct>` / `ref<Class>` handles. These references preserve
shared object identity; they are not references to the caller's variable binding.
Finite recursive schemas use the same handles and still require initialized
fields before values escape. The explicit scalar binding-reference parameter
mode below has a separate, nonescaping contract. Slices, unsupported scalar widths
and unsupported field layouts remain fail-closed in the native backend.

### Mutable parameters

`mut` or `mutable` makes the callee's local parameter binding mutable. It does
not mutate an ordinary scalar variable in the caller.

```ny
fn increment_local(mut value: i32) -> i32
    value = value + 1
    return value
end fn

let original = 5
let incremented = increment_local(original)
# original is 5; incremented is 6
```

Matrix accepts `mutable` and `mut`; the existing `variable` spelling remains
an alias in parameter declarations. Ordinary Matrix local declarations still
use `variable`; Ny local declarations accept `let mut` and `let mutable`.

```matrix
increment-local receives mutable amount as number returns number begin paragraph
    set amount to amount plus 1
    give amount
end paragraph
```

Use either commas or `and` between parameter declarations. Modifiers remain
part of the following parameter, as in `receives initial as number and mutable
amount as number`. A variadic mutable binding uses `more mutable values as number`.

An aggregate parameter or `ref<Struct>` shares object identity with its caller;
field mutations are visible through aliases, while rebinding the parameter
does not redirect the caller's binding.
These shared handles do not carry borrowing or lifetime proofs. Explicit
[owned buffers](../advanced/owned-buffers.md) have a separate checked local
ownership/borrowing contract; owners and loans cannot be function parameters.

### Reference parameters

`ref` or `reference` before a parameter name allows the function to update the
caller's binding. Both languages accept both spellings. The call must
explicitly identify the binding too: Ny accepts `ref total` or `reference total`,
and Matrix accepts `reference to total` or `ref to total`. The aliases keep each
language's surrounding syntax unchanged.

```ny
fn increment(ref amount: i64)
    amount = amount + 1
end fn

fn main() -> i32
    let mut total: i64 = 5
    increment(ref total)
    println(total) # 6
    return 0
end fn
```

```matrix
increment receives reference amount as number begin paragraph
    set amount to amount plus 1
end paragraph

main returns number begin paragraph
    variable total as number is 5
    evaluate increment with amount being reference to total
    say total !!! 6
    give 0
end paragraph
```

The initial profile supports `i32`, `i64`, `u8`, `bool`, `f64`, and `text`.
The target must be a mutable local or mutable parameter of exactly the declared
type. A reference parameter can forward its binding using the same explicit
call syntax. Passing an immutable value, global, field, indexed element,
temporary, or a numerically convertible but different type is rejected.

Writes take effect immediately. Two reference arguments naming the same local
observe the same storage, and a write remains visible if a later operation
raises a fault. This is not copy-in/copy-out or a transaction. Reading or
returning `amount` produces its scalar/text value; the binding reference itself
cannot be saved, returned, captured, or placed in a collection or field.

Reference parameters currently belong to ordinary non-generic named functions.
Methods, anonymous functions, function values, foreign/intrinsic boundaries,
defaulted reference parameters, and variadic reference parameters are rejected.
`amount as reference to Record` remains the existing shared object-handle type;
it does not acquire the caller-binding behavior of `reference amount as number`.
See [NIL-0019](../design/NIL-0019-binding-reference-parameters.md) for the
representation and scope of this parameter mode.

The aliases also apply to existing reference types: Ny accepts
`ref<Record>` / `reference<Record>`, and Matrix accepts
`reference to Record` / `ref to Record`. Signature help uses Ny's short forms
and Matrix's long forms regardless of which alias appears in the declaration.

### Default parameters

Default expressions are retained in the syntax tree, but omitted arguments are
currently rejected. Callers must pass every declared parameter. Executable
default insertion is a design target.

### Variadic parameters

A final `..name: type` parameter collects trailing arguments into
`array<type>`. The registered conformance fixture verifies zero, one, and
multiple `i32` arguments on all six execution routes.

```ny
fn sum_all(..values: i32) -> i32
    let mut total: i32 = 0
    let mut index: i32 = 0
    while index < values.len()
        total = total + values[index]
        index = index + 1
    end while
    return total
end fn

sum_all()
sum_all(1, 2, 3, 4)
```

Other variadic element layouts do not yet have the same route evidence.

## Methods and traits

Concrete methods in `impl` blocks have interpreted and focused JIT/AOT
coverage, including multiple trait implementations on concrete generic
receivers. `impl Trait for Type` must name a declared trait and supply its
required signatures, including concrete type arguments, `Self`, mutability,
variadic shape, and method generic bounds. This is static conformance, not
dynamic trait-object dispatch; see the [trait contract](traits.md).

```ny
struct Counter
    value: i32
end struct

impl Counter
    fn increment(self) -> i32
        return self.value + 1
    end fn
end impl
```

## Partial or unimplemented features

### Overloading

Signature-based overload resolution is a design target. Duplicate function
names currently produce duplicate NIL labels or name-only native resolution;
do not declare overload sets yet.

### Lambdas, closures, and higher-order functions

Named function values and noncapturing lambda calls have interpreted
call-frame coverage. Captures are rejected explicitly. Native indirect calls,
closures, and the general higher-order function ABI remain incomplete.

## Built-ins and intrinsic wrappers

The `println(value)` statement takes exactly one argument and appends a newline.
Zero or multiple arguments are rejected before emitting NIL or native output,
including with `--no-typecheck`. Use `println("")` for a blank line and separate
statements to print several values. Text and supported scalar values have
cross-route output coverage; printing arbitrary handles is not a portable
serialization contract. Standard-library console functions use their declared
signatures and are separate from this statement.

Runtime-backed declarations use an annotation such as:

```ny
@intrinsic("console.writeln")
fn write_line(value: text)
end fn
```

An annotation does not by itself provide an implementation. The named runtime
provider must exist on every claimed route. The interpreter implements a broad
but explicitly audited intrinsic subset; native support is provider-specific.

## Annotations and foreign interfaces

Both frontends support stackable declaration metadata, including
`@doc(summary="...")`; Matrix also accepts
`note doc with summary being "..."`. The
[annotation reference](annotations.md) defines scalar values, supported targets,
and the distinction between metadata and executable decorators.

Structured declaration annotations are retained in the frontend, and selected
annotations such as `@intrinsic`, `@interop`, `@inline`, and `@ai_context` have
special handling. Current binary executable NIL v3 preserves function
annotations, flags, and declaration lines alongside type schemas; legacy v1
does not. Class-bearing artifacts use v4, and `--debug-info` uses v5 for source
paths and lexical bindings. Native x86_64 output can separately opt into
[executable context](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/advanced/executable-context.md) with `--embed-context`;
`--inspect-context` reads retained metadata without executing the artifact.
Foreign-interface declarations remain experimental and require a built,
linked provider; their presence in source is not evidence that the function
can execute.

For current route evidence and its limits, see the
[SDK capability catalog](../../scripts/sdk_capabilities.json) and the
[engineering notebook](../../notebook/README.md).

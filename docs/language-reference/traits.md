# Traits

A trait describes the methods a type provides. The compiler selects the
implementation at compile time using the receiver type and its bounds.

## Declaring and implementing a contract

```ny
trait Reading<T>
    fn read(self) -> T
    fn replace(mut self, value: T) -> void
end trait

struct Meter
    value: i64
end struct

impl Reading<i64> for Meter
    fn read(self) -> i64
        return self.value
    end fn

    fn replace(mut self, value: i64) -> void
        self.value = value
    end fn
end impl
```

Every required method must be present. Parameter and return types must match
after substituting the trait arguments and `Self`, including receiver
mutability and method generic bounds. Numeric assignment conversions do not
make different signatures equivalent: `i32` is not an implementation of an
`i64` parameter or result. Generic parameter names may differ when their
structure and bounds agree.

Extra concrete helper methods are allowed in an implementation. They do not
become requirements of the trait. Duplicate method names are rejected; Ny
does not select overloaded trait methods by signature.

After an implementation passes these checks, required methods that omit `pub`
inherit the trait's visibility. Required methods of an exported trait therefore
remain callable by consumers. Extra helper methods retain their declared access;
implementing an exported trait does not make private helpers public.

## Associated types and default methods

An associated type names a type chosen by the implementation. Use one when a
receiver determines the result. A generic argument such as `Reading<T>` is a
better fit when callers choose `T` as part of the contract.

```ny
trait Cursor
    type Item
    fn current(self) -> Self::Item

    fn peek(self) -> Item
        return self.current()
    end fn
end trait

struct Gauge
    level: i64
end struct

impl Cursor for Gauge
    type Item = i64
    fn current(self) -> i64
        return self.level
    end fn
end impl

fn first<T: Cursor>(source: T) -> T::Item
    return source.peek()
end fn
```

`Gauge` binds `Item` to `i64`. Inside the trait, `Item` and `Self::Item` refer to
the same type. Outside it, `Gauge::Item` denotes that binding and `T::Item`
uses the bound on `T`. A second parameter `U: Cursor` may have a different
item type. A value of `T::Item` cannot stand in for `U::Item`.

A generic alias can name the result type. A record can store that result
directly or in a collection. Given the `Cursor` trait and `Gauge` above,
`Reading<Gauge>` is `i64` and `Batch<Gauge>` stores numbers.

```ny
type Reading<T: Cursor> = T::Item
struct Batch<T: Cursor>
    first: T::Item
    samples: array<T::Item>
end struct
```

In Matrix the alias is `Reading of type T meeting Cursor means T.Item`.
The alias and record each bind their own `T`. An enclosing function can use
the same letter for a different receiver without changing either binding.

Each implementation must bind every associated type exactly once. An
inherent implementation cannot introduce a binding. A generic implementation
can use its receiver parameters, as in `impl<A> Cursor for Packet<A>` with
`type Item = A`. List the receiver's parameters in declaration order.
The compiler rejects ambiguous bindings for one receiver, unknown types,
and signatures that disagree after substitution.

A method with a body supplies a default. A matching method in the implementation
overrides it. A signature without a body remains required. Ny also treats an
immediately following `end fn` as a signature without a body. A default that
returns a value must cover every path. Include a final return when a loop
or switch can reach the end.

The compiler checks the default against the trait even when every implementation
overrides it. Calls on `self` select the receiver's methods, including overrides.
A default can call a required associated function through the implementing
type, as in `Self.create(value)` or Matrix's `Self.create with value`.
An instance method that calls a mutable requirement through `self` needs
`mut self` in Ny or `on mutable receiver` in Matrix. Named parameters with
trait bounds also need a mutable binding to call a mutable requirement.

Free functions keep the module where the trait was declared. Two defaults
with the same method name on one receiver are ambiguous. Two different
modules can each define `Packet<T>` with a `peek` method. The receiver's
module determines which one is called, regardless of import order.

Matrix writes `type Item` in a contract, `type Item is number` in an
implementation and `T.Item` for a projected result. See the complete iterator
examples in [Ny](../../examples/traits/iterator.ny) and
[Matrix](../../examples/traits/iterator.matrix). They sample a clock and a
flashing beacon. Both inherit `take`, while only the clock overrides `stride`.
The beacon is on at 125, 625 and 1125 milliseconds.

### Compiler and analysis

Both [compiler switches](../tools/index.md#language-feature-switches) default
to enabled. `--no-associated-types` rejects associated types.
`--no-trait-defaults` rejects method bodies in traits and contracts. The
settings apply independently to source and imported library interfaces.

`nilcompiler --analyze` lists type declarations and bindings in
`reflection.associated_types`. The `type` value is null on the declaration.
`reflection.trait_defaults` identifies each authored default and every
implementation that inherits it. Both arrays use `owner_id` to index
`reflection.declarations`. An inherited entry points to the implementation
header and carries `inherited: true`. The original method appears once
in the source declarations.

## Generic bounds

```ny
trait Fingerprint
    fn fingerprint(self) -> i64
end trait

struct Envelope<T>
    item: T
end struct

impl<T: Fingerprint> Envelope<T>
    fn item_fingerprint(self) -> i64
        return self.item.fingerprint()
    end fn
end impl
```

Bounds constrain which concrete types can instantiate generic code. Matching
generic implementations must respect the actual type arguments and their
bounds, not just the number of arguments. Native layout restrictions still
apply independently: a valid trait implementation does not by itself make an
unsupported field layout or scalar reference available on the native route.
Concrete nested structs, aggregate references, nested arrays and finite
recursive schemas follow the [verified type subset](types.md), including its
initialization requirements and invariant container types.

Associated functions without a `self` parameter can also be called through a
bounded type parameter, such as `T.default()` when `T: Default`. The checker
validates the arguments and result against the bound; monomorphization selects
the concrete implementation. Multiple different bounds exposing the same
associated function are ambiguous and reject rather than choosing one by
declaration order. Repeating an identical bound does not introduce ambiguity.
Associated functions with their own method-level generic parameters are not
supported through this route and diagnose explicitly.

## Standard library contracts

The core library declares `Clone`, `Display`, `Debug`, `Default`, `Eq`, and
`Hash`. `Self` denotes the implementing type; for example, `Clone.clone`
returns `Self`, while `Eq.eq` and `Eq.ne` take another `Self`.

Collection interfaces spell out their complete method lists. `IList<T>`,
`ISet<T>`, and `IDictionary<K, V>` are independent contracts, **not** checked
subtraits of `ICollection<T>`. In particular, set insertion returns `bool`,
whereas `ICollection.add` returns `void`. An implementation of one does not
implicitly satisfy a bound naming another.

## Not implemented

Supertrait inheritance (`: Parent` or `where Self:`), default associated
type bindings on the trait, dynamic trait objects, automatic operator-trait
dispatch and generic default arguments remain unsupported.
The existence of a similarly named method does not establish any of these
features. See the [release profile](../release/v1-profile.md)
for the current release limitations and route evidence.

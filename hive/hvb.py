# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
"""Construct Hivemind source nodes. Payloads are raw bytes or UTF-8 strings."""

from math import isfinite
from struct import pack


def field(value):
    if not isinstance(value, (bytes, bytearray, memoryview, str)):
        raise TypeError("a field must be text or bytes")
    data = value.encode("utf-8") if isinstance(value, str) else bytes(value)
    if len(data) > 255:
        return b"\x04" + pack("<I", len(data)) + data
    return bytes([1, len(data)]) + data


def node(op, *fields):
    return bytes([op]) + b"".join(fields) + b"\0"


def record(name, /, **fields):
    """Declare a named NIL struct with ordered field types."""
    return node(0x17, field(name), *(field(k) + field(v) for k, v in fields.items()))


def emit(value):
    if isinstance(value, Expr):
        return value.data
    if isinstance(value, bool):
        return bytes([0x30, 3, value])
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not isfinite(value):
            raise ValueError("expected a finite number")
        # The positive magnitude of INT64_MIN is not a valid signed leaf.
        if isinstance(value, int) and value < 0 and value != -(1 << 63):
            return node(0x2B, bytes([14]), emit(-value))
        data = str(value).encode()
        return bytes([0x2E, 2, len(data)]) + data
    if isinstance(value, (bytes, bytearray, memoryview, str)):
        return b"\x2d" + field(value)
    raise TypeError(value)


def binary(op, left, right):
    return Expr(node(0x2A, bytes([op]), emit(left), emit(right)))


class Expr:
    def __init__(self, data):
        self.data = data

    def __bool__(self):
        raise TypeError("cannot evaluate a Hivemind expression while building")

    def __add__(self, rhs):
        return binary(13, self, rhs)

    def __sub__(self, rhs):
        return binary(14, self, rhs)

    def __mul__(self, rhs):
        return binary(15, self, rhs)

    def __floordiv__(self, rhs):
        return binary(16, self, rhs)

    def __mod__(self, rhs):
        return binary(17, self, rhs)

    def __radd__(self, lhs):
        return binary(13, lhs, self)

    def __rsub__(self, lhs):
        return binary(14, lhs, self)

    def __rmul__(self, lhs):
        return binary(15, lhs, self)

    def __eq__(self, rhs):
        return binary(19, self, rhs)

    def __ne__(self, rhs):
        return binary(20, self, rhs)

    def __lt__(self, rhs):
        return binary(21, self, rhs)

    def __gt__(self, rhs):
        return binary(22, self, rhs)

    def __le__(self, rhs):
        return binary(23, self, rhs)

    def __ge__(self, rhs):
        return binary(24, self, rhs)

    def __and__(self, rhs):
        return binary(28, self, rhs)

    def __or__(self, rhs):
        return binary(30, self, rhs)

    def __getitem__(self, index):
        return Expr(node(0x36, self.data, emit(index)))

    def cast(self, target):
        return Expr(node(0x32, self.data, field(target)))

    def method(self, name, *args):
        return call(Expr(node(0x31, self.data, field(name))), *args)


def ref(name):
    return Expr(b"\x2c" + field(name))


def refs(*names):
    return tuple(map(ref, names))


def array(*items):
    return Expr(node(0x33, *map(emit, items)))


def choose(test, yes, no):
    return Expr(node(0x35, *map(emit, (test, yes, no))))


def call(name, *args):
    target = ref(name) if isinstance(name, str) else name
    return Expr(node(0x29, emit(target), *map(emit, args)))


def link(module):
    return node(0x15, field(module.replace(".", "::")))


def module(name):
    return node(0x11, field(name))


def run(expr):
    return node(0x1D, emit(expr))


def ret(value):
    return node(0x1B, emit(value))


def log(*args):
    return node(0x1C, *map(emit, args))


def set_(target, value):
    return run(Expr(node(0x25, emit(target), emit(value))))


def block(*stmts):
    return node(0x1A, *stmts)


def when(test, *stmts, other=()):
    return node(0x1F, emit(test), block(*stmts), block(*other) if other else b"")


def loop(test, *stmts):
    return node(0x20, emit(test), block(*stmts))


def forever(*stmts):
    return node(0x22, block(*stmts))


def break_():
    return node(0x23)


def continue_():
    return node(0x24)


def let(name, value, kind=None, mut=False):
    decl = node(
        0x14, field(name), field(kind) if kind else b"", b"\xf0" if mut else b"", emit(value)
    )
    return node(0x1E, decl)


def fn(name, args, result, *stmts, proofs=(), tests=()):
    params = []
    for param in args:
        label, kind = (param, "i32") if isinstance(param, str) else param
        params.append(node(0x13, field(label), field(kind)))
    return node(0x12, field(name), *params, field(result) if result else b"", *proofs, block(*stmts), *tests)


def unit(name, *stmts):
    return node(0x40, field(name), bytes([0]), block(*stmts))


def check(method, *args):
    return run(Expr(node(0x39, field(method), *map(emit, args))))


def named(name, *tail, types=(), **arguments):
    """Named call in source order, with an optional positional variadic tail."""
    target = ref(name) if isinstance(name, str) else name
    fields = [emit(target), *(b"\xf5" + field(t) for t in types)]
    fields.extend(field(k) + emit(v) for k, v in arguments.items())
    fields.extend(field("") + emit(arg) for arg in tail)
    return Expr(node(0x90, *fields))


def interpolate(*parts):
    """Fields are literal byte spans. Expressions become formatted holes."""
    return Expr(node(0x91, b"\1", *(emit(v) if isinstance(v, Expr) else field(v) for v in parts)))


def markup(*parts):
    """NIL decides each hole's escaping context from the surrounding markup."""
    return Expr(node(0x94, *(node(0x95, b"\1", emit(v)) if isinstance(v, Expr)
                             else field(v) for v in parts)))


def query(label, source, projection, *, where=None, order=None, descending=False,
          skip=None, take=None):
    if descending and order is None:
        raise ValueError("descending requires an order key")
    clauses = ((1, where), (2, order), (8, skip), (16, take))
    mask = sum(bit for bit, value in clauses if value is not None) | (4 if descending else 0)
    return Expr(node(0x92, field(label), emit(source), bytes([mask]),
                     *(emit(v) for _, v in clauses if v is not None), emit(projection)))


def tuple_(*values):
    return Expr(node(0x89, *map(emit, values)))


def _part(item):
    """Accept an encoded node or an Expr. A host value still needs `emit`."""
    return item.data if isinstance(item, Expr) else item


def pattern(*parts):
    """A structural pattern. No part is a wildcard; a bare `field("")` opens a tuple.

    Parts are encoded nodes or Expr values, not host values: pass `emit(7)`
    for a literal and `ref("name")` for a binding, as the wire spells them.
    """
    return node(0x85, *map(_part, parts))


def guard(test):
    """An arm's boolean guard. A failed guard falls through to the next arm."""
    return node(0x86, emit(test))


def case(*parts):
    """One arm. Its payload is whatever the enclosing match or switch expects.

    A match statement takes `pattern guard? stmt`, a match expression
    `expr guard? expr`, and a switch `label? block`. A switch arm with no
    label is the default. Parts are encoded nodes or Expr values; a host
    value still needs `emit`, so a bare literal is never guessed at.
    """
    return node(0x84, *map(_part, parts))


def stop(value=None, *, switch=False):
    """Leave the enclosing switch, optionally with its value, or the nearest loop.

    `break_` still exits a loop, so a switch arm inside one stays unambiguous.
    A switch expression yields through `stop(value, switch=True)`.
    """
    return node(0x87, bytes([int(switch)]), b"" if value is None else emit(value))


def match(target, *arms):
    """Structural match as an expression. Arms join into one result type."""
    return Expr(node(0x80, emit(target), *map(_part, arms)))


def match_stmt(target, *arms):
    """Structural match as a statement, binding each pattern's payload."""
    return node(0x81, emit(target), *map(_part, arms))


def switch(target, *arms):
    """Value switch as an expression. Each arm's block exits with `stop`."""
    return Expr(node(0x82, emit(target), *map(_part, arms)))


def switch_stmt(target, *arms):
    """Value switch as a statement. Arms fall through unless one stops."""
    return node(0x83, emit(target), *map(_part, arms))


def unpack(names, value, *, mut=False):
    bindings = [node(0x13, field(name)) for name in names]
    return node(0x1E, node(0x8A, b"\xf0" if mut else b"", *bindings, emit(value)))


def asm(target, template, *inputs, output=None):
    return node(0x88, field(target), field(template),
                field(output) if output is not None else b"", *map(emit, inputs))


def annotation(name, *values, **named_values):
    """Typed metadata. Text is raw, including quotes, line feeds and slashes."""
    def argument(key, value):
        kind = {str: "text", bytes: "text", int: "integer", float: "floating", bool: "boolean"}[type(value)]
        raw = value if kind == "text" else str(value).lower()
        return field(key) + field(kind) + field(raw)
    args = [argument("", value) for value in values]
    args.extend(argument(k, v) for k, v in named_values.items())
    return node(0x97, field(name), bytes([bool(args)]), *args)


def decorate(declaration, *attributes):
    return node(0x96, *attributes, bytes(declaration)) if attributes else bytes(declaration)


def ensures(binder, predicate, guard=None):
    return node(0x98, field(binder), emit(predicate), b"" if guard is None else emit(guard))

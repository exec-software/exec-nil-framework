"""Hivemind graph v1. This library writes binary source; NIL executes it.

A Value is a function-local handle, never its runtime contents. Effects flow
through one explicit chain per region. Numeric IDs survive binary edits.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from struct import pack

if __package__:
    from .hvb import field, node
else:
    from hvb import field, node

# Keep the assembler, compiler, and graph authoring library on one wire table.
if getattr(__loader__, "archive", None):
    from pkgutil import get_data
    _TABLE = get_data(__package__, "hive_opcodes.def").decode("utf-8")
else:
    _TABLE = (Path(__file__).resolve().parents[1] / "nilcompiler/src/hive_opcodes.def").read_text(
        encoding="utf-8")
OP = {name: int(value, 16) for name, value in
      re.findall(r"HVB\((\w+),\s*(0x[0-9a-f]+)\)", _TABLE)}
GRAPH_VERSION = 1


def uint(n: int) -> bytes:
    if type(n) is not int or not 0 <= n < 1 << 64:
        raise ValueError("expected an unsigned 64-bit integer")
    result = bytearray()
    while n > 127:
        result.append(128 | n & 127)
        n >>= 7
    result.append(n)
    return bytes(result)


def literal(value):
    """Return the operation and payload for a scalar, with no quoting step."""
    if isinstance(value, bool):
        return "g_bool", bytes([value])
    if isinstance(value, int):
        if not -(1 << 63) <= value < (1 << 63):
            raise ValueError("integer outside i64")
        return "g_int", uint((value << 1) ^ (value >> 63))
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("expected a finite float")
        return "g_real", pack("<d", value)
    if isinstance(value, (bytes, bytearray, str, memoryview)):
        raw = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        return "g_text", uint(len(raw)) + raw
    raise TypeError(f"cannot encode graph constant {type(value).__name__}")


def instruction(op, key, *fields):
    return bytes([OP[op]]) + uint(key) + b"".join(fields)


def _global_name(name):
    if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)
            or name.startswith("__hvb_")):
        raise ValueError("expected a simple graph global name without the reserved __hvb_ prefix")
    return name


@dataclass(frozen=True, eq=False)
class Value:
    graph: Graph
    id: int
    cell: bool = False

    def __bool__(self):
        raise TypeError("a graph value is not a host condition; use all_of(a, lambda: b) "
                        "or any_of(a, lambda: b) to short-circuit, select(test, yes, no) "
                        "for a strict choice, choose(test, yes_fn, no_fn) to guard the arms, "
                        "or branch for a statement")

    def __add__(self, rhs): return self.graph.binary(13, self, rhs)
    def __radd__(self, lhs): return self.graph.binary(13, lhs, self)
    def __sub__(self, rhs): return self.graph.binary(14, self, rhs)
    def __rsub__(self, lhs): return self.graph.binary(14, lhs, self)
    def __mul__(self, rhs): return self.graph.binary(15, self, rhs)
    def __rmul__(self, lhs): return self.graph.binary(15, lhs, self)
    def __truediv__(self, rhs): return self.graph.binary(16, self, rhs)
    def __rtruediv__(self, lhs): return self.graph.binary(16, lhs, self)
    def __floordiv__(self, rhs): return self / rhs
    def __rfloordiv__(self, lhs): return self.graph.binary(16, lhs, self)
    def __mod__(self, rhs): return self.graph.binary(17, self, rhs)
    def __rmod__(self, lhs): return self.graph.binary(17, lhs, self)
    def __eq__(self, rhs): return self.graph.binary(19, self, rhs)
    def __ne__(self, rhs): return self.graph.binary(20, self, rhs)
    def __lt__(self, rhs): return self.graph.binary(21, self, rhs)
    def __gt__(self, rhs): return self.graph.binary(22, self, rhs)
    def __le__(self, rhs): return self.graph.binary(23, self, rhs)
    def __ge__(self, rhs): return self.graph.binary(24, self, rhs)
    def __lshift__(self, rhs): return self.graph.binary(25, self, rhs)
    def __rlshift__(self, lhs): return self.graph.binary(25, lhs, self)
    def __rshift__(self, rhs): return self.graph.binary(26, self, rhs)
    def __rrshift__(self, lhs): return self.graph.binary(26, lhs, self)
    def __and__(self, rhs): return self.graph.binary(27, self, rhs)
    def __rand__(self, lhs): return self.graph.binary(27, lhs, self)
    def __or__(self, rhs): return self.graph.binary(29, self, rhs)
    def __ror__(self, lhs): return self.graph.binary(29, lhs, self)
    def __xor__(self, rhs): return self.graph.binary(85, self, rhs)
    def __rxor__(self, lhs): return self.graph.binary(85, lhs, self)
    def __neg__(self): return self.graph.unary(14, self)
    def __invert__(self): return self.graph.unary(86, self)
    def __getitem__(self, i): return self.graph.load(self, i)
    def __setitem__(self, i, v): self.graph.write(self, i, v)
    def cast(self, kind): return self.graph._emit("g_cast", self.graph._use(self), field(kind))
    def select(self, yes, no): return self.graph.select(self, yes, no)
    def field(self, name): return self.graph.field(self, str(name))
    def set_field(self, name, value): self.graph.set_field(self, name, value)
    def unpack(self, count): return tuple(self.field(i) for i in range(count))
    def read(self): return self.graph.read(self)
    def store(self, value): self.graph.store(self, value)
    def method(self, name, *args): return self.graph._call("g_method", name, args, self)
    def invoke(self, name, *args): self.graph._call("g_do_method", name, args, self)


class Graph:
    """One function. Arguments are names (default i32) or (name, type[, 'ref'])."""

    def __init__(self, name="main", args=(), result="i32", *, public=False, proofs=(), generics=()):
        self._header = (b"\xf4" if public else b"") + field(name)
        for param in generics:
            label, *bounds = (param,) if isinstance(param, str) else param
            self._header += node(OP["generic_param"], field(label), *map(field, bounds))
        self._records = bytearray()
        self._active = set()
        self._next, self._effect = 1, 0
        self._loop_breaks = []
        # A direct terminator seals this region. An exhaustive nested statement
        # also prevents fallthrough, but low-level builders may emit a fallback.
        self._done = False
        self._exits = False
        self._returns_value = self._returns_void = False
        self._choosing = False
        self._fault = None
        self.args = []
        self._parameters = set()
        for arg in args:
            label, kind, *mode = (arg, "i32") if isinstance(arg, str) else arg
            if mode and mode != ["ref"]:
                raise ValueError("unknown parameter mode")
            self._header += node(OP["param"], field(label), field(kind), b"\xf6" if mode else b"")
            raw = label.encode("utf-8") if isinstance(label, str) else bytes(label)
            self._parameters.add(raw.replace(b"-", b"_"))
            self.args.append(self._value(self._reserve(), bool(mode)))
        self.result = result
        self._proofs = tuple(proofs)

    def _reserve(self):
        if self._done:
            raise ValueError(f"instruction after {self._done}")
        key = self._next
        if key > 0xffffffff:
            raise OverflowError("graph ID outside u32")
        self._next += 1
        return key

    def _value(self, key, cell=False):
        self._active.add(key)
        return Value(self, key, cell)

    def _emit(self, op, *fields, effect=False, value=True, cell=False):
        key = self._reserve()
        previous = uint(self._effect) if effect else b""
        self._records.extend(instruction(op, key, previous, *fields))
        if effect:
            self._effect = key
        if value:
            return self._value(key, cell)

    def _use(self, item, cell=False):
        if not isinstance(item, Value):
            if cell:
                raise TypeError("expected a cell")
            item = self(item)
        if item.graph is not self or item.id not in self._active:
            raise ValueError("value is outside the current function or region")
        if cell is not None and item.cell != cell:
            raise TypeError("expected a cell" if cell else "read the cell before using its value")
        return uint(item.id)

    def __call__(self, scalar):
        return self._emit(*literal(scalar))

    def binary(self, op, left, right):
        # 28 and 30 spell && and || but cannot short-circuit here: both operands
        # are bindings the graph has already evaluated. Refuse them by name.
        if op in (28, 30):
            helper = "all_of" if op == 28 else "any_of"
            raise ValueError(
                f"graph {'&&' if op == 28 else '||'} cannot short-circuit because both "
                f"operands are already-evaluated bindings; use {helper}(a, lambda: b) "
                "to guard evaluation or select(test, yes, no) for a strict boolean")
        return self._emit("g_binary", bytes([op]), self._use(left), self._use(right))

    def unary(self, op, value):
        return self._emit("g_unary", bytes([op]), self._use(value))

    def select(self, test, yes, no):
        return self._emit("g_select", self._use(test), self._use(yes), self._use(no))

    def _call(self, op, name, args, receiver=None):
        target = b"" if receiver is None else self._use(receiver)
        return self._emit(op, target, field(name), uint(len(args)),
                          *(self._use(a, None) for a in args), effect=True,
                          value=op in ("g_call", "g_method"))

    def call(self, name, /, *args, **named):
        if named:
            return self.apply(name, *args, named=named)
        return self._call("g_call", name, args)

    def invoke(self, name, /, *args, **named):
        if named:
            self.apply(name, *args, named=named, discard=True)
        else:
            self._call("g_invoke", name, args)

    def apply(self, name, *args, types=(), named=None, receiver=None, discard=False):
        """Typed call. Positional values after named parameters form a variadic tail."""
        named = named or {}
        labels = bool(named)
        if isinstance(types, str):
            types = (types,)
        flags = int(bool(discard)) | (2 if receiver is not None else 0) | (4 if labels else 0)
        if len(types) > 4096 or len(named) + len(args) > 4096:
            raise ValueError("too many graph call arguments")
        parts = [bytes([flags])]
        if receiver is not None:
            parts.append(self._use(receiver))
        parts.extend((field(name), uint(len(types)), *map(field, types), uint(len(named) + len(args))))
        for label, value in named.items():
            if not label:
                raise ValueError("empty argument name")
            parts.extend((field(label), self._use(value, None)))
        for value in args:
            if labels:
                parts.append(field(""))
            parts.append(self._use(value, None))
        return self._emit("g_apply", *parts, effect=True, value=not discard)

    def _aggregate(self, op, values):
        if len(values) > 65536:
            raise ValueError("too many graph aggregate elements")
        return self._emit(op, uint(len(values)), *(self._use(x) for x in values), effect=True)

    def array(self, *values, kind=None):
        if kind is not None:
            if len(values) > 65536:
                raise ValueError("too many graph aggregate elements")
            return self._emit("g_typed_array", field(kind), uint(len(values)),
                              *(self._use(x) for x in values), effect=True)
        return self._aggregate("g_array", values)

    def tuple(self, *values):
        if not values:
            raise ValueError("expected at least one tuple element")
        return self._aggregate("g_tuple", values)

    def struct(self, name, /, **fields):
        if len(fields) > 65536:
            raise ValueError("too many graph struct fields")
        return self._emit("g_struct", field(name), uint(len(fields)),
                          *(field(k) + self._use(v) for k, v in fields.items()), effect=True)

    def format(self, *parts):
        return self._aggregate("g_format", parts)

    def asm(self, target, template, *inputs, output=None):
        """Native-only inline assembly. NIL checks its normal target and operand rules."""
        if len(inputs) > 4096:
            raise ValueError("too many graph assembly inputs")
        dest = b"\0" if output is None else self._use(output, True)
        self._emit("g_asm", field(target), field(template), dest, uint(len(inputs)),
                   *(self._use(v) for v in inputs), effect=True, value=False)

    def reload_point(self): return self._emit("g_live", b"\0", effect=True)
    def reload_version(self): return self._emit("g_live", b"\1", effect=True)
    def reload_run(self): return self._emit("g_live", b"\3", effect=True)
    def live_enabled(self): return self._emit("g_live", b"\2", effect=True)

    def print(self, x): self._emit("g_print", self._use(x), effect=True, value=False)
    def check(self, test): self._emit("g_assert", self._use(test), effect=True, value=False)
    def cell(self, x): return self._emit("g_cell", self._use(x), effect=True, cell=True)
    def read(self, x): return self._emit("g_read", self._use(x, True), effect=True)
    def store(self, x, v):
        self._emit("g_store", self._use(x, True), self._use(v), effect=True, value=False)

    def _global(self, name):
        if _global_name(name).encode("ascii") in self._parameters:
            raise ValueError(f"graph parameter shadows global {name!r}")
        return field(name)

    def get_global(self, name):
        """Read the current value of a same-module variable exactly once."""
        return self._emit("g_get_global", self._global(name), effect=True)

    def set_global(self, name, value):
        """Write a same-module variable in effect order."""
        self._emit("g_set_global", self._global(name), self._use(value), effect=True, value=False)

    def owned(self, kind, size):
        """Declare a mutable owner. NIL checks its affine lifetime."""
        return self._emit("g_owned", field(kind), self._use(size), effect=True)

    def move(self, owner):
        return self._emit("g_move", self._use(owner), effect=True)

    def borrow(self, owner, *, mutable=False):
        return self.call("owned_borrow_mut" if mutable else "owned_borrow", owner)

    def scope(self, body):
        if not callable(body):
            raise TypeError("scope requires a callable body")
        region, exits = self._region(body)
        self._emit("g_scope", region, effect=True, value=False)
        self._exits |= exits

    def alloc(self, kind, size):
        return self._emit("g_alloc", field(kind), self._use(size), effect=True)

    def free(self, p): self._emit("g_free", self._use(p), effect=True, value=False)
    def load(self, p, i): return self._emit("g_load", self._use(p), self._use(i), effect=True)
    def write(self, p, i, v):
        self._emit("g_write", self._use(p), self._use(i), self._use(v), effect=True, value=False)

    def field(self, obj, name):
        return self._emit("g_field", self._use(obj), field(name), effect=True)

    def set_field(self, obj, name, v):
        self._emit("g_set_field", self._use(obj), field(name), self._use(v), effect=True, value=False)

    def _region(self, body, *, needs_yield=False, fault_type=None):
        outer = self._records, self._active, self._effect, self._done, self._exits
        loops, choosing, fault = self._loop_breaks, self._choosing, self._fault
        self._records, self._active = bytearray(), self._active.copy()
        self._exits = False
        if needs_yield:
            self._loop_breaks, self._choosing = [], True
        try:
            if fault_type is not None:
                self._fault = self._emit("g_handler", field(fault_type), effect=True)
                value = body(self._fault)
            else:
                value = body() if body is not None else None
            if needs_yield:
                if value is None:
                    raise TypeError("choice arm must return a value")
                self._emit("g_yield", self._use(value), effect=True, value=False)
            return node(OP["g_region"], self._records), bool(self._done or self._exits)
        finally:
            self._records, self._active, self._effect, self._done, self._exits = outer
            self._loop_breaks, self._choosing, self._fault = loops, choosing, fault

    def attempt(self, body, handlers=(), cleanup=None):
        """Trace an attempt with ordered (type or None, handler) pairs and optional cleanup."""
        handlers = tuple(handlers)
        if not handlers and cleanup is None:
            raise ValueError("attempt requires a handler or cleanup")
        if len(handlers) > 4096:
            raise ValueError("attempt exceeds 4096 handlers")
        if not callable(body) or (cleanup is not None and not callable(cleanup)):
            raise TypeError("attempt body and cleanup must be callable")
        protected, exits = self._region(body)
        clauses = []
        for kind, handler in handlers:
            if kind is not None and (not isinstance(kind, str) or not kind):
                raise TypeError("expected a fault type or None")
            if not callable(handler):
                raise TypeError("expected a callable fault handler")
            clause, handler_exits = self._region(handler, fault_type=kind or "")
            clauses.append(clause)
            exits &= handler_exits
        final, cleanup_exits = self._region(cleanup) if cleanup is not None else (b"", False)
        self._emit("g_attempt", protected, uint(len(clauses)), *clauses, final,
                   effect=True, value=False)
        self._exits |= exits or cleanup_exits

    def raise_(self, fault):
        self._emit("g_raise", self._use(fault), effect=True, value=False)
        self._done = "raise"

    def rethrow(self):
        if self._fault is None:
            raise ValueError("rethrow outside a fault handler")
        self._emit("g_rethrow", self._use(self._fault), effect=True, value=False)
        self._done = "raise"

    def choose(self, predicate, yes_fn, no_fn):
        """Trace two value-producing arms. Only the selected arm runs in NIL."""
        if not callable(yes_fn) or not callable(no_fn):
            raise TypeError("choose requires two callable arms")
        cond = self._use(predicate)
        yes, _ = self._region(yes_fn, needs_yield=True)
        no, _ = self._region(no_fn, needs_yield=True)
        return self._emit("g_choose", cond, yes, no, effect=True)

    def all_of(self, first, *rest):
        """Evaluate left to right until false. Terms after the first are builders."""
        return self._short_circuit(first, rest, False)

    def any_of(self, first, *rest):
        """Evaluate left to right until true. Terms after the first are builders."""
        return self._short_circuit(first, rest, True)

    def _short_circuit(self, first, rest, stop):
        name = "any_of" if stop else "all_of"
        if not rest or not all(callable(term) for term in rest):
            raise TypeError(f"{name} requires a condition and one or more zero-argument builders")

        # A balanced tree keeps region depth logarithmic. Only enter the
        # right subtree when the left subtree has not settled the result.
        def build(lo, hi):
            if hi == lo + 1:
                value = first if lo == 0 else rest[lo - 1]()
                if not isinstance(value, (Value, bool)):
                    raise TypeError(f"{name} condition {lo + 1} must be a graph value or bool")
                return value
            mid = (lo + hi) // 2
            left = build(lo, mid)

            def right():
                return build(mid, hi)

            if stop:
                return self.choose(left, lambda: True, right)
            return self.choose(left, right, lambda: False)

        return build(0, len(rest) + 1)

    def branch(self, test, yes, no=None):
        cond = self._use(test)
        then, yes_exits = self._region(yes)
        otherwise, no_exits = self._region(no)
        self._emit("g_branch", cond, then, otherwise, effect=True, value=False)
        self._exits |= yes_exits and no_exits

    def loop(self, body):
        self._loop_breaks.append(False)
        try:
            region, _ = self._region(body)
            self._emit("g_loop", region, effect=True, value=False)
            self._exits |= not self._loop_breaks[-1]
        finally:
            self._loop_breaks.pop()

    def break_if(self, test):
        if not self._loop_breaks:
            raise ValueError("break outside loop")
        self._emit("g_break_if", self._use(test), effect=True, value=False)
        self._loop_breaks[-1] = True

    def ret(self, value=None):
        if self._choosing:
            raise ValueError("graph return inside a choice arm")
        self._emit("g_ret", b"\0" if value is None else self._use(value), effect=True, value=False)
        self._returns_value |= value is not None
        self._returns_void |= value is None
        self._done = "return"

    def body(self):
        return node(OP["graph"], bytes([GRAPH_VERSION]), self._records)

    def __bytes__(self):
        return node(OP["function_decl"], self._header, field(self.result) if self.result else b"",
                    *self._proofs, self.body())


def kernel(name, args, compute, result="i32", public=False):
    """Build a returning function with typed inputs and inferred intermediates."""
    g = Graph(name, args, result, public=public)
    g.ret(compute(*g.args))
    return bytes(g)

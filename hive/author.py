"""Trace trusted host functions into HVB without reading or parsing host source.

Each decorated body runs once at authoring time with symbolic arguments. A
subsequent call inside another body emits a NIL call and never replays it.
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from inspect import Parameter, signature, iscoroutinefunction, isgeneratorfunction

if __package__:
    from .graph import Graph, OP, _global_name
    from .hvb import Expr, field, node, decorate, emit
else:
    from graph import Graph, OP, _global_name
    from hvb import Expr, field, node, decorate, emit


_current = ContextVar("hive_graph", default=None)


def current():
    graph = _current.get()
    if graph is None:
        raise RuntimeError("graph operations require an active @fn body")
    return graph


def _fragment(start_id, effect, callback, inputs):
    """Trace a checked editor insertion with fresh IDs and the existing chain."""
    graph = Graph()
    graph._next, graph._effect = start_id, effect
    args = [graph._value(key) for key in inputs]
    token = _current.set(graph)
    try:
        result = callback(*args)
        if graph._done:
            raise ValueError("an inserted computation cannot terminate the enclosing region")
        target = graph._use(result)
        return bytes(graph._records), target, graph._effect
    finally:
        _current.reset(token)


class ref:
    """Mutable binding. Each .v read/write contributes a distinct effect."""
    __slots__ = ("_slot",)

    def __init__(self, slot):
        self._slot = slot

    @property
    def v(self):
        return self._slot.read()

    @v.setter
    def v(self, value):
        self._slot.store(value)


class state:
    """Mutable module declaration. Pass it to unit() and use .v in graph bodies."""
    __slots__ = ("_name", "_kind", "_data")

    def __init__(self, name, kind, initial):
        self._name = _global_name(name)
        if kind in ("i32", "i64"):
            limit = 1 << (31 if kind == "i32" else 63)
            if type(initial) is not int:
                raise TypeError(f"expected an integer for {kind} state")
            if not -limit <= initial < limit:
                raise ValueError(f"initial value outside {kind}")
        elif kind == "u8":
            if type(initial) is not int:
                raise TypeError("expected an integer for u8 state")
            if not 0 <= initial <= 255:
                raise ValueError("initial value outside u8")
            initial = Expr(emit(initial)).cast("u8")
        elif kind == "f64":
            if type(initial) not in (float, int):
                raise TypeError("expected a number for f64 state")
            initial = float(initial)
        elif kind == "bool":
            if type(initial) is not bool:
                raise TypeError("expected a boolean for bool state")
        elif kind == "text":
            if not isinstance(initial, (str, bytes, bytearray, memoryview)):
                raise TypeError("expected text or bytes for text state")
        else:
            raise ValueError("state requires i32, i64, u8, f64, bool or text")
        self._kind = kind
        self._data = node(OP["variable_decl"], field(name), field(kind), b"\xf0", emit(initial))

    @property
    def name(self):
        return self._name

    @property
    def kind(self):
        return self._kind

    def __bytes__(self):
        return self._data

    def __bool__(self):
        raise TypeError("read state with .v inside a graph body")

    @property
    def v(self):
        return current().get_global(self._name)

    @v.setter
    def v(self, value):
        current().set_global(self._name, value)


def _args(values):
    return tuple(x._slot if isinstance(x, ref) else x for x in values)


def _named(values):
    return {k: v._slot if isinstance(v, ref) else v for k, v in values.items()}


def call(name, /, *args, **named): return current().call(name, *_args(args), **_named(named))
def invoke(name, /, *args, **named): current().invoke(name, *_args(args), **_named(named))
def array(*values, kind=None): return current().array(*values, kind=kind)
def reload_point(): return current().reload_point()
def reload_version(): return current().reload_version()
def reload_run(): return current().reload_run()
def live_enabled(): return current().live_enabled()
def ret(value=None): current().ret(value)
def tuple_(*values): return current().tuple(*values)
def struct(name, /, **fields): return current().struct(name, **fields)
def format_text(*parts): return current().format(*parts)
def select(test, yes, no): return current().select(test, yes, no)
def all_of(first, *rest): return current().all_of(first, *rest)
def any_of(first, *rest): return current().any_of(first, *rest)
def choose(predicate, yes_fn, no_fn): return current().choose(predicate, yes_fn, no_fn)
def asm(target, template, *inputs, output=None):
    dest = output._slot if isinstance(output, ref) else output
    current().asm(target, template, *inputs, output=dest)


def show(value): current().print(value)
def check(value): current().check(value)
def cell(value): return ref(current().cell(value))
def attempt(body, handlers=(), cleanup=None): current().attempt(body, handlers, cleanup)
def raise_(fault): current().raise_(fault)
def rethrow(): current().rethrow()
def scope(body): current().scope(body)
def owned(kind, count): return current().owned(kind, count)
def move(owner): return current().move(owner)
def borrow(owner, *, mutable=False): return current().borrow(owner, mutable=mutable)
def alloc(kind, count): return current().alloc(kind, count)
def free(pointer): current().free(pointer)
def loop(body): current().loop(body)
def break_if(test): current().break_if(test)
def branch(test, yes, no=None): current().branch(test, yes, no)


def unit(*declarations):
    """Join generated functions, module state, imports and binary declarations."""
    if any(not isinstance(d, (Function, state, bytes, bytearray, memoryview)) for d in declarations):
        raise TypeError("expected a generated function, state or binary declaration")
    return b"".join(map(bytes, declarations))


@dataclass(frozen=True)
class Function:
    name: str
    result: str | None
    data: bytes

    def __bytes__(self):
        return self.data

    def __call__(self, /, *args, **named):
        return (call if self.result else invoke)(self.name, *args, **named)

    def of(self, *types):
        """Return a callable with these explicit NIL type arguments."""
        def typed(*args, **named):
            return current().apply(self.name, *_args(args), named=_named(named), types=types,
                                   discard=not self.result)
        return typed


def _type(label):
    # No evaluation of code or string annotations. Accept postponed annotations.
    if isinstance(label, str) and len(label) >= 2 and label[0] in "'\"" and label[-1] == label[0]:
        label = label[1:-1]
    kind = {Parameter.empty: "i32", int: "i32", "int": "i32", float: "f64", "float": "f64",
            bool: "bool", str: "text", "str": "text", ref: "ref",
            type(None): "void", None: "void", "None": "void"}.get(label, label)
    if not isinstance(kind, str) or not kind:
        raise TypeError(f"expected a NIL type, got {label!r}")
    return kind


def fn(body=None, *, public=False, name=None, annotations=(), proofs=(), generics=()):
    """Create one binary function. Defaults are i32 and void for no result."""
    if body is None:
        return lambda f: fn(f, public=public, name=name, annotations=annotations, proofs=proofs, generics=generics)
    if iscoroutinefunction(body) or isgeneratorfunction(body):
        raise TypeError("expected a synchronous graph builder")
    sig = signature(body)
    args = []
    for p in sig.parameters.values():
        if p.kind not in (Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD) or p.default is not Parameter.empty:
            raise TypeError("graph parameters must be positional and have no defaults")
        kind = _type(p.annotation)
        if kind == "ref" or kind.startswith("ref "):
            args.append((p.name, "i32" if kind == "ref" else kind[4:], "ref"))
        else:
            args.append((p.name, kind))
    symbol = name or body.__name__
    g = Graph(symbol, args, public=public, proofs=proofs, generics=generics)
    token = _current.set(g)
    try:
        value = body(*(ref(x) if x.cell else x for x in g.args))
        result = _type(sig.return_annotation)
        # ret() writes a graph terminator and returns Python None. Count those
        # returns across nested arms as well as a final Python result.
        has_value = value is not None or g._returns_value
        if sig.return_annotation is Parameter.empty and not has_value:
            result = "void"
        if g._done and value is not None:
            raise ValueError("result after graph terminator")
        missing = value is None and not (g._done or g._exits)
        if (result == "void" and has_value) or (result != "void" and (g._returns_void or missing)):
            raise TypeError(f"{symbol}: return value does not match {result}")
        g.result = None if result == "void" else result
        # Preserve the existing trailing ret() and graph IDs for void functions.
        if not g._done and (value is not None or result == "void"):
            g.ret(value)
        return Function(symbol, g.result, decorate(g, *annotations))
    finally:
        _current.reset(token)


def test(description, *, kind="unit"):
    """Build a standalone NIL test with its own graph ID space."""
    kinds = ("unit", "example", "property", "integration")
    if kind not in kinds:
        raise ValueError(f"unknown test kind {kind!r}")

    def trace(body):
        if (signature(body).parameters or iscoroutinefunction(body)
                or isgeneratorfunction(body)):
            raise TypeError("expected a synchronous test with no parameters")
        graph = Graph(result=None)
        token = _current.set(graph)
        try:
            if body() is not None:
                raise TypeError("a test body cannot return a value")
            return node(OP["test_block"], field(description), bytes([kinds.index(kind)]),
                        graph.body())
        finally:
            _current.reset(token)
    return trace


def nil_import(name, args=(), result="i32", *, public=False):
    """Declare a callable with an implementation supplied by nillinker --bind-nil."""
    proto = Graph(name, args, result, public=public)
    return Function(name, None if result == "void" else result,
                    node(OP["nil_import"], proto._header, field(result) if result else b""))

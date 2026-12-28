"""Regenerate the binary examples with the same public API shipped in the SDK."""

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from hive import alloc, break_if, cell, fn, free, loop, show, unit
from hive import hvb as tree


def hello():
    @fn
    def main():
        show("Hello, 世界 🌍")
        return 0

    return bytes(main)


def terrain():
    @fn
    def height(x, y):
        return (x * 17 + y * 11 + x * y * 3) % 19

    @fn
    def main():
        grid = alloc("i32", 64)
        cursor, volume = cell(0), cell(0)

        def column():
            i = cursor.v
            break_if(i >= 64)
            grid[i] = height(i % 8, i // 8)
            volume.v = volume.v + grid[i]
            cursor.v = i + 1

        loop(column)
        show(volume.v)
        free(grid)
        return 0

    return unit(height, main)


def recovery():
    # A typed recovery handler followed by an unconditional cleanup. Both
    # bodies start with statements, so the stream cannot depend on lookahead.
    field, node, block = tree.field, tree.node, tree.block
    a, b = tree.refs("a", "b")
    error = node(0x17, field("DivFault"), field("code"), field("i32"))
    fault = node(0x34, field("DivFault"), field("code"), tree.emit(1))
    guard = tree.when(b == 0, node(0x26, fault))
    attempt = node(0x27, block(guard, tree.ret(a // b)),
                   node(0x41, field("DivFault"), field("failure"), block(tree.ret(0))),
                   block(tree.log("cleanup")))
    divide = tree.fn("safe_divide", ["a", "b"], "i32", attempt, tree.ret(-1))
    main = tree.fn("main", [], "i32", tree.log(tree.call("safe_divide", 18, 3)),
                   tree.log(tree.call("safe_divide", 18, 0)), tree.ret(0))
    return unit(error, divide, main)


def multiply():
    # Host literals by themselves would fold to 42 before reaching the SDK.
    from hive import Graph
    g = Graph()
    g.print(g(6) * 7)
    g.ret(0)
    return bytes(g)


def points():
    from hive import array, choose, current, format_text, record, struct, tuple_

    @fn(generics=["T"])
    def identity(x: "T") -> "T":
        return x

    @fn
    def delta(a, b):
        return a - b

    @fn
    def main():
        rows = array(tuple_(3, 4), tuple_(6, 8))
        a, b = rows[1].unpack(2)
        point = struct("Point", x=a, y=b)
        show(format_text("x=", point.field("x"), " y=", point.field("y"), r" 🌊{\}"))
        show(delta(b=3, a=8))
        show(identity.of("i64")(current()(30).cast("i64")))
        # The invalid read would fail on the VM if both arms ran.
        show(choose(a > b, lambda: rows[20].field(1), lambda: a * b))
        return 0

    return unit(record("Point", x="i32", y="i32"), identity, delta, main)


def ownership():
    from hive import borrow, move, owned, scope

    @fn
    def main():
        samples = owned("i32", 3)
        samples[1] = 40

        def change():
            view = borrow(samples, mutable=True)
            view[1] = view[1] + 2

        scope(change)
        scope(lambda: show(borrow(samples)[1]))
        final = move(samples)
        final[2] = final[1] + 1
        show(final[2])
        return 0

    return unit(main)


EXAMPLES = {"01-hello": hello, "02-voxel-terrain": terrain, "03-fault-recovery": recovery,
            "04-multiply": multiply, "05-points": points, "06-ownership": ownership}

if __name__ == "__main__":
    for name, build in EXAMPLES.items():
        (HERE / (name + ".hvb")).write_bytes(build())

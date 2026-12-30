"""Exercise compact Hivemind expressions through the codec, checker and runtime."""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from roundtrip import block, field, name, node, number, statement, text

STDLIB = Path(__file__).resolve().parents[2] / "nilstd/src"
EXPECTED = (
    "digits=1234, chosen=ok\n"
    "before\0middle=1\0after\n"
    "outer=1\n"
    "2 rows: 40:30:10\n"
    '<ul data-label="A&amp;B&quot;"><li>&lt;first&gt;</li><li><em>second</em></li>'
    '<li>3</li></ul><a href="/search?q=a%20b%26c">search</a>\n'
)


def binary(op, lhs, rhs):
    return node(0x2A, bytes([op]), lhs, rhs)


def at(label, index):
    return node(0x36, name(label), number(index))


def let(label, value):
    return node(0x1E, node(0x14, field(label), value))


def item(kind, *parts):
    return node(0x95, bytes([kind]), *parts)


def program(*body, declarations=b""):
    return (
        node(0x11, field("expressions"))
        + declarations
        + node(0x12, field("main"), field("i32"), block(*body, node(0x1B, number(0))))
    )


def functions():
    # digits(left, right, ..rest) weights its arguments by decimal position.
    high = binary(13, binary(15, name("left"), number(1000)),
                  binary(15, name("right"), number(100)))
    low = binary(13, binary(15, at("rest", 0), number(10)), at("rest", 1))
    digits = node(
        0x12, field("digits"),
        node(0x13, field("left"), field("i32")),
        node(0x13, field("right"), field("i32")),
        node(0x13, field("rest"), field("array<i32>"), b"\xf1"),
        field("i32"), block(node(0x1B, binary(13, high, low))),
    )
    pick = node(
        0x12, field("pick"), node(0x42, field("T")),
        node(0x13, field("chosen"), field("T")),
        node(0x13, field("ignored"), field("i32")),
        field("T"), block(node(0x1B, name("chosen"))),
    )
    return digits + pick


def fixture():
    digits = node(
        0x90, name("digits"), field("right"), number(2), field("left"), number(1),
        field(""), number(3), field(""), number(4),
    )
    pick = node(
        0x90, name("pick"), b"\xf5", field("text"),
        field("ignored"), number(9), field("chosen"), text("ok"),
    )
    # Filtering removes 7. Sort descending, skip the outer row's value (1),
    # take two and multiply each by ten. The query-local row must not escape.
    row = name("row")
    query = node(
        0x92, field("row"), node(0x33, *map(number, [5, 1, 4, 2, 3, 7])), b"\x1f",
        binary(21, row, number(6)), binary(13, row, number(1)),
        row, number(2), binary(15, row, number(10)),
    )
    count = node(0x29, node(0x31, name("ordered"), field("len")))
    plain = node(0x92, field("row"), node(0x33, number(9)), b"\x00", binary(13, row, number(1)))
    # Exercise every control arm and let shared markup validation infer each
    # hole's escape context from the literal fragments that surround it.
    page = node(
        0x94, field('<ul data-label="'), item(1, text('A&B"')), field('">'),
        item(7, field("i"), node(0x33, number(1), number(2), number(3))),
        field("<li>"), item(3, binary(19, name("i"), number(1))),
        item(1, text("<first>")), item(4, binary(19, name("i"), number(2))),
        item(2, text("<em>second</em>")), item(5), item(1, name("i")), item(6),
        field("</li>"), item(8), field('</ul><a href="/search?q='),
        item(1, text("a b&c")), field('">search</a>'),
    )
    return program(
        node(0x1C, node(0x91, b"\x01", field("digits="), digits, field(", chosen="), pick)),
        let("row", number(1)), let("ordered", query), let("plain", plain),
        node(0x1C, node(0x91, b"\x01", field("before\0middle="), row, field("\0after"))),
        node(0x1C, node(0x91, b"\x00", field("outer="), row)),
        node(0x1C, node(0x91, b"\x01", count, field(" rows: "), at("ordered", 0),
                        field(":"), at("ordered", 1), field(":"), at("plain", 0))),
        node(0x1C, node(0x29, name("nil::std::markup::render"), page)),
        declarations=node(0x15, field("nil::std::markup::escaping")) + functions(),
    )


def malformed():
    yield "no-arguments", node(0x90, name("pick"))
    yield "unpaired-label", node(0x90, name("pick"), field("chosen"))
    yield "unlabelled-value", node(0x90, name("pick"), number(2))
    yield "interpolation-flag", node(0x91, b"\x02", field("unexpected"))
    yield "interpolation-statement", node(0x91, b"\x01", node(0x1B, number(1)))
    yield "unknown-query-flag", node(0x92, field("i"), name("rows"), b"\x20", name("i"))
    yield "descending-without-order", node(0x92, field("i"), name("rows"), b"\x04", name("i"))
    yield "missing-projection", node(0x92, field("i"), name("rows"), b"\x10", number(1))
    yield "empty-method", node(0x93, field(""))
    yield "unwrapped-hole", node(0x94, number(1))
    yield "unknown-item", node(0x94, item(9))
    yield "missing-hole-value", node(0x94, item(1))
    yield "extra-end-value", node(0x94, item(7, field("i"), name("rows")), item(8, number(1)))
    yield "crossed-directives", node(0x94, item(3, name("ok")), item(8))
    yield "missing-repeat-name", node(0x94, item(7, name("rows")), item(8))
    yield "stray-else", node(0x94, item(5))
    yield "unclosed-repeat", node(0x94, item(7, field("x"), name("rows")))
    yield "unbalanced-element", node(0x94, field("<ul></li>"))
    yield "unsafe-hole", node(0x94, field("<script>"), item(1, text("x")), field("</script>"))
    yield "item-outside-markup", item(1, number(1))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for tool in ("compiler", "assembler", "interpreter"):
        parser.add_argument("--" + tool, required=True, type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    assembler = args.assembler.resolve(strict=True)
    interpreter = args.interpreter.resolve(strict=True)

    with tempfile.TemporaryDirectory(prefix="hive-expressions-") as directory:
        root = Path(directory)
        environment = {k: v for k, v in os.environ.items() if not k.startswith(("NIL_", "NY_"))}

        def run(*command, reject=None):
            result = subprocess.run(
                command, check=False, cwd=root, env=environment, capture_output=True,
                text=True, encoding="utf-8", timeout=90,
            )
            if reject is None:
                if result.returncode:
                    raise AssertionError(result)
            elif result.returncode != 1 or reject not in result.stderr:
                raise AssertionError(f"expected rejection containing {reject!r}: {result!r}")
            return result.stdout

        def roundtrip(label, data):
            source = root / (label + ".hvb")
            source.write_bytes(data)
            copy = root / (label + "-copy.hvb")
            run(assembler, "--hvb-check", source)
            run(assembler, "--hvb-roundtrip", source, "-o", copy)
            if copy.read_bytes() != data:
                raise AssertionError(f"roundtrip changed {label}")
            return copy

        # Legacy watcher methods have no runtime lowering. Their names and
        # arguments must still survive transport, including zero arguments.
        roundtrip("hotreload", program(statement(node(0x93, field("enable"))),
                                       statement(node(0x93, field("watch_file"), text("page.ny")))))
        # Literal segments are byte fields, even with NULs, braces and quotes.
        segments = node(0x91, b"\x01", field(""), field('a"\0{}' * 60), text("{literal}"))
        roundtrip("segments", program(node(0x1C, segments)))
        source = roundtrip("expressions", fixture())
        build = [compiler, "--quiet", "--no-stdlib", "-I", STDLIB]
        for route, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
            artifact = root / (route + ".nil")
            run(*build, "--no-bundle", *flags, source, "-o", artifact)
            actual = run(interpreter, artifact)
            if actual != EXPECTED:
                raise AssertionError(f"{route} VM: got {actual!r}, expected {EXPECTED!r}")

        if args.llvm == "ON":
            executable = root / ("expressions.exe" if os.name == "nt" else "expressions")
            run(*build, "--native", source, "-o", executable)
            actual = run(executable)
            if actual != EXPECTED:
                raise AssertionError(f"native: got {actual!r}, expected {EXPECTED!r}")

        # Well-framed input still has to satisfy the shared NIL type checker.
        for label, expression, diagnostic in (
            ("unknown-label", node(0x90, name("pick"), field("unknown"), number(2)),
             "No parameter named"),
            ("array-in-text", node(0x91, b"\x01", node(0x33, number(1))), "Cannot interpolate"),
            ("query-scalar", node(0x92, field("x"), number(4), b"\0", name("x")), "requires an array"),
        ):
            path = root / (label + ".hvb")
            path.write_bytes(program(node(0x1C, expression), declarations=functions()))
            run(assembler, "--hvb-check", path)
            run(*build, "--no-bundle", path, "-o", root / "invalid.nil", reject=diagnostic)

        for label, expression in malformed():
            path = root / (label + ".hvb")
            path.write_bytes(program(statement(expression)))
            run(assembler, "--hvb-check", path, reject="byte ")


if __name__ == "__main__":
    main()

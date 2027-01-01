#!/usr/bin/env python3
"""Author, edit and run one graph from every frontend, without a host encoder at runtime."""

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "hive" / "samples" / "authoring"
sys.path.insert(0, str(ROOT))
from hive import Graph, module
from hive import hvb


def reference(factor):
    graph = Graph("cost", ["x"], public=True)
    k = graph(factor)
    graph.ret(graph.args[0] * k + k)
    return module("relay") + bytes(graph)


def rollback():
    g = Graph(share_literals=True)
    value = g(4)
    original = bytes(g)

    def generator(resource):
        yield resource

    async def coroutine(resource):
        return resource

    for release in (None, generator, coroutine, lambda r: coroutine(r)):
        try:
            with g.managed(value, release):
                g.ret(2)
        except TypeError:
            pass
        else:
            raise AssertionError("expected a synchronous release")
        assert bytes(g) == original and not g._returns_value

    try:
        with g.managed(1, g.print) as resource:
            leaked = resource + 5
            g.ret(leaked)
            raise RuntimeError("interrupted trace")
    except RuntimeError as exc:
        assert str(exc) == "interrupted trace"
    assert bytes(g) == original and not g._returns_value
    try:
        g.print(leaked)
    except ValueError:
        pass
    else:
        raise AssertionError("aborted region leaked a handle")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    rollback()
    targets = ["text", "binary"] + (["native"] if args.llvm == "ON" else [])
    with tempfile.TemporaryDirectory(prefix="NIL graph author ") as folder:
        work = Path(folder)

        def run(*cmd):
            result = subprocess.run(cmd, cwd=work, text=True, capture_output=True, timeout=60)
            if result.returncode:
                raise AssertionError((cmd, result.returncode, result.stdout, result.stderr))
            return result.stdout

        def execute(source, target, expected):
            image = work / ("program.exe" if target == "native" else "program.nil")
            options = {"native": ["--native"], "text": ["--no-bundle"],
                       "binary": ["--no-bundle", "--emit-binary-nil"]}
            run(args.compiler, "--quiet", "--no-stdlib", "--sdk-path", ROOT / "nilstd/src",
                "-I", SOURCES, "-I", work, *options[target], source, "-o", image)
            output = run(image) if target == "native" else run(args.interpreter, "--strict-bounds", image)
            if output != expected:
                raise AssertionError((source, target, expected, output))

        # The host builder only traces the author. Run the resulting HVB in
        # exactly the same environment as the two textual authors.
        run(sys.executable, "-I", "-B", "-c",
            "import runpy,sys;sys.path.insert(0,sys.argv[1]);runpy.run_path(sys.argv[2],run_name='__main__')",
            ROOT, SOURCES / "author.py")
        assert (work / "author.hvb").read_bytes() == (SOURCES / "author.hvb").read_bytes()
        snapshots = {"original": reference(2), "edited": reference(7)}
        for target in targets:
            for source in (SOURCES / "author.ny", SOURCES / "author.matrix", work / "author.hvb"):
                execute(source, target, "cost(x: i32) -> i32\n12\n")
                for name, expected in snapshots.items():
                    path = work / (name + ".hvb")
                    assert path.read_bytes() == expected, (name, source, target)
                    # Consume the graph the guest actually wrote.
                    snapshots[name] = path.read_bytes()
                    path.unlink()

            consumer = SOURCES / "main.ny"
            for name, value in (("original", 12), ("edited", 42)):
                (work / "relay.hvb").write_bytes(snapshots[name])
                execute(consumer, target, f"{value}\n")

            # Tree builders can name the exact local whose cleanup they want.
            tree = work / "cleanup.hvb"
            tree.write_bytes(hvb.fn("done", ["x"], None, hvb.log(hvb.ref("x"))) +
                             hvb.fn("main", [], "i32", hvb.let("r", hvb.managed(4, "done")),
                                    hvb.ret(0)))
            execute(tree, target, "4\n")


if __name__ == "__main__":
    main()

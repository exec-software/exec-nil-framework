# Copyright (C) MMVIII - MMXXVI Execute Software.  All rights reserved.
"""Measure authored text separately from generated HVB bytes, entirely offline.

    python3 tests/hive/authoring_cost.py --tokenizer /path/to/tokenizer.json --verify

Each row produces one complete function. The common module, test driver,
file-writing step, environment setup and ID discovery are outside the count.
For edits both snippets already have a pathlib.Path named path, and know
the target. An ID lookup and a first-match text substitution have different
safety properties. These fixtures do not estimate model-wide token savings.
"""

import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from tokenizers import Tokenizer

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "hive"))
from graph import Graph

KERNEL = "from graph import kernel\n"
GRAPH = "from graph import Graph\n"
EDITOR = "from editor import Source\n"
# name, Ny function, graph authoring snippet, optional Python import
CASES = [
    (
        "distance",
        """fn distance(x: i32) -> i32
    return if x < 0 then -x else x end if
end fn
""",
        """source = kernel("distance", ["x"], lambda x: (x < 0).select(-x, x))
""",
        KERNEL,
    ),
    (
        "polynomial",
        """fn polynomial(x: i32) -> i32
    return (7 * x + 3) * x + 1
end fn
""",
        """source = kernel("polynomial", ["x"], lambda x: (7 * x + 3) * x + 1)
""",
        KERNEL,
    ),
    (
        "scatter",
        """fn scatter(x: i32, y: i32, seed: i32) -> i32
    let n = (x * 113 + y * 307 + seed * 83 + 900000) % 4093
    return ((n * n * 97 + n * 31) % 104729) % 1000
end fn
""",
        """def scatter(x, y, seed):
    n = (x * 113 + y * 307 + seed * 83 + 900000) % 4093
    return ((n * n * 97 + n * 31) % 104729) % 1000

source = kernel("scatter", ["x", "y", "seed"], scatter)
""",
        KERNEL,
    ),
    (
        "swap",
        """fn swap(ref a: i32, ref b: i32)
    let old = a
    a = b
    b = old
end fn
""",
        """g = Graph("swap", [("a", "i32", "ref"), ("b", "i32", "ref")], None)
a, b = g.args
old = a.read()
a.store(b.read())
b.store(old)
g.ret()
source = bytes(g)
""",
        GRAPH,
    ),
]

COMPACT = {
    "distance": """@fn
def distance(x):
    return (x<0).select(-x,x)
""",
    "polynomial": """@fn
def polynomial(x):
    return (7*x+3)*x+1
""",
    "scatter": """@fn
def scatter(x,y,seed):
    n=(x*113+y*307+seed*83+900000)%4093
    return (n*n*97+n*31)%104729%1000
""",
    "swap": """@fn
def swap(a:ref,b:ref):
    a.v,b.v=b.v,a.v
""",
}

NY_EDIT = 'path.write_text(path.read_text().replace("7 * x", "9 * x", 1))\n'
GRAPH_EDIT = 'Source(path).edit("polynomial", {2: 9}).save()\n'


def make_counter(path):
    tokenizer = Tokenizer.from_file(str(path))
    if hasattr(tokenizer, "compile"):
        encoder = tokenizer.compile()

        def count(text):
            return len(
                encoder.encode(
                    text,
                    add_special_tokens=False,
                    encode_special_tokens=True,
                    padding=None,
                    truncation=None,
                )
            )
    else:
        tokenizer.no_padding()
        tokenizer.no_truncation()

        def count(text):
            return len(tokenizer.encode(text, add_special_tokens=False).ids)

    return count


def run_fixture(snippet, **bindings):
    # Only the fixed in-file fixtures above are executed, never tokenizer data
    # or CLI input. Run the same strings we measure to prevent benchmark drift.
    exec(snippet, bindings)  # noqa: S102
    return bindings


def verify(ny, hvb, compiler, interpreter):
    """Execute matching calls and both sides of a reference swap on the NIL VM."""
    calls = [
        ("distance", (-12,)),
        ("distance", (0,)),
        ("distance", (4,)),
        ("polynomial", (-3,)),
        ("polynomial", (0,)),
        ("polynomial", (5,)),
        ("scatter", (0, 0, 0)),
        ("scatter", (164, 43, 37)),
        ("scatter", (50, 71, 9999)),
    ]
    main = Graph()
    lines = ["fn main() -> i32"]
    for name, args in calls:
        lines.append(f"    println({name}({', '.join(map(str, args))}))")
        main.print(main.call(name, *args))
    lines.extend(
        (
            "    let mut a = 3",
            "    let mut b = 8",
            "    swap(ref a, ref b)",
            "    println(a)",
            "    println(b)",
            "    return 0",
            "end fn",
        )
    )
    a, b = main.cell(3), main.cell(8)
    main.invoke("swap", a, b)
    main.print(a.read())
    main.print(b.read())
    main.ret(0)

    with tempfile.TemporaryDirectory(prefix="hive-cost-") as tmp:
        root = Path(tmp)
        ny_path, graph_path = root / "cases.ny", root / "cases.hvb"
        ny_path.write_bytes((ny + "\n".join(lines) + "\n").encode())
        graph_path.write_bytes(hvb + bytes(main))

        def execute(src):
            out = root / (src.suffix[1:] + ".nil")
            subprocess.run(
                [compiler, "-q", "--no-stdlib", "--no-bundle", "--emit-binary-nil", src, "-o", out],
                cwd=root,
                timeout=60,
                check=True,
            )
            return subprocess.check_output(
                [interpreter, "--strict-bounds", out], cwd=root, text=True, timeout=60
            ).splitlines()

        for coefficient in (7, 9):
            if coefficient == 9:
                run_fixture(NY_EDIT, path=ny_path)
                run_fixture(EDITOR + GRAPH_EDIT, path=graph_path)
            expected = [12, 0, 4] + [(coefficient * x + 3) * x + 1 for x in (-3, 0, 5)]
            for _, (x, y, seed) in calls[6:]:
                n = (x * 113 + y * 307 + seed * 83 + 900000) % 4093
                expected.append(((n * n * 97 + n * 31) % 104729) % 1000)
            expected += [8, 3]
            for path in (ny_path, graph_path):
                actual = execute(path)
                if actual != list(map(str, expected)):
                    raise AssertionError(f"{path.name}: expected {expected}, got {actual}")
            print(
                f"VM verified both sources, {len(expected)} outputs for coefficient {coefficient}"
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tokenizer", type=Path, required=True)
    parser.add_argument(
        "--verify", action="store_true", help="compile and run before and after edit"
    )
    parser.add_argument("--compiler", type=Path, default=ROOT / "build/bin/nilcompiler")
    parser.add_argument("--interpreter", type=Path, default=ROOT / "build/bin/nilinterpreter")
    args = parser.parse_args()
    count = make_counter(args.tokenizer)
    print("tokenizer.json sha256", hashlib.sha256(args.tokenizer.read_bytes()).hexdigest())
    print("Tokens include final LF. Graph warm assumes imports. Cold includes its own import.")
    print("Compact uses @fn and ref from hive. Cold includes the import in every snippet.")
    print("case           Ny tokens  graph warm  graph cold  @fn warm  @fn cold  Ny bytes  HVB bytes")
    ny_parts, hvb_parts, compact_parts = [], [], []
    totals = [0] * 7
    for name, ny, snippet, preamble in CASES:
        encoded = run_fixture(preamble + snippet)["source"]
        ny_parts.append(ny)
        compact = COMPACT[name]
        imports = "from hive import fn" + (", ref" if name == "swap" else "") + "\n"
        compact_bytes = bytes(run_fixture(imports + compact)[name])
        # Simultaneous swap snapshots b then a. The explicit builder reads a
        # then b. The two programs must agree on values, not on instruction IDs.
        if name != "swap" and compact_bytes != encoded:
            raise AssertionError(f"compact builder changed the graph for {name}")
        hvb_parts.append(encoded)
        compact_parts.append(compact_bytes)
        assert len(compact_bytes) == len(encoded)
        row = (count(ny), count(snippet), count(preamble + snippet), count(compact),
               count(imports + compact), len(ny.encode()), len(encoded))
        totals = [x + y for x, y in zip(totals, row)]
        print("{:14}{:10}{:12}{:12}{:10}{:10}{:10}{:11}".format(name, *row))
    print("{:14}{:10}{:12}{:12}{:10}{:10}{:10}{:11}".format("function sum", *totals))
    print(f"Known-target edit: Ny {count(NY_EDIT)}, graph {count(GRAPH_EDIT)} warm,"
          f" {count(EDITOR + GRAPH_EDIT)} cold.")
    print("Each function is tokenized separately. Bytes exclude the common VM driver.")
    print("Edit assumes a known path and target. Only the graph editor checks before saving.")
    print("Counts apply only to these snippets and this tokenizer.")
    if args.verify:
        compiler = args.compiler.resolve(strict=True)
        # The graph editor locates nilcompiler and nilassembler in the same SDK.
        os.environ["NIL_SDK"] = str(compiler.parent)
        for label, parts in (("explicit", hvb_parts), ("compact", compact_parts)):
            print(label)
            verify("\n".join(ny_parts), b"".join(parts), compiler,
                   args.interpreter.resolve(strict=True))


if __name__ == "__main__":
    main()

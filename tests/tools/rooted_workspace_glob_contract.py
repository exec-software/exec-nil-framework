"""Check verified rooted file discovery through textual and binary NIL."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def run_case(interpreter, artifact, room):
    root = room / "private workspace"
    root.mkdir()
    outside = room / "outside"
    outside.mkdir()
    sentinel = outside / "secret.txt"
    sentinel.write_bytes(b"private synthetic fixture")
    for name in (
        "README.TXT", ".env", ".secret.txt", "src/a.txt", "src/deep/b.TxT", "elsewhere/a.txt",
        "src/deep/Résumé.txt", "src/deep/ς.txt", "src/deep/🦉.md", "src/[literal].md", "src/.private/x.txt",
        "node_modules/vendor.txt", "src/build/output.txt", "src/odd\nname.txt", "src/path:alias.txt",
    ):
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("synthetic", encoding="utf-8")
    (root / "directory-link").symlink_to(outside, target_is_directory=True)
    (root / "escape.txt").symlink_to(sentinel)
    os.link(sentinel, root / "hard-link.txt")
    os.mkfifo(root / "pipe.txt")
    with open(os.fsencode(root) + b"/invalid-\xff.txt", "xb"):
        pass

    def invoke(*args, error=None, budget=8):
        completed = subprocess.run([interpreter, "--no-ai", artifact, "--", *(str(arg) for arg in args)],
                                   text=True, capture_output=True, timeout=budget)
        assert completed.returncode == (1 if error else 0) and not completed.stderr, completed
        if error:
            assert error in completed.stdout, completed
        return completed.stdout.splitlines()

    identity, = invoke("inspect", root)

    def search(pattern, *, mode="find", case="yes", base="yes", maximum=100, examined=1000, error=None):
        return invoke(mode, root, identity, pattern, case, base, maximum, examined, error=error)

    assert search("*.txt") == [
        "complete", "README.TXT", "elsewhere/a.txt", "src/a.txt", "src/deep/Résumé.txt", "src/deep/b.TxT", "src/deep/ς.txt",
    ]
    assert search("*.txt", case="no", base="no") == ["complete"]
    assert search("src/**/*.txt", base="no") == ["complete", "src/a.txt", "src/deep/Résumé.txt", "src/deep/b.TxT", "src/deep/ς.txt"]
    assert search("src/**/**/?.txt") == ["complete", "src/a.txt", "src/deep/b.TxT", "src/deep/ς.txt"]
    assert search("**/résumé.TXT") == ["complete", "src/deep/Résumé.txt"]
    assert search("**/Σ.txt") == ["complete", "src/deep/ς.txt"]
    assert search("**/?.md") == ["complete"]
    assert search("**/??.md") == ["complete", "src/deep/🦉.md"]
    assert search("src/[literal].md") == ["complete", "src/[literal].md"]
    assert search(".env") == ["complete", ".env"]
    assert search(".env", mode="plain") == ["complete"]
    assert search("**/vendor.txt", mode="plain") == ["complete", "node_modules/vendor.txt"]
    assert search("README.TXT", maximum=1) == ["complete", "README.TXT"]
    capped = search("*.txt", maximum=2)
    assert capped[0] == "truncated" and len(capped) == 3, capped
    assert search("no-match", examined=1)[0] == "truncated"
    assert search("a*" * 200 + "b") == ["complete"]
    stress = root / "stress"
    stress.mkdir()
    for index in range(1400):
        (stress / ("a" * 230 + f"{index:04d}")).touch()
    assert search("stress/*" + "a" * 115 + "b", examined=4000) == ["truncated"]
    for pattern in ("", "../*.txt", "/etc/*", "src//*.txt", "./*", "src\\*.txt", "a" * 513):
        search(pattern, error="invalid")
    search("*.txt", mode="invalid-option", error="invalid arguments")
    search("*.txt", examined=100001, error="invalid arguments")
    search("*.txt", maximum=1001, error="invalid arguments")
    assert sentinel.read_bytes() == b"private synthetic fixture"

    deep = root / "deep"
    for _ in range(65):
        deep /= "d"
    deep.mkdir(parents=True)
    (deep / "too-deep").touch()
    assert search("too-deep") == ["truncated"]
    moved = room / "original"
    root.rename(moved)
    root.mkdir()
    (root / "replacement.txt").touch()
    search("*.txt", error="root identity changed")
    alias = room / "root-link"
    alias.symlink_to(moved, target_is_directory=True)
    invoke("find", alias, identity, "*.txt", "yes", "yes", 100, 1000, error="cannot open root directory")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--interpreter", required=True)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    source = args.root / "tests/matrix/io/rooted-workspace-glob.matrix"
    with tempfile.TemporaryDirectory(prefix="nil-rooted-glob-") as temporary:
        for binary in (False, True):
            room = Path(temporary) / ("binary" if binary else "text")
            room.mkdir()
            artifact = room / "glob.nil"
            flags = ["--emit-binary-nil"] if binary else []
            subprocess.run([args.compiler, "--quiet", "--no-bundle", *flags, "-I", args.root / "nilstd/src",
                            "-o", artifact, source], timeout=30, check=True)
            run_case(args.interpreter, artifact, room)
    print("Verified rooted glob discovery passed in text and binary NIL.")


if __name__ == "__main__":
    main()

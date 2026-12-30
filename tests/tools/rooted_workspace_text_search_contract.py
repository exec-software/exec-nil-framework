"""Check bounded text search with actual root admission in both NIL encodings."""

from argparse import ArgumentParser
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


def identity(path):
    info = path.stat()
    return f"{info.st_dev}:{info.st_ino}"


def check(compiler, interpreter, framework, room):
    project = room / "confirmed workspace"
    project.mkdir()
    for name in ("src", "vendor", ".hidden"):
        (project / name).mkdir()
    (project / "src/sample").write_text("Heading\n Alpha-01   \nalpha-02\n", encoding="utf-8")
    (project / "src/binary").write_bytes(b"Alpha-99\x00binary")
    (project / "src/huge").write_bytes(b"Alpha-99" + b"a" * (1024 * 1024))
    (project / ".env").write_text("Alpha-03\n", encoding="utf-8")
    (project / "vendor/ignored").write_text("Alpha-04\n", encoding="utf-8")
    (project / ".hidden/ignored").write_text("Alpha-05\n", encoding="utf-8")
    unrelated = room / "unrelated"
    unrelated.mkdir()
    (unrelated / "outside").write_text("Alpha-06\n", encoding="utf-8")
    (project / "linked").symlink_to(unrelated, target_is_directory=True)
    revision = identity(project)
    source = framework / "tests/matrix/io/rooted-workspace-text-search.matrix"
    for flags in ([], ["--emit-binary-nil"]):
        artifact = room / "text-search.nil"
        subprocess.run([compiler, "--quiet", "--no-bundle", *flags, "-I", framework / "nilstd/src",
                        "-o", artifact, source], check=True, timeout=20)

        def run(relative, query, mode="folded", limit=10, entries=1000, error=None, bound=revision):
            result = subprocess.run([interpreter, "--no-ai", artifact, "--", project, bound, relative, query,
                                     mode, str(limit), str(entries)], capture_output=True, text=True, timeout=6)
            assert not result.stderr and result.returncode == int(error is not None), result
            if error is not None:
                assert error in result.stdout and str(project) not in result.stdout, result
            return result.stdout.splitlines()

        hits = run("", "alpha-[0-9]+")
        assert hits[0] == "complete"
        assert set(hits[1:]) == {".env|1|Alpha-03", "src/sample|2|Alpha-01", "src/sample|3|alpha-02"}, hits
        assert run("src", "^alpha-[0-9]+$", "exact") == ["complete", "src/sample|3|alpha-02"]
        assert run("src", "alpha", limit=1) == ["partial", "src/sample|2|Alpha-01"]
        assert run("", "missing", entries=1) == ["partial"]
        assert run("src", "^$") == ["complete", "src/sample|4|"]
        run("", "[", error="unfinished character class")
        run("linked", "alpha", error="open")
        run("../unrelated", "alpha", error="invalid")
        run("", "alpha", error="identity changed", bound="0:0")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="nil-rooted-text-search-") as room:
        check(args.compiler.resolve(), args.interpreter.resolve(), args.root.resolve(), Path(room))
    print("Rooted text search preserved scope, filtering, line offsets, and limits in both NIL encodings.")

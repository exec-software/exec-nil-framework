"""Compare filesystem byte counts through the ELF interpreter to statvfs."""

from argparse import ArgumentParser
import os
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nil-filesystem-space-") as scratch:
        root = Path(scratch)
        artifact = root / "space.nil"
        subprocess.run([
            args.compiler, "--quiet", "--no-bundle", "-I", args.root / "nilstd/src",
            "-o", artifact, args.root / "tests/matrix/io/filesystem-space.matrix",
        ], check=True, timeout=20)

        def run(path, *, error=None):
            completed = subprocess.run(
                [args.interpreter, "--no-ai", artifact, "--", path],
                cwd=root, text=True, capture_output=True, timeout=5,
            )
            assert not completed.stderr, completed.stderr
            if error is not None:
                assert completed.returncode == 1 and error in completed.stdout, completed
                assert str(root) not in completed.stdout, completed.stdout
                return
            assert completed.returncode == 0, completed
            return tuple(map(int, completed.stdout.splitlines()))

        file = root / "résumé"
        file.write_text("fixture")
        (root / "alias").symlink_to(file.name)
        for path in (str(root), file.name, "alias", "/proc/self/mounts"):
            target = root / path
            expected = os.statvfs(target)
            total, free, available = run(path)
            assert total == expected.f_frsize * expected.f_blocks
            assert 0 <= available <= free <= total
            assert free % expected.f_frsize == available % expected.f_frsize == 0
            expected_reserved = (expected.f_bfree - expected.f_bavail) * expected.f_frsize
            assert free - available == expected_reserved

        run("", error="nonempty UTF-8")
        run("nul", error="without NUL bytes")
        run("/" + "x" * 4096, error="exceeds 4096 bytes")
        run(str(root / "does not exist"), error="cannot inspect filesystem")


if __name__ == "__main__":
    main()

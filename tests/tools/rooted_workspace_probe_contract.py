"""Exercise Linux workspace path classification through textual and binary NIL."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def identity_of(path):
    status = path.stat()
    return f"{status.st_dev}:{status.st_ino}"


def verify(interpreter, artifact, fixture):
    root = fixture / "workspace λ"
    root.mkdir()
    child = root / "dir"
    child.mkdir()
    (child / "file λ").write_bytes(b"unchanged")
    outside = fixture / "outside"
    outside.mkdir()
    (outside / "secret").write_bytes(b"outside")
    (root / "linked").symlink_to(outside, target_is_directory=True)
    (root / "dangling").symlink_to(root / "absent")
    os.mkfifo(root / "pipe")
    identity = identity_of(root)

    def probe(relative, expected, *, error=False, root_path=root, root_identity=identity, mode="probe"):
        reply = subprocess.run(
            [interpreter, "--no-ai", artifact, "--", root_path, root_identity, relative, mode],
            check=False, capture_output=True, text=True, timeout=8,
        )
        assert not reply.stderr and reply.returncode == int(error), (relative, reply)
        if error:
            assert expected in reply.stdout and str(root) not in reply.stdout, reply
        else:
            assert reply.stdout.strip() == expected, reply

    probe("dir", "directory")
    probe("dir/file λ", "file")
    probe("missing", "missing")
    probe("missing/parent/file", "missing")
    probe("dir/absent", "missing")
    probe("linked", "symbolic link", error=True)
    probe("linked/secret", "symbolic link", error=True)
    probe("dangling", "symbolic link", error=True)
    probe("pipe", "ordinary file or directory", error=True)
    probe("dir/file λ/child", "non-directory ancestor", error=True)
    probe("dir/../file", "invalid relative path", error=True)
    probe("", "invalid relative path", error=True)
    probe("dir/", "invalid relative path", error=True)
    probe(str(root / "dir"), "invalid relative path", error=True)
    probe("dir", "root identity changed", error=True, root_identity="0:0")

    def check_stat(relative, kind):
        path = root / relative
        stats = path.stat()
        probe(relative, f"{path.name if relative else '.'}|{kind}|{stats.st_size}|{stats.st_mtime_ns // 1000000}", mode="stat")

    check_stat("dir/file λ", "file")
    check_stat("dir", "directory")
    check_stat("", "directory")
    (root / "hardlink").hardlink_to(outside / "secret")
    probe("hardlink", "metadata is unavailable", error=True, mode="stat")
    probe("missing", "cannot inspect", error=True, mode="stat")
    probe("linked/secret", "symbolic link", error=True, mode="stat")
    probe("pipe", "ordinary file or directory", error=True, mode="stat")
    probe("", "root identity changed", error=True, mode="stat", root_identity="0:0")

    dev = Path("/dev")
    null = (dev / "null").lstat()
    probe("null", f"{os.major(null.st_rdev)}:{os.minor(null.st_rdev)}",
          root_path=dev, root_identity=identity_of(dev), mode="device")
    probe("null", "root identity changed", root_path=dev, root_identity="0:0", error=True, mode="device")
    (root / "fake-device").symlink_to(dev / "null")
    for relative in ("fake-device", "pipe", "dir", "dir/file λ", "linked/secret", "missing"):
        probe(relative, "entry is not a character device", error=True, mode="device")
    probe("../null", "invalid relative path", error=True, mode="device")

    moved = root.with_name("prior workspace")
    root.rename(moved)
    root.mkdir()
    (root / "dir").mkdir()
    probe("dir", "root identity changed", error=True)
    probe("", "root identity changed", error=True, mode="stat")
    probe("dir", "directory", root_identity=identity_of(root))
    probe("dir/file λ", "file", root_path=moved)
    assert (moved / "dir/file λ").read_bytes() == b"unchanged"
    assert (outside / "secret").read_bytes() == b"outside"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    args = parser.parse_args()
    framework = Path(__file__).resolve().parents[2]
    source = framework / "tests/matrix/io/rooted-workspace-probe.matrix"
    with tempfile.TemporaryDirectory(prefix="nil-rooted-workspace-probe-") as temporary:
        root = Path(temporary)
        for route, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
            artifact = root / f"probe-{route}.nil"
            subprocess.run(
                [args.compiler.resolve(), "--quiet", "--no-bundle", *flags, "-I", framework / "nilstd/src",
                 "-o", artifact, source],
                check=True, timeout=25,
            )
            fixture = root / route
            fixture.mkdir()
            verify(args.interpreter.resolve(), artifact, fixture)
    print("Verified workspace path probe passed text and binary NIL fixtures.")


if __name__ == "__main__":
    main()

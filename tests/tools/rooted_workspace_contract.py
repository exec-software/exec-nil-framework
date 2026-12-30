"""Exercise rooted workspace entry points through typed textual and binary NIL."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import errno
import fcntl
import hashlib
import os
from pathlib import Path
import stat
import struct
import subprocess
import tempfile

INITIAL = "original ☀\n".encode()
REPLACEMENT = b"\x00A\xc3\xa9\n"


def sha(content):
    return hashlib.sha256(content).hexdigest()


def run_case(interpreter, artifact, directory):
    root = directory / "workspace-ω"
    outside = directory / "outside"
    root.mkdir()
    outside.mkdir()
    sentinel = outside / "outside.txt"
    sentinel.write_bytes(b"never replace")
    child = root / "src-λ"
    child.mkdir()
    edited = child / "code.txt"
    edited.write_bytes(INITIAL)
    edited.chmod(0o751)
    (root / "a.txt").write_bytes(b"a")
    (root / "bad:path").write_bytes(b"colon")
    (root / "folder-symlink").symlink_to(outside, target_is_directory=True)
    (child / "file-symlink").symlink_to(sentinel)
    os.link(sentinel, child / "hard-link")
    os.mkfifo(child / "fifo")
    bad_name = os.fsencode(root) + b"/bad-\xff"
    with open(bad_name, "xb"):
        pass
    alias = directory / "root-alias"
    alias.symlink_to(root, target_is_directory=True)

    def invoke(*args, successful=True, reason=None):
        details = subprocess.run(
            [interpreter, "--no-ai", str(artifact), "--", *(str(arg) for arg in args)],
            text=True, capture_output=True, timeout=10, check=False,
        )
        assert details.returncode == (0 if successful else 1), (args, details.stdout, details.stderr)
        assert not details.stderr, details.stderr
        if reason is not None:
            assert reason in details.stdout and str(root) not in details.stdout, details.stdout
        return details.stdout.strip().splitlines()

    path, identity = invoke("inspect", str(root) + "/.")
    assert path == str(root.resolve())
    root_status = root.stat()
    assert identity == f"{root_status.st_dev}:{root_status.st_ino}"
    invoke("inspect", str(alias) + "/.", successful=False, reason="cannot open root directory")
    invoke("inspect", ".", successful=False, reason="invalid absolute root")

    assert invoke("list", root, identity, "", 8) == ["a.txt\tfile\t1", "src-λ\tdirectory\t0"]
    assert invoke("list", root, identity, "src-λ", 8) == [
        f"code.txt\tfile\t{len(INITIAL)}", "hard-link\tfile\t13",
    ]
    invoke("list", root, identity, "", 1, successful=False, reason="directory entry limit")
    invoke("list", root, identity, "folder-symlink", 8, successful=False, reason="descendant directory")
    invoke("list", root, identity, "../outside", 8, successful=False, reason="relative path")
    invoke("list", root, "0:0", "", 8, successful=False, reason="root identity changed")
    assert invoke("read", root, identity, "src-λ/code.txt", 64) == [sha(INITIAL), str(len(INITIAL))]
    assert invoke("permissions", root, identity, "src-λ/code.txt", 64) == [sha(INITIAL), str(len(INITIAL)), str(0o751)]
    edited.chmod(0o640)
    assert invoke("permissions", root, identity, "src-λ/code.txt", 64) == [sha(INITIAL), str(len(INITIAL)), str(0o640)]
    edited.chmod(0o751)
    invoke("permissions", root, "0:0", "src-λ/code.txt", 64, successful=False, reason="root identity changed")
    invoke("permissions", root, identity, "src-λ/file-symlink", 64, successful=False, reason="regular file")
    invoke("read", root, identity, "src-λ/file-symlink", 64, successful=False, reason="regular file")
    invoke("read", root, identity, "src-λ/fifo", 64, successful=False, reason="regular file")
    invoke("read", root, identity, "src-λ/hard-link", 64, successful=False, reason="singly linked")
    invoke("read", root, identity, "src-λ/code.txt", 4, successful=False, reason="maximum_bytes")
    invoke("read", root, "0:0", "src-λ/code.txt", 64, successful=False, reason="root identity changed")

    def save(digest, successful=True, reason=None, relative="src-λ/code.txt", root_id=identity):
        return invoke("replace", root, root_id, relative, 64, digest, successful=successful, reason=reason)

    save(sha(INITIAL), successful=False, reason="root identity changed", root_id="0:0")
    save(sha(INITIAL), successful=False, reason="invalid relative path", relative="../outside/outside.txt")
    save(sha(INITIAL), successful=False, reason="descendant directory", relative="folder-symlink/outside.txt")
    for relative in ("file-symlink", "hard-link", "fifo", "missing"):
        save(sha(INITIAL), successful=False, reason="eligible writable regular file", relative=f"src-λ/{relative}")
    save("g" * 64, successful=False, reason="invalid arguments")
    save(sha(b"old"), successful=False, reason="content changed")
    with edited.open("rb") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        save(sha(INITIAL), successful=False, reason="destination is busy")
    assert edited.read_bytes() == INITIAL
    assert not list(child.glob(".ny-write-*"))
    assert save(sha(INITIAL)) == [sha(REPLACEMENT)]
    assert edited.read_bytes() == REPLACEMENT
    assert stat.S_IMODE(edited.stat().st_mode) == 0o751
    assert invoke("read", root, identity, "src-λ/code.txt", 64) == [sha(REPLACEMENT), str(len(REPLACEMENT))]
    save(sha(INITIAL), successful=False, reason="content changed")

    edited.write_bytes(INITIAL)

    def independent_save():
        return subprocess.run(
            [interpreter, "--no-ai", str(artifact), "--", "replace", str(root), identity,
             "src-λ/code.txt", "64", sha(INITIAL)], text=True, capture_output=True, timeout=8, check=False,
        )

    with ThreadPoolExecutor(max_workers=2) as parallel:
        attempts = [parallel.submit(independent_save) for _ in range(2)]
        first, second = [future.result() for future in attempts]
    assert sorted([first.returncode, second.returncode]) == [0, 1], (first, second)
    assert edited.read_bytes() == REPLACEMENT and sentinel.read_bytes() == b"never replace"
    assert not list(child.glob(".ny-write-*"))

    # The named-user ACL and its group mask are distinct from st_mode.
    edited.write_bytes(INITIAL)
    acl = struct.pack("<I", 2) + b"".join(
        struct.pack("<HHI", tag, permissions, owner)
        for tag, permissions, owner in (
            (1, 7, 0xFFFFFFFF), (2, 4, os.geteuid() + 1), (4, 4, 0xFFFFFFFF),
            (16, 5, 0xFFFFFFFF), (32, 1, 0xFFFFFFFF),
        )
    )
    try:
        os.setxattr(edited, "system.posix_acl_access", acl)
    except OSError as error:
        if error.errno != errno.ENOTSUP:
            raise
    else:
        assert save(sha(INITIAL)) == [sha(REPLACEMENT)]
        assert stat.S_IMODE(edited.stat().st_mode) == 0o751
        assert os.getxattr(edited, "system.posix_acl_access") == acl

    root.rename(directory / "displaced-original")
    root.mkdir()
    invoke("list", root, identity, "", 8, successful=False, reason="root identity changed")
    invoke("read", root, identity, "src-λ/code.txt", 64, successful=False, reason="root identity changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--interpreter", required=True)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    source = args.root / "tests" / "matrix" / "io" / "rooted-workspace.matrix"
    with tempfile.TemporaryDirectory(prefix="nil-rooted-workspace-") as temporary:
        for binary in (False, True):
            directory = Path(temporary) / ("binary" if binary else "textual")
            directory.mkdir()
            artifact = directory / "workspace.nil"
            subprocess.run(
                [args.compiler, "--quiet", "--no-bundle", *(["--emit-binary-nil"] if binary else []),
                 "-I", str(args.root / "nilstd" / "src"), "-o", str(artifact), str(source)],
                timeout=30, check=True,
            )
            run_case(args.interpreter, artifact, directory)
    print("Root admission, verified listing/read, atomic replacement, stale edits and cooperative contention passed on textual and binary NIL.")


if __name__ == "__main__":
    main()

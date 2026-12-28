"""Exercise rooted workspace listing and conditional saves on Linux hosted routes."""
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


def entry_lines(paths):
    lines = []
    for path in paths:
        info = path.stat()
        kind, size = ("directory", 0) if path.is_dir() else ("file", info.st_size)
        lines.extend((path.name, kind, str(size), str(info.st_mtime_ns // 1_000_000)))
    return lines


def run_case(command, directory, verified):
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

    errors = []

    def invoke(*args, successful=True, reason=None):
        details = subprocess.run(
            [*command, *(str(arg) for arg in args)],
            text=True, capture_output=True, timeout=30, check=False,
        )
        assert details.returncode == (0 if successful else 1), (command, args, details.stdout, details.stderr)
        assert not details.stderr, details.stderr
        if reason is not None:
            assert reason in details.stdout and str(root) not in details.stdout, details.stdout
            errors.append(details.stdout)
        return details.stdout.strip().splitlines()

    root_status = root.stat()
    identity = f"{root_status.st_dev}:{root_status.st_ino}"
    if verified:
        assert invoke("inspect", str(root) + "/.") == [str(root.resolve()), identity]
        invoke("inspect", str(alias) + "/.", successful=False, reason="cannot open root directory")
        invoke("inspect", ".", successful=False, reason="invalid absolute root")

    assert invoke("list", root, identity, "", 2) == entry_lines([root / "a.txt", child])
    assert invoke("list", root, identity, "src-λ", 8) == entry_lines([edited, child / "hard-link"])
    batch = child / "batch"
    batch.mkdir()
    assert invoke("list", root, identity, "src-λ/batch", 8) == []
    # Exercise the entire record array, with names and lengths independent of enumeration order.
    files = [batch / f"λ-{i:03}.bin" for i in range(257)]
    for i, path in reversed(list(enumerate(files))):
        path.write_bytes(b"a" * i)
    assert invoke("list", root, identity, "src-λ/batch", len(files)) == entry_lines(files)
    for limit in (-1, 0, 10001):
        invoke("list", root, identity, "", limit, successful=False, reason="invalid arguments")
    invoke("list", root, identity, "", 1, successful=False, reason="directory entry limit")
    invoke("list", root, identity, "folder-symlink", 8, successful=False, reason="descendant directory")
    invoke("list", root, identity, "../outside", 8, successful=False, reason="relative path")
    if verified:
        invoke("list", root, "", "", 8, successful=False, reason="file.list_verified_rooted_directory: invalid arguments")
        invoke("list", root, "0:0", "", 8, successful=False, reason="root identity changed")
        assert invoke("read", root, identity, "src-λ/code.txt", 64) == [sha(INITIAL), str(len(INITIAL))]
        invoke("read", root, identity, "src-λ/file-symlink", 64, successful=False, reason="regular file")
        invoke("read", root, identity, "src-λ/fifo", 64, successful=False, reason="regular file")
        invoke("read", root, identity, "src-λ/hard-link", 64, successful=False, reason="singly linked")
        invoke("read", root, identity, "src-λ/code.txt", 4, successful=False, reason="maximum_bytes")
        invoke("read", root, "0:0", "src-λ/code.txt", 64, successful=False, reason="root identity changed")

    def save(digest, successful=True, reason=None, relative="src-λ/code.txt", root_id=identity, limit=64):
        return invoke("replace", root, root_id, relative, limit, digest, successful=successful, reason=reason)

    if verified:
        save(sha(INITIAL), successful=False, reason="file.replace_verified_rooted_snapshot: invalid arguments", root_id="")
        save(sha(INITIAL), successful=False, reason="root identity changed", root_id="0:0")
    for limit in (-1, len(REPLACEMENT) - 1, 536870913):
        save(sha(INITIAL), successful=False, reason="invalid arguments", limit=limit)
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
    if verified:
        assert invoke("read", root, identity, "src-λ/code.txt", 64) == [sha(REPLACEMENT), str(len(REPLACEMENT))]
    save(sha(INITIAL), successful=False, reason="content changed")
    assert edited.read_bytes() == REPLACEMENT

    edited.write_bytes(INITIAL)

    def independent_save():
        return subprocess.run(
            [*command, "replace", str(root), identity,
             "src-λ/code.txt", "64", sha(INITIAL)], text=True, capture_output=True, timeout=30, check=False,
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

    if verified:
        root.rename(directory / "displaced-original")
        (root / "src-λ").mkdir(parents=True)
        edited.write_bytes(INITIAL)
        invoke("list", root, identity, "", 8, successful=False, reason="root identity changed")
        invoke("read", root, identity, "src-λ/code.txt", 64, successful=False, reason="root identity changed")
        save(sha(INITIAL), successful=False, reason="root identity changed")
        assert edited.read_bytes() == INITIAL
    return errors


def routes(args, directory, source):
    compiler = [args.compiler, "--quiet", "--no-stdlib", "--sdk-path", args.nilstd]
    for binary in (False, True):
        label = "binary" if binary else "textual"
        artifact = directory / (label + ".nil")
        flags = ["--emit-binary-nil"] if binary else []
        subprocess.run([*compiler, "--no-bundle", *flags, "-o", artifact, source], timeout=30, check=True)
        yield label, [args.interpreter, "--strict-bounds", "--no-ai", artifact, "--"]

    bundle = directory / "app"
    subprocess.run([*compiler, "-o", bundle, source], timeout=30, check=True)
    yield "bundle", [bundle, "--strict-bounds", "--no-ai", "--"]
    if args.llvm == "ON":
        obj = directory / "workspace.o"
        linked = directory / "workspace-linked"
        subprocess.run([args.assembler, "-o", obj, directory / "binary.nil"], timeout=30, check=True)
        subprocess.run([args.linker, "--runtime", args.runtime, "-o", linked, obj], timeout=30, check=True)
        yield "linked", [linked]
        native = directory / "workspace-native"
        subprocess.run([*compiler, "--native", "-o", native, source], timeout=30, check=True)
        yield "native", [native]
        yield "jit", [*compiler, "--native", "--jit", "-o", directory / "workspace-jit", source, "--"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--interpreter", required=True)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--nilstd", type=Path)
    parser.add_argument("--llvm", choices=("ON", "OFF"), default="OFF")
    for name in ("assembler", "linker", "runtime"):
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    args.nilstd = args.nilstd or args.root / "nilstd" / "src"
    if args.llvm == "ON" and not all((args.assembler, args.linker, args.runtime)):
        parser.error("--llvm ON requires --assembler, --linker and --runtime")
    with tempfile.TemporaryDirectory(prefix="nil-rooted-workspace-") as temporary:
        for source in (args.root / "tests/tools/rooted_workspace.ny",
                       args.root / "tests/matrix/io/rooted-workspace.matrix"):
            directory = Path(temporary) / source.suffix[1:]
            directory.mkdir()
            reference = None
            for label, command in routes(args, directory, source):
                work = directory / label
                work.mkdir()
                errors = run_case(command, work, verified=source.suffix == ".matrix")
                if reference is None:
                    reference = errors
                elif errors != reference:
                    raise AssertionError((source.name, label, errors, reference))
                print(source.name, label, "rooted workspace contract passed")


if __name__ == "__main__":
    main()

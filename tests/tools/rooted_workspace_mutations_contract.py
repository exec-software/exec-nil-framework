"""Exercise Linux rooted file mutations through textual and binary Matrix NIL."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
from hashlib import sha256
from pathlib import Path
import os
import stat
import subprocess
import tempfile


def identity_of(path):
    stats = path.stat()
    return f"{stats.st_dev}:{stats.st_ino}"


def check_route(interpreter, artifact, workspace):
    root = workspace / "root-λ"
    root.mkdir()
    outside = workspace / "outside"
    outside.mkdir()
    witness = outside / "unchanged.txt"
    witness.write_bytes(b"outside witness")
    (root / "escape").symlink_to(outside, target_is_directory=True)
    (root / "link.txt").symlink_to(witness)
    os.mkfifo(root / "fifo")
    root_id = identity_of(root)

    def invoke(action, path, extra=None, parents=False, *, content="", replacement=None, root_identity=root_id, cwd_root=root, umask=-1):
        mode = content if action in ("tree", "publish-versioned", "publish-versioned-owned", "unlink-versioned-owned",
                                     "replace-versioned-owned") else ("yes" if parents else "no")
        flags = [] if extra is None else [extra, mode]
        if replacement is not None:
            flags.append(replacement)
        return subprocess.run(
            [interpreter, "--no-ai", str(artifact), "--", action, str(cwd_root), root_identity, path, *flags],
            text=True, capture_output=True, check=False, timeout=10, umask=umask,
        )

    def require(action, path, extra=None, parents=False, *, expected=None, reason=None, **kwargs):
        run = invoke(action, path, extra, parents, **kwargs)
        assert not run.stderr, run.stderr
        if reason is None:
            assert run.returncode == 0 and run.stdout.strip() == expected, (
                action, path, run.returncode, run.stdout,
            )
        else:
            assert run.returncode == 1 and reason in run.stdout and str(root) not in run.stdout, (
                action, path, run.returncode, run.stdout,
            )

    require("create", "main.txt", "file", expected="main.txt\tfile\t0")
    main = root / "main.txt"
    assert main.read_bytes() == b""
    main.write_bytes(b"original contents")
    main.chmod(0o751)
    original = main.stat()
    require("create", "main.txt", "file", reason="destination already exists")
    assert main.read_bytes() == b"original contents"
    require("create", "side/deep/leaf", "directory", True, expected="leaf\tdirectory\t0")
    assert (root / "side/deep/leaf").is_dir()
    require("create", "side/deep/entry-λ.txt", "file", expected="entry-λ.txt\tfile\t0")
    require("create", "folder-not-made/leaf", "file", reason="workspace parent")
    assert not (root / "folder-not-made").exists()

    for rejected in ("", "bad/../path", "/absolute", "double//slash", "trailing/"):
        require("create", rejected, "file", True, reason="invalid arguments")
    require("create", "unsupported", "socket", reason="invalid arguments")
    require("create", "escape/file.txt", "file", True, reason="workspace parent")
    require("create", "link.txt", "file", reason="destination already exists")
    require("create", "wrong-root.txt", "file", reason="root identity changed", root_identity="0:0")

    pci = root / "devices/pci0000:00/0000:00:18.3/hwmon/hwmon0"
    pci.mkdir(parents=True)
    require("inspect-directory", str(pci.relative_to(root)), expected=f"{pci}\t{identity_of(pci)}")
    require("inspect-directory", str(pci.relative_to(root)), reason="root identity changed", root_identity="0:0")
    require("inspect-directory", "devices/pci0000:00/../outside", reason="expected a relative directory")
    require("inspect-directory", "devices\\pci0000:00", reason="expected a relative directory")
    (root / "devices/alias:0").symlink_to(outside, target_is_directory=True)
    require("inspect-directory", "devices/alias:0", reason="cannot open the rooted directory")
    require("create", "devices/file:0", "file", reason="invalid arguments")
    access = root / "mode.txt"
    access.write_text("untouched")
    access.chmod(0o600)
    require("access", "mode.txt", expected=f"file\t{identity_of(access)}")
    require("access", "mode.txt", reason="root identity changed", root_identity="0:0")
    require("access", "link.txt", reason="expected a singly linked")
    require("access", "fifo", reason="expected a singly linked")
    require("access", "escape/unchanged.txt", reason="cannot open ancestor directory")
    access.chmod(0o400)
    if os.geteuid() != 0:
        require("access", "mode.txt", reason="effective read and write access")
    assert access.read_text() == "untouched"

    nested_publish = root / "published/deep/data-λ.txt"
    require("publish", "published/deep/data-λ.txt", "complete λ\n", True, expected="1")
    assert nested_publish.read_bytes() == "complete λ\n".encode("utf-8")
    assert stat.S_IMODE(nested_publish.stat().st_mode) == 0o600
    require("publish-binary", "published/data.bin", "", expected="1")
    assert (root / "published/data.bin").read_bytes() == bytes((0, 128, 255))
    require("publish", "published/deep/data-λ.txt", "rejected", reason="destination already exists")
    require("publish", "main.txt", "rejected", reason="destination already exists")
    require("publish", "link.txt", "rejected", reason="destination already exists")
    require("publish", "escape/new/file.txt", "rejected", True, reason="workspace parent")
    require("publish", "not-created/file.txt", "rejected", reason="workspace parent")
    require("publish", "missing/" + "z" * 256, "rejected", True, reason="cannot publish staging file")
    require("publish", "../outside.txt", "rejected", True, reason="invalid relative path")
    require("publish", "wrong-file.txt", "rejected", True, reason="root identity changed", root_identity="0:0")
    assert nested_publish.read_bytes() == "complete λ\n".encode("utf-8")
    assert main.read_bytes() == b"original contents"
    assert witness.read_bytes() == b"outside witness"
    assert list(outside.iterdir()) == [witness]
    assert not (root / "not-created").exists() and not (root / "missing").exists()
    assert not (root / "wrong-file.txt").exists()

    def capture_missing(path):
        outcome = invoke("capture-missing", path)
        assert outcome.returncode == 0 and len(outcome.stdout.strip()) == 64, outcome
        return outcome.stdout.strip()

    for rejected in ("../outside.txt", "escape/file.txt", "main.txt", "fifo", "link.txt"):
        assert invoke("capture-missing", rejected).returncode == 1
    deep_file = "expected/deep/path.txt"
    revision = capture_missing(deep_file)
    assert not (root / "expected").exists()
    require("publish-versioned", "expected/deep/other.txt", revision, reason="destination changed")
    with ThreadPoolExecutor(max_workers=2) as workers:
        attempts = [workers.submit(invoke, "publish-versioned", deep_file, revision, content=body, umask=0)
                    for body in ("λ" * 15000, "β" * 16000)]
        complete = [attempt.result() for attempt in attempts]
    assert sorted(result.returncode for result in complete) == [0, 1], complete
    assert (root / deep_file).read_text() in ("λ" * 15000, "β" * 16000)
    assert stat.S_IMODE((root / deep_file).stat().st_mode) == 0o600
    require("publish-versioned", deep_file, revision, reason="destination changed")

    direct = "expected/empty.txt"
    revision = capture_missing(direct)
    (root / "expected/sibling").touch()
    require("publish-versioned", direct, revision, expected="1")
    assert (root / direct).read_bytes() == b""
    revision = capture_missing("expected/elsewhere/path.txt")
    (root / "expected").rename(root / "displaced")
    (root / "expected").mkdir()
    require("publish-versioned", "expected/elsewhere/path.txt", revision, reason="destination changed")
    assert not (root / "expected/elsewhere").exists() and not (root / "displaced/elsewhere").exists()
    revision = capture_missing("future/path.txt")
    (root / "future").mkdir()
    require("publish-versioned", "future/path.txt", revision, reason="destination changed")
    assert not (root / "future/path.txt").exists()
    direct = "already-claimed.txt"
    revision = capture_missing(direct)
    (root / direct).symlink_to(outside / "missing")
    require("publish-versioned", direct, revision, reason="destination changed")
    assert (root / direct).is_symlink() and not (outside / "missing").exists()
    capped = "too-much/content.txt"
    require("publish-versioned", capped, capture_missing(capped), reason="invalid arguments", content="a" * 65537)
    assert not (root / "too-much").exists()
    assert not list(root.rglob(".ny-write-*"))

    # Typical service directories and files are readable by other users.
    root.chmod(0o755)
    unit = root / "services" / "engine.service.d"
    unit.mkdir(parents=True)
    unit.parent.chmod(0o755)
    unit.chmod(0o755)
    override = unit / "allocation.conf"
    relative = str(override.relative_to(root))
    payload = "[Service]\n# synthetic λ\n".encode()
    override.write_bytes(payload)
    override.chmod(0o644)

    def captured_file():
        outcome = invoke("capture-file-revision", relative)
        assert outcome.returncode == 0, outcome
        digest, revision = outcome.stdout.strip().split("\t")
        assert digest == sha256(override.read_bytes()).hexdigest() and len(revision) == 64, outcome
        return digest, revision

    digest, revision = captured_file()
    require("unlink-versioned-owned", relative, "0" * 64, reason="content or parent changed", content=revision)
    require("unlink-versioned-owned", relative, digest, reason="target revision changed", content="0" * 64)
    require("unlink-versioned-owned", relative, digest, reason="root identity changed", content=revision, root_identity="0:0")
    require("unlink-versioned-owned", "escape/unchanged.txt", digest, reason="owned directories", content=revision)
    with override.open("rb") as locked:
        fcntl.flock(locked, fcntl.LOCK_EX)
        require("unlink-versioned-owned", relative, digest, reason="target is busy", content=revision)
    for mode in (0o775, 0o757):
        unit.parent.chmod(mode)
        require("unlink-versioned-owned", relative, digest, reason="owned directories", content=revision)
    unit.parent.chmod(0o755)
    override.chmod(0o664)
    digest, unsafe_revision = captured_file()
    require("unlink-versioned-owned", relative, digest, reason="eligible owned", content=unsafe_revision)
    override.chmod(0o644)
    override.write_bytes(b"x" * 65537)
    oversized_digest, oversized_revision = captured_file()
    require("unlink-versioned-owned", relative, oversized_digest, reason="eligible owned", content=oversized_revision)
    assert override.stat().st_size == 65537
    override.write_bytes(payload)
    digest, revision = captured_file()
    hard_link = override.with_suffix(".link")
    hard_link.hardlink_to(override)
    require("unlink-versioned-owned", relative, digest, reason="eligible owned", content=revision)
    hard_link.unlink()
    digest, revision = captured_file()
    moved_override = override.with_suffix(".held")
    override.rename(moved_override)
    override.write_bytes(payload)
    override.chmod(0o644)
    require("unlink-versioned-owned", relative, digest, reason="target revision changed", content=revision)
    assert override.read_bytes() == moved_override.read_bytes() == payload
    digest, revision = captured_file()
    answer = invoke("unlink-versioned-owned", relative, digest, content=revision)
    assert answer.returncode == 0 and not answer.stderr and not override.exists(), answer
    missing = answer.stdout.strip()
    assert missing == capture_missing(relative)
    require("unlink-versioned-owned", relative, digest, reason="eligible owned", content=revision)
    override.symlink_to(moved_override)
    require("unlink-versioned-owned", relative, digest, reason="eligible owned", content=revision)
    assert override.is_symlink() and moved_override.read_bytes() == payload
    override.unlink()
    require("capture-owned-missing", relative, expected=missing)
    unit.chmod(0o775)
    require("capture-owned-missing", relative, reason="owned directories")
    require("publish-versioned-owned", relative, missing, reason="destination changed", content="not published")
    unit.chmod(0o755)
    published = invoke("publish-versioned-owned", relative, missing, content="baseline fallback")
    assert published.returncode == 0 and not published.stderr, published
    assert published.stdout.strip() == captured_file()[1]
    assert stat.S_IMODE(override.stat().st_mode) == 0o600
    require("publish-versioned-owned", relative, missing, reason="destination changed", content="not replaced")
    assert override.read_bytes() == b"baseline fallback" and moved_override.read_bytes() == payload
    digest, revision = captured_file()
    replacement = invoke("replace-versioned-owned", relative, digest, content=revision, replacement="new configuration")
    assert replacement.returncode == 0 and not replacement.stderr, replacement
    fresh_digest, fresh_revision = captured_file()
    assert replacement.stdout.strip() == fresh_revision and fresh_revision != revision
    assert override.read_bytes() == b"new configuration" and stat.S_IMODE(override.stat().st_mode) == 0o600
    require("replace-versioned-owned", relative, digest, reason="destination revision changed",
            content=revision, replacement="old confirmation")
    unit.chmod(0o775)
    require("replace-versioned-owned", relative, fresh_digest, reason="owned directories",
            content=fresh_revision, replacement="shared folder")
    unit.chmod(0o755)
    assert override.read_bytes() == b"new configuration" and moved_override.read_bytes() == payload
    assert not list(root.rglob(".nil-remove-*"))

    nested = "missing-unit/deep/edited.conf"
    token = invoke("capture-owned-missing", nested)
    assert token.returncode == 0 and not (root / "missing-unit").exists(), token
    published = invoke("publish-versioned-owned", nested, token.stdout.strip(), content="new configuration", umask=0)
    snapshot = invoke("capture-file-revision", nested)
    assert published.returncode == snapshot.returncode == 0 and not published.stderr, (published, snapshot)
    assert published.stdout.strip() == snapshot.stdout.strip().split("\t")[1]
    assert stat.S_IMODE((root / "missing-unit").stat().st_mode) == 0o700
    assert stat.S_IMODE((root / "missing-unit/deep").stat().st_mode) == 0o700
    assert stat.S_IMODE((root / nested).stat().st_mode) == 0o600

    contents = ("first producer" * 2000, "second producer" * 2000)
    with ThreadPoolExecutor(max_workers=2) as workers:
        publications = [workers.submit(invoke, "publish", "contested/one.txt", body, True) for body in contents]
        results = [operation.result() for operation in publications]
    assert sorted(result.returncode for result in results) == [0, 1], results
    assert (root / "contested/one.txt").read_text(encoding="utf-8") in contents
    assert not list(root.rglob(".ny-write-*"))

    require("rename", "main.txt", "side/deep/entry-λ.txt", reason="destination already exists")
    require("rename", "main.txt", "link.txt", reason="destination already exists")
    require("rename", "main.txt", "escape/nope.txt", True, reason="workspace parent")
    require("rename", "link.txt", "nope.txt", reason="ordinary file or directory")
    require("rename", "fifo", "nope.txt", reason="ordinary file or directory")
    require("rename", "side", "side/child/not-made", True, reason="cannot move")
    assert not (root / "side/child").exists()
    assert main.read_bytes() == b"original contents" and (root / "link.txt").is_symlink()

    too_long = "z" * 256
    for action, to_create in (("create", "undo-create"), ("rename", "undo-rename")):
        doomed = f"{to_create}/second/{too_long}"
        if action == "create":
            require(action, doomed, "file", True, reason="could not create workspace file")
        else:
            require(action, "main.txt", doomed, True, reason="could not publish workspace entry")
        assert not (root / to_create).exists(), list(root.iterdir())

    require("rename", "main.txt", "moved/deep/new.txt", True, expected="new.txt\tfile\t17")
    moved = root / "moved/deep/new.txt"
    assert not main.exists()
    assert moved.read_bytes() == b"original contents"
    assert moved.stat().st_ino == original.st_ino
    assert stat.S_IMODE(moved.stat().st_mode) == 0o751
    require("rename", "side/deep/leaf", "renamed", expected="renamed\tdirectory\t0")
    assert (root / "renamed").is_dir() and not (root / "side/deep/leaf").exists()

    tree = root / "renamed"
    (tree / "deep").mkdir()
    (tree / "deep/data").write_bytes(b"fixture")
    (tree / "outside-link").symlink_to(outside, target_is_directory=True)
    require("remove", "renamed", expected="1")
    require("remove", "renamed", expected="1")
    require("remove", "link.txt", reason="linked target is refused")
    require("remove", "", reason="nonempty rooted relative path")
    assert not tree.exists()
    assert (root / "link.txt").is_symlink() and witness.read_bytes() == b"outside witness"
    assert not list(root.rglob(".nil-remove-*"))

    # Competing no-clobber renames leave the losing source and one destination.
    for name in ("first.txt", "second.txt"):
        (root / name).write_text(name, encoding="ascii")
    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(invoke, "rename", name, "winner.txt")
                   for name in ("first.txt", "second.txt")]
        contenders = [future.result() for future in futures]
    assert sorted(contender.returncode for contender in contenders) == [0, 1], contenders
    winner = (root / "winner.txt").read_text(encoding="ascii")
    assert winner in ("first.txt", "second.txt") and not (root / winner).exists()
    assert (root / ("first.txt" if winner == "second.txt" else "second.txt")).is_file()
    assert not list(root.rglob(".ny-write-*"))
    assert witness.read_bytes() == b"outside witness"

    def tree_identity(name):
        path = root / name
        return f"{path}\t{identity_of(path)}"

    private = root / "private-λ"
    with ThreadPoolExecutor(max_workers=2) as workers:
        operations = [workers.submit(invoke, "private-directory", private.name, umask=0)
                      for _ in range(2)]
        contenders = [operation.result() for operation in operations]
    assert sorted(contender.returncode for contender in contenders) == [0, 1], contenders
    assert any(contender.stdout.strip() == tree_identity(private.name) for contender in contenders)
    assert stat.S_IMODE(private.stat().st_mode) == 0o700 and not list(private.iterdir())
    existing = root / "other-cache"
    existing.mkdir(mode=0o755)
    existing.chmod(0o755)
    original = existing.stat()
    private_file = existing / "contents"
    private_file.write_bytes(b"keep original")
    for collision in (existing.name, "escape", "link.txt"):
        require("private-directory", collision, reason="destination already exists")
    assert existing.stat().st_ino == original.st_ino
    assert stat.S_IMODE(existing.stat().st_mode) == 0o755
    assert private_file.read_bytes() == b"keep original"
    assert witness.read_bytes() == b"outside witness"
    assert not list(root.glob(".ny-write-*"))

    for child in ("", "escape/child", "/absolute", ".", ".."):
        require("private-directory", child, reason="expected a child directory")
    require("private-directory", "blocked", reason="root identity changed", root_identity="0:0")
    require("private-directory", "blocked", reason="cannot open root directory",
            root_identity=identity_of(outside), cwd_root=root / "escape")
    require("private-directory", "blocked", reason="cannot create a mode 0700 directory", umask=0o777)
    assert not (root / "blocked").exists() and not list(root.glob(".ny-write-*"))

    tree = root / "project-λ"
    contents = "tree λ\n"
    run = invoke("tree", tree.name, "empty.txt", content=contents)
    assert run.returncode == 0 and run.stdout.strip() == tree_identity(tree.name), run
    assert (tree / "nested/leaf.txt").read_bytes() == contents.encode("utf-8")
    assert (tree / "empty.txt").read_bytes() == b""
    require("tree", tree.name, "replace.txt", reason="destination already exists")
    assert not (tree / "replace.txt").exists()
    require("tree", "escape", "witness.txt", reason="destination already exists")
    assert not (outside / "witness.txt").exists()
    require("tree", "nested/project", "extra.txt", reason="expected a child directory")
    for path, reason in (
        ("../invalid.txt", "file paths must stay inside the new directory"),
        ("nested/leaf.txt", "cannot write"),
        ("nested", "cannot write"),
        ("z" * 4097, "path or content size limit"),
    ):
        entries = sorted(root.iterdir())
        require("tree", "incomplete", path, reason=reason)
        assert sorted(root.iterdir()) == entries

    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(invoke, "tree", "one-project", name + ".txt", content=name)
                   for name in ("first", "second")]
        contenders = [future.result() for future in futures]
    assert sorted(contender.returncode for contender in contenders) == [0, 1], contenders
    assert any(contender.stdout.strip() == tree_identity("one-project") for contender in contenders)
    contents = (root / "one-project/nested/leaf.txt").read_text(encoding="ascii")
    assert contents in ("first", "second")
    assert {path.name for path in (root / "one-project").iterdir()} == {"nested", f"{contents}.txt"}
    assert not list(root.rglob(".ny-write-*"))

    # The successful absolute path must fit a Linux pathname with its NUL.
    long_root = workspace.resolve()
    while len(os.fsencode(long_root)) < 3841:
        long_root /= "d" * 230
        long_root.mkdir()
    long_identity = identity_of(long_root)
    destination = "z" * (4095 - len(os.fsencode(long_root)))
    require("tree", destination, "extra.txt", reason="destination path is too long",
            root_identity=long_identity, cwd_root=long_root)
    assert not list(long_root.iterdir())
    destination = destination[:-1]
    run = invoke("tree", destination, "extra.txt", root_identity=long_identity, cwd_root=long_root)
    long_child = long_root / destination
    assert run.returncode == 0 and run.stdout.strip() == f"{long_child}\t{identity_of(long_child)}", run

    root.rename(workspace / "previous-root")
    root.mkdir()
    require("create", "stale.txt", "file", reason="root identity changed")
    assert not (root / "stale.txt").exists()
    require("tree", "stale-project", "file.txt", reason="root identity changed")
    require("private-directory", "stale-downloads", reason="root identity changed")
    assert not list(root.iterdir())


def check_ny_tree_route(interpreter, artifact, workspace):
    root = workspace / "ny-root"
    root.mkdir()
    run = subprocess.run(
        [interpreter, "--no-ai", str(artifact), "--", str(root), identity_of(root)],
        text=True, capture_output=True, check=False, timeout=10,
    )
    child = root / "empty"
    private = root / "private"
    assert run.returncode == 0 and run.stdout.splitlines() == [
        str(child.resolve()), f"{private}\t{identity_of(private)}",
    ], run
    assert set(root.iterdir()) == {child, private} and not list(child.iterdir()) and not list(private.iterdir())
    assert stat.S_IMODE(private.stat().st_mode) == 0o700


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--interpreter", required=True)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    matrix_fixture = args.root / "tests" / "matrix" / "io" / "rooted-workspace-mutations.matrix"
    ny_fixture = args.root / "tests" / "language" / "rooted-workspace-tree.ny"
    with tempfile.TemporaryDirectory(prefix="nil-rooted-workspace-mutations-") as temporary:
        for binary in (False, True):
            directory = Path(temporary) / ("binary" if binary else "textual")
            directory.mkdir()
            for fixture, check in ((matrix_fixture, check_route), (ny_fixture, check_ny_tree_route)):
                artifact = directory / (fixture.stem + ".nil")
                subprocess.run(
                    [args.compiler, "--quiet", "--no-bundle", *(["--emit-binary-nil"] if binary else []),
                     "-I", str(args.root / "nilstd" / "src"), "-o", str(artifact), str(fixture)],
                    check=True, timeout=30,
                )
                check(args.interpreter, artifact, directory)
    print("Rooted entry mutations, private directory creation, and atomic tree publication passed in Matrix and Ny on textual and binary NIL.")


if __name__ == "__main__":
    main()

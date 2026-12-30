"""Verify the resumable rooted staging STL on textual and ELF binary NIL."""

import argparse
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import stat
import subprocess
import tempfile


PREFIX = bytes((0, 128, 255))
CONTENTS = PREFIX + b"tail\xc3\x00"
SIZE = len(CONTENTS)
DIGEST = sha256(CONTENTS).hexdigest()


def identity(directory):
    state = directory.stat()
    return f"{state.st_dev}:{state.st_ino}"


def private_file(path, contents):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(contents)


def check(interpreter, artifact, workspace):
    root = workspace / "staging"
    root.mkdir(mode=0o700)
    parent = root / "cache"
    parent.mkdir(mode=0o700)
    root_identity = identity(root)
    stage = parent / "payload.incomplete"
    final = parent / "payload.bin"

    def run(action, wanted, *, failed=False, partial="cache/payload.incomplete", destination="cache/payload.bin",
            root_id=root_identity, size=SIZE, digest=DIGEST, extra=()):
        completed = subprocess.run([
            str(interpreter), "--no-ai", str(artifact), "--", action, str(root), root_id, partial, destination,
            str(size), digest, *extra,
        ], text=True, capture_output=True, timeout=5, check=False)
        assert completed.returncode == int(failed) and not completed.stderr, completed
        assert wanted in completed.stdout if failed else completed.stdout.strip() == wanted, completed
        assert str(root) not in completed.stdout

    run("read-staged", "ok")
    run("pause", "ok")
    assert stat.S_IMODE(stage.stat().st_mode) == 0o600 and stage.read_bytes() == PREFIX and not final.exists()
    with stage.open("rb") as claimed:
        fcntl.flock(claimed, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run("size", "already in use", failed=True)
    run("size", "3")
    run("verify-one", "1")
    run("window", "verification window", failed=True)
    run("unaligned", "offset must match", failed=True)
    assert stage.read_bytes() == PREFIX and not final.exists()
    run("resume", "ok")
    assert not stage.exists() and final.read_bytes() == CONTENTS
    assert stat.S_IMODE(final.stat().st_mode) == 0o600
    checked_path = "cache/payload.bin"
    owned_parent = root / "manual"
    owned_parent.mkdir(mode=0o755)
    owned = owned_parent / "weights.gguf"
    private_file(owned, CONTENTS)
    owned.chmod(0o644)
    run("owned-digest", "ok", partial="manual/weights.gguf")
    run("owned-digest", "digest byte limit", failed=True, partial="manual/weights.gguf", size=SIZE - 1)
    run("owned-digest", "root identity changed", failed=True, partial="manual/weights.gguf", root_id="0:0")
    run("owned-digest-no-alias", "cannot publish an alias", failed=True, partial="manual/weights.gguf")
    owned.chmod(0o664)
    run("owned-digest", "not owner-controlled", failed=True, partial="manual/weights.gguf")
    owned.chmod(0o644)
    owned_parent.chmod(0o777)
    run("owned-digest", "owner-controlled directory tree", failed=True, partial="manual/weights.gguf")
    owned_parent.chmod(0o755)
    assert owned.read_bytes() == CONTENTS
    os.utime(final, ns=(1_000_000, final.stat().st_mtime_ns))
    stamp_before = final.stat()
    run("check-early", "check is incomplete", failed=True, partial=checked_path)
    run("check-append", "read-only verification", failed=True, partial=checked_path)
    run("check-read", "ok", partial=checked_path)
    run("check-read-outside", "ok", partial=checked_path)
    run("check-discard", "read-only verification", failed=True, partial=checked_path)
    run("check-finish", "published file size does not match", failed=True, partial=checked_path, size=SIZE + 1)
    run("check-finish", "ok", partial=checked_path)
    run("check-witness", "ok", partial=checked_path)
    run("check-witness", "checksum does not match", failed=True, partial=checked_path, digest="0" * 64)
    run("reader", "ok", partial=checked_path, size=SIZE + 1)
    run("reader", "reader byte limit", failed=True, partial=checked_path, size=SIZE - 1)
    removable = parent / "remove.bin"
    private_file(removable, CONTENTS)
    run("unlink", "root identity changed", failed=True, partial="cache/remove.bin", root_id="0:0")
    run("unlink", "ok", partial="cache/remove.bin")
    assert not removable.exists()
    alias = parent / "alias.bin"
    alias.symlink_to(final.name)
    run("same-file", "same", partial="cache/alias.bin", destination=checked_path)
    run("same-file", "different", partial=checked_path, destination="cache/not-present.bin")
    run("same-file", "different", partial="cache", destination="cache")
    alias.unlink()
    stamp_after = final.stat()
    assert (stamp_after.st_ino, stamp_after.st_atime_ns, stamp_after.st_mtime_ns, stamp_after.st_ctime_ns) == (
        stamp_before.st_ino, stamp_before.st_atime_ns, stamp_before.st_mtime_ns, stamp_before.st_ctime_ns,
    )
    assert final.read_bytes() == CONTENTS and not stage.exists()
    run("check-finish", "cannot open a private regular published file", failed=True)
    assert not stage.exists(), "read-only check created an absent file"
    corrupted = parent / "corrupted.bin"
    private_file(corrupted, b"x" * SIZE)
    run("check-finish", "published file checksum does not match", failed=True, partial="cache/corrupted.bin")
    assert corrupted.read_bytes() == b"x" * SIZE

    run("stage", "3")
    assert stage.read_bytes() == PREFIX
    run("resume", "destination already exists", failed=True)
    assert stage.read_bytes() == CONTENTS and final.read_bytes() == CONTENTS
    run("reset", "0")
    assert stage.stat().st_size == 0
    run("discard", "ok")
    assert not stage.exists() and final.read_bytes() == CONTENTS

    private_file(stage, bytes((1, 128, 255)))
    run("resume", "checksum does not match", failed=True)
    assert stage.read_bytes() != CONTENTS and final.read_bytes() == CONTENTS
    run("discard", "ok")
    private_file(stage, CONTENTS)
    run("publish", "ok", destination="cache/other.bin")
    assert (parent / "other.bin").read_bytes() == CONTENTS

    witness = workspace / "witness"
    private_file(witness, b"unchanged")
    stage.symlink_to(witness)
    run("discard", "cannot open a private regular", failed=True)
    stage.unlink()
    os.link(witness, stage)
    run("discard", "not private", failed=True)
    stage.unlink()
    os.mkfifo(stage, 0o600)
    run("size", "cannot open a private regular", failed=True)
    stage.unlink()
    private_file(stage, b"")
    stage.chmod(0o644)
    run("discard", "not private", failed=True)
    assert stage.exists() and witness.read_bytes() == b"unchanged"
    stage.unlink()
    run("size", "root identity changed", failed=True, root_id="0:0")
    run("size", "invalid staged file paths", failed=True, partial="cache/../escape")
    run("size", "invalid staged file paths", failed=True, destination="different/payload")
    run("size", "invalid staged file paths", failed=True, digest=DIGEST.upper())
    run("size", "private parent", failed=True, partial="not-made/stage", destination="not-made/file")
    assert not (root / "not-made").exists()
    parent.chmod(0o755)
    run("size", "private parent", failed=True)
    parent.chmod(0o700)

    linked = "models/snapshots/revision/subfolder/payload.bin"
    blob = "models/blobs/digest"
    linked_path = root / linked
    blob_path = root / blob
    linked_path.parent.mkdir(parents=True, mode=0o755)
    blob_path.parent.mkdir(mode=0o755)
    for directory in [root / "models", root / "models/snapshots", root / "models/snapshots/revision",
                      linked_path.parent, blob_path.parent]:
        directory.chmod(0o755)
    blob_path.write_bytes(CONTENTS)
    blob_path.chmod(0o644)
    os.utime(blob_path, ns=(1_000_000, blob_path.stat().st_mtime_ns))
    blob_stamp = blob_path.stat()
    target = "../../../blobs/digest"
    linked_path.symlink_to(target)
    run("linked-check", "ok", partial=linked, destination=blob)
    run("linked-check", "ok", partial="", destination=blob)
    run("linked-check", "root identity", failed=True, root_id="", partial=linked, destination=blob)
    run("linked-check", "root identity changed", failed=True, root_id="0:0", partial=linked, destination=blob)
    run("linked-copy", "ok", partial=linked, destination=blob)
    assert (parent / "copied.bin").read_bytes() == CONTENTS
    run("linked-race", "changed", failed=True, partial=linked, destination=blob)
    linked_path.with_name(linked_path.name + ".old").rename(linked_path)
    for wrong in (str(blob_path), "../../../../staging/models/blobs/digest", "../../../blobs/other"):
        linked_path.unlink()
        linked_path.symlink_to(wrong)
        run("linked-check", "does not name", failed=True, partial=linked, destination=blob)
    linked_path.unlink()
    linked_path.symlink_to(target)
    alternate = blob_path.with_name("other")
    alternate.symlink_to(blob_path.name)
    run("linked-check", "owner-controlled regular file", failed=True, partial="", destination="models/blobs/other")
    alternate.unlink()
    os.link(blob_path, alternate)
    run("linked-check", "owner-controlled", failed=True, partial=linked, destination=blob)
    alternate.unlink()
    linked_path.parent.chmod(0o775)
    run("linked-check", "does not name", failed=True, partial=linked, destination=blob)
    linked_path.parent.chmod(0o755)
    run("linked-check", "ok", partial=linked, destination=blob)
    assert os.readlink(linked_path) == target
    after = blob_path.stat()
    assert (after.st_ino, after.st_atime_ns, after.st_mtime_ns, stat.S_IMODE(after.st_mode)) == (
        blob_stamp.st_ino, blob_stamp.st_atime_ns, blob_stamp.st_mtime_ns, 0o644,
    )
    assert blob_path.read_bytes() == CONTENTS

    object_name = "fresh/blobs/" + DIGEST
    object_file = root / object_name
    alias_name = "fresh/snapshots/commit/weights/new.bin"
    alias_file = root / alias_name
    run("anonymous-cancel", "ok", partial=object_name, destination=alias_name)
    assert not list(object_file.parent.iterdir()) and not alias_file.exists()
    run("anonymous-link", "checksum does not match", failed=True, partial=object_name, destination=alias_name, digest="0" * 64)
    run("anonymous-link", "invalid rooted link path", failed=True, partial=object_name, destination="../external.bin")
    assert not list(object_file.parent.iterdir()) and not alias_file.exists()
    run("anonymous-link", "ok", partial=object_name, destination=alias_name)
    assert alias_file.readlink().as_posix() == "../../../blobs/" + DIGEST
    assert alias_file.read_bytes() == CONTENTS and stat.S_IMODE(object_file.stat().st_mode) == 0o600
    existing = alias_file.lstat()
    run("anonymous-existing", "ok", partial=object_name, destination=alias_name)
    assert alias_file.lstat().st_ino == existing.st_ino
    assert set(object_file.parent.iterdir()) == {object_file}

    race = "race/blobs/" + DIGEST
    aliases = [f"race/snapshots/commit{index}/weights/new.bin" for index in range(2)]
    contenders = [subprocess.Popen([
        str(interpreter), "--no-ai", str(artifact), "--", "anonymous-link", str(root), root_identity, race, alias,
        str(SIZE), DIGEST,
    ], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for alias in aliases]
    results = [process.communicate(timeout=8) for process in contenders]
    assert sorted(process.returncode for process in contenders) == [0, 1], results
    winner = (root / race).stat()
    for alias, process, (output, error) in zip(aliases, contenders, results):
        assert not error, error
        if process.returncode:
            assert "staged file destination already exists" in output
            run("anonymous-existing", "ok", partial=race, destination=alias)
        assert (root / alias).read_bytes() == CONTENTS
    assert (root / race).stat().st_ino == winner.st_ino
    assert set((root / race).parent.iterdir()) == {root / race}

    occupied = alias_file.with_name("occupied.bin")
    occupied.write_bytes(b"existing user entry")
    occupied.chmod(0o644)
    absent = "fresh/blobs/unused"
    run("anonymous-link", "link destination already exists", failed=True, partial=absent,
        destination=occupied.relative_to(root).as_posix())
    assert not (root / absent).exists() and occupied.read_bytes() == b"existing user entry"
    run("anonymous-only", "ok", partial="fresh/blobs/unlinked")
    assert (object_file.parent / "unlinked").read_bytes() == CONTENTS

    huge = (1 << 31) + 19
    private_file(stage, b"")
    os.truncate(stage, huge)
    run("size", str(huge), size=huge)
    run("verify-one", "1", size=huge)
    run("discard", "ok", size=huge)
    assert not stage.exists()

    stream_file = "stream/payload"
    target = root / stream_file
    receipt = f"{SIZE} {DIGEST}"
    run("stream-unsealed", "not sealed", failed=True, partial=stream_file)
    run("stream-publish", "byte limit", failed=True, partial=stream_file, size=SIZE - 1)
    run("stream-discard", receipt, partial=stream_file, size=huge)
    run("stream-exit", receipt, partial=stream_file)
    assert not target.parent.exists()
    run("stream-publish", receipt, partial=stream_file)
    expected = target.stat()
    assert target.read_bytes() == CONTENTS and stat.S_IMODE(expected.st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    run("stream-publish", "destination already exists", failed=True, partial=stream_file)
    assert target.stat().st_ino == expected.st_ino and target.read_bytes() == CONTENTS
    run("stream-empty", f"0 {sha256(b'').hexdigest()}", partial="stream/empty", size=0)
    assert (target.parent / "empty").read_bytes() == b""
    stream_link = target.parent / "linked"
    stream_link.symlink_to(witness)
    run("stream-publish", "destination already exists", failed=True, partial="stream/linked")
    assert stream_link.is_symlink() and witness.read_bytes() == b"unchanged"
    run("stream-publish", "root identity changed", failed=True, partial="stream/stale", root_id="0:0")
    run("stream-publish", "invalid staged stream", failed=True, partial="../outside")
    assert {item.name for item in target.parent.iterdir()} == {"payload", "empty", "linked"}

    local_install = workspace / "install"
    local_install.mkdir(mode=0o700)
    published_dir = root / "published"
    published_dir.mkdir(mode=0o755)
    published = published_dir / "artifact.bin"
    published.write_bytes(CONTENTS)
    published.chmod(0o644)
    external = "published/artifact.bin"
    initial = published.stat()
    published_dir.chmod(0o555)
    try:
        run("artifact-check", "ok", partial=external)
        run("check-finish", "private parent", failed=True, partial=external)
        run("artifact-check", "published file size does not match", failed=True, partial=external, size=SIZE + 1)
        run("artifact-check", "published file checksum does not match", failed=True, partial=external, digest="f" * 64)
        run("artifact-check", "invalid published artifact", failed=True, partial="published/../artifact.bin")
        run("artifact-check", "root identity changed", failed=True, partial=external, root_id="0:0")
        with published.open("rb") as claimed:
            fcntl.flock(claimed, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run("artifact-check", "already in use", failed=True, partial=external)
        destination = (str(local_install), identity(local_install))
        run("artifact-copy", "ok", partial=external, destination="copied.bin", extra=destination)
        run("artifact-copy", "checksum does not match", failed=True, partial=external, destination="rejected.bin",
            digest="f" * 64, extra=destination)
        assert not (local_install / "rejected.bin").exists()
        copy = local_install / "copied.bin"
        assert copy.read_bytes() == CONTENTS and not copy.samefile(published)
        assert stat.S_IMODE(copy.stat().st_mode) == 0o600
    finally:
        published_dir.chmod(0o755)

    run("artifact-no-alias", "cannot publish an alias", failed=True, partial=external, destination="alias.bin")
    run("artifact-no-mutation", "read-only verification", failed=True, partial=external)
    assert not (root / "alias.bin").exists()
    after_checks = published.stat()
    assert (after_checks.st_ino, after_checks.st_mode, after_checks.st_size, after_checks.st_mtime_ns,
            after_checks.st_ctime_ns) == (initial.st_ino, initial.st_mode, initial.st_size, initial.st_mtime_ns,
                                           initial.st_ctime_ns)
    assert published.read_bytes() == CONTENTS

    (published_dir / "linked.bin").symlink_to(published.name)
    run("artifact-check", "cannot open a regular rooted artifact", failed=True, partial="published/linked.bin")
    (root / "linked-published").symlink_to(published_dir.name, target_is_directory=True)
    run("artifact-check", "rooted artifact directory", failed=True, partial="linked-published/artifact.bin")
    os.mkfifo(published_dir / "pipe")
    run("artifact-check", "cannot open a regular rooted artifact", failed=True, partial="published/pipe")
    hard = published_dir / "hard.bin"
    os.link(published, hard)
    run("artifact-check", "not a singly linked regular file", failed=True, partial="published/hard.bin")
    hard.unlink()
    replacement = published.with_name("artifact.bin.replacement")
    replacement.write_bytes(CONTENTS)
    replacement.chmod(0o644)
    run("artifact-replaced", "staged file or directory changed", failed=True, partial=external)
    assert published.read_bytes() == CONTENTS and published.stat().st_ino != initial.st_ino
    run("artifact-check", "ok", partial=external)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    source = args.root / "tests/matrix/io/rooted-file-stage.matrix"
    stdlib = args.root / "nilstd/src"
    with tempfile.TemporaryDirectory(prefix="nil-rooted-staging-") as directory:
        temporary = Path(directory)
        for binary in (False, True):
            workspace = temporary / ("binary" if binary else "text")
            workspace.mkdir()
            artifact = workspace / "stage.nil"
            flags = ["--emit-binary-nil"] if binary else []
            subprocess.run([str(args.compiler), "--quiet", "--no-bundle", *flags, "-I", str(stdlib),
                            "--output", str(artifact), str(source)], check=True, timeout=15)
            check(args.interpreter, artifact, workspace)
    print("Rooted artifact checks, stream sealing, staged resume, locking, sparse i64 offsets, and publication verified on both NIL routes.")


if __name__ == "__main__":
    main()

"""Stream a fixed project into one live VM and freeze accepted source revisions."""

from __future__ import annotations

from collections.abc import Mapping
import hashlib
import os
from pathlib import Path
import stat
import sys
import tempfile
from types import MappingProxyType
import unicodedata

from .editor import Source, _sdk_root
from .session import LiveError, LiveSession


def _name(path):
    name = os.fspath(path)
    if (not isinstance(name, str) or any(c in name for c in ("\\", ":", "\0"))
            or any(part in ("", ".", "..") for part in name.split("/"))):
        raise ValueError("expected a canonical relative project path")
    return name


def _contents(value):
    if isinstance(value, str):
        return value.encode("utf-8")
    if isinstance(value, (bytes, Source)):
        return bytes(value)
    raise TypeError("expected bytes, text or a Hivemind Source")


def _check_names(files):
    # A project may be frozen on a different, case-insensitive filesystem.
    names = {}
    for name in files:
        for path in (Path(name), *Path(name).parents):
            key = unicodedata.normalize("NFC", str(path)).casefold()
            if names.setdefault(key, path) != path:
                raise ValueError("project paths have conflicting aliases")
        if any(str(parent) in files for parent in Path(name).parents):
            raise ValueError("a project file cannot also be a directory")


def _materialize(folder, files):
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(data)


def _replace(root_fd, name, staged):
    # Resolve every parent beneath the locked directory, refusing links
    # even if an application changes a component after the preflight.
    *parents, leaf = name.split("/")
    fd = os.dup(root_fd)
    try:
        for part in parents:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        os.replace(staged, leaf, dst_dir_fd=fd)
    finally:
        os.close(fd)


def _publish(folder, target):
    # os.rename can silently replace an existing empty directory on POSIX.
    # Publish all files together, with exclusion decided inside the kernel.
    import ctypes as c
    libc = c.CDLL(None, use_errno=True)
    if sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        rename = libc.renameat2
        rename.argtypes = [c.c_int, c.c_char_p, c.c_int, c.c_char_p, c.c_uint]
        failed = rename(-100, os.fsencode(folder), -100, os.fsencode(target), 1)  # RENAME_NOREPLACE
    elif sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        rename = libc.renamex_np
        rename.argtypes = [c.c_char_p, c.c_char_p, c.c_uint]
        failed = rename(os.fsencode(folder), os.fsencode(target), 4)  # RENAME_EXCL
    else:
        raise NotImplementedError("atomic exclusive directory publication is unavailable")
    if failed:
        code = c.get_errno()
        raise OSError(code, os.strerror(code), str(target))


class _BufferedSession(LiveSession):
    # State inspections and UI requests can consume additional events between
    # the caller's vm.wait() and the next buffer operation. Keep the actual
    # boundary receipt even if the latest message is about a widget.
    boundary = None
    on_boundary = None

    def _record(self, event):
        event = super()._record(event)
        if event["event"] in ("waiting", "rejected"):
            self.boundary = dict(event)
            if self.on_boundary:
                self.on_boundary()
        return event


class LiveBuffer:
    """Single-owner working copy backed by a long-lived LiveSession.

    Call wait() before the first push. A rejected draft stays private for
    repair. restore(id) sends the saved *sources* through the live checker,
    so VM state and the process continue. freeze() publishes only accepted
    bytes. history_limit bounds the number of retained snapshots. byte_limit
    bounds their source bytes plus the draft, counting shared blobs once.
    The current accepted snapshot must fit alongside a proposed revision.
    Set journal to a new file to durably retain verified sources for recovery.
    """

    def __init__(self, entry, files, *, sdk=None, history_limit=32,
                 byte_limit=64 * 1024 * 1024, journal=None, **session_options):
        if any(type(n) is not int or n < 1 for n in (history_limit, byte_limit)):
            raise ValueError("history_limit and byte_limit must be positive integers")
        if not isinstance(files, Mapping) or not 1 <= len(files) <= 4096:
            raise ValueError("expected a project mapping of 1 to 4096 files")
        if {"cwd", "project", "djinn", "_buffered"} & session_options.keys():
            raise ValueError("LiveBuffer owns its private project directory")
        self._journal = self._revision = None
        self._versions = {}
        self._draft = {}
        self._history_limit, self._byte_limit = history_limit, byte_limit
        self._frame = self._rejection = self._observed = None
        self._pending = True
        self._entry = _name(entry)
        self._sdk = Path(sdk or _sdk_root()).resolve()
        remaining = byte_limit
        for key, value in files.items():
            name = _name(key)
            if name in self._draft:
                raise ValueError("duplicate project path")
            data = _contents(value)
            remaining -= len(data)
            if remaining < 0:
                raise ValueError("project exceeds byte_limit")
            self._draft[name] = data
        _check_names(self._draft)
        self._known(self._entry)
        if session_options.get("source") is not None:
            session_options["source"] = self._known(session_options["source"])
        self._temp = tempfile.TemporaryDirectory(prefix="hive-buffer-")
        self._root = Path(self._temp.name).resolve()
        try:
            _materialize(self._root, self._draft)
            includes = session_options.pop("includes", ())
            if isinstance(includes, (str, bytes)):
                raise TypeError("includes requires a sequence of directories")
            self._includes = tuple(self._root / p for p in includes) + (self._root,)
            if journal is not None:
                from .journal import _Writer
                self._journal = (journal if isinstance(journal, _Writer) else
                                 _Writer.create(journal, self._entry, self._draft,
                                                history_limit, byte_limit))
            self.vm = _BufferedSession(self._entry, sdk=self._sdk, cwd=self._root,
                                       includes=self._includes, _buffered=True, **session_options)
            if self._journal:
                # Direct vm.wait() calls must also commit before they acknowledge a frame.
                self.vm.on_boundary = self._observe
        except BaseException:
            if self._journal:
                self._journal.close()
            self._temp.cleanup()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        try:
            self.vm.close()
        finally:
            self.vm.on_boundary = None
            if self._journal:
                self._journal.close()
            self._temp.cleanup()

    def _known(self, path):
        name = _name(path)
        if name not in self._draft:
            raise KeyError(f"unknown project file {name!r}")
        return name

    def _observe(self):
        # A caller may also drive the first frame or a rerun via live.vm.
        frame = self.vm.boundary
        if frame is None or frame is self._observed:
            return
        if frame.get("event") == "rejected":
            self._observed = frame
            self._pending = False
            self._rejection = frame
            return
        generation = frame["generation"]
        if generation not in self._versions:
            digests = self.vm._revision
            if str(self._root / self._entry) not in digests:
                raise LiveError({"message": "missing entry digest in live receipt"})
            for path, digest in digests.items():
                try:
                    name = Path(path).relative_to(self._root).as_posix()
                except ValueError:
                    continue  # SDK modules and explicit includes are external.
                data = self._draft.get(name)
                if data is None or hashlib.sha256(data).hexdigest() != digest:
                    raise LiveError({"message": f"unexpected live source revision for {name}"})
            if self._journal:
                self._revision = self._journal.record(self._draft)
            self._versions[generation] = MappingProxyType(self._draft)
            while len(self._versions) > self._history_limit:
                del self._versions[next(iter(self._versions))]
        self._frame = dict(frame)
        self._observed = frame
        self._pending = False
        self._rejection = None

    def wait(self, *, timeout=120):
        """Wait for the initial or pending frame and verify its source receipt."""
        self._observe()
        if self._pending:
            if self._journal:
                self.vm.wait(timeout=timeout)  # on_boundary also observes rejected drafts.
            else:
                try:
                    self.vm.wait(timeout=timeout)
                finally:
                    self._observe()
        if self._rejection:
            raise LiveError(self._rejection)
        return dict(self._frame)

    @property
    def revision(self):
        """Last durable source ID, or None before a journal commit."""
        return self._revision

    @property
    def history(self):
        """Accepted generation IDs in increasing order, oldest retained first."""
        self._observe()
        return tuple(self._versions)

    def _version(self, snapshot):
        self._observe()
        if not self._versions:
            raise RuntimeError("no accepted source snapshot")
        if snapshot is None:
            snapshot = next(reversed(self._versions))
        if type(snapshot) is not int or snapshot not in self._versions:
            raise KeyError(f"unknown or expired snapshot {snapshot!r}")
        return self._versions[snapshot]

    def _check_file(self, name):
        path = self._root / name
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                path.resolve(strict=True) != path):
            raise ValueError(f"unsafe project path {name!r}")
        data = self._draft[name]
        if info.st_size != len(data) or path.read_bytes() != data:
            raise RuntimeError(f"buffered file changed outside LiveBuffer: {name}")
        return path

    def source(self, name):
        """Inspect a graph in the private draft. Pass edits to push(), not save()."""
        path = self._check_file(self._known(name))
        tools = self._sdk / "build/bin" if (self._sdk / "build/bin").is_dir() else self._sdk
        stdlib = self._sdk / "nilstd"
        if (stdlib / "src").is_dir():
            stdlib /= "src"
        includes = (*self._includes, (self._root / self._entry).parent)
        if stdlib.is_dir():
            includes += (stdlib,)
        return Source(path, compiler=tools / "nilcompiler", assembler=tools / "nilassembler",
                      includes=includes)

    def _retain(self, draft):
        # Reserve room for a rejected draft without losing the last good frame.
        # Unchanged files share the exact same bytes between mapping snapshots.
        seen = set()
        remaining = self._byte_limit
        keep = []
        for version in (None, *reversed(self._versions)):
            files = draft if version is None else self._versions[version]
            for data in files.values():
                if id(data) not in seen:
                    remaining -= len(data)
                    seen.add(id(data))
            if remaining < 0:
                if not keep:
                    raise ValueError("draft and current revision exceed byte_limit")
                break
            if version is not None:
                keep.append(version)
        return {key: self._versions[key] for key in reversed(keep)}

    def _write(self, draft, changes):
        import fcntl
        # The watcher takes the matching shared lock across discovery, build
        # and digest collection. Never let it observe an intermediate batch.
        fd = os.open(self._root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            for name in self._draft:
                self._check_file(name)
            with tempfile.TemporaryDirectory(dir=self._root) as scratch:
                stage = Path(scratch)
                for i, name in enumerate(changes):
                    (stage / str(i)).write_bytes(draft[name])
                    # Reserve the rollback before replacing any file, including
                    # when a full filesystem would prevent writing a backup.
                    (stage / f"old-{i}").write_bytes(self._draft[name])
                written = []
                try:
                    for i, name in enumerate(changes):
                        _replace(fd, name, stage / str(i))
                        written.append(name)
                except BaseException:
                    for i, name in enumerate(written):
                        _replace(fd, name, stage / f"old-{i}")
                    raise
        finally:
            os.close(fd)

    def push(self, name, value, *, timeout=120):
        return self.push_many({name: value}, timeout=timeout)

    def push_many(self, changes, *, timeout=120):
        """Send one coherent revision. Unchanged bytes do not trigger a frame."""
        self._observe()
        if self._pending or self.vm.done or self.vm._pending or self.vm._stopping:
            raise RuntimeError("wait for a live frame or a rejected revision before pushing")
        if not isinstance(changes, Mapping):
            raise TypeError("expected a mapping of project files")
        draft, edited, keys = dict(self._draft), [], set()
        remaining = self._byte_limit
        for key, value in changes.items():
            name = self._known(key)
            if name in keys:
                raise ValueError("duplicate project path")
            keys.add(name)
            data = _contents(value)
            remaining -= len(data)
            if remaining < 0:
                raise ValueError("batch exceeds byte_limit")
            if data != self._draft[name]:
                # Reuse the accepted blob when repairing a rejected draft.
                draft[name] = next((prior[name] for prior in reversed(self._versions.values())
                                   if prior[name] == data), data)
                edited.append(name)
        if not edited:
            return self.wait(timeout=timeout)
        if (not self._rejection and not any(str(self._root / name) in self.vm._revision
                                           for name in edited)):
            raise ValueError("batch does not change any watched source")
        retain = self._retain(draft)
        self._write(draft, edited)
        self._versions = retain
        self._draft = draft
        self._pending = True
        self._rejection = None
        return self.wait(timeout=timeout)

    def restore(self, snapshot, *, timeout=120):
        """Reapply a retained set of sources as a new checked revision."""
        return self.push_many(self._version(snapshot), timeout=timeout)

    def freeze(self, new_directory, snapshot=None):
        """Atomically create a new directory from accepted bytes, never a draft."""
        files = self._version(snapshot)
        return _freeze(new_directory, files, self._root)


def _freeze(new_directory, files, scratch=None):
    target = Path(new_directory).absolute()
    if ".." in target.parts or target.parent.resolve(strict=True) != target.parent:
        raise ValueError("expected a destination without symlink or traversal components")
    if scratch is not None and (target == scratch or scratch in target.parents):
        raise ValueError("freeze outside the temporary live project")
    if os.path.lexists(target):
        raise FileExistsError(target)
    with tempfile.TemporaryDirectory(prefix=".hive-freeze-", dir=target.parent) as stage:
        _materialize(Path(stage), files)
        _publish(stage, target)
    return target

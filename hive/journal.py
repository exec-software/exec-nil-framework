"""Optional, transactional source history for LiveBuffer. Opening a reader runs no code."""

from __future__ import annotations

from contextlib import closing, contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
from types import MappingProxyType

from .stream import LiveBuffer, _check_names, _freeze, _name

_MAX_BYTES = 256 * 1024 * 1024
_MAX_HEADER = 1024 * 1024
_MAX_HISTORY = 256
_FORMAT = "hive.sources.1"


def _header(entry, names, history, size):
    if (type(history) is not int or not 1 <= history <= _MAX_HISTORY or
            type(size) is not int or not 1 <= size <= _MAX_BYTES):
        raise ValueError("journal limits must be within 256 revisions and 256 MiB")
    if (type(names) is not list or not 1 <= len(names) <= 4096
            or not all(isinstance(x, str) for x in names)
            or sorted(set(names)) != names or entry not in names):
        raise ValueError("invalid journal project")
    _check_names(set(map(_name, names)))
    data = json.dumps([_FORMAT, entry, names, history, size], ensure_ascii=False,
                      separators=(",", ":")).encode()
    if len(data) > _MAX_HEADER:
        raise ValueError("journal project names exceed 1 MiB")
    return data


def _read_header(data):
    if not isinstance(data, bytes) or len(data) > _MAX_HEADER:
        raise ValueError("invalid journal header")
    try:
        _, entry, names, history, size = json.loads(data)
    except (RecursionError, TypeError, ValueError) as exc:
        raise ValueError("invalid journal header") from exc
    if data != _header(entry, names, history, size):
        raise ValueError("unsupported journal format")
    return entry, names, history, size


def _digest(header, revision, refs):
    return hashlib.sha256(header + revision.to_bytes(8, "big") + refs).digest()


def _path(path):
    path = Path(path).absolute()
    if ".." in path.parts or path.parent.resolve(strict=True) != path.parent:
        raise ValueError("journal path must have a real parent without symlinks or traversal")
    return path


def _identity(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("expected a regular journal file without hard links")
    return info.st_dev, info.st_ino


@contextmanager
def _database(path, *, write=False):
    # Keep sqlite3 optional for SDK consumers that never request persistence.
    import sqlite3
    def connect(stack, mode):
        db = stack.enter_context(closing(sqlite3.connect(
            path.as_uri() + "?mode=" + mode, uri=True, isolation_level=None)))
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MAX_BYTES + _MAX_HEADER)
        db.execute("PRAGMA trusted_schema=OFF")
        return db

    try:
        with ExitStack() as stack:
            if write:
                db = connect(stack, "rw")
                db.execute("PRAGMA synchronous=FULL")
                db.execute("PRAGMA secure_delete=ON")
                db.execute("BEGIN IMMEDIATE")
            else:
                # Only SQLite can identify a hot rollback journal. A process
                # may have died after uncommitted pages reached the database.
                db = connect(stack, "ro")
                try:
                    db.execute("BEGIN")
                    db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
                except sqlite3.OperationalError as exc:
                    if exc.sqlite_errorcode != sqlite3.SQLITE_READONLY_ROLLBACK:
                        raise
                    stack.close()
                    db = connect(stack, "rw")
                    db.execute("PRAGMA query_only=ON")
                    db.execute("BEGIN")
            yield db
            db.commit()
    except sqlite3.Error as exc:
        raise RuntimeError(f"source journal transaction failed: {exc}") from exc


def _head(db):
    return db.execute("SELECT id, digest FROM revisions ORDER BY id DESC LIMIT 1").fetchone()


class LiveJournal:
    """Detached, checked copy of a journal. Open again to see subsequent edits.

    Reading and freezing do not require a compiler, VM or working project.
    Resume only trusted sources. It runs the selected entry in a fresh VM.
    """

    def __init__(self, path):
        self._path = _path(path)
        self._identity = _identity(self._path)
        self._refs, self._blobs = {}, {}
        with _database(self._path) as db:
            row = db.execute("SELECT header FROM project WHERE id=1").fetchone()
            if not row:
                raise ValueError("missing source journal header")
            self._header = row[0]
            self._entry, self._names, self._history_limit, self._byte_limit = _read_header(self._header)
            self._head = _head(db)
            previous = None
            needed = set()
            for revision, raw, checksum in db.execute(
                    "SELECT id, refs, digest FROM revisions ORDER BY id"):
                if (type(revision) is not int or revision < 1
                        or (previous is not None and revision != previous + 1)
                        or len(self._refs) >= self._history_limit
                        or not isinstance(raw, bytes) or len(raw) != 32 * len(self._names)
                        or checksum != _digest(self._header, revision, raw)):
                    raise ValueError("invalid source journal revision")
                refs = tuple(raw[i:i+32] for i in range(0, len(raw), 32))
                self._refs[revision] = refs
                needed.update(refs)
                previous = revision
            remaining = self._byte_limit
            for key, data in db.execute("SELECT hash, data FROM blobs"):
                if (key not in needed or not isinstance(data, bytes)
                        or len(data) > remaining or hashlib.sha256(data).digest() != key):
                    raise ValueError("invalid source journal blob")
                remaining -= len(data)
                needed.remove(key)
                self._blobs[key] = data
            if needed:
                raise ValueError("missing source journal blob")

    @property
    def entry(self):
        return self._entry

    @property
    def history(self):
        """Persistent revision numbers, independent of VM generation numbers."""
        return tuple(self._refs)

    def files(self, snapshot=None):
        """Return the immutable project mapping for a retained revision."""
        if not self._refs:
            raise RuntimeError("no checked source revisions")
        if snapshot is None:
            snapshot = self._head[0]
        if type(snapshot) is not int or snapshot not in self._refs:
            raise KeyError(f"unknown or expired journal revision {snapshot!r}")
        return MappingProxyType({name: self._blobs[key]
                                 for name, key in zip(self._names, self._refs[snapshot])})

    def diff(self, path, before, after=None, *, limit=32, assembler=None):
        """Index one archived HVB in two revisions using the SDK assembler only."""
        from .editor import Source
        name = _name(path)
        if not name.lower().endswith(".hvb"):
            raise ValueError("expected a .hvb project path")
        versions = self.files(before)[name], self.files(after)[name]
        with tempfile.TemporaryDirectory(prefix="hive-diff-") as root:
            sources = []
            for filename, data in zip(("before.hvb", "after.hvb"), versions):
                local = Path(root) / filename
                local.write_bytes(data)
                sources.append(Source(local, assembler=assembler))
            return sources[0].diff(sources[1], limit=limit)

    def freeze(self, new_directory, snapshot=None):
        """Export an entire checked project without executing it."""
        return _freeze(new_directory, self.files(snapshot))

    def resume(self, snapshot=None, **options):
        """Recheck a saved project with caller-supplied launch settings and a fresh VM."""
        files = self.files(snapshot)
        writer = _Writer.reopen(self, snapshot)
        try:
            return LiveBuffer(self.entry, files, journal=writer, history_limit=self._history_limit,
                              byte_limit=self._byte_limit, **options)
        except BaseException:
            writer.close()
            raise


class _Writer:
    """One owner per session. Each accepted boundary is a separate SQLite transaction."""

    def __init__(self, path, header, *, create):
        import fcntl
        self.path, self.header = path, header
        _, self.names, self.history_limit, self.byte_limit = _read_header(header)
        self.refs, self.sizes, self.head = {}, {}, None
        self.branch = False
        flags = os.O_RDWR | os.O_NOFOLLOW
        if create:
            flags |= os.O_CREAT | os.O_EXCL
        self.fd = os.open(path, flags, 0o600)
        try:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("another live buffer owns this journal") from exc
            self.identity = _identity(path)
            if not os.path.samestat(os.fstat(self.fd), path.lstat()):
                raise RuntimeError("source journal replaced during open")
            if create:
                with _database(path, write=True) as db:
                    db.execute("CREATE TABLE project(id INTEGER PRIMARY KEY, header BLOB NOT NULL)")
                    db.execute("INSERT INTO project VALUES (1,?)", (header,))
                    db.execute("CREATE TABLE revisions(id INTEGER PRIMARY KEY, refs BLOB NOT NULL,"
                               " digest BLOB NOT NULL)")
                    db.execute("CREATE TABLE blobs(hash BLOB PRIMARY KEY, data BLOB NOT NULL)")
        except BaseException:
            self.close()
            raise

    @classmethod
    def create(cls, path, entry, files, history, size):
        return cls(_path(path), _header(entry, sorted(files), history, size), create=True)

    @classmethod
    def reopen(cls, reader, snapshot):
        writer = cls(reader._path, reader._header, create=False)
        try:
            with _database(writer.path, write=True) as db:
                if reader._identity != writer.identity or _head(db) != reader._head:
                    raise RuntimeError("stale journal view, reopen before resuming")
            writer.refs = dict(reader._refs)
            writer.sizes = {key: len(value) for key, value in reader._blobs.items()}
            writer.head = reader._head
            writer.branch = snapshot is not None and snapshot != reader._head[0]
            return writer
        except BaseException:
            writer.close()
            raise

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def record(self, files):
        if self.fd is None or _identity(self.path) != self.identity:
            raise RuntimeError("source journal was closed or replaced")
        keys = tuple(hashlib.sha256(files[name]).digest() for name in self.names)
        if self.head and not self.branch and keys == self.refs[self.head[0]]:
            return self.head[0]
        number = self.head[0] + 1 if self.head else 1
        raw = b"".join(keys)
        checksum = _digest(self.header, number, raw)
        additions = {key: files[name] for name, key in zip(self.names, keys)
                     if key not in self.sizes}
        sizes = {**self.sizes, **{k: len(data) for k, data in additions.items()}}
        # Keep the newest contiguous suffix that fits. An invalid draft never
        # evicts an accepted revision, and repeated blobs count just once.
        kept, used, remaining = {}, set(), self.byte_limit
        for n, refs in reversed({**self.refs, number: keys}.items()):
            fresh = set(refs) - used
            remaining -= sum(sizes[key] for key in fresh)
            if remaining < 0 or len(kept) == self.history_limit:
                break
            used.update(fresh)
            kept[n] = refs
        if number not in kept:
            raise ValueError("journal revision exceeds byte_limit")
        with _database(self.path, write=True) as db:
            if _head(db) != self.head:
                raise RuntimeError("source journal head changed")
            db.execute("DELETE FROM revisions WHERE id < ?", (min(kept),))
            db.executemany("DELETE FROM blobs WHERE hash=?", ((k,) for k in self.sizes.keys() - used))
            db.executemany("INSERT INTO blobs VALUES (?,?)", additions.items())
            db.execute("INSERT INTO revisions VALUES (?,?,?)", (number, raw, checksum))
        self.head = number, checksum
        self.refs = dict(reversed(kept.items()))
        self.sizes = {k: sizes[k] for k in used}
        self.branch = False
        return number

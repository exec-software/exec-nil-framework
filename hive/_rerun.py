"""Bounded messages from LiveSession to its own local watcher.

No command text or executable image crosses this side of the channel. The
source field names an existing checked dependency. VM arguments stay bytes.
"""
from __future__ import annotations

from collections.abc import Mapping
import math
import os
import select
import struct
from typing import NamedTuple

KEEP = object()
_UNSET = 0xffffffff
_HEADER = struct.Struct("!4s6I")
_LIMIT = 65536
_MAX_PACKET = _HEADER.size + 16384 + 1024 + _LIMIT + 4 + _LIMIT


class Request(NamedTuple):
    generation: int
    run: int
    source: str
    probe: object
    line: int
    arguments: bytes  # length word and raw argv, forwarded only after validation
    state: bytes = b""  # length word and names, typed writes or UI payload
    inspect: bool = False
    ui: bool = False


def _name(raw, seen):
    if not 1 <= len(raw) <= 256 or b"\0" in raw or raw in seen:
        raise ValueError("state names must be unique, NUL-free and 1–256 UTF-8 bytes")
    seen.add(raw)


def _value(value):
    if type(value) is bool:
        return struct.pack("!BB", 3, value)
    if type(value) is int:
        if not -(1 << 63) <= value < (1 << 63):
            raise ValueError("state integer outside signed i64")
        return struct.pack("!Bq", 1, value)
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("state numbers must be finite")
        return struct.pack("!Bd", 2, value)
    if isinstance(value, (str, bytes)):
        if len(value) > _LIMIT:
            raise ValueError("state text exceeds 64 KiB")
        raw = value.encode("utf-8") if isinstance(value, str) else value
        return struct.pack("!BI", 4, len(raw)) + raw
    raise TypeError("state values require int, float, bool, str or bytes")


def _state(names, write):
    if not 1 <= len(names) <= 64:
        raise ValueError("expected 1–64 state names")
    body = bytearray(struct.pack("!I", len(names)))
    seen = set()
    for name in names:
        if not isinstance(name, str):
            raise TypeError("state names must be strings")
        raw = name.encode("utf-8")
        _name(raw, seen)
        body.extend(struct.pack("!H", len(raw)) + raw)
        if write:
            body.extend(_value(names[name]))
        if len(body) > _LIMIT:
            raise ValueError("state request exceeds 64 KiB")
    return struct.pack("!I", len(body)) + body


def inspect(generation, run, names):
    return (_HEADER.pack(b"HVS1", generation, run, 0, 0, 0, _UNSET)
            + _state(names, False))


def ui(generation, run, data):
    if not isinstance(data, bytes):
        raise TypeError("UI request requires bytes")
    if not 1 <= len(data) <= _LIMIT:
        raise ValueError("UI request requires 1–65536 bytes")
    return (_HEADER.pack(b"HVI1", generation, run, 0, 0, 0, _UNSET)
            + struct.pack("!I", len(data)) + data)


def encode(generation, run, args, source, probe, line, updates=None):
    """Encode one rerun. Omitted arguments and an empty list have distinct meanings."""
    path = b"" if source is None else os.fsencode(source)
    if source is not None and (not path or len(path) > 16384 or b"\0" in path):
        raise ValueError("invalid probe source")
    name = b""
    if line is not None:
        if probe is not KEEP:
            raise ValueError("choose a graph probe or a source line")
        position = line
    elif probe is KEEP or probe is None:
        if path:
            raise ValueError("source requires a graph probe or a line")
        position = 0 if probe is KEEP else _UNSET
    else:
        if not isinstance(probe, (tuple, list)) or len(probe) != 2:
            raise ValueError("expected probe=(function, node)")
        function, position = probe
        if not isinstance(function, str) or not function:
            raise ValueError("invalid probe function")
        name = function.encode("utf-8")
        if len(name) > 1024 or b"\0" in name:
            raise ValueError("invalid probe function")
    if line is not None or name:
        if type(position) is not int or not 1 <= position <= 0x7fffffff:
            raise ValueError("expected a positive probe position")
    data = bytearray()
    if args is not None:
        if isinstance(args, (str, bytes, os.PathLike)):
            raise TypeError("args requires a sequence of arguments")
        for i, value in enumerate(args):
            raw = os.fsencode(value)
            if b"\0" in raw:
                raise ValueError("embedded NUL in argument")
            if i >= 256 or len(data) + len(raw) + 1 > _LIMIT:
                raise ValueError("rerun accepts up to 256 arguments and 64 KiB including terminators")
            data.extend(raw)
            data.append(0)
    if updates is not None and not isinstance(updates, Mapping):
        raise TypeError("updates requires a mapping of state names to values")
    state = b"" if updates is None else _state(updates, True)
    return (_HEADER.pack(b"HVU1" if state else b"HVR1", generation, run, len(path), len(name),
                         position, _UNSET if args is None else len(data)) + path + name + data + state)


def _validate_state(data, write):
    """Validate the entire bounded body before forwarding any bytes to the VM."""
    pos = 4  # Skip the already checked byte length.

    def read(fmt):
        nonlocal pos
        try:
            value, = struct.unpack_from(fmt, data, pos)
        except struct.error:
            raise ValueError("truncated state request") from None
        pos += struct.calcsize(fmt)
        return value

    count = read("!I")
    if not 1 <= count <= 64:
        raise ValueError("expected 1–64 state names")
    seen = set()
    for _ in range(count):
        length = read("!H")
        raw = data[pos:pos + length]
        pos += length
        _name(raw, seen)
        raw.decode("utf-8")
        if write:
            tag = read("!B")
            if tag == 1:
                read("!q")
            elif tag == 2:
                if not math.isfinite(read("!d")):
                    raise ValueError("nonfinite state number")
            elif tag == 3:
                if read("!B") > 1:
                    raise ValueError("invalid state boolean")
            elif tag == 4:
                size = read("!I")
                pos += size
            else:
                raise ValueError("invalid state value tag")
    if pos != len(data):
        raise ValueError("invalid state body length")


class Reader:
    """Incremental single-request reader. EOF is also a cooperative stop."""
    def __init__(self, peer):
        self.peer = peer
        self.buffer = bytearray()
        self.pending = None

    def closed(self):
        if self.peer is None or not select.select([self.peer], [], [], 0)[0]:
            return False
        chunk = self.peer.recv(_MAX_PACKET + 1 - len(self.buffer))
        if not chunk:
            return True
        self.buffer.extend(chunk)
        if len(self.buffer) < _HEADER.size:
            return False
        magic, generation, run, plen, flen, pos, size = _HEADER.unpack_from(self.buffer)
        inspect, ui = magic == b"HVS1", magic == b"HVI1"
        if (magic not in (b"HVR1", b"HVU1", b"HVS1", b"HVI1") or self.pending or
                ((inspect or ui) and (pos or size != _UNSET)) or plen > 16384 or flen > 1024 or
                (size != _UNSET and size > _LIMIT) or
                (pos != _UNSET and pos > 0x7fffffff) or
                (pos in (0, _UNSET) and (plen or flen))):
            raise ValueError("invalid rerun header")
        start = _HEADER.size
        end = start + plen + flen
        total = argv_end = end + (0 if size == _UNSET else size)
        if magic != b"HVR1":
            if len(self.buffer) < argv_end + 4:
                return False
            length, = struct.unpack_from("!I", self.buffer, argv_end)
            if not 1 <= length <= _LIMIT:
                raise ValueError("invalid request body length")
            total += 4 + length
        if len(self.buffer) < total:
            return False
        if len(self.buffer) != total or 0 in self.buffer[start:end]:
            raise ValueError("invalid rerun framing")
        source = os.fsdecode(bytes(self.buffer[start:start + plen]))
        name = self.buffer[start + plen:end].decode("utf-8")
        data = bytes(self.buffer[end:argv_end])
        if data and (data[-1] or data.count(b"\0") > 256):
            raise ValueError("invalid rerun arguments")
        state = bytes(self.buffer[argv_end:])
        if state and not ui:
            _validate_state(state, not inspect)
        probe = (name, pos) if name else None if pos == _UNSET else KEEP
        line = pos if not name and pos != _UNSET else 0
        self.pending = Request(generation, run, source, probe, line,
                               struct.pack("!I", size) + data, state, inspect, ui)
        self.buffer.clear()
        return False

    def take(self):
        request, self.pending = self.pending, None
        return request

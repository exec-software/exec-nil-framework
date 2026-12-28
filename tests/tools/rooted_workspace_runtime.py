#!/usr/bin/env python3
"""Check native workspace field order, managed roots and identity selection."""
import ctypes as ct
import hashlib
import os
from pathlib import Path
import sys
import tempfile


def main():
    lib = ct.CDLL(sys.argv[1])
    ptr, text, flag, slot = ct.c_void_p, ct.c_char_p, ct.c_int32, ct.c_uint32
    word, number = ct.c_uint64, ct.c_int64
    error_ptr = ct.POINTER(text)
    record, byte = 9, 4  # NYRT_ARRAY_RECORD, NYRT_ARRAY_U8

    def bind(name, result, *arguments):
        fn = getattr(lib, "nyrt_" + name)
        fn.restype, fn.argtypes = result, arguments
        return fn

    begin = bind("context_begin", None, ct.c_int, ct.POINTER(text))
    end = bind("context_end", None)
    enter = bind("roots_enter", None, ct.POINTER(ptr), word)
    leave = bind("roots_leave", None, ct.POINTER(ptr))
    collect = bind("collect", None)
    array = bind("array_new", ptr, slot, number)
    length = bind("array_length", number, ptr, slot)
    get = bind("array_get", word, ptr, slot, number)
    listing = bind("list_rooted_directory_v1", flag, flag, text, text, text, number,
                   slot, slot, slot, slot, ct.POINTER(ptr), error_ptr)
    replace = bind("replace_rooted_snapshot", flag, flag, text, text, text, text,
                   ptr, number, error_ptr, error_ptr)
    with tempfile.TemporaryDirectory() as tmp:
        root = os.fsencode(tmp)
        item = Path(tmp, "sample")
        item.write_bytes(b"old")
        modified = item.stat().st_mtime_ns // 1_000_000
        digest = hashlib.sha256(item.read_bytes()).hexdigest().encode()
        begin(0, None)
        try:
            out, error = ptr(), text()
            order = (3, 2, 0, 1)
            if not listing(0, root, None, b"", 1, *order, out, error) or error.value:
                raise AssertionError(error.value)
            # Only the array survives in the root frame. Tracing must keep
            # the record and its two text allocations alive transitively.
            roots = (ptr * 1)(ct.addressof(out))
            enter(roots, 1)
            try:
                collect()
                if length(out, record) != 1:
                    raise AssertionError("rooted array lost its record")
                row = (word * 4).from_address(get(out, record, 0))
                if (row[0], row[1], ct.string_at(row[2]), ct.string_at(row[3])) != (
                        3, modified, b"file", b"sample"):
                    raise AssertionError("wrong record layout after collection")
            finally:
                leave(roots)
            content = array(byte, 0)
            for mode, identity in ((1, None), (1, b""), (0, b"unexpected"), (2, None)):
                if (listing(mode, root, identity, b"", 1, *order, out, error)
                        or out.value or not error.value):
                    raise AssertionError("listing accepted an invalid identity contract")
                result = text()
                if (replace(mode, root, identity, b"sample", digest, content, 3, result, error)
                        or result.value or not error.value or item.read_bytes() != b"old"):
                    raise AssertionError("replacement accepted an invalid identity contract")
            for invalid in ((0, 0, 2, 3), (0, 1, 2, 4)):
                if listing(0, root, None, b"", 1, *invalid, out, error) or out.value or not error.value:
                    raise AssertionError("listing accepted an invalid field layout")
        finally:
            end()


if __name__ == "__main__":
    main()

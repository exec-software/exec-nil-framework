#!/usr/bin/env python3
"""Exercise two hosted contexts sharing one private pseudo-terminal."""
import ctypes as ct
import os
import sys
import termios
from concurrent.futures import ThreadPoolExecutor


def main():
    runtime = ct.CDLL(sys.argv[1])
    runtime.nyrt_context_begin.argtypes = [ct.c_int, ct.POINTER(ct.c_char_p)]
    runtime.nyrt_context_begin.restype = None
    runtime.nyrt_context_end.argtypes = []
    runtime.nyrt_context_end.restype = None
    word = ct.c_uint64
    runtime.nyrt_io_v1.argtypes = [
        ct.c_char_p, word, word, word, ct.POINTER(word), ct.POINTER(ct.c_char_p)]
    runtime.nyrt_io_v1.restype = ct.c_int32

    def call(operation, expected):
        result, error = word(), ct.c_char_p()
        status = runtime.nyrt_io_v1(b"terminal." + operation, 0, 0, 0,
                                    ct.byref(result), ct.byref(error))
        if status != expected or bool(error.value) != (expected == 0):
            raise AssertionError((operation, status, error.value))

    def worker():
        runtime.nyrt_context_begin(0, None)
        try:
            for operation in (b"begin_raw", b"read_available", b"end_raw"):
                call(operation, 0)
        finally:
            runtime.nyrt_context_end()

    master, slave = os.openpty()
    # Only this test process's private input descriptor is used by the runtime.
    os.dup2(slave, 0)
    try:
        for echo in (True, False):
            original = termios.tcgetattr(slave)
            if echo:
                original[3] |= termios.ECHO
            else:
                original[3] &= ~termios.ECHO
            termios.tcsetattr(slave, termios.TCSANOW, original)
            runtime.nyrt_context_begin(0, None)
            try:
                call(b"begin_raw", 1)
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pool.submit(worker).result(timeout=5)
                if termios.tcgetattr(slave)[3] & (termios.ECHO | termios.ICANON):
                    raise AssertionError("worker released the owning context's terminal")
                call(b"read_available", 1)
            finally:
                runtime.nyrt_context_end()
            if termios.tcgetattr(slave) != original:
                raise AssertionError("invocation did not restore its own initial attributes")
    finally:
        os.close(slave)
        os.close(master)


if __name__ == "__main__":
    main()

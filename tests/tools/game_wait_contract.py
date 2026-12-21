#!/usr/bin/env python3
"""Check Matrix wait-frame on an isolated software-rendered X11 display."""
import argparse
import ctypes as c
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ui_display_contract import X11Input, isolated_display, terminate


def probe_window(driver, title):
    # XFetchName accepts STRING, but the canvas uses UTF8_STRING for WM_NAME.
    class TextProperty(c.Structure):
        _fields_ = [("value", c.c_void_p), ("encoding", c.c_ulong),
                    ("format", c.c_int), ("count", c.c_ulong)]

    root, parent = c.c_ulong(), c.c_ulong()
    children, count = c.POINTER(c.c_ulong)(), c.c_uint()
    x, display = driver.x, driver.display
    x.XGetWMName.argtypes = [c.c_void_p, c.c_ulong, c.POINTER(TextProperty)]
    if not x.XQueryTree(display, driver.root, c.byref(root), c.byref(parent),
                        c.byref(children), c.byref(count)):
        raise AssertionError("cannot inspect the private display")
    try:
        for window in children[:count.value]:
            name = TextProperty()
            if x.XGetWMName(display, window, c.byref(name)) and name.value:
                try:
                    if c.string_at(name.value, name.count) == title:
                        return window
                finally:
                    x.XFree(name.value)
    finally:
        if children:
            x.XFree(children)
    raise AssertionError("cannot find the wait-frame probe on the private display")


def responsive_canvas(driver, frames, expect):
    x, display = driver.x, driver.display
    window = probe_window(driver, b"NIL responsive probe")
    x.XSetInputFocus(display, window, 2, 0)
    start = len(frames())
    x.XResizeWindow(display, window, 600, 360)
    driver.check_errors()
    expect(start, b"wide", "resize")

    # Change Xft.dpi on this private server while the app is asleep.
    x.XChangeProperty.argtypes = [c.c_void_p, c.c_ulong, c.c_ulong, c.c_ulong,
                                  c.c_int, c.c_int, c.c_char_p, c.c_int]

    def set_dpi(value):
        settings = f"Xft.dpi:\t{value}\n".encode()
        x.XChangeProperty(display, driver.root, 23, 31, 8, 0, settings, len(settings))
        driver.check_errors()

    start = len(frames())
    set_dpi(144)
    expect(start, b"dense", "density change")
    # The two logical clips overlap at (50,40)..(100,60), which becomes
    # (75,60)..(150,90) on the 1.5x surface. Check the presented image.
    x.XGetImage.argtypes = [c.c_void_p, c.c_ulong, c.c_int, c.c_int, c.c_uint,
                            c.c_uint, c.c_ulong, c.c_int]
    x.XGetImage.restype = c.c_void_p
    x.XGetPixel.argtypes = [c.c_void_p, c.c_int, c.c_int]
    x.XGetPixel.restype = c.c_ulong
    x.XDestroyImage.argtypes = [c.c_void_p]
    image = x.XGetImage(display, window, 0, 0, 600, 360, 0xffffff, 2)
    if not image:
        raise AssertionError("no canvas image")
    try:
        for px, py, color in [(110, 70, 0xffffff), (60, 70, 0x203040), (170, 70, 0x203040),
                              (110, 50, 0x203040), (110, 100, 0x203040), (590, 5, 0x203040)]:
            actual = x.XGetPixel(image, px, py) & 0xffffff
            if actual != color:
                raise AssertionError(f"pixel at {px},{py}: {actual:#x}, expected {color:#x}")
    finally:
        x.XDestroyImage(image)

    start = len(frames())
    driver.press("a", shifted=True)
    driver.press("Tab", shifted=True)
    expect(start, b"shift tab", "reverse focus traversal")
    if [line for line in frames()[start:] if line.startswith(b"commit ")] != [b"commit A"]:
        raise AssertionError("expected one uppercase commit and no tab character")
    start = len(frames())
    driver.key("Control_L", True)
    driver.press("c")
    driver.press("v")
    driver.key("Control_L", False)
    expect(start, b"pasted", "clipboard round trip on a private X server")
    if [line for line in frames()[start:] if line.startswith((b"copied", b"pasted", b"commit "))] != [b"copied", b"pasted"]:
        raise AssertionError("clipboard shortcuts must not also commit letters")
    driver.xt.XTestFakeMotionEvent(display, -1, 120, 60, 0)
    for button, label in ((4, b"scroll up"), (5, b"scroll down")):
        start = len(frames())
        driver.xt.XTestFakeButtonEvent(display, button, True, 0)
        driver.xt.XTestFakeButtonEvent(display, button, False, 0)
        driver.check_errors()
        expect(start, label, "wheel on a high density canvas")

    def point(px, down):
        driver.xt.XTestFakeMotionEvent(display, -1, px, 60, 0)
        driver.xt.XTestFakeButtonEvent(display, 1, down, 0)
        driver.check_errors()

    start = len(frames())
    point(120, True)
    point(660, False)
    expect(start, b"release", "release outside the window")
    edges = [line for line in frames()[start:] if line in (b"press", b"outside", b"release", b"cancel")]
    if edges != [b"press", b"outside", b"release"]:
        raise AssertionError(f"incorrect pointer order: {edges}")
    start = len(frames())
    point(120, True)
    expect(start, b"press", "second press")
    x.XSetInputFocus(display, driver.root, 2, 0)
    driver.check_errors()
    expect(start, b"cancel", "capture cancelled on focus loss")
    point(120, False)
    start = len(frames())
    set_dpi(96)
    expect(start, b"wide", "density restored")
    return window


def exercise(driver, command, env, root, responsive):
    x, display = driver.x, driver.display
    window_args = [c.c_void_p, c.c_ulong]
    x.XResizeWindow.argtypes = window_args + [c.c_uint, c.c_uint]
    x.XClearArea.argtypes = window_args + [c.c_int, c.c_int, c.c_uint, c.c_uint, c.c_int]
    x.XUnmapWindow.argtypes = x.XMapWindow.argtypes = window_args
    driver.xt.XTestFakeMotionEvent.argtypes = [c.c_void_p, c.c_int, c.c_int, c.c_int, c.c_ulong]
    driver.xt.XTestFakeButtonEvent.argtypes = [c.c_void_p, c.c_uint, c.c_int, c.c_ulong]

    log = root / "frames"
    with log.open("wb") as output:
        app = subprocess.Popen(command, cwd=root, env=env, stdout=output, start_new_session=True)

    def frames():
        lines = log.read_bytes().split(b"\n")[:-1]
        if app.poll() is not None:
            raise AssertionError(f"probe exited early ({app.returncode}): {lines[-10:]}")
        return lines

    def expect(start, marker, action):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if marker in frames()[start:]:
                return
            time.sleep(.01)
        raise AssertionError(f"{action} did not produce {marker!r}: {frames()[-10:]}")

    def idle():
        # Initial mapping, exposing and resizing may deliver several batches.
        # Require silence longer than two 250 ms platform polling timeouts.
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            before = len(frames())
            time.sleep(.6)
            if len(frames()) == before:
                return before
        raise AssertionError(f"canvas continued to redraw while idle: {len(frames())} frames")

    try:
        if responsive:
            expect(0, b"initial", "open responsive canvas")
            window = responsive_canvas(driver, frames, expect)
            driver.request_close(window)
            if app.wait(timeout=8) or log.read_bytes().splitlines()[-1:] != [b"closed"]:
                raise AssertionError(f"bad close: {app.returncode}, {log.read_bytes()[-200:]!r}")
            return
        expect(0, b"visible", "open")
        window = probe_window(driver, b"NIL wait-frame probe")
        x.XSetInputFocus(display, window, 2, 0)
        driver.check_errors()
        start = idle()
        # Shrink the window, then separately damage part of it without resizing.
        x.XResizeWindow(display, window, 240, 135)
        driver.check_errors()
        expect(start, b"visible", "resize")
        start = idle()
        x.XClearArea(display, window, 0, 0, 20, 20, True)
        driver.check_errors()
        expect(start, b"visible", "expose")
        for down, marker in ((True, b"key-down"), (False, b"key-up")):
            start = len(frames())
            driver.key("space", down)
            expect(start, marker, "keyboard")
        driver.xt.XTestFakeMotionEvent(display, -1, 120, 60, 0)
        for down, marker in ((True, b"pointer-down"), (False, b"pointer-up")):
            start = len(frames())
            driver.xt.XTestFakeButtonEvent(display, 1, down, 0)
            driver.check_errors()
            expect(start, marker, "pointer")
            if down:
                start = len(frames())
                x.XResizeWindow(display, window, 480, 270)
                driver.check_errors()
                expect(start, b"rescaled", "resize while pressed")
        start = len(frames())
        x.XUnmapWindow(display, window)
        driver.check_errors()
        expect(start, b"hidden", "suspend")
        start = idle()
        x.XMapWindow(display, window)
        driver.check_errors()
        expect(start, b"resumed", "resume")
        start = idle()
        driver.request_close(window)
        if app.wait(timeout=8) or log.read_bytes().splitlines()[start:] != [b"closed"]:
            raise AssertionError(f"bad close: {app.returncode}, {log.read_bytes()[-200:]!r}")
    finally:
        terminate(app)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("compiler", "interpreter", "stdlib", "source"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--xvfb", default=shutil.which("Xvfb"))
    parser.add_argument("--llvm", default="OFF")
    parser.add_argument("--responsive", action="store_true")
    args = parser.parse_args()
    if sys.platform != "linux" or not args.xvfb or not Path(args.xvfb).is_file() or not shutil.which("xauth"):
        print("SKIP: wait-frame needs Linux, Xvfb and xauth")
        return 77
    try:
        for library in ("libX11.so.6", "libXtst.so.6", "libEGL.so.1"):
            c.CDLL(library)
    except OSError as error:
        print(f"SKIP: optional display dependency is unavailable: {error}")
        return 77
    with tempfile.TemporaryDirectory(prefix="nil-wait-") as directory, isolated_display(args.xvfb) as env:
        root = Path(directory)
        env.update(EGL_LOG_LEVEL="fatal", LIBGL_ALWAYS_SOFTWARE="1", ALSA_CONFIG_PATH=str(root / "no-sound.conf"))
        driver = X11Input(env)
        try:
            interpreter = [args.interpreter.resolve(), "--no-ai"]
            routes = [("text", ["--no-bundle"], interpreter),
                      ("binary", ["--no-bundle", "--emit-binary-nil"], interpreter),
                      ("bundled", ["--bundle"], [])]
            if args.llvm == "ON":
                routes.extend([("native", ["--native"], []), ("jit", ["--native", "--jit"], [])])
            for route, flags, prefix in routes:
                artifact = root / route
                compile_command = [args.compiler.resolve(), "--quiet", "--sdk-path", args.stdlib.resolve(),
                                   *flags, "-o", artifact, args.source.resolve()]
                if route == "jit":
                    exercise(driver, compile_command, env, root, args.responsive)
                else:
                    subprocess.run(compile_command, cwd=root, env=env, check=True, timeout=60)
                    exercise(driver, [*prefix, artifact], env, root, args.responsive)
                print(f"{args.source.stem}: {route} passed")
        finally:
            driver.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

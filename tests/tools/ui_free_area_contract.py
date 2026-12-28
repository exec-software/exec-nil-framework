#!/usr/bin/env python3
"""Check GTK free-area allocation, focus and actual stacking on a private Xvfb."""
import argparse
import ctypes as c
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile

from game_wait_contract import probe_window
from ui_display_contract import X11Input, checked, isolated_display, session_command, terminate


def click_overlap(driver):
    window = probe_window(driver, b"NIL free area probe")
    info = driver.Attributes()
    if not driver.x.XGetWindowAttributes(driver.display, window, c.byref(info)) or info.map_state != 2:
        raise AssertionError("the free-area window is not mapped")
    # The test window is a direct child of the private root, with no window
    # manager. This point is inside both buttons, below the entry.
    if info.width <= 160 or info.height <= 155:
        raise AssertionError("unexpected free-area window dimensions")
    motion = driver.xt.XTestFakeMotionEvent
    motion.argtypes = [c.c_void_p, c.c_int, c.c_int, c.c_int, c.c_ulong]
    button = driver.xt.XTestFakeButtonEvent
    button.argtypes = [c.c_void_p, c.c_uint, c.c_int, c.c_ulong]
    if not motion(driver.display, -1, info.x + 160, info.y + 155, 0):
        raise AssertionError("could not position the private pointer")
    for down in (1, 0):
        if not button(driver.display, 1, down, 0):
            raise AssertionError("could not click the overlapping panes")
    driver.check_errors()


def exercise(driver, command, env, directory):
    with tempfile.TemporaryFile() as errors:
        app = subprocess.Popen([*session_command(directory), *command], env=env, cwd=directory,
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors,
                               start_new_session=True)
        try:
            for marker in (b"first\n", b"second\n"):
                if not select.select([app.stdout], [], [], 12)[0] or app.stdout.readline() != marker:
                    raise AssertionError(f"expected click request {marker!r}")
                click_overlap(driver)
            window = probe_window(driver, b"NIL free area probe")
            driver.x.XSetInputFocus(driver.display, window, 2, 0)
            driver.check_errors()
            for key in ("Left", "Right", "Escape"):
                if not select.select([app.stdout], [], [], 12)[0] or app.stdout.readline() != (key + "\n").encode():
                    raise AssertionError(f"expected shortcut request {key}")
                if key != "Escape":
                    driver.key("Control_L", True)
                driver.press(key)
                if key != "Escape":
                    driver.key("Control_L", False)
                driver.check_errors()
            output, _ = app.communicate(timeout=12)
            if app.returncode or output != b"free-area-ok\n":
                raise AssertionError((command, app.returncode, output))
        except Exception:
            terminate(app)
            errors.seek(0)
            print(f"free-area exit {app.returncode}: {errors.read().decode(errors='replace')}", file=sys.stderr)
            raise
        finally:
            terminate(app)
            app.stdout.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--xvfb", default=shutil.which("Xvfb"))
    for name in ("compiler", "interpreter", "sdk", "source"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), default="OFF")
    args = parser.parse_args()
    if sys.platform != "linux" or not args.xvfb or not Path(args.xvfb).is_file() or not shutil.which("xauth"):
        print("SKIP: GTK free-area needs Linux, Xvfb and xauth")
        return 77
    try:
        for library in ("libgtk-4.so.1", "libX11.so.6", "libXtst.so.6"):
            c.CDLL(library)
    except OSError as error:
        print(f"SKIP: missing optional display dependency: {error}")
        return 77

    with tempfile.TemporaryDirectory(prefix="nil-free-area-") as directory, isolated_display(args.xvfb) as env:
        env.update(GDK_SCALE="1", GDK_DPI_SCALE="1", G_DEBUG="fatal-criticals")
        driver = X11Input(env)
        try:
            vm = [args.interpreter.resolve(), "--no-ai", "--strict-bounds"]
            routes = [("vm", ["--no-bundle"], vm),
                      ("binary", ["--no-bundle", "--emit-binary-nil"], vm),
                      ("bundle", [], [])]
            if args.llvm == "ON":
                routes.append(("native", ["--native"], []))
            for route, flags, runner in routes:
                artifact = Path(directory) / route
                checked([args.compiler.resolve(), "--quiet", "--sdk-path", args.sdk.resolve(),
                         *flags, "-o", artifact, args.source.resolve()], env, timeout=45)
                exercise(driver, [*runner, artifact], env, directory)
                print(f"GTK free-area {route} passed")
        finally:
            driver.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

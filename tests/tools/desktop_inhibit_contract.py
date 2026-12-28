"""Qualify VM sleep inhibition without changing any system or user power settings."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import select
import subprocess
import sys
from tempfile import TemporaryDirectory

from desktop_inhibit_fixture import GNOME, POWER, SCREEN, fake_desktop, until


@contextmanager
def interpreter(binary, program, mode):
    with subprocess.Popen([binary, "--no-ai", program, "--", mode], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
        try:
            yield child
        finally:
            if child.poll() is None:
                child.kill()


def read(child, expected):
    assert select.select([child.stdout], [], [], 7)[0], f"Interpreter did not report {expected}"
    line = child.stdout.readline().strip()
    assert line == expected, (line, expected, child.poll())


def proceed(child):
    child.stdin.write("continue\n")
    child.stdin.flush()


def verify(args, room):
    root = Path(__file__).resolve().parents[2]
    for binary in (False, True):
        program = room / ("sleep-binary.nil" if binary else "sleep-text.nil")
        subprocess.run([args.compiler, "--quiet", "--no-bundle", *(["--emit-binary-nil"] if binary else []),
                        "-I", root / "nilstd/src", "-o", program, root / "tests/matrix/io/desktop_inhibit.matrix"],
                       timeout=20, check=True)
        command = [args.interpreter, "--no-ai", program, "--"]
        subprocess.run([*command, "unsupported"], env={k: v for k, v in os.environ.items() if k != "DBUS_SESSION_BUS_ADDRESS"},
                       timeout=8, check=True)
        suffix = str(binary)
        with fake_desktop(room / ("gnome-" + suffix), [GNOME, POWER, SCREEN]) as (events, service):
            with interpreter(args.interpreter, program, "release") as child:
                read(child, "active")
                requests = events.rows("requested")
                assert len(requests) == 1 and requests[0]["service"] == GNOME
                assert requests[0]["args"] == ["NIL Fixture", 0, "Private fixture suspension", 4]
                proceed(child)
                read(child, "released")
                until(lambda: events.rows("released"), "Explicit GNOME lease release")
                assert not events.active() and not events.rows("invalid-release")
                proceed(child)
                assert child.wait(timeout=5) == 0
            with interpreter(args.interpreter, program, "exit") as child:
                read(child, "active")
                assert events.active()
                proceed(child)
                assert child.wait(timeout=5) == 0
                until(lambda: not events.active(), "VM exit did not retire its private connection")
            with interpreter(args.interpreter, program, "lost") as child:
                read(child, "active")
                service.terminate()
                service.wait(timeout=5)
                proceed(child)
                assert child.wait(timeout=7) == 0
        with fake_desktop(room / ("freedesktop-" + suffix), [POWER, SCREEN]) as (events, _):
            with interpreter(args.interpreter, program, "release") as child:
                read(child, "active")
                request, = events.rows("requested")
                assert request["service"] == POWER and request["args"] == ["NIL Fixture", "Private fixture suspension"]
                proceed(child)
                read(child, "released")
                until(lambda: events.rows("released"), "Explicit Freedesktop lease release")
                assert not events.active() and not events.rows("invalid-release")
                proceed(child)
                assert child.wait(timeout=5) == 0
        with fake_desktop(room / ("screen-only-" + suffix), [SCREEN]) as (events, _):
            subprocess.run([*command, "unavailable"], timeout=8, check=True)
            assert not events.rows()
        with fake_desktop(room / ("delayed-" + suffix), [GNOME, POWER], delay=1100) as (events, _):
            with interpreter(args.interpreter, program, "cancel") as child:
                read(child, "pending")
                until(lambda: events.rows("requested"), "Pending acquisition reached the private service")
                proceed(child)
                read(child, "released")
                proceed(child)
                assert child.wait(timeout=5) == 0
            subprocess.run([*command, "unavailable"], timeout=8, check=True)
            assert not events.rows("leased") and all(row["service"] == GNOME for row in events.rows("requested"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True)
    parser.add_argument("--interpreter", type=Path, required=True)
    parser.add_argument("--inner", action="store_true")
    options = parser.parse_args()
    with TemporaryDirectory(prefix="nil-desktop-power-") as temporary:
        root = Path(temporary)
        if options.inner:
            verify(options, root)
        else:
            env = {"HOME": str(root), "XDG_RUNTIME_DIR": str(root), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
            subprocess.run(["dbus-run-session", "--", sys.executable, str(Path(__file__).resolve()),
                            "--compiler", options.compiler.resolve(), "--interpreter", options.interpreter.resolve(),
                            "--inner"], env=env, timeout=65, check=True)
    if not options.inner:
        print("Private D-Bus desktop inhibitor passed suspend-only acquisition, release, owner loss, timeout and VM exit.")

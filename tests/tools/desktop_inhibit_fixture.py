"""Disposable session-bus services for desktop sleep inhibitor contract tests."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import time


GNOME = "org.gnome.SessionManager"
POWER = "org.freedesktop.PowerManagement"
SCREEN = "org.freedesktop.ScreenSaver"
DBUS = "org.freedesktop.DBus"
SERVICES = {
    GNOME: ("/org/gnome/SessionManager", GNOME, "susu", "Uninhibit"),
    POWER: ("/org/freedesktop/PowerManagement/Inhibit", POWER + ".Inhibit", "ss", "UnInhibit"),
    SCREEN: ("/org/freedesktop/ScreenSaver", SCREEN, "ss", "UnInhibit"),
}


def until(predicate, description, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = predicate()
        if found:
            return found
        time.sleep(0.02)
    raise AssertionError(description)


class Events:
    def __init__(self, path):
        self.path = path

    def rows(self, event=None):
        return [row for line in self.path.read_text().splitlines() if line and
                ((row := json.loads(line))["event"] == event or event is None)]

    def active(self):
        leases = set()
        for row in self.rows():
            identity = (row["sender"], row.get("cookie"))
            if row["event"] == "leased":
                leases.add(identity)
            if row["event"] in {"released", "disconnected"}:
                leases.discard(identity)
        return leases


@contextmanager
def fake_desktop(path, names, *, delay=0):
    """The caller must launch the scenario through a fresh dbus-run-session."""
    assert os.environ["DBUS_SESSION_BUS_ADDRESS"].startswith("unix:")
    path.mkdir()
    journal = path / "events"
    journal.touch(mode=0o600)
    env = dict(os.environ)
    child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), str(path), str(delay), *names], env=env)
    try:
        until(lambda: (path / "ready").exists(), "The private session services did not start")
        yield Events(journal), child
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=5)


def serve(path, delay, names):
    from gi.repository import Gio, GLib

    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    leases = {}
    gone = set()
    serial = 0

    def record(event, sender, **extra):
        with (path / "events").open("a") as journal:
            journal.write(json.dumps({"event": event, "sender": sender, **extra}) + "\n")

    def changed(_bus, _sender, _path, _iface, _signal, parameters):
        name, old, new = parameters.unpack()
        if name.startswith(":") and old and not new:
            gone.add(name)
            for key in list(leases):
                service, sender, cookie = key
                if sender == name:
                    del leases[key]
                    record("disconnected", sender, service=service, cookie=cookie)

    def service_callback(service, release):
        def handle(_bus, sender, _path, _interface, method, parameters, invocation):
            nonlocal serial
            if method == "Inhibit":
                serial += 1
                cookie = serial
                args = parameters.unpack()
                record("requested", sender, service=service, cookie=cookie, args=args)
                def reply():
                    if sender in gone:
                        invocation.return_dbus_error("org.nil.Test.CallerGone", "The private caller disconnected.")
                    else:
                        leases[(service, sender, cookie)] = True
                        record("leased", sender, service=service, cookie=cookie)
                        invocation.return_value(GLib.Variant("(u)", (cookie,)))
                    return False
                if delay:
                    GLib.timeout_add(delay, reply)
                else:
                    reply()
                return
            cookie, = parameters.unpack()
            key = (service, sender, cookie)
            if method != release or key not in leases:
                record("invalid-release", sender, service=service, cookie=cookie)
                invocation.return_dbus_error("org.nil.Test.WrongOwner", "The lease is not owned by the caller.")
                return
            del leases[key]
            record("released", sender, service=service, cookie=cookie)
            invocation.return_value(GLib.Variant("()", ()))
        return handle

    bus.signal_subscribe(DBUS, DBUS, "NameOwnerChanged", "/org/freedesktop/DBus", None,
                         Gio.DBusSignalFlags.NONE, changed)
    for service in names:
        location, interface, args, release = SERVICES[service]
        inputs = "".join(f'<arg type="{part}" direction="in"/>' for part in args)
        declaration = Gio.DBusNodeInfo.new_for_xml(
            f'<node><interface name="{interface}"><method name="Inhibit">{inputs}'
            f'<arg type="u" direction="out"/></method><method name="{release}">'
            '<arg type="u" direction="in"/></method></interface></node>'
        )
        bus.register_object(location, declaration.interfaces[0], service_callback(service, release), None, None)
        acquired, = bus.call_sync(DBUS, "/org/freedesktop/DBus", DBUS, "RequestName",
                                  GLib.Variant("(su)", (service, 4)),
                                  GLib.VariantType.new("(u)"), Gio.DBusCallFlags.NONE, 1000, None).unpack()
        assert acquired == 1
    (path / "ready").touch()
    GLib.MainLoop().run()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("delay", type=int)
    parser.add_argument("names", nargs="*", choices=SERVICES)
    options = parser.parse_args()
    serve(options.path, options.delay, options.names)

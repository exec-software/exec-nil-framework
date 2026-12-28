"""A single-owner client for checked edits in a running NIL program.

    with LiveSession("main.ny", source="accumulator.hvb", probe=("advance", 6)) as vm:
        vm.wait()
        vm.apply(Source("accumulator.hvb").edit("advance", {3: 100}))
        print(vm.probe["values"])

The host launches once. Source saves replace code. Explicit reruns can
supply new arguments or move a probe in the already loaded program.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import time

from . import _rerun
from .editor import Source, _sdk_root

_RUN = """import sys,runpy
sys.path.insert(0,sys.argv.pop(1))
runpy.run_module('hive.live',run_name='__main__',alter_sys=True)
"""
_MAX_EVENT = 1024 * 1024


class LiveError(RuntimeError):
    """A failed build, incompatible edit, protocol error or early exit."""

    def __init__(self, event):
        self.event = event
        super().__init__(event.get("message") or
                         f"live program stopped with status {event.get('status')}")


class LiveSession:
    """Launch directly with entry=... or through Djinn with project=....

    read(0) is nonblocking. wait() consumes events through the next completed
    frame. The latest probe belongs to the current run. state holds the
    migration receipt from the last accepted code revision, when present.
    With profile=True, profile holds the last completed VM frame. Choose
    profile="counts" to skip per-instruction clock reads. A rejected
    edit or state inspection leaves it intact. Use a context manager or
    explicitly call close().
    """

    def __init__(self, entry=None, *, project=None, djinn=None, sdk=None, source=None,
                 probe=None, line=None, includes=(), args=(), wait_for_fix=True, profile=False,
                 cwd=None, stdin=None, stdout=None, stderr=None, _buffered=False):
        if os.name != "posix":
            raise OSError("live sessions require POSIX")
        if (entry is None) == (project is None):
            raise ValueError("supply exactly one of entry or project")
        if _buffered and project is not None:
            raise ValueError("buffered sessions require a direct entry")
        if project is not None and (includes or cwd):
            raise ValueError("Djinn resolves include paths and cwd from the project")
        if djinn is not None and project is None:
            raise ValueError("djinn requires a project")
        if probe is not None and line is not None:
            raise ValueError("choose a graph probe or a source line")
        if source is not None and probe is None and line is None:
            raise ValueError("source requires a graph probe or a line")
        if isinstance(args, (str, bytes)) or isinstance(includes, (str, bytes)):
            raise TypeError("args and includes require sequences of arguments")
        if subprocess.PIPE in (stdin, stdout, stderr):
            raise ValueError("pass a file, inherited stream or DEVNULL, not an undrained pipe")

        if type(profile) is not bool and not (type(profile) is str and profile == "counts"):
            raise TypeError("profile must be a boolean or 'counts'")
        self._profiling = profile
        self._profile_rows = []
        self.profile = None
        self.pid = self.probe = self.status = self.last = self.state = None
        self.generation = self.run = 0
        self._at_boundary = False
        self._pending = self._cooperative = None
        self._buffer = bytearray()
        self._closed = self._eof = self._stopping = False
        self._revision = {}
        root = Path(sdk or _sdk_root()).resolve()
        folder = Path(project if project is not None else cwd or ".").resolve()
        if project is not None and folder.is_file():
            folder = folder.parent
        env = dict(os.environ, NIL_SDK=str(root))
        # Djinn already transports the environment to its isolated SDK host.
        # Consume this flag there so it cannot become an application argument.
        env.pop("NIL_HIVE_PROFILE", None)
        if profile:
            env["NIL_HIVE_PROFILE"] = "counts" if profile == "counts" else "1"
        if project is None:
            package = root if (root / "hive/live.py").is_file() else root / "hive.zip"
            # The launcher runs isolated, so a wrong root only surfaces as an
            # ImportError inside a child whose streams the caller owns. Name
            # the paths here instead, while the setting is still in view.
            if not (root / "hive/live.py").is_file() and not package.is_file():
                raise ValueError(
                    f"no Hivemind package under {root}: expected a checkout containing "
                    f"hive/live.py or an SDK containing hive.zip. Set NIL_SDK to that "
                    f"directory, or pass sdk=, rather than to its tools directory")
            command = [sys.executable, "-I", "-S", "-B", "-u", "-c", _RUN, package, entry]
            if _buffered:
                command.append("--_buffered")
            for path in includes:
                command.extend(["-I", path])
            prefix = "--"
        else:
            driver = Path(djinn).resolve() if djinn else folder / ".execute/djinn.an"
            command = [driver, "live", "--project", folder]
            prefix = "--live-"
        if wait_for_fix:
            command.append(prefix + "wait-for-fix")
        if source is not None:
            command.extend([prefix + "source", source])
        if probe is not None:
            fn, key = probe
            command.extend([prefix + "probe", fn, str(key)])
        if line is not None:
            command.extend([prefix + "line", str(line)])

        parent, child = socket.socketpair()
        try:
            with child:
                command.extend([prefix + "events-fd", str(child.fileno())])
                if project is not None:
                    command.append("--live-args")
                command.extend(["--", *args])
                self._process = subprocess.Popen(
                    command, cwd=folder, env=env, stdin=stdin, stdout=stdout, stderr=stderr,
                    start_new_session=True, pass_fds=(child.fileno(),))
        except BaseException:
            parent.close()
            raise
        self._channel = parent

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @property
    def done(self):
        return self._closed or self._eof or self.status is not None

    @property
    def ui(self):
        from .ui import Controls
        return Controls(self)

    def _record(self, event):
        kind = event["event"]
        pid = event.get("pid")
        if pid is not None:
            if self.pid is not None and self.pid != pid:
                raise LiveError({"message": "VM identity changed during a session"})
            self.pid = pid
        if kind in ("ready", "applied"):
            if event["generation"] != self.generation + 1:
                raise LiveError({"message": "out-of-order live revision"})
            self.generation = event["generation"]
            if event.get("run", 1) != 1:
                raise LiveError({"message": "invalid initial run for this revision"})
            self.run = 1
            if kind == "ready":
                self._cooperative = event.get("cooperative")
            self._at_boundary = False
            self.probe = None
            self._revision = dict(event.get("digests", {}))
            self.state = event.get("state")
        elif event.get("generation", self.generation) != self.generation:
            raise LiveError({"message": "stale live event"})
        if kind == "rerun":
            if self._pending != "rerun" or event["run"] != self.run + 1:
                raise LiveError({"message": "unexpected rerun acknowledgement"})
            self.run = event["run"]
            self._pending = None
            self._at_boundary = False
            self.probe = None
        elif event.get("run", self.run) != self.run:
            raise LiveError({"message": "stale live run"})
        if kind == "profile_rows":
            if (not self._profiling or self._at_boundary or not event["sites"] or
                    len(self._profile_rows) + len(event["sites"]) > 16384):
                raise LiveError({"message": "unexpected live profile rows"})
            self._profile_rows.extend(event["sites"])
            return event
        if kind == "waiting":
            if self._profiling:
                header = event.get("profile") or {}
                timed = self._profiling != "counts"
                if (header.get("site_count") != len(self._profile_rows) or
                        header.get("timing", True) is not timed or
                        any(header.get(k) != event[k] for k in ("pid", "generation", "run"))):
                    raise LiveError({"message": "incomplete live profile"})
                self.profile = {**header, "sites": self._profile_rows}
                self._profile_rows = []
            self._at_boundary = True
        elif kind in ("state_snapshot", "ui_result", "rerun_rejected", "state_rejected", "ui_rejected"):
            if self._pending != kind.split("_", 1)[0]:
                raise LiveError({"message": "unexpected live command response"})
            self._pending = None
            if kind == "state_snapshot":
                for slot in event["slots"].values():
                    if slot["type"] == "text":
                        slot["value"] = bytes.fromhex(slot.pop("hex"))
                    elif slot["type"] == "f64":
                        slot["value"] = float(slot["value"])
        elif kind == "probe":
            self.probe = event
        if kind == "stopped":
            self.status = event["status"]
        self.last = event
        return event

    def read(self, timeout=0):
        """Consume one complete event or return None if none is ready."""
        if self.done:
            return None
        deadline = time.monotonic() + timeout
        while True:
            end = self._buffer.find(b"\n")
            if end > _MAX_EVENT or (end < 0 and len(self._buffer) > _MAX_EVENT):
                raise LiveError({"message": "oversized SDK event"})
            if end >= 0:
                line = self._buffer[:end]
                del self._buffer[:end + 1]
                event = self._record(json.loads(line))
                if event["event"] == "profile_rows":
                    continue
                return event
            if not select.select([self._channel], [], [], max(0, deadline - time.monotonic()))[0]:
                return None
            part = self._channel.recv(65536)
            if not part:
                self._eof = True
                if self.last and self.last["event"] == "error":
                    return None
                code = self._process.poll()
                msg = "live launcher closed without a final VM event"
                if code is not None:
                    msg += f" (exit {code})"
                return self._record({"event": "error", "message": msg})
            self._buffer.extend(part)

    def wait(self, kind="waiting", *, timeout=120, after=None):
        """Wait for a fresh event. Fail fast on a rejection or terminal error."""
        deadline = time.monotonic() + timeout
        while not self.done:
            event = self.read(max(0, deadline - time.monotonic()))
            if event is None:
                break
            if event["event"] == kind and (after is None or self.generation > after):
                return event
            if (kind in ("rerun", "state_snapshot", "ui_result") and self._pending
                    and event["event"] == "rejected"):
                # An overlapping save can fail before the watcher sees the
                # request. Drain its receipt so the next request is unambiguous.
                continue
            if event["event"] in ("error", "rejected", "rerun_rejected", "state_rejected",
                                  "ui_rejected", "stopped"):
                raise LiveError(event)
        if self.done:
            raise LiveError(self.last or {"message": "session closed"})
        raise TimeoutError(f"no {kind} event within {timeout}s")

    def _require_boundary(self, *, ui=False):
        active_ui = ui and self._cooperative is False and self.generation > 0
        if self.done or self._stopping or self._pending or not (self._at_boundary or active_ui):
            raise RuntimeError("wait for the running program at a frame boundary first")

    def _ui_request(self, data: bytes, timeout=120):
        self._require_boundary(ui=True)
        self._channel.sendall(_rerun.ui(self.generation, self.run, data))
        self._pending = "ui"
        return self.wait("ui_result", timeout=timeout)

    def request_inspect_state(self, *names):
        """Request exact storage names at the waiting frame without resuming it."""
        self._require_boundary()
        self._channel.sendall(_rerun.inspect(self.generation, self.run, names))
        self._pending = "state"

    def inspect_state(self, *names, timeout=120):
        """Return selected slots with type, mutability and value. Text is bytes."""
        self.request_inspect_state(*names)
        return self.wait("state_snapshot", timeout=timeout)["slots"]

    def request_rerun(self, *, args=None, source=None, probe=_rerun.KEEP, line=None, updates=None):
        """Schedule one run at the last observed boundary without rebuilding.

        By default keep arguments and probe. Use args=[] to clear arguments
        or probe=None to detach the probe. A new location can be a graph
        (function, node) or a text line in a checked dependency. Pass updates
        as a mapping from exact storage names to scalar values. Consume
        rerun, optional probe and waiting events with read() or wait().
        """
        self._require_boundary()
        packet = _rerun.encode(self.generation, self.run, args, source, probe, line, updates)
        self._channel.sendall(packet)
        self._pending = "rerun"

    def rerun(self, *, args=None, source=None, probe=_rerun.KEEP, line=None, updates=None, timeout=120):
        """Request another run and wait for its exact completed frame."""
        generation, run = self.generation, self.run + 1
        deadline = time.monotonic() + timeout
        self.request_rerun(args=args, source=source, probe=probe, line=line, updates=updates)
        ack = self.wait("rerun", timeout=max(0, deadline - time.monotonic()))
        result = self.wait(timeout=max(0, deadline - time.monotonic()))
        if (generation, run) != (self.generation, self.run):
            raise LiveError({"message": "a code change superseded this rerun", "frame": result})
        if "updated" in ack:
            result["updated"] = ack["updated"]
        return result

    def apply(self, candidate: Source, *, timeout=120):
        """Save a checked graph and wait for the frame containing these exact bytes.

        A VM-level rejection leaves the proposed source on disk for repair.
        The previous generation keeps running. External writers are never
        overwritten to try to roll back a failed revision.
        """
        self._require_boundary()
        data = bytes(candidate)
        if candidate.path.read_bytes() == data:
            raise ValueError("edit has no changes")
        generation = self.generation
        path = candidate.save()
        result = self.wait(after=generation, timeout=timeout)
        if self._revision.get(str(path)) != hashlib.sha256(data).hexdigest():
            raise LiveError({"message": "observed a different source revision", "frame": result})
        return result

    def stop(self):
        """Request cooperative shutdown. The event side remains open for the final status."""
        if not self._stopping and not self._closed:
            self._stopping = True
            try:
                self._channel.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    def close(self):
        if self._closed:
            return
        self.stop()
        deadline = time.monotonic() + 9
        try:
            while not self.done and time.monotonic() < deadline:
                self.read(max(0, deadline - time.monotonic()))
        finally:
            self._channel.close()
            self._closed = True
            # Reap only our own foreground group. Its leader can exit before
            # the worker finishes, so drain the dedicated event channel first.
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    self._process.wait(timeout=2)
                    break
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(self._process.pid, sig)
                    except ProcessLookupError:
                        pass
            self._process.wait(timeout=2)

#!/usr/bin/env python3
"""Exercise manifest-free guarded NIL checks, builds and runs on Linux."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from shlex import quote
import signal
import subprocess
import tempfile
import time


NY = '''module standalone
import nil.std.io
import nil.std.system

fn main() -> i32
    let marker = nil::std::io::write_text("run-marker", "workspace cwd")
    println(nil::std::system::arg(0))
    return 17
end fn
'''
MATRIX = '''book standalone
main returns number begin paragraph
    say "loose Matrix"
    give 0
end paragraph
'''
FAULT = '''module standalone_fault

struct FixtureFault
    message: text
end struct

fn main() -> i32
    raise FixtureFault { message: "standalone fixture fault" }
end fn
'''


def script(path, body):
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o700)
    return path


def wait_for_marker(marker):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if marker.exists() and marker.stat().st_size:
            return
        time.sleep(0.025)
    raise AssertionError("standalone compiler did not start")


def verify(tools, base):
    root = base / "workspace ; α"
    outside = base / "outside"
    staging = base / "staging"
    for directory in (root, outside, staging):
        directory.mkdir()
    (root / "samples").mkdir()
    source = root / "samples" / "very loose #é.ny"
    source.write_text(NY, encoding="utf-8")
    matrix = root / "single.mat"
    matrix.write_text(MATRIX, encoding="utf-8")
    root_stat = root.stat()
    identity = f"{root_stat.st_dev}:{root_stat.st_ino}"
    artifact_directory = ".antimatter/build"
    marker = root / "run-marker"
    env = dict(os.environ, TMPDIR=str(staging))

    def command(action, selected, *extra, compiler=tools.compiler):
        args = [tools.builder, action, "--source", selected, "--workspace-root", root,
                "--workspace-root-identity", identity]
        if Path(selected).suffix.lower() != ".nil":
            args.extend(["--compiler", compiler, "--sdk", tools.stdlib])
            if action != "check":
                args.extend(["--artifact-directory", artifact_directory])
        if action == "check":
            args.extend(["--format", "json"])
        if action == "run":
            args.extend(["--no-ai", "--interpreter", tools.interpreter])
        args.extend(extra)
        return args

    def invoke(action, selected=source, *extra, **kwargs):
        return subprocess.run(command(action, selected, *extra, **kwargs), cwd=outside,
                              capture_output=True, text=True, timeout=15, env=env)

    relative = source.relative_to(root)
    checked = invoke("check", relative)
    assert checked.returncode == 0 and json.loads(checked.stdout)["success"], checked
    assert not (root / ".antimatter").exists() and not marker.exists()

    built = invoke("build")
    output = root / artifact_directory / (source.stem + "-" + sha256(relative.as_posix().encode()).hexdigest()[:10] + ".nil")
    assert built.returncode == 0 and built.stdout.strip() == str(output), built
    expected = output.read_bytes()
    assert expected.startswith(b"NIL\0\x05\0\0\0") and not marker.exists()
    assert not any(staging.iterdir())

    ran = invoke("run", relative, "--", "single argument ; Ω")
    assert ran.returncode == 17 and ran.stdout.strip() == "single argument ; Ω", ran
    assert marker.read_text() == "workspace cwd" and not (outside / marker.name).exists()
    assert not any(staging.iterdir()), list(staging.iterdir())
    matrix_run = invoke("run", matrix)
    assert matrix_run.returncode == 0 and matrix_run.stdout.strip() == "loose Matrix", matrix_run

    # Swap the visible artifact just before invoking the real interpreter.
    # The program still opens the sealed bytes that were selected before the swap.
    swapped = script(outside / "swap-runtime", f"printf 'invalid module' > {quote(str(output))}\n"
                     f"exec {quote(str(tools.interpreter))} \"$@\"\n")
    args = command("run", output, "--", "original snapshot")
    args[args.index("--interpreter") + 1] = swapped
    ran = subprocess.run(args, cwd=outside, capture_output=True, text=True, timeout=10, env=env)
    assert ran.returncode == 17 and ran.stdout.strip() == "original snapshot", ran
    output.write_bytes(expected)

    fault_source = root / "throwing sample.ny"
    fault_source.write_text(FAULT, encoding="utf-8")
    fault_digest = sha256(fault_source.name.encode()).hexdigest()[:10]
    fault_artifact = root / artifact_directory / (fault_source.stem + "-" + fault_digest + ".nil")
    crash_dir = base / "crashes"
    crash_dir.mkdir()
    env.update(NIL_CRASH_REPORT="1", NIL_CRASH_DIR=str(crash_dir))
    for file in (fault_source, fault_artifact):
        previous = set(crash_dir.iterdir())
        ran = invoke("run", file)
        assert ran.returncode == 1 and "standalone_fault::FixtureFault" in ran.stderr, ran
        report, = set(crash_dir.iterdir()) - previous
        assert report.name.startswith(fault_artifact.stem + "-") and report.suffix == ".nycrash", report
        crash_text = report.read_text(encoding="utf-8")
        assert f"program = {fault_artifact}\n" in crash_text and "/proc/self/fd/" not in crash_text, crash_text

    source.write_text("fn main() -> i32\n    return missing_name\nend fn\n", encoding="utf-8")
    invalid = invoke("check")
    report = json.loads(invalid.stdout)
    assert invalid.returncode == 1 and not report["success"] and report["diagnostics"], invalid
    assert str(source) in {item["path"] for item in report["diagnostics"]}, report
    broken_build = invoke("build")
    assert broken_build.returncode == 1 and broken_build.stderr and output.read_bytes() == expected, broken_build
    build_report = json.loads(broken_build.stdout)
    assert build_report["schema"] == "nil.analysis.v1" and not build_report["success"], build_report
    assert any(item["path"] == str(source) and item["start"] > 0
               for item in build_report["diagnostics"]), build_report
    source.write_text(NY, encoding="utf-8")

    fake_source = root / "external.ny"
    fake_source.symlink_to(source)
    alias = root / "linked.nil"
    os.link(output, alias)
    assert invoke("check", fake_source).returncode == 2
    assert invoke("run", alias).returncode == 2
    alias.unlink()
    assert invoke("check", "../outside/unsafe.ny").returncode == 2
    args = command("build", source)
    args[args.index("--artifact-directory") + 1] = outside
    denied = subprocess.run(args, cwd=outside, capture_output=True, text=True, timeout=10, env=env)
    assert denied.returncode == 2 and "outside the workspace" in denied.stderr, denied

    started = outside / "compiler-started"
    slow = script(outside / "slow-compiler", "sleep 30 &\n"
                  f"printf '%s\\n' \"$!\" > {quote(str(started))}\nwait \"$!\"\n")
    with subprocess.Popen(command("build", source, compiler=slow), cwd=outside, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True) as process:
        try:
            wait_for_marker(started)
            assert any(staging.iterdir()), "expected a temporary compile directory"
            process.send_signal(signal.SIGTERM)
            stdout, stderr = process.communicate(timeout=5)
            assert process.returncode == 143, (process.returncode, stdout, stderr)
        finally:
            if process.poll() is None:
                process.kill()
    child = Path("/proc") / started.read_text().strip() / "stat"
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        try:
            if child.read_text().split(") ", 1)[1][0] == "Z":
                break
        except FileNotFoundError:
            break
        time.sleep(0.025)
    else:
        raise AssertionError("compiler child survived cancellation")
    assert not any(staging.iterdir()) and output.read_bytes() == expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("builder", "compiler", "interpreter", "stdlib"):
        parser.add_argument("--" + name, required=True, type=lambda value: Path(value).resolve())
    tools = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nil-standalone-contract-") as directory:
        verify(tools, Path(directory))
    print("Verified guarded standalone checks, builds, sealed runs and compiler cancellation.")


if __name__ == "__main__":
    main()

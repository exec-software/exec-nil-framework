#!/usr/bin/env python3
"""Build a private debug artifact and exercise its source maps with the DAP adapter."""

import argparse
import json
import os
from pathlib import Path
from shlex import quote
import signal
import subprocess
import sys
import tempfile

from workspace_project_contract import inspect_identity, save
from workspace_standalone_file_contract import script, wait_for_marker

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "nildebugger/tests"))
from dap_protocol import Client


MATRIX = '''book debug-fixture
main returns override integer begin paragraph
    variable sample as array of number is [41, 42]
    value before is sample at 0
    value outside is sample at 99
    say "finished"
    give 0
end paragraph
'''


def inspect_program(debugger, report, source):
    client = Client(debugger)
    try:
        client.request("initialize", {})
        client.request("launch", {
            "program": report["program"],
            "cwd": report["cwd"],
            "strictBounds": report["strictBounds"],
        })
        client.event("initialized")
        assert client.breakpoints(source, 5)[0]["verified"]
        client.request("configurationDone")
        assert client.event("stopped")["reason"] == "entry"
        client.request("continue", {"threadId": 1})
        assert client.event("stopped")["reason"] == "breakpoint"
        frame = client.stack()[0]
        assert Path(frame["source"]["path"]) == source and frame["line"] == 5, frame
        assert client.evaluate("before", frame["id"]) == "41"
        client.request("continue", {"threadId": 1})
        if report["strictBounds"]:
            failed = client.event("stopped")
            assert failed["reason"] == "exception" and "out of bounds" in failed["text"], failed
        else:
            assert client.event("exited")["exitCode"] == 0
            printed = client.wait(lambda item: item.get("event") == "output"
                                  and "finished" in item["body"]["output"])
            assert printed
    finally:
        client.close()


def verify(tools, base):
    workspace = base / "workspace λ"
    project = workspace / "nested project"
    reference = workspace / "ref"
    for path in (project, reference):
        path.mkdir(parents=True)
    entry = project / "main.matrix"
    entry.write_text(MATRIX, encoding="utf-8")
    reference_source = reference / "main.ny"
    reference_source.write_text("fn main() -> i32\n    return 0\nend fn\n", encoding="utf-8")
    reference_manifest = reference / "nil.project.json"
    save(reference_manifest, "support", "main.ny")
    manifest = project / "nil.project.json"
    identity = inspect_identity(tools, base, workspace)
    fixed = ["--project", manifest, "--workspace-root", workspace,
             "--workspace-root-identity", identity, "--compiler", tools.compiler,
             "--sdk", tools.stdlib, "--jobs", "1"]

    def run(action, *options, fixed_args=fixed):
        return subprocess.run([tools.builder, action, *fixed_args, *options],
                              capture_output=True, text=True, cwd=base, timeout=25)

    private = base / "debug session"
    private.mkdir(mode=0o700)
    public = base / "shared session"
    public.mkdir(mode=0o755)
    alias = base / "debug alias"
    alias.symlink_to(private, target_is_directory=True)
    outside = base / "forbidden output"
    save(manifest, "app", entry.name, outputDirectory=str(outside))
    for invalid in (
        run("debug-build", "--debug-directory", private),
        run("debug-build", "--debug-directory", public),
        run("debug-build", "--debug-directory", alias),
        run("debug-build", "--debug-directory", private, "--target", "native"),
        run("debug-build", "--debug-directory", private, fixed_args=["--project", manifest]),
        run("build", "--debug-directory", private),
    ):
        assert invalid.returncode != 0 and not invalid.stdout, invalid
        assert not outside.exists() and not list(private.iterdir()), invalid

    save(manifest, "app", entry.name, projectReferences=["../ref/nil.project.json"])
    standalone = run("debug-build", "--debug-directory", private)
    assert standalone.returncode == 0, standalone
    debug_artifact = private / "program.nil"
    report = json.loads(standalone.stdout)
    assert report == {"schema": "nil.project.debug.v1", "program": str(debug_artifact),
                      "cwd": str(project), "strictBounds": False}, report
    assert (reference / "build/support.nil").is_file()
    assert not (project / "build").exists()
    inspect_program(tools.debugger, report, entry)

    existing = debug_artifact.read_bytes()
    refused = run("debug-build", "--debug-directory", private)
    assert refused.returncode != 0 and not refused.stdout and "must not exist" in refused.stderr, refused
    assert debug_artifact.read_bytes() == existing and list(private.iterdir()) == [debug_artifact]

    save(manifest, "app", entry.name, projectReferences=["../ref/nil.project.json"], edition="2026")
    built = run("build")
    assert built.returncode == 0, built
    normal_artifact = project / "build/app.nil"
    normal = normal_artifact.read_bytes()
    strict = base / "strict session"
    strict.mkdir(mode=0o700)
    built = run("debug-build", "--debug-directory", strict)
    assert built.returncode == 0, built
    report = json.loads(built.stdout)
    assert report["strictBounds"] and Path(report["program"]) == strict / "program.nil", report
    assert normal_artifact.read_bytes() == normal
    inspect_program(tools.debugger, report, entry)

    entry.write_text("not valid Matrix source", encoding="utf-8")
    failed = base / "failed session"
    failed.mkdir(mode=0o700)
    built = run("debug-build", "--debug-directory", failed)
    assert built.returncode != 0 and not built.stdout and built.stderr, built
    assert not list(failed.iterdir()) and normal_artifact.read_bytes() == normal


def verify_standalone(tools, base):
    workspace = base / "standalone λ"
    nested = workspace / "files"
    nested.mkdir(parents=True)
    matrix = nested / "main.mat"
    matrix.write_text(MATRIX, encoding="utf-8")
    ny = nested / "main.ny"
    ny.write_text('module debug_standalone\n'
                  'fn main() -> i32\n'
                  '    let sample = [41, 42]\n'
                  '    let before = sample[0]\n'
                  '    println("finished")\n'
                  '    return 0\n'
                  'end fn\n', encoding="utf-8")
    identity = inspect_identity(tools, base, workspace)

    def command(source, directory, *extra, compiler=tools.compiler):
        return [tools.builder, "debug-build", "--source", source,
                "--workspace-root", workspace, "--workspace-root-identity", identity,
                "--compiler", compiler, "--sdk", tools.stdlib,
                "--debug-directory", directory, "--jobs", "1", *extra]

    def run(source, directory, *extra):
        return subprocess.run(command(source, directory, *extra), capture_output=True,
                              text=True, cwd=base, timeout=25)

    for source, spelling in ((matrix, matrix), (ny, ny.relative_to(workspace))):
        private = base / (source.suffix[1:] + " standalone session")
        private.mkdir(mode=0o700)
        built = run(spelling, private)
        assert built.returncode == 0, built
        artifact = private / "program.nil"
        report = json.loads(built.stdout)
        assert report == {"schema": "nil.project.debug.v1", "program": str(artifact),
                          "cwd": str(workspace), "strictBounds": False}, report
        assert list(private.iterdir()) == [artifact]
        inspect_program(tools.debugger, report, source)
        previous = artifact.read_bytes()
        refused = run(spelling, private)
        assert refused.returncode != 0 and not refused.stdout and "must not exist" in refused.stderr, refused
        assert artifact.read_bytes() == previous and list(private.iterdir()) == [artifact]

    private = base / "empty standalone session"
    private.mkdir(mode=0o700)
    alias = nested / "alias.ny"
    alias.symlink_to(ny)
    outside = base / "outside.ny"
    outside.write_bytes(ny.read_bytes())
    for invalid in (run(alias, private), run(outside, private),
                    run(ny, private, "--artifact-directory", "build")):
        assert invalid.returncode != 0 and not invalid.stdout and invalid.stderr, invalid
        assert not list(private.iterdir())

    matrix.write_text("not valid Matrix source", encoding="utf-8")
    failed = run(matrix, private)
    assert failed.returncode != 0 and not failed.stdout and failed.stderr, failed
    assert not list(private.iterdir())

    marker = base / "debug-compiler-started"
    slow = script(base / "block-debug-compiler", f"printf ready > {quote(str(marker))}\nexec sleep 60\n")
    with subprocess.Popen(command(ny, private, compiler=slow), cwd=base, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            wait_for_marker(marker)
            child.send_signal(signal.SIGTERM)
            output, error = child.communicate(timeout=10)
            assert child.returncode == 143 and not output, (child.returncode, output, error)
        finally:
            if child.poll() is None:
                child.kill()
    assert not list(private.iterdir())
    assert not (workspace / "build").exists() and not (workspace / ".antimatter").exists()


def verify_prebuilt_artifacts(tools, base):
    workspace = base / "artifact workspace λ"
    workspace.mkdir()
    source = workspace / "debug fixture.matrix"
    source.write_text(MATRIX, encoding="utf-8")
    identity = inspect_identity(tools, base, workspace)

    def compile_artifact(output, *options, entry=source):
        compiled = subprocess.run([tools.compiler, "--no-stdlib", "--no-bundle", "--quiet",
                                   "--output", output, *options, entry], cwd=base,
                                  capture_output=True, text=True, timeout=25)
        assert compiled.returncode == 0, compiled

    def snapshot(artifact, directory, *extra):
        return subprocess.run([tools.builder, "debug-build", "--source", artifact,
                               "--workspace-root", workspace, "--workspace-root-identity", identity,
                               "--debug-directory", directory, *extra], cwd=base,
                              capture_output=True, text=True, timeout=25)

    def report_path(selected, private):
        assert selected.returncode == 0, selected
        report = json.loads(selected.stdout)
        assert report == {"schema": "nil.project.debug.v1", "program": str(private / "program.nil"),
                          "cwd": str(workspace), "strictBounds": False}, report
        return report

    for name, flags in (("Binary snapshot.NIL", ("--emit-binary-nil",)), ("Text snapshot.nil", ())):
        artifact = workspace / name
        compile_artifact(artifact, "--debug-info", *flags)
        original = artifact.read_bytes()
        private = base / (artifact.stem + " session")
        private.mkdir(mode=0o700)
        report = report_path(snapshot(artifact.name, private), private)
        staged = Path(report["program"])
        assert list(private.iterdir()) == [staged] and staged.read_bytes() == original
        assert artifact.read_bytes() == original
        artifact.write_bytes(b"the selected file changed after snapshotting")
        inspect_program(tools.debugger, report, source)
        refused = snapshot(artifact, private)
        assert refused.returncode != 0 and not refused.stdout and "must not exist" in refused.stderr, refused
        assert staged.read_bytes() == original and list(private.iterdir()) == [staged]

    empty = base / "rejected artifact session"
    empty.mkdir(mode=0o700)
    outside = base / "outside.nil"
    outside.write_bytes(original)
    alias = workspace / "alias.nil"
    alias.symlink_to(outside)
    hard_link = workspace / "hard link.nil"
    os.link(outside, hard_link)
    for invalid in (snapshot(alias, empty), snapshot(hard_link, empty), snapshot(outside, empty),
                    snapshot(artifact, empty, "--artifact-directory", "build")):
        assert invalid.returncode != 0 and not invalid.stdout and invalid.stderr, invalid
        assert not list(empty.iterdir())
    (empty / "program.nil").symlink_to(base / "absent.nil")
    refused = snapshot(artifact, empty)
    assert refused.returncode != 0 and not refused.stdout and "must not exist" in refused.stderr, refused
    assert (empty / "program.nil").is_symlink() and not (base / "absent.nil").exists()

    unmapped = workspace / "unmapped.nil"
    compile_artifact(unmapped, "--emit-binary-nil")
    corrupt = workspace / "corrupt.nil"
    corrupt.write_bytes(b"NIL\0")
    library_source = workspace / "library.ny"
    library_source.write_text("module fixture\npub fn item() -> i32\n    return 7\nend fn\n", encoding="utf-8")
    library = workspace / "library.nil"
    compile_artifact(library, "--emit-binary-nil", "--emit-library", entry=library_source)
    for invalid in (unmapped, corrupt, library):
        private = base / (invalid.stem + " artifact session")
        private.mkdir(mode=0o700)
        report = report_path(snapshot(invalid, private), private)
        client = Client(tools.debugger)
        try:
            client.request("initialize", {})
            response = client.request("launch", {"program": report["program"], "cwd": report["cwd"]},
                                      success=False)
            expected = "--debug-info" if invalid == unmapped else "could not load NIL program"
            assert expected in response["message"], response
        finally:
            client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("builder", "compiler", "interpreter", "debugger", "stdlib"):
        parser.add_argument("--" + name, required=True, type=lambda value: Path(value).resolve(strict=True))
    with tempfile.TemporaryDirectory(prefix="nil-guarded-debug-project-") as folder:
        tools = parser.parse_args()
        base = Path(folder).resolve(strict=True)
        verify(tools, base)
        verify_standalone(tools, base)
        verify_prebuilt_artifacts(tools, base)
    print("Guarded project, standalone and prebuilt debug artifacts preserved normal outputs and retained DAP source maps.")


if __name__ == "__main__":
    main()

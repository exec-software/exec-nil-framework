#!/usr/bin/env python3
"""Exercise nilbuild's opt-in project path guard with the real NIL tools."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import resource
from shlex import quote
import signal
import subprocess
import tempfile


def save(path, name, entry, **fields):
    path.write_text(json.dumps({"schema": "nil.project.v1", "name": name, "entry": entry, **fields}), encoding="utf-8")


def inspect_identity(tools, base, directory):
    source = base / "inspect.matrix"
    source.write_text(
        "book inspect\nread nil.std.io.file\nread nil.std.core.result\nread nil.std.system.std_sys\n"
        "main returns number begin paragraph\n"
        "    value found is nil.std.io::inspect_rooted_directory with (nil.std.system::arg with 0)\n"
        "    consider found\n"
        "        when Result.Ok holding directory then say directory.identity\n"
        "        when Result.Error holding failure then give 1\n"
        "    end consider\n"
        "    give 0\n"
        "end paragraph\n",
        encoding="utf-8",
    )
    program = base / "inspect.nil"
    subprocess.run([tools.compiler, "--quiet", "--no-bundle", "-I", tools.stdlib, "--output", program, source],
                   cwd=base, capture_output=True, check=True, timeout=10)
    return subprocess.check_output([tools.interpreter, "--no-ai", program, "--", directory],
                                   cwd=base, text=True, timeout=10).strip()


def verify(tools, base):
    root = base / "workspace ; with spaces"
    outside = base / f"{root.name} sibling"
    dependency = root / "dependency"
    for folder in (root, outside, dependency):
        folder.mkdir()

    manifest = root / "nil.project.json"
    reference = dependency / "nil.project.nildata"
    invalid_reference = dependency / "override.json"
    outside_manifest = outside / manifest.name
    outside_entry = outside / "main.ny"
    entry = root / "main.matrix"
    entry.write_text('book sample\nmain returns number begin paragraph\n    say "rooted Matrix"\n    give 0\nend paragraph\n', encoding="utf-8")
    ny = 'module sample\nfn main() -> i32\n println("rooted Ny")\n return 0\nend fn\n'
    (dependency / "main.ny").write_text(ny, encoding="utf-8")
    outside_entry.write_text(ny, encoding="utf-8")
    save(outside_manifest, "outside", "main.ny")
    subprocess.run([tools.builder, "init", "--project", reference, "--name", "child", "--entry", "main.ny"],
                   cwd=base, capture_output=True, check=True, timeout=10)

    def invoke(action, *extra, source=manifest, workspace=root, sdk=True, cwd=base, compiler=tools.compiler):
        command = [tools.builder, action, "--compiler", compiler]
        if source is not None:
            command.extend(["--project", source])
        if workspace is not None:
            command.extend(["--workspace-root", workspace])
        if sdk:
            command.extend(["--sdk", tools.stdlib])
        command.extend(extra)
        return subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=25)

    # An invalid graph must be rejected before starting compiler work or creating output directories.
    touched = base / "compiler was started"
    trap = base / "never launch compiler"
    trap.write_text(f"#!/bin/sh\n: > {quote(str(touched))}\nexit 70\n", encoding="utf-8")
    trap.chmod(0o700)

    def reject(action, expected, *extra, **options):
        response = invoke(action, *extra, compiler=trap, **options)
        assert response.returncode == 2 and expected in response.stderr, response
        assert response.stdout == "" and not touched.exists(), response

    def reject_graph(expected):
        for action in ("describe", "check", "build", "run"):
            reject(action, expected)
        assert not (root / "build").exists()
        assert not (dependency / "build").exists()
        assert not (outside / "forbidden output").exists()

    def main_project(**fields):
        save(manifest, "parent", "main.matrix", **fields)

    main_project()
    root_identity = inspect_identity(tools, base, root)
    reject("describe", "root must be an absolute directory", workspace=Path(root.name))
    reject("describe", "--workspace-root-identity requires --workspace-root",
           "--workspace-root-identity", root_identity, workspace=None)
    alias = base / "workspace alias"
    alias.symlink_to(root, target_is_directory=True)
    reject("describe", "root must be an existing physical directory", workspace=alias)
    reject("describe", "project manifest is outside the workspace", source=outside_manifest)
    for action in ("build", "run"):
        reject(action, "native project build/run with --workspace-root-identity", "--target", "native")
    reject("build", "--no-ai requires run --target vm", "--no-ai")

    main_project(outputDirectory=str(outside / "forbidden output"))
    reject_graph("output directory is outside the workspace")
    # Without the flag the general-purpose CLI continues to allow outside output paths.
    assert invoke("describe", "--format", "json", workspace=None).returncode == 0

    main_project(projectReferences=[str(outside_manifest)])
    reject_graph("project reference is outside the workspace")
    save(invalid_reference, "child", "main.ny", outputDirectory=str(outside / "forbidden output"))
    main_project(projectReferences=["dependency/override.json"])
    reject_graph("output directory is outside the workspace")
    save(invalid_reference, "child", "main.ny", projectReferences=[str(outside_manifest)])
    reject_graph("project reference is outside the workspace")
    save(invalid_reference, "child", "main.ny", projectReferences=["../nil.project.json"])
    reject_graph("project reference cycle")

    save(manifest, "parent", str(outside_entry))
    reject_graph("project entry is outside the workspace")
    main_project(includePaths=[str(outside)])
    reject_graph("include directory is outside the workspace")
    main_project(sdkPath=str(outside))
    reject("check", "manifest SDK directory is outside the workspace", sdk=False)
    assert invoke("describe", "--format", "json").returncode == 0

    redirected = root / "redirected"
    redirected.symlink_to(outside, target_is_directory=True)
    main_project(outputDirectory="redirected/forbidden output")
    reject_graph("output directory uses a symbolic link")
    alias_manifest = root / "alias.json"
    alias_manifest.symlink_to(outside_manifest)
    reject("describe", "project manifest uses a symbolic link", source=alias_manifest)
    main_project(projectReferences=[alias_manifest.name])
    reject_graph("project reference uses a symbolic link")
    linked_entry = root / "linked.ny"
    os.link(outside_entry, linked_entry)
    save(manifest, "parent", linked_entry.name)
    reject_graph("project entry must be a singly linked regular file")
    main_project(outputDirectory="nested/.nilbuild/artifacts")
    reject_graph("reserved .nilbuild directory")

    output = root / "existing artifacts"
    output.mkdir()
    main_project(outputDirectory=output.name)
    artifact = output / "parent.nil"
    artifact.symlink_to(outside / "dangling.nil")
    reject_graph("VM artifact uses a symbolic link")
    artifact.unlink()
    state = output / ".nilbuild"
    state.symlink_to(outside, target_is_directory=True)
    reject_graph("build state uses a symbolic link")
    state.unlink()
    state.mkdir()
    lock = state / (sha256(os.fsencode(artifact)).hexdigest() + ".lock")
    lock.symlink_to(outside / "dangling.lock")
    reject_graph("build state uses a symbolic link")
    lock.unlink()

    main_project(projectReferences=["dependency/nil.project.nildata"], includePaths=["future inputs"])
    description = invoke("describe", "--format", "json", "--workspace-root-identity", root_identity)
    assert description.returncode == 0, description
    value = json.loads(description.stdout)
    assert value["schema"] == "nil.project.description.v1" and value["projectReferences"] == [str(reference)], value
    checked = invoke("check", "--format", "json", source=None, cwd=dependency)
    assert checked.returncode == 0 and json.loads(checked.stdout)["source"] == str(dependency / "main.ny"), checked
    checked = invoke("check", "--format", "json", "--workspace-root-identity", root_identity)
    assert checked.returncode == 0 and json.loads(checked.stdout)["success"], checked
    built = invoke("build", "--target", "vm", "--workspace-root-identity", root_identity)
    artifact = root / "build/parent.nil"
    child_artifact = dependency / "build/child.nil"
    assert built.returncode == 0 and built.stdout.strip() == str(artifact), built
    for program, expected in ((artifact, "rooted Matrix"), (child_artifact, "rooted Ny")):
        run = subprocess.run([tools.interpreter, "--no-ai", program], capture_output=True, check=True, text=True, timeout=10)
        assert run.stdout.strip() == expected, run
    run = invoke("run", "--target", "vm", "--interpreter", tools.interpreter, "--no-ai",
                 "--workspace-root-identity", root_identity, source=reference)
    assert run.returncode == 0 and run.stdout.strip() == "rooted Ny", run

    empty = outside / "isolated"
    empty.mkdir()
    reject("describe", "no nil.project.nildata", source=None, cwd=empty, workspace=empty)

    stale = base / "original workspace"
    replacement = base / "moved workspace"
    stale.mkdir()
    save(stale / manifest.name, "stale", "main.ny")
    (stale / "main.ny").write_text(ny, encoding="utf-8")
    mover = base / "replace workspace during check"
    mover.write_text(
        f"#!/bin/sh\nset -eu\nmv {quote(str(stale))} {quote(str(replacement))}\n"
        f"mkdir {quote(str(stale))}\n"
        "printf '%s\\n' '{\"schema\":\"nil.analysis.v1\",\"success\":true,\"diagnostics\":[]}'\n",
        encoding="utf-8",
    )
    mover.chmod(0o700)
    stale_result = invoke("check", "--format", "json", source=stale / manifest.name, workspace=stale, compiler=mover)
    assert stale_result.returncode == 2 and "root changed during the operation" in stale_result.stderr, stale_result
    assert stale_result.stdout == "" and (replacement / manifest.name).is_file(), stale_result

    # An independently verified descriptor may retain the old directory after its pathname changes.
    identity_at_selection = inspect_identity(tools, base, replacement)
    save(stale / manifest.name, "replacement", "main.ny")
    (stale / "main.ny").write_text(ny, encoding="utf-8")
    for action in ("describe", "check", "build", "run"):
        reject(action, "root identity changed", "--workspace-root-identity", identity_at_selection,
               workspace=stale, source=stale / manifest.name, cwd=replacement)
    assert not (stale / "build").exists() and not (replacement / "build").exists()


def verify_native(tools, base):
    workspace = base / "native workspace"
    project = workspace / "native matrix project"
    project.mkdir(parents=True)
    config = project / "nil.project.json"
    entry = project / "main.matrix"
    save(config, "sample-native", "main.matrix", outputDirectory="output/nested")
    source = ('book sample\nmain returns number begin paragraph\n'
              '    say "Native Matrix"\n    give 7\nend paragraph\n')
    entry.write_text(source, encoding="utf-8")
    identity = inspect_identity(tools, base, workspace)
    base_arguments = ["--project", config, "--workspace-root", workspace, "--workspace-root-identity", identity,
                      "--sdk", tools.stdlib, "--compiler", tools.compiler]

    def invoke(action, *arguments, target="native"):
        return subprocess.run([tools.builder, action, *base_arguments, "--target", target, *arguments],
                              cwd=base, text=True, capture_output=True, timeout=25)

    description = invoke("describe", "--format", "json", target="vm")
    assert description.returncode == 0 and json.loads(description.stdout)["guardedNative"] is True, description
    artifact = project / "output/nested/sample-native"
    built = invoke("build")
    assert built.returncode == 0 and built.stdout.strip() == str(artifact), built
    original = artifact.read_bytes()
    assert original.startswith(b"\x7fELF") and artifact.stat().st_mode & 0o7777 == 0o700
    run = invoke("run")
    assert run.returncode == 7 and run.stdout.strip() == "Native Matrix", run

    entry.write_text(source.replace("give 7", "give unknown_value"), encoding="utf-8")
    failed = invoke("run")
    assert failed.returncode != 7 and "Native Matrix" not in failed.stdout, failed
    assert artifact.read_bytes() == original
    entry.write_text(source.replace("Native Matrix", "Revised Native Matrix"), encoding="utf-8")

    outside = base / "inert outside file"
    outside.write_bytes(b"Keep this synthetic file")
    artifact.unlink()
    artifact.symlink_to(outside)
    rejected = invoke("run")
    assert rejected.returncode == 2 and "symbolic link" in rejected.stderr and artifact.is_symlink(), rejected
    assert outside.read_bytes() == b"Keep this synthetic file"
    artifact.unlink()
    artifact.write_bytes(original)
    artifact.chmod(0o777)
    rejected = invoke("build")
    assert rejected.returncode == 2 and artifact.read_bytes() == original, rejected
    artifact.unlink()
    fresh = invoke("run")
    assert fresh.returncode == 7 and fresh.stdout.strip() == "Revised Native Matrix", fresh


def verify_init(tools, base):
    parent = base / "guarded init λ; with spaces"
    parent.mkdir()
    parent_identity = inspect_identity(tools, base, parent)

    def create(name, language="ny", *, selected=parent, identity=parent_identity, **options):
        command = [tools.builder, "init", "--workspace-root", selected, "--workspace-root-identity", identity,
                   "--name", name, "--language", language, "--format", "json"]
        return subprocess.run(command, cwd=base, capture_output=True, text=True, timeout=15, **options)

    def contents(response, name, entry):
        assert response.returncode == 0 and response.stderr == "", response
        result = json.loads(response.stdout)
        root = parent / name
        metadata = root.stat()
        assert result == {"schema": "nil.project.created.v1", "root": str(root), "entry": entry,
                          "identity": f"{metadata.st_dev}:{metadata.st_ino}"}, result
        return root, result["identity"]

    def rejected(response, diagnostic):
        assert response.returncode == 2 and response.stdout == "" and diagnostic in response.stderr, response

    for language, entry, greeting in (("ny", "src/main.ny", "Hello from Ny"),
                                       ("matrix", "src/main.matrix", "Hello from Matrix"),
                                       ("mixed", "src/main.matrix", "Hello from Ny and Matrix")):
        name = f"{language}  starter"
        root, identity = contents(create(name, language), name, entry)
        assert (root / entry).is_file()
        assert (root / "src/greeting.ny").is_file() == (language == "mixed")
        assert (root / ".gitignore").read_text(encoding="utf-8") == "build/\n.antimatter/build/\n"
        assert (root / "README.md").read_text(encoding="utf-8").startswith(f"# {name}\n")
        assert json.loads((root / "nil.project.json").read_text(encoding="utf-8"))["name"] == f"{language}-starter"
        for manifest, output in (("nil.project.json", greeting), ("tests/nil.project.json", "Smoke test passed")):
            run = subprocess.run([tools.builder, "run", "--workspace-root", root, "--workspace-root-identity", identity,
                                  "--project", root / manifest, "--sdk", tools.stdlib, "--compiler", tools.compiler,
                                  "--interpreter", tools.interpreter, "--no-ai"],
                                 cwd=base, capture_output=True, text=True, timeout=15)
            assert run.returncode == 0 and run.stdout.strip() == output, run

    existing = parent / "existing"
    existing.mkdir()
    marker = existing / "keep"
    marker.write_text("existing bytes", encoding="utf-8")
    alias = parent / "alias"
    alias.symlink_to(existing)
    before = sorted(path.name for path in parent.iterdir())
    rejected(create("existing"), "destination already exists")
    rejected(create("alias"), "destination already exists")
    rejected(create("../outside"), "use a project name")
    rejected(create("trailing space "), "use a project name")
    rejected(create("foreign", "cpp"), "choose ny, matrix or mixed")
    rejected(create("wrong parent", identity="0:0"), "root identity changed")
    assert alias.is_symlink() and not (base / "outside").exists()
    assert marker.read_text(encoding="utf-8") == "existing bytes"

    # Force a write failure after placing the short Ny entry point. The
    # incomplete tree and its private staging directory must both disappear.
    def limit_file_size():
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        resource.setrlimit(resource.RLIMIT_FSIZE, (100, 100))

    rejected(create("write failure", preexec_fn=limit_file_size), "cannot write tests/smoke.ny")
    assert sorted(path.name for path in parent.iterdir()) == before

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = executor.submit(create, "simultaneous"), executor.submit(create, "simultaneous")
        winner, collision = sorted((first.result(), second.result()), key=lambda response: response.returncode)
    contents(winner, "simultaneous", "src/main.ny")
    rejected(collision, "destination already exists")
    assert sorted(path.name for path in parent.iterdir()) == sorted(before + ["simultaneous"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("builder", "compiler", "interpreter", "stdlib"):
        parser.add_argument("--" + name, required=True, type=lambda value: Path(value).resolve(strict=True))
    parser.add_argument("--native", default="OFF")
    with tempfile.TemporaryDirectory(prefix="nil-guarded-project-") as folder:
        tools = parser.parse_args()
        base = Path(folder).resolve(strict=True)
        verify(tools, base)
        verify_init(tools, base)
        if tools.native == "ON":
            verify_native(tools, base)
            print("Verified guarded Native ELF publication, execution and refusal of stale and redirected artifacts.")
    print("Verified guarded project discovery, initialization, path refusals, Matrix and Ny builds, VM execution, and project references.")


if __name__ == "__main__":
    main()

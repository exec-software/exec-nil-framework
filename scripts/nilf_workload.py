# Copyright (C) 2008 - 2027 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Publish a relocatable AI workload from Djinn's native build."""
from __future__ import annotations

import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

from hive_sdk import validate_hive_zip, write_hive_zip

PROGRAMS = ("hivepick", "nilinterpreter", "nilprofile")
DATA = ("hive.zip", "hivepick.nil", "hivepick.matrix", "hivespan.matrix",
        "hivespan.h", "hivespan.o", "README.md", "LICENSE")


def inventory(stage: Path, version: str, agent: bool) -> dict:
    programs = PROGRAMS + (("nilagent",) if agent else ())
    expected = set(DATA + programs)
    found = {path.name for path in stage.iterdir()}
    if found != expected:
        raise ValueError(f"Unexpected AI workload inventory: {sorted(found ^ expected)}")
    files = {}
    for name in sorted(found):
        path = stage / name
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ValueError(f"Expected a nonempty regular file for {name}")
        files[name] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                       "bytes": path.stat().st_size, "executable": name in programs}
    validate_hive_zip(stage / "hive.zip", require_native=True)
    for name in programs:
        result = subprocess.run([stage / name, "--version"], check=True, capture_output=True,
                                text=True, timeout=15)
        if result.stdout.strip() != f"{name} {version}":
            raise ValueError(f"Unexpected {name} version for AI workload")
    return {"schema": "nilf.workload.v1", "workload": "ai", "version": version,
            "host": "linux-x86_64", "files": files,
            "hive": {"native": "hivepick", "vm": "hivepick.nil", "python": "hive.zip",
                     "freestanding": {"target": "x86_64-unknown-none-elf",
                                      "object": "hivespan.o", "header": "hivespan.h",
                                      "symbol": "hivespan__owner"}}}


def package_ai(root: Path, build: Path, output: Path) -> Path:
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+(?:[-+][a-zA-Z0-9.+-]+)?", version):
        raise ValueError("Expected the framework product version")
    cache = (build / "CMakeCache.txt").read_text(encoding="utf-8").splitlines()
    if "NIL_BUILD_HIVEPICK:INTERNAL=ON" not in cache:
        raise ValueError("The AI workload requires an x86-64 Linux build with LLVM enabled and found")
    label = f"nilf-ai-v{version}-linux-x86_64"
    with tempfile.TemporaryDirectory(dir=output) as workspace:
        stage = Path(workspace) / label
        stage.mkdir()
        subprocess.run(["cmake", "--install", build, "--prefix", stage,
                        "--component", "Hivemind"], cwd=root, check=True)
        manifest = inventory(stage, version, "NIL_BUILD_EXPERIMENTAL_TOOLS:BOOL=ON" in cache)
        write_hive_zip(root, stage / "hive.zip", check_existing=True)
        data = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()
        archive = stage.parent / (label + ".tar.gz")
        # Normalize timestamps, ownership and permissions for identical input bytes.
        with archive.open("xb") as stream, gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w", format=tarfile.USTAR_FORMAT) as package:
                for name, entry in manifest["files"].items():
                    member = tarfile.TarInfo(f"{label}/{name}")
                    member.mode = 0o755 if entry["executable"] else 0o644
                    member.size = entry["bytes"]
                    with (stage / name).open("rb") as source:
                        package.addfile(member, source)
                member = tarfile.TarInfo(f"{label}/workload.json")
                member.size = len(data)
                package.addfile(member, io.BytesIO(data))
        destination = archive.replace(output / archive.name)
        print(f"{hashlib.sha256(destination.read_bytes()).hexdigest()}  {destination.relative_to(root)}")
        return destination

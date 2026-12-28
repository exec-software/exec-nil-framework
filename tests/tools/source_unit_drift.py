#!/usr/bin/env python3
# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Offline integration tests for the source unit checks, with real Git objects."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

CHECK = Path(__file__).resolve().parents[2] / "scripts/check_unit_drift.py"
REPOSITORY = "exec-nilf-sample"
URL = f"https://github.com/exec-software/{REPOSITORY}.git"
MOUNT = "framework/sample"


def main():
    with tempfile.TemporaryDirectory(prefix="nil source pins ") as work:
        root = Path(work)
        unit = root / MOUNT
        unit.mkdir(parents=True)
        # Redirect only the known test repository. Even a broken checker
        # cannot use the network or consult the developer's Git preferences.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                   GIT_AUTHOR_NAME="Unit test", GIT_AUTHOR_EMAIL="test@example.invalid",
                   GIT_COMMITTER_NAME="Unit test", GIT_COMMITTER_EMAIL="test@example.invalid",
                   GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_COUNT="1",
                   GIT_CONFIG_KEY_0=f"url.{unit.as_uri()}.insteadOf", GIT_CONFIG_VALUE_0=URL)

        def git(where, *args):
            return subprocess.check_output(["git", *args], cwd=where, env=env, text=True).strip()

        def check(*args, expect, ok=False):
            result = subprocess.run([sys.executable, "-I", str(CHECK), *args], cwd=root,
                                    capture_output=True, text=True, env=env, timeout=20)
            output = result.stdout if ok else result.stderr
            assert result.returncode == (0 if ok else 1) and expect in output, (
                args, result.returncode, result.stdout, result.stderr)
            assert "Traceback" not in result.stderr, result.stderr

        for repo in (root, unit):
            git(repo, "init", "-q")
            git(repo, "symbolic-ref", "HEAD", "refs/heads/main")
        (unit / "version").write_text("v1\n", encoding="utf-8")
        (unit / "source").write_text("original\n", encoding="utf-8")
        git(unit, "add", "source", "version")
        git(unit, "commit", "-qm", "published")
        pin = git(unit, "rev-parse", "HEAD")
        info = {"repository": REPOSITORY, "commit": pin, "version": "v1"}
        inventory = json.dumps({MOUNT: info})
        modules = (f'[submodule "{REPOSITORY}"]\n'
                   f'    path = {MOUNT}\n    url = {URL}\n    branch = main\n')
        project = ('nildata 1\nobject\n  build is an object\n    units is an array\n'
                   f'      item is "{MOUNT}"\n    end array\n  end object\nend object\n')

        def snapshot(manifest=inventory, config=modules, djinn=project, commit=pin):
            for name, data in (("nilf.units.json", manifest), (".gitmodules", config),
                               ("djinn.nilf.nildata", djinn)):
                (root / name).write_text(data, encoding="utf-8")
                git(root, "add", name)
            git(root, "update-index", "--add", "--cacheinfo", f"160000,{commit},{MOUNT}")
            git(root, "commit", "-qm", "framework", "--allow-empty")
            return git(root, "rev-parse", "HEAD")

        original = snapshot()
        check("--local", expect="gitlinks and versions: 1", ok=True)
        check("--pinned", expect="pinned commit", ok=True)
        check("--only", MOUNT, expect="comparing: main", ok=True)
        check("--only", "missing", expect="unknown unit path")
        snapshot(commit="1" * 40)
        check("--pinned", expect="gitlink")
        check("--local", "--rev", original, expect="gitlinks and versions: 1", ok=True)
        snapshot(config=modules.replace(URL, "https://example.invalid/other.git"))
        check("--pinned", expect=".gitmodules:")
        snapshot(config=modules.replace(MOUNT, "incorrect"))
        check("--local", expect=".path must be")
        snapshot(config=modules.replace("main", "other"))
        check("--local", expect=".branch must be")
        snapshot(djinn=project.replace(MOUNT, "other"))
        check("--local", expect="Djinn build.units: missing")
        snapshot(djinn=project.replace("end array", f'item is "{MOUNT}"\n    end array'))
        check("--local", expect="duplicate Djinn unit")
        snapshot(manifest=inventory.replace(REPOSITORY, "../other"))
        check("--pinned", expect="invalid or duplicate NIL repository")
        snapshot(manifest=inventory.replace("v1", "v2"))
        check("--pinned", expect="unit version")
        snapshot(manifest="{}")
        check("--local", expect="empty or invalid")
        snapshot(manifest=inventory.replace(pin, "1" * 40), commit="1" * 40)
        check("--pinned", expect="git fetch")
        snapshot()
        git(root, "update-index", "--add", "--cacheinfo", f"160000,{pin},unexpected")
        git(root, "commit", "-qm", "additional gitlink")
        check("--only", MOUNT, expect="unexpected ['unexpected']")
        git(root, "update-index", "--force-remove", "unexpected", MOUNT)
        git(root, "commit", "-qm", "missing gitlink")
        check("--local", expect="gitlinks: missing")
        snapshot()
        (unit / "source").write_text("changed\n", encoding="utf-8")
        git(unit, "commit", "-qam", "independent release")
        check("--local", expect="HEAD is")
        check(expect="FETCH_HEAD is")
        check("--pinned", expect="gitlinks and versions: 1", ok=True)

        # Compare a historical source tree to the same independent release.
        # It has no submodule metadata or inventory of its own.
        historical = root / "old"
        historical.mkdir()
        git(historical, "init", "-q")
        directory = historical / MOUNT
        directory.mkdir(parents=True)
        (directory / "source").write_text("original\n", encoding="utf-8")
        (directory / "README.md").write_text("kit-owned\n", encoding="utf-8")
        (directory / "transformed").write_text("source layout\n", encoding="utf-8")
        git(historical, "add", MOUNT)
        git(historical, "commit", "-qm", "before split")
        (historical / "nilf.units.json").write_text(inventory, encoding="utf-8")
        (historical / "nilf.projection.json").write_text(json.dumps(
            {"transforms": {MOUNT: [{"file": "transformed"}]}}), encoding="utf-8")
        check("--framework", str(historical), "--pinned", expect="projected files: 1", ok=True)
        check("--framework", str(historical), expect="projected file differs")
        (directory / "source").unlink()
        git(historical, "commit", "-qam", "no source to compare")
        check("--framework", str(historical), "--pinned", expect="no projected files")
    print("source unit pin, drift and historical projection checks passed")


if __name__ == "__main__":
    main()

"""Bundle the Lab extension into the wheel. Installed users need no Node.js."""

from pathlib import Path
import shutil
import subprocess

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class LabBuild(BuildHookInterface):
    def initialize(self, version, build_data):
        npm = shutil.which("npm")
        if not npm:
            raise RuntimeError("Building nilnotebook from source requires Node.js and npm")
        folder = Path(self.root) / "labextension"
        subprocess.run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
                       cwd=folder, check=True)
        subprocess.run([npm, "run", "build"], cwd=folder, check=True)

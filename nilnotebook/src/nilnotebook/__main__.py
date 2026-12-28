"""Start a local JupyterLab rooted at a notebook directory."""

import argparse
import os
from pathlib import Path
import subprocess
import sys

from .runner import CellError, _tool


def copy_demo(root: Path) -> None:
    files = sorted(Path(__file__).with_name("examples").glob("*.*"))
    if not files:
        raise FileNotFoundError("The installed tutorial is missing")
    for source in files:
        if (root / source.name).exists():
            raise FileExistsError(f"Tutorial file already exists: {root / source.name}")
    for source in files:
        with (root / source.name).open("xb") as handle:
            handle.write(source.read_bytes())


def main(argv=None):
    parser = argparse.ArgumentParser(prog="nilnotebook", description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=Path.cwd())
    parser.add_argument("--sdk", type=Path, help="NIL SDK root (default: NIL_SDK, then PATH)")
    parser.add_argument("--demo", action="store_true", help="Copy and open the tutorial and linked note")
    parser.add_argument("--no-browser", action="store_true", help="Start without opening a browser")
    parser.add_argument("--port", type=int, help="Preferred local port")
    args = parser.parse_args(argv)
    root = args.directory.expanduser().resolve()
    env = os.environ.copy()
    sdk_root = args.sdk or env.get("NIL_SDK")
    if sdk_root:
        # Kernels start in the notebook directory, which may differ from ours.
        sdk = Path(sdk_root).expanduser().resolve()
        try:
            for tool in ("nilcompiler", "nilinterpreter"):
                _tool(tool, sdk)
        except CellError as exc:
            parser.error(str(exc))
        env["NIL_SDK"] = str(sdk)
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.demo:
        try:
            root.mkdir(parents=True, exist_ok=True)
            copy_demo(root)
        except OSError as exc:
            parser.error(str(exc))
    if not root.is_dir():
        parser.error(f"not a directory: {root}")
    # Probing optional language servers can invoke unrelated runtime installers.
    cmd = [sys.executable, "-m", "jupyterlab", "--ServerApp.ip=127.0.0.1",
           "--LanguageServerManager.autodetect=False",
           f"--ServerApp.root_dir={root}"]
    if args.no_browser:
        cmd.append("--no-browser")
    if args.port is not None:
        cmd.append(f"--port={args.port}")
    if args.demo:
        cmd.append("--LabApp.default_url=/lab/tree/First%20experiment.ipynb")
    if os.name != "nt":
        return os.execve(sys.executable, cmd, env)
    return subprocess.call(cmd, env=env)


if __name__ == "__main__":
    sys.exit(main())

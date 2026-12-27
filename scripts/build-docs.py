#!/usr/bin/env python3
"""Build the NIL Framework Markdown documentation as a self-contained HTML SDK manual."""

from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


STYLE = """
:root {
  color-scheme: light dark;
  --background: #11141a;
  --surface: #191e27;
  --text: #edf1f7;
  --muted: #aeb8c7;
  --accent: #7dd3fc;
  --border: #354052;
}
* { box-sizing: border-box; }
body {
  background: var(--background);
  color: var(--text);
  font: 17px/1.62 system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  margin: 0 auto;
  max-width: 78rem;
  padding: 2.5rem clamp(1.25rem, 4vw, 4rem) 5rem;
}
h1, h2, h3, h4 { line-height: 1.2; margin-top: 1.8em; }
h1 { border-bottom: 1px solid var(--border); padding-bottom: .45rem; }
a { color: var(--accent); }
code, pre { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }
code { background: var(--surface); border-radius: .3rem; padding: .1rem .3rem; }
pre { background: var(--surface); border: 1px solid var(--border); border-radius: .5rem; overflow: auto; padding: 1rem; }
pre code { padding: 0; }
blockquote { border-left: .25rem solid var(--border); color: var(--muted); margin-left: 0; padding-left: 1rem; }
table { border-collapse: collapse; display: block; overflow-x: auto; }
th, td { border: 1px solid var(--border); padding: .5rem .7rem; text-align: left; vertical-align: top; }
img { height: auto; max-width: 100%; }
""".strip()


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--revision", default="master")
    parser.add_argument("--pandoc", default="pandoc")
    return parser.parse_args()


def title_for(source: Path) -> str:
    for line in source.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return source.stem.replace("-", " ").title()


def output_for(source: Path, repo_root: Path, docs_root: Path, output: Path) -> Path:
    if source == repo_root / "readme.md":
        return output / "project-overview.html"
    relative = source.relative_to(docs_root)
    if relative.name == "README.md":
        relative = relative.with_name("index.html")
    else:
        relative = relative.with_suffix(".html")
    return output / relative


def rewrite_links(
    document: str,
    source: Path,
    destination: Path,
    repo_root: Path,
    docs_root: Path,
    output_root: Path,
    revision: str,
) -> str:
    pattern = re.compile(r'href="([^"]+)"')

    def replace(match: re.Match[str]) -> str:
        raw = html.unescape(match.group(1))
        split = urlsplit(raw)
        if split.scheme or split.netloc or not split.path:
            return match.group(0)

        target = (source.parent / unquote(split.path)).resolve()
        mapped: Path | None = None
        if target == repo_root / "nilnotebook" / "README.md":
            mapped = output_root / "downloads" / "nilnotebook.zip"
        elif target == repo_root / "readme.md":
            mapped = output_root / "project-overview.html"
        else:
            try:
                target.relative_to(docs_root)
                if target.suffix == ".md" and target.is_file():
                    mapped = output_for(target, repo_root, docs_root, output_root)
            except ValueError:
                pass

        suffix = ""
        if split.query:
            suffix += "?" + split.query
        if split.fragment:
            suffix += "#" + split.fragment

        if mapped is not None:
            rewritten = os.path.relpath(mapped, destination.parent).replace(os.sep, "/")
            return 'href="{}{}"'.format(html.escape(rewritten, quote=True), suffix)

        try:
            repo_relative = target.relative_to(repo_root).as_posix()
        except ValueError:
            return match.group(0)
        github = (
            "https://github.com/exec-software/exec-nil-framework/blob/"
            + revision
            + "/"
            + repo_relative
            + suffix
        )
        return 'href="{}"'.format(html.escape(github, quote=True))

    return pattern.sub(replace, document)


def notebook_kit(repo_root: Path, output: Path) -> None:
    """Ship the optional local tool without making SDK builds run pip or npm."""
    # Explicit inputs keep local notebooks, virtual environments, generated
    # assets, runtime records and developer configuration out of the SDK.
    sources = (
        "LICENSE", "README.md", "THIRD_PARTY.md", "pyproject.toml", "hatch_build.py",
        "kernels/nilnotebook/kernel.json",
        "labextension/package.json", "labextension/package-lock.json",
        "labextension/index.js", "labextension/catalog.js", "labextension/links.js",
        "labextension/style.css", "labextension/catalog.test.mjs", "labextension/links.test.mjs",
        "src/nilnotebook/__init__.py", "src/nilnotebook/__main__.py",
        "src/nilnotebook/kernel.py", "src/nilnotebook/magics.py", "src/nilnotebook/runner.py",
        "src/nilnotebook/session.py",
        "src/nilnotebook/examples/First experiment.ipynb", "src/nilnotebook/examples/Field notes.md",
        "src/nilnotebook/examples/Live objects.ipynb",
        "tests/test_kernel.py", "tests/test_runner.py", "tests/test_session.py",
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "x") as archive:
        for name in sorted(sources):
            source = repo_root / "nilnotebook" / name
            if not source.is_file() or source.resolve() != source:
                raise SystemExit(f"missing or linked nilnotebook source: {name}")
            # A fixed timestamp and mode keep the payload independent of checkout time.
            info = ZipInfo("nilnotebook/" + name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, source.read_bytes(), compress_type=ZIP_DEFLATED)


def main() -> int:
    args = arguments()
    repo_root = args.repo_root.resolve(strict=True)
    docs_root = repo_root / "docs"
    output_argument = args.output.absolute()
    if output_argument.is_symlink():
        raise SystemExit("documentation output must not be a symlink")
    output_root = output_argument.resolve(strict=False)
    if output_root == Path(output_root.anchor) or output_root == repo_root:
        raise SystemExit("refusing unsafe documentation output: {}".format(output_root))
    try:
        repo_root.relative_to(output_root)
    except ValueError:
        pass
    else:
        raise SystemExit(
            "refusing documentation output that contains the repository: {}".format(
                output_root
            )
        )
    pandoc = shutil.which(args.pandoc)
    if pandoc is None:
        raise SystemExit("pandoc is required to build the SDK documentation")
    if not docs_root.is_dir():
        raise SystemExit("documentation source directory is missing: {}".format(docs_root))

    if output_root.exists():
        shutil.rmtree(output_root)
    output_root.mkdir(parents=True)

    sources = [repo_root / "readme.md", *sorted(docs_root.rglob("*.md"))]
    for source in sources:
        destination = output_for(source, repo_root, docs_root, output_root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        process = subprocess.run(
            [
                pandoc,
                "--from=gfm",
                # The project overview includes the two renderer outputs.
                # Keep those images available when the manual is read offline.
                *(["--self-contained", "--resource-path", str(repo_root)]
                  if source == repo_root / "readme.md" else []),
                "--to=html5",
                "--standalone",
                "--toc",
                "--metadata=title:{}".format(title_for(source)),
                str(source),
            ],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        if process.returncode != 0:
            raise SystemExit(
                "pandoc failed for {}:\n{}".format(source, process.stderr.rstrip())
            )
        document = process.stdout.replace(
            "</head>", "<style>\n{}\n</style>\n</head>".format(STYLE), 1
        )
        document = rewrite_links(
            document,
            source,
            destination,
            repo_root,
            docs_root,
            output_root,
            args.revision,
        )
        destination.write_text(document, encoding="utf-8")

    # Keep redistribution notices and the reviewed dependency contract with the
    # extracted SDK, not only beside the downloadable archive.
    for name in ("THIRD_PARTY_NOTICES.txt", "dependency-policy.json"):
        source = repo_root / "release" / name
        if not source.is_file() or source.is_symlink():
            raise SystemExit("release documentation input is missing or unsafe: {}".format(source))
        destination = output_root / "release" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)

    notebook_kit(repo_root, output_root / "downloads" / "nilnotebook.zip")
    print("built {} SDK documentation pages".format(len(sources)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

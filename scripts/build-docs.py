#!/usr/bin/env python3
"""Build the NIL Framework Markdown documentation as a self-contained HTML SDK manual."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from nilf_units import UNITS


FRAMEWORK = "exec-nilf"
# Published unit guides retain the GitHub paths in use at their pinned revisions.
LEGACY_REPOS = {
    "exec-nil-framework": FRAMEWORK,
    **{f"exec-nil-framework-{suffix}": f"{FRAMEWORK}-{suffix}"
       for suffix in ("audio", "displacer", "display", "layout", "mobile", "shell", "web", "webview")},
}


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


def guide_sources(repo_root: Path) -> dict[Path, Path]:
    """Map public manual paths to checked-out sources before replacing any output."""
    docs = repo_root / "docs"
    marker = "<!-- nilf-guide-redirect -->"

    def read(path: Path) -> str:
        if not path.is_file() or path.resolve() != path:
            raise SystemExit(f"missing or unsafe documentation source: {path}")
        return path.read_text(encoding="utf-8")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise SystemExit(f"duplicate manual path in docs/unit-guides.json: {key}")
            result[key] = value
        return result

    try:
        guides = json.loads(read(docs / "unit-guides.json"), object_pairs_hook=unique)
    except json.JSONDecodeError as error:
        raise SystemExit(f"invalid docs/unit-guides.json: {error}") from error
    if not isinstance(guides, dict):
        raise SystemExit("docs/unit-guides.json must be an object")

    overview = repo_root / "readme.md"
    read(overview)
    sources = {overview: overview}
    redirects = set()
    for public in sorted(docs.rglob("*.md")):
        sources[public] = public
        if marker in read(public).splitlines():
            redirects.add(public.relative_to(repo_root).as_posix())
    # Keys must be discovered redirects. Each value must be that exact path
    # under a known mount, never an arbitrary file supplied in JSON.
    if redirects != guides.keys():
        raise SystemExit("docs/unit-guides.json differs from the guide redirects: "
                         + ", ".join(sorted(redirects.symmetric_difference(guides))))
    for public, source in guides.items():
        if not isinstance(source, str) or not any(source == f"{unit}/{public}" for unit in UNITS):
            raise SystemExit(f"invalid unit guide for {public}: {source}")
        actual = repo_root / source
        if marker in read(actual).splitlines():
            raise SystemExit(f"expected a complete unit guide: {actual}")
        sources[repo_root / public] = actual
    return sources


def rewrite_links(
    document: str,
    source: Path,
    destination: Path,
    repo_root: Path,
    pages: dict[Path, Path],
    revision: str,
) -> str:
    # Pinned NILData examples also contain literal Git remotes. Keep these
    # copyable without resolving code examples as local manual links.
    document = re.sub(
        r'(https://github\.com/exec-software/)([\w-]+)(?=\.git(?:&quot;|[<"\s]|$))',
        lambda m: m[1] + LEGACY_REPOS.get(m[2], m[2]), document,
    )
    # Only resolve anchors. The markup guide also demonstrates literal href
    # attributes inside code blocks.
    pattern = re.compile(r'(<a\b[^>]*?\s)href="([^"]+)"')
    # Component Markdown links to other repositories on GitHub. Resolve
    # these links back into this manual whenever the target is included.
    repos = {f"{FRAMEWORK}/blob/master": repo_root}
    repos.update({f"{slug}/blob/main": repo_root / unit for unit, slug in UNITS.items()})

    def replace(match: re.Match[str]) -> str:
        split = urlsplit(html.unescape(match.group(2)))
        if not split.path:
            return match.group(0)
        external = match.group(0)
        remote = bool(split.scheme or split.netloc)
        if remote:
            if split.scheme != "https" or split.netloc != "github.com":
                return match.group(0)
            parts = split.path.split("/", 5)
            if len(parts) < 3 or parts[1] != "exec-software":
                return match.group(0)
            if parts[2] in LEGACY_REPOS:
                parts[2] = LEGACY_REPOS[parts[2]]
                url = split._replace(path="/".join(parts)).geturl()
                external = match.group(1) + 'href="{}"'.format(html.escape(url, quote=True))
            if len(parts) != 6:
                return external
            mount = repos.get("/".join(parts[2:5]))
            path = unquote(parts[5])
            if mount is None or ".." in path.split("/") or path.startswith("/"):
                return external
            target = mount / path
        else:
            target = (source.parent / unquote(split.path)).resolve()

        suffix = ("?" + split.query if split.query else "") + ("#" + split.fragment if split.fragment else "")
        if target in pages:
            relative = os.path.relpath(pages[target], destination.parent).replace(os.sep, "/")
            return match.group(1) + 'href="{}"'.format(html.escape(quote(relative) + suffix, quote=True))
        if remote:
            return external
        try:
            relative = target.relative_to(repo_root).as_posix()
        except ValueError:
            return match.group(0)
        # The parent stores a gitlink. Refer to the repository owning the file.
        slug, ref = FRAMEWORK, revision
        for unit, name in UNITS.items():
            if relative == unit or relative.startswith(unit + "/"):
                slug, ref = name, "main"
                relative = relative[len(unit):].lstrip("/")
                break
        kind = "tree" if target.is_dir() else "blob"
        url = f"https://github.com/exec-software/{slug}/{kind}/{ref}/{quote(relative)}"
        return match.group(1) + 'href="{}"'.format(html.escape(url + suffix, quote=True))

    return pattern.sub(replace, document)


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

    sources = guide_sources(repo_root)
    pages = {}
    for public, source in sources.items():
        destination = output_for(public, repo_root, docs_root, output_root)
        if output_root in source.parents or output_root in public.parents:
            raise SystemExit(f"documentation output would overwrite a source: {output_root}")
        pages[public] = pages[source] = destination

    if output_root.exists():
        shutil.rmtree(output_root)
    output_root.mkdir(parents=True)

    for source in sources.values():
        destination = pages[source]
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
            pages,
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

    print("built {} SDK documentation pages".format(len(sources)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

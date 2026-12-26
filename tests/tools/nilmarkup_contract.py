#!/usr/bin/env python3
"""NILMarkup's reading contract, and the guarantee that reading never runs.

NIL-0037 rests on one property: rendering a document executes nothing, so a
`result` is believed only because it carries the hash of the source it came
from. These routes check both halves -- that a document reads and renders as
specified, and that a recorded result that no longer matches its source is
reported as STALE rather than displayed as current.

The guarantee itself is checked structurally as well as behaviourally. A
behavioural test can only show that nothing ran this time; the import check
shows there is nothing in the module that could run at all.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

DRIVER = """book main

read everything from nil.std.io
read everything from nil.std.system
read everything from nil.std.nilmarkup
read everything from driver_support

main returns number begin paragraph
    value path as text is arg with index being 0
    value content as text is read_whole_file with path being path

    value doc is parse with source being content
    when not doc.ok then
        say formatted "REFUSED line {doc.problem_line}: {doc.problem}"
        give 0
    end when

    say formatted "OK dialect {doc.dialect} blocks {the length of doc.blocks}"
    value states is check_results with doc being doc
    variable index as number is 0
    repeat while index is less than (the length of states)
        value s is states at index
        say formatted "STATE {s.state} {s.id}"
        set index to index plus 1
    end repeat
    say render_text with doc being doc
    give 0
end paragraph
"""

SUPPORT = """module driver_support

import nil.std.core
import nil.std.io

pub fn read_whole_file(path: text) -> text
    match read_text(path)
        Result.Error(why) -> return ""
        Result.Ok(content) -> return content
    end match
end fn
"""

RUN_SOURCE = 'print("toolchain  library  void  files")'


def digest_of(source: str) -> str:
    return "sha256:" + hashlib.sha256(source.encode("utf-8")).hexdigest()


def document(result_digest: str | None) -> str:
    body = [
        "nilmarkup 1",
        "",
        "# The runtime areas",
        "",
        "Four areas, every project.",
        "",
        "figure",
        '  source is "runtime-areas.effigy"',
        '  caption is "The four runtime areas"',
        '  alt is "Boxes: toolchain, library, void and files"',
        "  width is 720",
        "end figure",
        "",
        "run python",
        '  id is "area-table"',
        "  source begin text",
        RUN_SOURCE,
        "  end text",
        "end run",
        "",
    ]
    if result_digest is not None:
        body += [
            'result "area-table"',
            f'  of is "{result_digest}"',
            '  status is "ok"',
            "  output begin text",
            "toolchain  library  void  files",
            "  end text",
            "end result",
            "",
        ]
    return "\n".join(body)


# Each case: name, document text, and the substrings the output must contain.
def cases() -> list[tuple[str, str, list[str]]]:
    current = digest_of(RUN_SOURCE)
    stale = digest_of(RUN_SOURCE + " # edited")
    return [
        (
            "a current result is current",
            document(current),
            ["OK dialect 1 blocks 4", "STATE current area-table",
             "[figure] The four runtime areas",
             "[python, declared and NOT run, id area-table]",
             "[recorded output for area-table, current]"],
        ),
        (
            "a result that no longer matches its source is STALE",
            document(stale),
            ["STATE stale area-table",
             "[recorded output for area-table, stale]"],
        ),
        (
            "a run with no result is reported, not assumed fine",
            document(None),
            ["STATE no-result area-table"],
        ),
        (
            "a result with no run block is an orphan",
            "nilmarkup 1\n\nresult \"ghost\"\n  of is \"sha256:abc\"\n"
            "  output begin text\nold\n  end text\nend result\n",
            ["STATE orphan-result ghost"],
        ),
        (
            "a result with no digest cannot be called current",
            "nilmarkup 1\n\nrun python\n  id is \"a\"\n  source begin text\n"
            "print(1)\n  end text\nend run\n\nresult \"a\"\n  status is \"ok\"\n"
            "  output begin text\n1\n  end text\nend result\n",
            ["STATE no-digest a"],
        ),
        (
            "an `of` that is not a digest is not called stale",
            "nilmarkup 1\n\nrun shell\n  id is \"a\"\n  source begin text\n"
            "ls\n  end text\nend run\n\nresult \"a\"\n  of is \"unrecorded\"\n"
            "  output begin text\nnothing yet\n  end text\nend result\n",
            ["STATE no-digest a"],
        ),
        (
            "a document of nothing but blank lines is refused as empty",
            "\n\n   \n",
            ["REFUSED line 0", "the document is empty"],
        ),
        (
            "a document with no version line is refused",
            "hello\n",
            ["REFUSED line 1", "must begin with a 'nilmarkup <dialect>' line"],
        ),
        (
            "another dialect is refused, not read with this one's rules",
            "nilmarkup 2\n\nhello\n",
            ["REFUSED line 1", "this reader reads nilmarkup 1"],
        ),
        (
            "a dialect that is not a number is refused",
            "nilmarkup one\n\nhello\n",
            ["REFUSED line 1", "is not a dialect number"],
        ),
        (
            "an unclosed block names its closer",
            "nilmarkup 1\n\nfigure\n  caption is \"x\"\n",
            ["REFUSED line 3", "never closed by 'end figure'"],
        ),
        (
            "an unclosed literal names its field",
            "nilmarkup 1\n\nrun python\n  id is \"a\"\n  source begin text\n"
            "print(1)\nend run\n",
            ["REFUSED line 3", "never closed by 'end text'"],
        ),
        (
            "fields that are not NILData are refused, and the line is placed",
            "nilmarkup 1\n\nfigure\n  caption \"missing the is\"\nend figure\n",
            ["REFUSED line 3", "not NILData", "counted within the block"],
        ),
        (
            "an unknown block is refused rather than rendered as prose",
            "nilmarkup 1\n\nsidebar\n  text is \"x\"\nend sidebar\n",
            ["REFUSED line 3", "'sidebar' is not a block this dialect knows"],
        ),
        (
            # This route asserted the opposite until a real page disproved it:
            # a bare known word with NO fields and NO closer is
            # indistinguishable from the word in prose, and the notation
            # cannot tell. Demanding a refusal here made where a paragraph
            # WRAPPED decide whether a document parsed.
            "a known kind with neither fields nor a closer is prose",
            "nilmarkup 1\n\nfigure\n\nThat word, alone.\n",
            ["OK dialect 1 blocks 1"],
        ),
        (
            # The regression that found it, from this repository's own
            # experiments page: a paragraph wrapped so that a continuation
            # line began with "run".
            "prose wrapping onto a line that starts with a kind stays prose",
            "nilmarkup 1\n\nPut the cheap check first: a small probe\n"
            "run against the real thing. Prefer a harness you can iterate in.\n",
            ["OK dialect 1 blocks 1"],
        ),
        (
            # The second arm of the rule: indented fields are evidence the
            # author meant a block, so an unclosed one is still refused
            # rather than silently becoming prose.
            "a known kind with fields but no closer is still refused",
            'nilmarkup 1\n\nfigure\n  source is "x.effigy"\n\nprose\n',
            ["REFUSED line 3", "never closed by 'end figure'"],
        ),
        (
            "a word that merely starts with a kind's letters is prose",
            "nilmarkup 1\n\nrunning the tool is easy\n\nmore prose\n",
            ["OK dialect 1 blocks 1"],
        ),
        (
            "a lone word in prose is prose, not an unknown block",
            "nilmarkup 1\n\nOverview\n\nSome prose.\n",
            ["OK dialect 1 blocks 1"],
        ),
        (
            "a document that is only a version line holds no blocks",
            "nilmarkup 1\n",
            ["OK dialect 1 blocks 0"],
        ),
    ]


# Anything that could start a process, read the environment, or otherwise turn
# reading a document into an execution event. NIL-0037's guarantee is that none
# of this is reachable from the module, and the cheapest proof is that none of
# it is imported.
FORBIDDEN_IMPORTS = (
    "nil.std.system",
    "nil.std.net",
    "nil.std.threading",
    "nil.std.db",
    "nil.std.runtime",
    "nil.std.reflection",
)
FORBIDDEN_INTRINSICS = ("@intrinsic",)


def check_no_execution_path(module: Path) -> list[str]:
    """The structural half of the guarantee."""
    problems: list[str] = []
    text = module.read_text(encoding="utf-8")
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("import "):
            continue
        imported = stripped[len("import "):].split("#")[0].strip()
        for banned in FORBIDDEN_IMPORTS:
            if imported == banned or imported.startswith(banned + "."):
                problems.append(
                    f"{module.name} imports {imported}: NIL-0037's guarantee is that "
                    "reading a document is not an execution event, and this module "
                    "must not be able to start one")
    for banned in FORBIDDEN_INTRINSICS:
        if re.search(r"^\s*" + re.escape(banned), text, re.MULTILINE):
            problems.append(
                f"{module.name} declares an {banned}: an intrinsic is a door out of "
                "the language, and this module is supposed to have none")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", required=True)
    parser.add_argument("--interpreter", required=True)
    parser.add_argument("--nilstd", required=True)
    args = parser.parse_args()

    nilstd = Path(args.nilstd)
    module = nilstd / "nilmarkup" / "nilmarkup.ny"
    if not module.is_file():
        print(f"nilmarkup module not found at {module}", file=sys.stderr)
        return 1

    failures: list[str] = []

    for problem in check_no_execution_path(module):
        failures.append(f"GUARANTEE: {problem}")

    with tempfile.TemporaryDirectory(prefix="nilmarkup-contract-") as work_name:
        work = Path(work_name)
        source_dir = work / "src"
        source_dir.mkdir()
        (source_dir / "main.matrix").write_text(DRIVER, encoding="utf-8")
        (source_dir / "driver_support.ny").write_text(SUPPORT, encoding="utf-8")
        bundle = work / "driver.nil"

        build = subprocess.run(
            [args.compiler, "--quiet", "--sdk-path", str(nilstd),
             "-I", str(source_dir), "--no-bundle", "-o", str(bundle),
             str(source_dir / "main.matrix")],
            capture_output=True, text=True)
        if build.returncode != 0 or not bundle.is_file():
            print("the driver did not compile:", file=sys.stderr)
            print(build.stdout, file=sys.stderr)
            print(build.stderr, file=sys.stderr)
            return 1

        for name, text, expected in cases():
            document_path = work / "case.nilmarkup"
            document_path.write_text(text, encoding="utf-8")
            run = subprocess.run(
                [args.interpreter, "--no-ai", str(bundle), str(document_path)],
                capture_output=True, text=True)
            if run.returncode != 0:
                failures.append(f"{name}: the reader exited {run.returncode}\n{run.stderr}")
                continue
            for wanted in expected:
                if wanted not in run.stdout:
                    failures.append(
                        f"{name}: expected {wanted!r} in the output, got:\n{run.stdout}")

        # The behavioural half of the guarantee: a run block whose source would
        # be plainly visible if it had been executed. Rendering must show the
        # source and never the effect of running it.
        telltale = "NILMARKUP-EXECUTED-THIS"
        probe = (
            "nilmarkup 1\n\nrun python\n  id is \"p\"\n  source begin text\n"
            f"print(\"{telltale}\")\n  end text\nend run\n")
        probe_path = work / "probe.nilmarkup"
        probe_path.write_text(probe, encoding="utf-8")
        run = subprocess.run(
            [args.interpreter, "--no-ai", str(bundle), str(probe_path)],
            capture_output=True, text=True)
        shown = f'print("{telltale}")'
        if shown not in run.stdout:
            failures.append(
                "the run block's source is not shown in the rendering; "
                f"expected {shown!r} in:\n{run.stdout}")
        if "declared and NOT run" not in run.stdout:
            failures.append(
                "the rendering does not say the block was not run, so a reader "
                "could take the text beneath it for fresh output")

    if failures:
        print(f"{len(failures)} nilmarkup contract failure(s):", file=sys.stderr)
        for failure in failures:
            print(f"  - {failure}", file=sys.stderr)
        return 1

    print(f"nilmarkup: {len(cases())} reading routes and the no-execution "
          "guarantee hold.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

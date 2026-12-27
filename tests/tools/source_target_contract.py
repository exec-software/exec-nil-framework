#!/usr/bin/env python3
"""Check target-aware preprocessing across compilers, portable NIL and project builds."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def program(language, body):
    if language == "matrix":
        return ("book host\nmain returns override integer begin paragraph\n"
                + body + "\ngive 0\nend paragraph\n")
    return "module host\nfn main() -> i32\n" + body + "\nreturn 0\nend fn\n"


def output(language, text):
    return f'say "{text}"' if language == "matrix" else f'println("{text}")'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for command in ("compiler", "interpreter", "builder", "tester"):
        parser.add_argument("--" + command, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()
    cc, vm, builder, tester = (p.resolve(strict=True) for p in
                              (args.compiler, args.interpreter, args.builder, args.tester))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("NY_", "NIL_"))}
    with tempfile.TemporaryDirectory(prefix="nil-target-") as tmp:
        work = Path(tmp)
        artifact = work / "app.nil"
        exe = work / ("app.exe" if os.name == "nt" else "app")

        def run(*cmd, ok=True):
            p = subprocess.run(cmd, cwd=work, env=env, text=True, capture_output=True,
                               stdin=subprocess.DEVNULL, timeout=90)
            assert (p.returncode == 0 if ok else p.returncode > 0), (
                cmd, p.returncode, p.stderr[:1200], p.stdout[:500])
            return p

        def check_nil(path, flags, expected, binary=False):
            run(cc, "--quiet", "--no-bundle", *flags,
                *(["--emit-binary-nil"] if binary else []), "-o", artifact, path)
            p = run(vm, "--strict-bounds", "--no-ai", artifact)
            assert p.stdout == expected, (path, flags, p.stdout)

        host = run(cc, "--print-target").stdout.strip()
        system, arch = host.split("/")
        expected = {"darwin": "macos", "win32": "windows", "linux": "linux"}.get(sys.platform)
        if expected and not hasattr(sys, "getandroidapilevel"):
            assert system == expected, (system, expected)
        assert arch != "unknown", host
        for language in ("ny", "matrix"):
            src = work / ("host." + language)
            # The branch selected in an included file must also parse during analysis.
            fragment = work / "choice.inc"
            src.write_text(program(language, '@include "choice.inc"'), encoding="utf-8")
            for spec, platform, cpu in [
                ("windows/x64", "win32", "amd64"), ("linux/x86_64", "linux", "x64"),
                ("macos/arm64", "darwin", "aarch64"), ("darwin/amd64", "macos", "x86_64"),
                ("android/aarch64", "android", "arm64"), ("ios/arm64", "ios", "arm64"),
                ("freestanding/riscv64", "freestanding", "riscv64"),
                ("wasi/wasm32", "wasi", "wasm32"),
            ]:
                flags = ["--cfg-target=" + spec, "--cfg-feature=panels"]
                fragment.write_text(
                    '@define LOCAL 0\n'
                    f'@if cfg(platform = "{platform}") and cfg(arch = "{cpu}")\n'
                    '@if cfg(feature = "panels") and cfg(feature = "LOCAL") and not defined(panels)\n'
                    + output(language, spec) +
                    '\n@else\n@error incorrect feature\n@endif\n'
                    '@else\n@error incorrect target\n@endif\n'
                    '@undef LOCAL\n@if cfg(feature = "LOCAL") or cfg(feature = "PANELS")\n'
                    '@error feature leaked\n@endif\n', encoding="utf-8")
                assert json.loads(run(cc, "--analyze", *flags, src).stdout)["success"]
                for binary in (False, True):
                    check_nil(src, flags, spec + "\n", binary)

            # Hosted artifacts can only select their own slice.
            src.write_text(program(language,
                f'@if cfg(platform = "{system}") and cfg(arch = "{arch}")\n'
                + output(language, host) + '\n@else\n@error wrong host\n@endif'), encoding="utf-8")
            check_nil(src, [], host + "\n")
            for route in ([[], ["--native"]] if args.llvm == "ON" else [[]]):
                run(cc, "--quiet", *route, src, "-o", exe)
                assert run(exe).stdout == host + "\n"

            for flags in (["--cfg-target=linux/x64"], ["--native", "--cfg-target=macos/arm64"],
                          ["--no-bundle", "--cfg-target=linux/nosuchcpu"],
                          ["--no-bundle", "--cfg-target=linux/x64", "--cfg-target=ios/arm64"],
                          ["--cfg-feature="], ["--cfg-feature=two words"]):
                artifact.write_bytes(b"preserve")
                run(cc, *flags, src, "-o", artifact, ok=False)
                assert artifact.read_bytes() == b"preserve"
            src.write_text(program(language, '@if cfg(feature = "optional")\n@error disabled\n'
                                   '@else\n@warning selected-warning\n@message selected-note\n@endif'),
                           encoding="utf-8")
            report = json.loads(run(cc, "--analyze", src).stdout)
            assert report["success"], report
            for severity in ("warning", "note"):
                assert any(item["severity"] == severity and "selected-" + severity in item["message"]
                           for item in report["diagnostics"]), report["diagnostics"]
            assert not json.loads(run(cc, "--analyze", "--warnings-as-errors", src, ok=False).stdout)["success"]
            assert not run(cc, "--quiet", "--no-bundle", src, "-o", artifact).stderr
            for condition in ('cfg(arch = "x46")', 'cfg(platfrm = "linux")',
                              'cfg(feature = "two words")', 'cfg(feature)'):
                src.write_text(program(language, f'@if {condition}\n@endif'), encoding="utf-8")
                report = json.loads(run(cc, "--analyze", src, ok=False).stdout)
                assert not report["success"] and "cfg" in str(report["diagnostics"]), report["diagnostics"]
                run(cc, "--no-bundle", src, "-o", artifact, ok=False)

            src.write_text(program(language, '@if cfg(feature = "panels")\n'
                                   + output(language, "on") + "\n@else\n"
                                   + output(language, "off") + "\n@endif")
                           + '@if cfg(feature = "panels")\n'
                           + ('test "enabled"\nassert.true(yes)\nend test\n' if language == "ny"
                              else 'enabled begin test\nexpect yes\nend test\n') + '@endif\n',
                           encoding="utf-8")
            (work / "nil.project.json").write_text(json.dumps(
                {"schema": "nil.project.v1", "name": "host", "entry": src.name}), encoding="utf-8")
            tools = ["--compiler", cc, "--interpreter", vm]
            flags = ["--cfg-feature=panels", "--cfg-feature=another"]
            run(builder, "check", *tools, *flags)
            off = run(builder, "run", *tools)
            on = run(builder, "run", *tools, *flags)
            assert off.stdout == "off\n" and on.stdout == "on\n", (off, on)
            repeat = run(builder, "build", *tools, *reversed(flags), flags[0])
            assert "up to date:" in repeat.stderr, repeat
            tests = run(builder, "test", *tools, "--tester", tester, *flags, "--format", "json")
            assert json.loads(tests.stdout)["summary"]["passed"] == 1, tests
            assert run(builder, "run", *tools).stdout == "off\n"

    print("Source targets, feature selection, diagnostics and project reuse passed on " + host)


if __name__ == "__main__":
    main()

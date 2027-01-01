#!/usr/bin/env python3
"""Exercise checked effect declarations on Hivemind graphs."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hive import annotation, effects, fn, show, unit


def program(limit, noisy=False):
    @fn
    def helper(x):
        if noisy:
            show(x)
        return x + 1

    @fn(annotations=[limit])
    def adjust(x):
        return helper(x)

    @fn(annotations=[effects("output")])
    def main():
        show(adjust(41))
        return 0

    return unit(helper, adjust, main)


def main():
    parser = argparse.ArgumentParser()
    for tool in ("compiler", "interpreter", "assembler"):
        parser.add_argument("--" + tool, type=Path, required=True)
    parser.add_argument("--llvm", choices=("ON", "OFF"), required=True)
    args = parser.parse_args()

    for invalid in ("", "None", "writing", "none,output", b"none", None, 0):
        try:
            effects(invalid)
        except ValueError:
            continue
        raise AssertionError(invalid)

    targets = {"text": ["--no-bundle"], "binary": ["--no-bundle", "--emit-binary-nil"]}
    if args.llvm == "ON":
        targets["native"] = ["--native"]

    with tempfile.TemporaryDirectory(prefix="hive-effects-") as directory:
        work = Path(directory)
        source, copy = work / "main.hvb", work / "copy.hvb"

        def run(*command, status=0):
            result = subprocess.run(command, cwd=work, capture_output=True, timeout=45)
            if result.returncode != status:
                raise AssertionError(result)
            return result.stdout

        def analyze(*flags, error=None):
            report = json.loads(run(args.compiler, "--analyze", "--no-stdlib", *flags,
                                    source, status=int(error is not None)))
            assert report["success"] == (error is None), report
            if error:
                assert any(error in d["message"] for d in report["diagnostics"]), report
            return report["reflection"]["effects"]

        for level, noisy, expected in (("none", False, [b"42"]), ("output", True, [b"41", b"42"])):
            data = program(effects(level), noisy)
            source.write_bytes(data)
            run(args.assembler, "--hvb-roundtrip", source, "-o", copy)
            assert copy.read_bytes() == data
            limits = analyze()
            assert [r["limit"] for r in limits] == [level, "output"], limits
            assert all(r["verified"] for r in limits)
            assert not any(r["verified"] for r in analyze("--no-effects", error="--no-effects"))
            for encoding, flags in targets.items():
                image = work / ("app.exe" if encoding == "native" else "app.nil")
                run(args.compiler, "--quiet", "--no-stdlib", *flags, source, "-o", image)
                output = run(image) if encoding == "native" else run(args.interpreter, "--strict-bounds", image)
                assert output.splitlines() == expected, (encoding, output)

        source.write_bytes(program(effects("none"), noisy=True))
        limits = analyze(error="console output requires")
        assert not limits[0]["verified"]
        source.write_bytes(program(annotation("effects", "none")))
        analyze(error="Effect limit must be")


if __name__ == "__main__":
    main()

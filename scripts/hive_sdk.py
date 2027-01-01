#!/usr/bin/env python3
"""Build or inspect the importable Hivemind library without executing SDK code."""

from __future__ import annotations

import argparse
import io
import stat
import zipfile
from pathlib import Path

HIVE_ARCHIVE = "hive.zip"
# Explicit inventory. No build products, samples or Python bytecode.
NATIVE_SOURCES = ("hive/native/hivepick.matrix", "hive/native/hivespan.matrix",
                  "hive/native/hivespan.h", "hive/native/README.md")
HIVE_SOURCES = {
    **{name: name for name in NATIVE_SOURCES},
    "hive/README.md": "hive/README.md",
    "hive/__init__.py": "hive/__init__.py",
    "hive/__main__.py": "hive/__main__.py",
    "hive/arithmetic.py": "hive/arithmetic.py",
    "hive/returns.py": "hive/returns.py",
    "hive/author.py": "hive/author.py",
    "hive/causes.py": "hive/causes.py",
    "hive/data_session.py": "hive/data_session.py",
    "hive/incremental.py": "hive/incremental.py",
    "hive/provenance.py": "hive/provenance.py",
    "hive/_aiff.py": "hive/_aiff.py",
    "hive/_text.py": "hive/_text.py",
    "hive/_y4m.py": "hive/_y4m.py",
    "hive/_avi.py": "hive/_avi.py",
    "hive/_riff.py": "hive/_riff.py",
    "hive/_view_probe.py": "hive/_view_probe.py",
    "hive/views.py": "hive/views.py",
    "hive/_raster.py": "hive/_raster.py",
    "hive/archive.py": "hive/archive.py",
    "hive/data.py": "hive/data.py",
    "hive/debug.py": "hive/debug.py",
    "hive/editor.py": "hive/editor.py",
    "hive/frames.py": "hive/frames.py",
    "hive/origins.py": "hive/origins.py",
    "hive/graph.py": "hive/graph.py",
    "hive/hive_opcodes.def": "nilcompiler/src/hive_opcodes.def",
    "hive/hvb.py": "hive/hvb.py",
    "hive/journal.py": "hive/journal.py",
    "hive/profile.py": "hive/profile.py",
    "hive/recover.py": "hive/recover.py",
    "hive/regress.py": "hive/regress.py",
    "hive/regression.py": "hive/regression.py",
    "hive/live.py": "hive/live.py",
    "hive/session.py": "hive/session.py",
    "hive/_rerun.py": "hive/_rerun.py",
    "hive/ui.py": "hive/ui.py",
    "hive/visits.py": "hive/visits.py",
    "hive/stream.py": "hive/stream.py",
    "hive/writer.py": "hive/writer.py",
}
_MAX_SIZE = 4 * 1024 * 1024


def _archive(members: dict[str, bytes]) -> bytes:
    # Fixed timestamp, mode, host and order. Stored members avoid zlib version
    # differences and allow importing the library on Python builds without zlib.
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name in sorted(members):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, members[name], compress_type=zipfile.ZIP_STORED)
    if data.tell() > _MAX_SIZE:
        raise ValueError("hive.zip exceeds the 4 MiB safety limit")
    return data.getvalue()


def write_hive_zip(repo_root: Path, output_path: Path, *, check_existing: bool = False) -> None:
    """Write a deterministic library or verify an already installed stage."""
    contents = {}
    for name, relative in HIVE_SOURCES.items():
        path = repo_root / relative
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError(f"expected regular Hivemind source: {path}")
        contents[name] = path.read_bytes()
    payload = _archive(contents)
    if output_path.is_symlink():
        raise ValueError(f"refusing to write through a symlink: {output_path}")
    if check_existing and output_path.exists():
        if output_path.stat().st_size != len(payload) or output_path.read_bytes() != payload:
            raise ValueError("staged hive.zip differs from the framework sources")
        return
    output_path.write_bytes(payload)


def validate_hive_zip(path: Path, *, profiler: bool = True, require_native: bool = False) -> None:
    """Check inventory, framing and CRC without extraction, imports or bytecode."""
    # The tool inventory determines the exact archive generation. A new
    # profiler executable must never be paired with a stale Python frontend.
    expected = set(HIVE_SOURCES)
    if not profiler:
        expected.difference_update(NATIVE_SOURCES)
        # The pre-profiler archive predates structured writes and frame windows.
        expected.difference_update(("hive/data_session.py", "hive/incremental.py", "hive/provenance.py",
                                    "hive/_aiff.py", "hive/_text.py", "hive/_y4m.py",
                                    "hive/_avi.py", "hive/_riff.py", "hive/_view_probe.py", "hive/views.py",
                                    "hive/_raster.py", "hive/archive.py",
                                    "hive/data.py", "hive/profile.py", "hive/frames.py", "hive/writer.py",
                                    "hive/origins.py", "hive/regress.py", "hive/regression.py",
                                    "hive/visits.py", "hive/causes.py", "hive/arithmetic.py", "hive/returns.py"))
    if path.stat().st_size > _MAX_SIZE:
        raise ValueError("hive.zip exceeds the 4 MiB safety limit")
    data = path.read_bytes()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            # Existing profiled SDKs predate the Matrix sources. A native
            # executable always requires the complete newer source inventory.
            if profiler and not require_native and archive.namelist() == sorted(expected.difference(NATIVE_SOURCES)):
                expected.difference_update(NATIVE_SOURCES)
            if archive.namelist() != sorted(expected):
                raise ValueError("hive.zip does not contain the expected Hivemind files")
            for info in archive.infolist():
                if (
                    info.compress_type != zipfile.ZIP_STORED
                    or info.flag_bits
                    or info.file_size != info.compress_size
                    or info.file_size > len(data)
                ):
                    raise ValueError(f"invalid hive.zip entry: {info.filename}")
            contents = {name: archive.read(name) for name in expected}
    except (zipfile.BadZipFile, RuntimeError, UnicodeError, EOFError) as exc:
        raise ValueError(f"invalid hive.zip: {exc}") from exc
    if data != _archive(contents):
        raise ValueError("hive.zip has noncanonical metadata or extra data")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="destination hive.zip")
    args = parser.parse_args()
    try:
        write_hive_zip(Path(__file__).resolve().parents[1], args.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

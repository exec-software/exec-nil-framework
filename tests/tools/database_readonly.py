"""Read a host-created SQLite database through Ny and Matrix without changing it."""
import argparse
from contextlib import closing
from pathlib import Path
import subprocess
import tempfile

try:
    import sqlite3
except ImportError:
    sqlite3 = None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("--compiler", "--interpreter", "--stdlib"):
        parser.add_argument(flag, type=Path, required=True)
    args = parser.parse_args()
    if sqlite3 is None:
        print("Python SQLite fixture support unavailable")
        return 77

    fixtures = Path(__file__).resolve().parent / "fixtures"
    with tempfile.TemporaryDirectory(prefix="nil-readonly-") as directory:
        root = Path(directory).resolve()
        database = root / "source data.sqlite"
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, name TEXT)")
            connection.execute("INSERT INTO sample VALUES (1, 'other'), (2, 'selected')")
            connection.commit()
        before = database.read_bytes()
        statuses = set()
        for language in ("ny", "matrix"):
            source = fixtures / f"database-readonly.{language}"
            artifact = root / f"{language}.nil"
            subprocess.run([args.compiler, "--quiet", "--no-bundle", "--emit-binary-nil",
                            "-I", args.stdlib, "-o", artifact, source], check=True, timeout=30)
            result = subprocess.run([args.interpreter, "--no-ai", artifact, "--", database],
                                    text=True, stdout=subprocess.PIPE, timeout=10)
            if database.read_bytes() != before:
                raise AssertionError(f"{language} changed the SQLite source")
            if result.returncode != 77:
                result.check_returncode()
                if result.stdout != "selected\n":
                    raise AssertionError(f"{language} unexpected result {result.stdout!r}")
                missing = root / "private missing source.sqlite"
                rejected = subprocess.run([args.interpreter, "--no-ai", artifact, "--", missing],
                                          text=True, capture_output=True, timeout=10)
                if (rejected.returncode != 1 or missing.exists() or rejected.stdout
                        or "database: expected an existing absolute SQLite file" not in rejected.stderr
                        or missing.name in rejected.stderr):
                    raise AssertionError(f"{language} failed to report a redacted read-only open error")
            statuses.add(result.returncode)
        if statuses == {77}:
            print("sqlite-readonly unavailable")
            return 77
        if statuses != {0}:
            raise AssertionError("Ny and Matrix disagree on sqlite-readonly availability")
    print("Ny and Matrix read the bound row, rejected DELETE and preserved the SQLite file")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

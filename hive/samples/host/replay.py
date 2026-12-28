"""Run the checked-in accumulator twice, edit a private copy and run it twice more."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from hive import LiveSession, Source


def main():
    with tempfile.TemporaryDirectory(prefix="hive-accumulator-") as folder:
        app = Path(folder)
        for filename in ("main.ny", "accumulator.hvb"):
            shutil.copy2(Path(__file__).with_name(filename), app)
        source = Source(app / "accumulator.hvb")
        with LiveSession("main.ny", cwd=app, source=source.path, probe=("advance", 6),
                         stdout=subprocess.DEVNULL) as vm:
            def observe(frame):
                values = vm.probe["values"]
                print(json.dumps({"pid": frame["pid"], "generation": frame["generation"],
                                  "run": frame["run"], "input": values["1"],
                                  "delta": values["2"], "result": values["5"]}))
                return values["5"]

            totals = [observe(vm.wait()), observe(vm.rerun())]
            totals.append(observe(vm.apply(source.edit("advance", {3: 100}))))
            totals.append(observe(vm.rerun()))
            if totals != [6, 12, 312, 612]:
                raise RuntimeError(f"unexpected accumulator history {totals}")


if __name__ == "__main__":
    main()

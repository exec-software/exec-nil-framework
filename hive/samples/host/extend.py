"""Add state on a graph edge without changing the host or restarting the VM."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from hive import LiveSession, Source, state


def main():
    with tempfile.TemporaryDirectory(prefix="hive-extend-") as folder:
        app = Path(folder)
        for name in ("main.ny", "accumulator.hvb"):
            shutil.copy2(Path(__file__).with_name(name), app)
        source = Source(app / "accumulator.hvb")
        visits = state("visits", "i64", 0)

        def reward(value):
            visits.v = visits.v + 1
            return value + visits.v

        with LiveSession("main.ny", cwd=app, source=source.path, probe=("advance", 6),
                         stdout=subprocess.DEVNULL) as vm:
            def observe(frame):
                # The return's existing ID stays 6. Read its newly wired input.
                key = next(a for a, b, slot in vm.probe["edges"] if b == 6 and slot == 0)
                values = vm.probe["values"]
                result = values[str(key)]
                print(json.dumps({"pid": frame["pid"], "generation": frame["generation"],
                                  "run": frame["run"], "host_total": values["1"],
                                  "return_input": key, "result": result, "state": vm.state}))
                return result

            original = observe(vm.wait())
            edit = source.with_state(visits).splice("advance", 6, 0, reward)
            after = observe(vm.apply(edit))
            receipt = vm.state
            again = observe(vm.rerun())
            if ((original, after, again) != (6, 13, 21) or
                    receipt != {"preserved": 1, "added": [
                        {"name": "accumulator::visits", "type": "i64"}]}):
                raise RuntimeError("unexpected state transition")


if __name__ == "__main__":
    main()

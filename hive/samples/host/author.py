"""Generate a stateless typed operation for a host-owned accumulator."""

from pathlib import Path
from hive import fn, module, unit


@fn(public=True)
def advance(total: "i64", delta: "i64") -> "i64":
    return total + delta * 2


if __name__ == "__main__":
    Path(__file__).with_name("accumulator.hvb").write_bytes(unit(module("accumulator"), advance))

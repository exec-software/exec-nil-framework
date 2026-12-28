# A typed operation with host-owned state

The Ny host imports one public graph function,
`accumulator::advance(total: i64, delta: i64) -> i64`. It stores the
returned value in its own `total` slot. A host managing several instances
can keep one total per instance and reuse the same graph. The function
needs no context pointer, global state, callbacks or view.

For a self-contained check, run `python3 replay.py` here with the SDK
environment set. It writes only a temporary copy and emits four JSON lines.
The first two runs return 6 and 12. Changing the multiplier to 100 starts
generation 2 with the previous total of 12. The next two runs return 312 and
612. All four observations share one PID.

Run `python3 extend.py` in the same directory to attach a new Hivemind
counter while the Ny host is parked. The first call returns 6. One edit
declares `accumulator::visits` and rewires the input of return node 6
from node 5 to node 12. The edited call returns 13. A rerun returns 21.
The JSON records include the host total, return input and state receipt.
The host retains its own total. All calls to this module in one VM share
the new counter. For independent instances, pass each instance's values
through the typed ports or give each instance its own VM.

For a manual edit, run in a disposable copy of this folder with the SDK environment set.
The checked-in binary is the input. `author.py` regenerates the original.

```sh
# Start once
python3 -m hive.live main.ny --source accumulator.hvb --probe advance 6

# In another terminal after the first waiting event
python3 -m hive accumulator.hvb advance 3 --int 100 --apply
```

The first call returns 6. The next call receives 6 and 3, multiplies 3
by 100 and returns 306. The checker preserved graph IDs while the wider
integer shifted the byte position of the return. Press Ctrl+C to stop.
Launching another VM starts the host's total at zero again.

| ID | Meaning |
| --- | --- |
| 1, 2 | Input ports `total`, `delta` |
| 3 | Multiplier |
| 4 | Weighted delta |
| 5 | Result |
| 6 | Return, probed just before it executes |

Use `Source.functions()`, `parameters("advance")`, `node("advance", 3)`
and `slice("advance", 6)` for discovery. Use the compiler's analyzed
signature for the ABI. An ID is local to a function in a particular source.
Carry the session, generation and run number with observations. Checked edits preserve
existing IDs. Rebuilding a graph from scratch can assign new ones.
A normal return discards local bindings. Globals live for the VM session.
Keep per-instance state in the host for persistence across process restarts.

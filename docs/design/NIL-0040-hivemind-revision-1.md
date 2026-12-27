# NIL-0040: Hivemind Revision 1

**Status:** Implemented in the development SDK. Verified on Linux x86-64.

**Decision date** 2026-12-27

## Context

An agent working on a running program needs to connect a measurement to the
operation it can change. In Stillwater, the time spent drawing a span led
to a comparison in the inner loop. Inserting a faster path ahead of that
loop moved its byte offset. Matching the old and new profiles by position
would have attributed the work to different operations.

The same edit also crosses a lifetime boundary. Rebuilding from scratch
allocates a fresh pixel buffer. A live edit can preserve the existing
buffer. Comparing a cold render with a warm one would credit the edit for
work avoided by the VM.

## Decision

Use one graph identity throughout authoring, inspection, editing and
profiling. Give each measurement a separate execution identity.

| Question | Identity | Lifetime |
| --- | --- | --- |
| Which operation can I change? | Source file, function and graph node ID | Checked edits preserve existing IDs. Regenerating a function can renumber them. |
| Which code produced this result? | VM process and accepted generation | A successful replacement advances the generation. Rejection leaves it unchanged. |
| Which execution did I measure? | Process, generation and run | A rerun advances the run. A new generation starts at run 1. |

Hivemind stores binary declarations in `.hvb` files. Graph v1 encodes
numbered operations and explicit effect dependencies. Tree declarations
cover additional constructs, including [pattern matching](NIL-0039-tree-matching-constructors.md).
Both forms use NIL's checker, runtime and native backend. Ny and Matrix
can inline Hivemind, and calls can cross all three language boundaries.
The authoring API is optional when compiling existing source. Language
revision, graph encoding and SDK build identity can evolve independently.

Keep the VM responsible for execution and state. The host checks an edit
and indexes its graph against the checked source bytes. It switches the
active index when the VM accepts the replacement. Compatible state can
survive a live edit. A frozen snapshot contains accepted sources only.
Starting a VM from those files initializes fresh state.

Ship profiling with the SDK. The VM collects opt-in counters at instruction
boundaries. The host resolves locations to graph IDs. Ny and Matrix source
lines remain available in rankings and contribute to execution totals.
`nilprofile` compares complete captures of the same kind offline, pairing
nodes by identity and reporting the newer cost minus the older cost.
It refuses incomplete captures or unresolved graphs. A rejected edit leaves
the last completed profile available.

## Consequences and alternatives

- Byte offsets are useful within one image. Across edits they drift.
  Matching by ID requires a shared source history. A newly generated graph
  may reuse a number for a different computation.
- Restarting the program on every edit simplifies state handling but loses
  the warm workload. An incompatible change can still require a restart.
  Compare warm runs with the same inputs and verify their outputs.
- Live counters measure executed instructions, instrumented elapsed time,
  logical allocation growth, raises and rethrows. Collecting a full heap
  history in every frame would increase overhead. Use a standalone capture
  for retained bytes, peak memory and terminal errors. A fatal exit before
  a waiting point produces no completed frame.
- Live profiling requires a POSIX host. Native and Android applications
  require rebuilding. Graph v1 covers a subset of the tree surface.
  Revision 1 makes no general claim of parity across all target combinations.

## Verification

Run the following checks from a configured framework checkout with the SDK
tools built.

```sh
ctest --test-dir build -R '^hive\.(editor|inline|nil-interop|live-buffer|live-profile|live-wire|profile|sdk)$' --output-on-failure
```

The Stillwater exercise in `hive/samples/profile_stillwater.py` warms the
renderer, measures a baseline, inserts an eight-pixel path before the
existing tail loop and freezes the accepted sources. With seed 37, camera
0 and scale 1, the two frames used 119,534,140 and 113,924,764 VM
instructions. Both allocated 90 logical bytes and produced identical TGA
files. The instruction counts document one build. The repeatable checks
are the image digest, fewer instructions and no increase in allocated bytes.

## Future changes

Use concrete friction encountered while writing, running or inspecting
programs to guide Hivemind changes. Ship reusable tools through the NIL SDK.
Record each related set of changes in an ADR with its rationale, tradeoffs
and verification. Link a superseding decision if a later revision changes
an existing contract.

# NIL-0182: Counts-only profiling and aggregate exports

**Status:** Implemented in the development SDK. Tested on Linux x86-64.

## Problem

Every warm Stillwater redraw dispatches over 117 million VM instructions.
When checking that a graph edit eliminated work, we need exact counters.
Reading a clock at every dispatch adds overhead and the resulting timings
vary with other work on the host. Sharing a full capture to demonstrate a
change in those counters also shares file names, graph locations and
sometimes the identity of the running process.

## Decision

Make the measurement and the export two independent choices.

* Keep timed profiling as the default. Add `nilprofile --counts-only`,
  `capture(..., counts_only=True)` and `profile="counts"` in live sessions.
  The live launcher accepts `--counts-only`. Djinn sessions carry the mode
  in `NIL_HIVE_PROFILE`, which the launcher consumes before starting the VM.
  All three languages use the same VM dispatch counters. The standalone
  worker selects a callback once. The live VM skips the two timing calls
  around each instruction while retaining probes, host polling and allocation
  tracking. No clock used for session control is removed.
* Preserve the internal row layout. A counts-only worker explicitly signals
  the mode and reports a zero in the private time slot. The host checks the
  mode and count of untimed instructions. In public reports it omits `ns`
  from totals and sites and sets `timing: false`. Missing `timing` still
  means timed. A counts-only ranking defaults to instructions. Time sorting
  requires measured time on both sides of a comparison.
* Add `--summary` for a fresh or saved capture and the Python functions
  `summary` and `save_summary`. Construct a separate `nil.profile-summary.v1`
  value with a fixed field list. Include capture kind, status, timing and
  truncation flags, untimed dispatches and applicable aggregate counters.
  Validate bounded unsigned integers, completion metadata and additive
  totals against recorded sites. Keep Aperture's overall heap totals because
  individual peaks may overlap and individual site records may be capped.
  Legacy reports without call counts keep that omission.
* Write this same object to standard output and the optional new private
  destination. Never export source, graph or session identifiers, guest
  exit codes, program values or unrecognized fields. Avoid echoing argument
  values, input data and file paths in summary diagnostics. Keep the usual
  CLI success and failure statuses. Reject filtered and ranked views,
  comparisons and summary input. No operation uploads a report.

## Tradeoffs

Counts-only profiling still incurs dispatch, allocation and bookkeeping
costs. It cannot show time spent waiting for a call. Timing comparisons
on busy systems are noisy. Keep measuring representative workloads.

An aggregate has no source attribution and cannot be used for graph diffs.
The numbers themselves can disclose workload size or behavior. The private
capture and its source metadata still exist during measurement. Only run
trusted programs because a capture allows the guest's usual file effects.
Use `--read` to export existing measurements without running the program.

## Verification

Run `ctest --test-dir build -R '^hive\.(profile|profile-summary|live-profile)$' --output-on-failure`.
The tests compare saved, live, rerun and edited counters, cover missing
timings and old reports, check the exact export fields and permissions,
and reject malformed metrics and incompatible options.

With the SDK on the Python import path and `NIL_SDK` configured, run
`python3 hive/samples/benchmark_stillwater.py Stillwater/code/terrain --repetitions 4`.
Use the guarded Stillwater scene from revision `1e1d1fa`. The benchmark
warms two live VMs and alternates the order of each pair. It checks every
frame against a known digest and compares all recorded site counters and
the centerline probe within each pair. It excludes compilation and checks
from elapsed time. Linux VM CPU samples use process clock ticks.

On one Linux x86-64 development host, all four pairs matched across
1,935 locations. Median elapsed time per warm frame was 25.84 seconds
with timing and 15.88 seconds with counts only. Median VM CPU time was
24.08 and 14.72 seconds respectively. These are observations for this
instrumented scene. They do not establish a general execution speedup.

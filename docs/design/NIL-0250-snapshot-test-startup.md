# NIL-0250: Coordinate the first publication in snapshot tests

**Status:** Implemented in the framework test suite.

## Problem

A full Linux qualification run failed the concurrent file snapshot check.
Its reader could complete all 500 attempts before the writer was scheduled.
The test then reported zero replacements. Delaying the writer by 100 ms in
an isolated build reproduced the failure.

## Decision

Hold the first directory or file replacement until the reader has captured
its result. Require the directory replacement to be refused and the file
replacement to return the second payload with its own timestamp. Bound
both sides of this exchange to five seconds. Then exercise the original
concurrent loops without a lock around reads or renames.

Require at least one successful file read during the unsynchronized phase.
If the first 500 attempts all miss, yield and continue within the original
two-second deadline. Keep all content, timestamp, path and writer checks.

## Tradeoffs

The fixture now has a deterministic startup observation and a separate
scheduling-dependent stress phase. It still fails if the writer stalls or
the reader never gets a valid snapshot. The production file API is unchanged.

## Verification

After a Djinn build, repeat the snapshot fixture under concurrent load.

```sh
ctest --test-dir .execute/djinn-void/cmake -R '^nil[.]rooted-file-snapshot$' --repeat until-fail:250 --output-on-failure
```

In a disposable test build, delay both writer threads by 100 ms at entry.
The original fixture can finish reading before the first write. The
updated fixture must pass both the initial and the concurrent assertions.
Run the full SDK qualification again without an injected delay.

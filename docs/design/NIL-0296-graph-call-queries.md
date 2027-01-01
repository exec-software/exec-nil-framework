# NIL-0296: Find graph calls and compare renamed files

**Status** Implemented December 31, 2026.

## Problem

A graph author needs to trace a measured call back to the sites that
could have made it, including branches skipped by the last execution.
Saving an edit under a new name also obscured small changes in a long
list of added and removed profile sites.

## Decision

Ship the [static call query](../../hive/docs/adr/0043-graph-call-sites.md)
and [profile comparison rules](../../hive/docs/adr/0044-profile-renames.md)
together through the SDK archive. The existing nilprofile executable
loads the same code as Python clients. Its help describes a single
runnable source entry, import directories and guest arguments.

Use `--calls --target NAME` to locate graph sites by their recorded target
spelling. Use `--by-target --include-unchanged` to see equal counts as
well as differences between two profiles. For node or function views
use `--rename OLD NEW` to explicitly identify a moved graph. The tool
reports the mapping and applies it offline, without reading source files.

## Tradeoffs

Static sites include unexecuted branches. A target spelling may cover
multiple dynamic dispatches. A caller who pairs unrelated files can
misinterpret the result. Reject collisions and retain exact file
identity by default. Compiled images remain outside the capture
interface. Existing graph and capture encodings stay unchanged.

## Verification

```sh
./djinn setup --offline
./djinn package --offline
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^hive[.](calls|eager-calls|origin-queries|profile|profile-summary|profile-comparison|live-profile|sdk)$'
```

From a directory containing Stillwater's terrain sources, copy
`main.hvb` to `shore.hvb` and `coast.hvb`. Use the packaged tools on PATH,
with the SDK archive on PYTHONPATH.

```sh
nilprofile shore.hvb --counts-only --save a.json -- a.tga 37 0 1
nilprofile coast.hvb --counts-only --save b.json -- b.tga 37 0 1
nilprofile --read b.json --compare a.json --rename shore.hvb coast.hvb
nilprofile --read b.json --compare a.json --by-target --include-unchanged
python3 -m hive coast.hvb --calls --target blend
```

The paired comparison should be empty, with matching rendered bytes.
For an edited control, reduce the glint count from 240 to 239 in a third
copy and repeat. The measured seed 37 fixture had 3,366 changed sites
from the rename alone, zero after pairing, and 108 after the edit.
The edited frame took 677 fewer VM instructions. These counts depend on
the workload and compiler.

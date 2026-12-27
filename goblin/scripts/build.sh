#!/bin/sh
# Build the goblin front end.
#
#   ./scripts/build.sh            # VM bundle at build/goblin.nil
#   NIL_SDK=/path ./scripts/build.sh
#
# A bundle rather than a native binary, and the reason is measured rather than
# preferred: the dir.* intrinsic family has no native lowering, so a natively
# built NIL tool cannot enumerate a directory. goblin does not walk a tree
# today, but the shell it is becoming will, and switching the artifact shape
# later is a worse surprise than starting in the shape that works.
set -eu

SDK="${NIL_SDK:-$(cd "$(dirname "$0")/../../sdk" && pwd)}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ -d "$SDK/nilstd/src" ]; then
    STDLIB="$SDK/nilstd/src"
else
    STDLIB="$SDK/nilstd"
fi

mkdir -p "$ROOT/build"
printf '  ..   building goblin (sdk: %s)\n' "$SDK"
"$SDK/nilcompiler" --no-bundle \
    -I "$STDLIB" -I "$ROOT/src" \
    --output "$ROOT/build/goblin.nil" "$ROOT/src/main.matrix" > /dev/null
printf '  ok   build/goblin.nil\n'
printf '       run it: %s/nilinterpreter %s/build/goblin.nil help\n' "$SDK" "$ROOT"

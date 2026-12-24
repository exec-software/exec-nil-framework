#!/bin/sh
# Compile and run Goblin's test suite.  The exit code is the verdict.
#
# NIL_SDK points at an SDK directory (nilcompiler, nilinterpreter, nilstd/).
# It defaults to the sibling framework checkout's SDK.
set -e
SDK="${NIL_SDK:-$(cd "$(dirname "$0")/../../sdk" && pwd)}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ -d "$SDK/nilstd/src" ]; then
    STDLIB="$SDK/nilstd/src"
else
    STDLIB="$SDK/nilstd"
fi
OUT="$ROOT/build"
mkdir -p "$OUT"
"$SDK/nilcompiler" --no-bundle \
    -I "$STDLIB" -I "$ROOT/src" -I "$ROOT/tests" \
    --output "$OUT/tests.nil" "$ROOT/tests/run-tests.matrix" > /dev/null
exec "$SDK/nilinterpreter" "$OUT/tests.nil"

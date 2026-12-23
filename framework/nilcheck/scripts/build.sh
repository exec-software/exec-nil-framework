#!/usr/bin/env bash
# Build nilcheck. Interpreted by default, natively with --native.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
repo="$(cd "${here}/../.." && pwd)"
sdk="${NIL_SDK:-${repo}/sdk}"
out="${here}/build"
mkdir -p "${out}"

# Order matters only in that every module is named; the compiler resolves the
# import graph itself.
sources=(
    "${here}/src/findings.matrix"
    "${here}/src/secrets.ny"
    "${here}/src/scan.ny"
    "${here}/src/style.ny"
    "${here}/src/walk.ny"
    "${here}/src/profile.ny"
    "${here}/src/main.ny"
)

if [ "${1:-}" = "--native" ]; then
    "${sdk}/nilcompiler" --no-bundle -o "${out}/nilcheck.nil" "${sources[@]}"
    "${sdk}/nilassembler" -o "${out}/nilcheck.o" "${out}/nilcheck.nil"
    "${sdk}/nillinker" -o "${out}/nilcheck" "${out}/nilcheck.o"
    echo "built ${out}/nilcheck (native)"
else
    "${sdk}/nilcompiler" -o "${out}/nilcheck" "${sources[@]}"
    echo "built ${out}/nilcheck (interpreted, bundled)"
fi

# NIL-0241: Verify freestanding Boolean expressions in the framework

**Status** Implemented for native Linux x86-64 with LLVM.

## Problem

Ny logical expressions in an Anomalous program compiled to an object that
needed `nyrt_bool_i64`. The freestanding archive omitted that symbol. The
existing scalar and memory fixtures linked without exercising this path.

## Decision

Pin [runtime de33c5e](https://github.com/exec-software/exec-nilf-runtime-freestanding/tree/de33c5e198693c82d6b684343426cbbe8dd77529)
in both the source inventory and the gitlink. [NIL-0240](https://github.com/exec-software/exec-nilf-runtime-freestanding/blob/de33c5e198693c82d6b684343426cbbe8dd77529/docs/design/NIL-0240-freestanding-integer-booleans.md)
defines the checked conversion and its failure behavior. Register the
component's test with CTest so it uses the same build's compiler, assembler
and archive. Keep ABI version 1 and the existing release profile.

## Tradeoffs

The fixture exercises both a normal and a high fixed link address. Its
startup and exit code use Linux x86-64 system calls. Run it natively with
GCC or an optimized build because Clang at `-O0` emits short absolute
references to the runtime's existing data. Other hosts retain their
existing archive and hook checks.

## Verification

Configure a native Linux x86-64 Release build with LLVM and testing enabled.
Run these checks after building the compiler, assembler, freestanding archive
and both hook tests.

```sh
python3 -I -B scripts/nilf_units.py verify
ctest --test-dir build -R '^nil\.(freestanding-|native-symbol-surface)' \
  --output-on-failure --no-tests=error
```

Confirm that `nil.freestanding-boolean` runs. It checks all combinations
of two logical inputs and an explicit cast, right-hand evaluation counts,
invalid signed integers and a returning failure reporter.

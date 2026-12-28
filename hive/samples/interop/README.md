# One program in three languages

Only `main.hvb` goes on the compiler command line. Its imports lead through
six public functions, all named `relay` and all taking and returning an
`i64` (a Matrix `number`). The chain crosses each ordered language pair once.

| Caller | Calls | Operation on the returned value |
| --- | --- | --- |
| `main.hvb` | `ny_first.ny` | Multiply by ten and add 6 |
| `ny_first.ny` | `mx_first.matrix` | Multiply by ten and add 5 |
| `mx_first.matrix` | `hive_mid.hvb` | Multiply by ten and add 4 |
| `hive_mid.hvb` | `mx_second.matrix` | Multiply by ten and add 3 |
| `mx_second.matrix` | `ny_second.ny` | Multiply by ten and add 2 |
| `ny_second.ny` | `hive_leaf.hvb` | Multiply by ten and add 1 |

The leaf doubles its input. Reading the result from left to right shows
that doubled value followed by the six digits in return order. The second
input, 5,000,000,000, also checks that every call preserves 64-bit values.

Run from the framework root with a built toolchain.

```sh
build/bin/nilcompiler --no-stdlib --no-bundle -I hive/samples/interop hive/samples/interop/main.hvb -o build/relay.nil
build/bin/nilinterpreter build/relay.nil
```

Expected output

```text
14123456
10000000000123456
```

The regression test in `tests/hive/cross_calls.py` also checks the qualified
call targets in textual NIL, runs binary NIL, and tests the native executable
when LLVM is enabled.

# Calling Hivemind from handwritten NIL and back

`driver.nil.in` is handwritten textual NIL. Its `main` passes two i64 values to
`bridge__relay`, the public function in `bridge.hvb`. The graph adds one, calls
`bridge__step` in the driver to double the value, then multiplies by three and
adds two. The two results are `50` and `30000000008`.

Run from the repository root with a built SDK.

```sh
build/bin/nilcompiler --no-stdlib --no-bundle hive/samples/nil_interop/bridge.hvb -o build/bridge.nil
build/bin/nillinker --bind-nil build/bridge.nil hive/samples/nil_interop/driver.nil.in -o build/driver.nil
build/bin/nilinterpreter build/driver.nil
```

Both compiler and binder accept `--emit-binary-nil`. An LLVM build can run the
same bound module as a native program.

```sh
build/bin/nilassembler build/driver.nil -o build/driver.o
build/bin/nillinker --runtime build/lib/libnil.a build/driver.o -o build/driver
build/driver
```

Each side declares the other side's function. An import is a typed, empty
`@nil_import` function in NIL or a `nil_import` declaration in Hivemind.
The symbol, argument count, ordered argument types and return type must match.
Parameter names are local. Every imported symbol needs one definition, and
the bound program needs a single parameterless `main`. Supply the module with
schemas or test registries first. Subsequent modules may contribute functions
and uniquely named string constants.

To regenerate the binary graph in this directory, run this Python code from
the repository root.

```python
from pathlib import Path
from hive import Graph, module, nil_import

step = nil_import("step", [("x", "i64")], "i64")
relay = Graph("relay", [("x", "i64")], result="i64", public=True)
x, = relay.args
relay.ret(relay.call("step", x + 1) * 3 + 2)
Path("hive/samples/nil_interop/bridge.hvb").write_bytes(
    module("bridge") + bytes(step) + bytes(relay)
)
```

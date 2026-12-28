# Desktop SDK integration checks

## Terminal tools

Build [the Ny probe](../tests/tools/process_foreground.ny) or
[the Matrix probe](../tests/tools/process_foreground.matrix) with the
candidate SDK. Run from the framework checkout on Linux.

```sh
out=$(mktemp -d)
for library in nilstd nillib; do
  "$NIL_SDK/nilcompiler" -I "$NIL_SDK/$library" --native \
    -o "$out/foreground" tests/tools/process_foreground.ny
  "$out/foreground" printf '%s\n' 'one literal argument'
done
```

Each invocation prints `parent`, the one argument, `exit` and `0` on
separate lines. The previous native assembler stopped at the reachable
`process.run_foreground` intrinsic. The same loose NIL should work with
the new assembler, linker and runtime without re-emitting the program.

For an application check, use Djinn's CMake driver from
[the Execute kit](https://github.com/exec-software/exec/commit/b96fafbad8c79b218d814880a42c4d11c5975b21).
Run a small CMake project in a directory containing spaces and verify
that both a bundled and a native driver can configure, build and run
CTest. The driver should wait for the direct child and pass its status
back to the caller.

Compiling the entire CLI from this kit is a separate test. Its reachable
library calls exposed missing native support for `substring`. After
adding both forms, the next failure was the `array<u64>` field in
`nil.std.collections.vec<u64>`. [NIL-0235](../docs/design/NIL-0235-unsigned-array-routes.md)
now covers this case. Rebuilding the complete CLI reaches the next
unsupported native operation, `file.inspect_rooted_directory`. Retain
the checked filesystem calls in the CLI. The framework itself uses
its pinned Djinn bootstrap.

## WebView lifetime

Use the [profile test procedure](../docs/design/NIL-0228-linux-website-profiles.md)
with the separate Linux provider. Repeat with explicit close and with
a live mounted view when the application returns. In the latter case,
the host lock must outlive the provider's profile directory lock.
Check the VM and the linked executable against each library directory.

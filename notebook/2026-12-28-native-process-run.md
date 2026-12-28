# Native process capture remains open

A minimal Matrix call to `nil.std.system.process::run` exposed a lowering
gap when testing a Linux desktop consumer. The 2026-12-28 Linux development
SDK at [60fc9109](https://github.com/exec-software/exec-nilf/commit/60fc9109765aeacdde89adbb1088dc6c37d3d745)
produced the same results with both library formats.

| Route | nilstd | nillib |
| --- | --- | --- |
| Strict VM | Exit 0 | Exit 0 |
| Standalone assembler | Rejected | Rejected |
| Direct native compiler | Rejected | Rejected |

Save the following as `process-run.matrix`. This probe expects Linux with
`/usr/bin/true` available.

```matrix
book main
read everything from nil.std.core
read nil.std.system.process

main returns number begin paragraph
    variable args as array of text is []
    value ran is nil.std.system.process::run with "/usr/bin/true", args, 1500
    when ran.is-error with nothing then give 1 end when
    value result is ran.unwrap with nothing
    give result.exit_code
end paragraph
```

From a temporary directory, point `NIL_SDK` at the installed SDK and run
each command first with `library=nilstd` and again with `library=nillib`.

```sh
library=nilstd
"$NIL_SDK/nilcompiler" --no-bundle -I "$NIL_SDK/$library" -o probe.nil process-run.matrix
"$NIL_SDK/nilinterpreter" --strict-bounds --no-ai probe.nil
"$NIL_SDK/nilassembler" -o probe.o probe.nil
"$NIL_SDK/nilcompiler" --native -I "$NIL_SDK/$library" -o probe process-run.matrix
```

The native diagnostic identifies an unsupported reachable
`@intrinsic("process.run")`. The failure occurs before linking and
before any child runs. [NIL-0229](../docs/design/NIL-0229-native-process-run.md)
records the acceptance criteria for future native support.

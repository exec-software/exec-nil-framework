# Run a child process

Import `nil.std.system.process` in Ny or Matrix. Use `run` for a deadline
in milliseconds or `run_wait` to wait indefinitely. The hosted VM and LLVM
routes pass the program and each argument directly to the operating system.
Spaces, quotes and wildcard characters in an argument stay literal.
Captured and foreground calls reject a NUL in the program name or any
argument before starting the child.

## Ny

```ny
import nil.std.core
import nil.std.system.process

fn main() -> i32
    let args: array<text> = ["--version"]
    let result = nil::std::system::process::run("nilcompiler", args, 5000)
    if result.is_error() then
        println(result.unwrap_error())
        return 1
    end if
    let child = result.unwrap()
    println(child.stdout)
    if child.exit_code != 0 then
        println(child.stderr)
        return 2
    end if
    return 0
end fn
```

## Matrix

```matrix
book main
read everything from nil.std.core
read nil.std.system.process

main returns number begin paragraph
    variable args as array of text is []
    append "--version" to args
    value result is nil.std.system.process::run with "nilcompiler", args, 5000
    when result.is-error with nothing then
        say result.unwrap-error with nothing
        give 1
    end when
    value child is result.unwrap with nothing
    say child.stdout
    when child.exit_code does not equal 0 then
        say child.stderr
        give 2
    end when
    give 0
end paragraph
```

Both examples assume the SDK tools are on the search path. Prefer an
explicit program path when your application selects a specific tool.

## Results and limits

| Condition | Result |
| --- | --- |
| Child starts and exits | `Ok(process_result)` with `exit_code: i64`, `stdout: text` and `stderr: text`, including nonzero exit codes |
| Program cannot start, timeout expires or timeout is negative | `Error(text)` |
| Timeout is zero or omitted via `run_wait(program, args)` | Wait indefinitely for output and exit |
| Either stream exceeds 16 MiB | Keep its first 16 MiB and continue draining the rest |
| Retained output contains NUL | Both `stdout` and `stderr` preserve zero bytes and the bytes that follow them on all hosted routes |

The record has no truncation flag. If completeness matters, arrange for
larger output to go to a file. Both streams and the wait for termination
share one deadline. On timeout the host stops the POSIX process group or
Windows Job and waits for the direct child. A descendant that leaves the
group or Job is outside that guarantee.

## Foreground programs

Use `run_foreground(program, args)` in Ny or Matrix to let a child use
the caller's terminal or redirected input, output and error streams.
The VM, bundled programs, LLVM JIT and hosted native executables flush
pending output before launching the child. They wait without a deadline
and return `Result<i64, text>`. A nonzero exit is a successful launch.
On POSIX a signal yields 128 plus the signal number. A launch or wait
failure returns an error.

The child receives literal arguments. Its output goes directly to the
inherited streams, so the capture limit does not apply. Use `run` when
you need to limit how long the child may run.

Freestanding builds have no host process service.

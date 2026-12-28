# The terminal

`nil.std.io.console` is line-oriented. `read_line` waits for a newline, `write`
goes to a buffered stream, and the host terminal echoes keys and assembles
lines for the program. That is the right shape for a filter or a script and it
makes three things impossible: reading a key before Return is pressed,
measuring the window, and knowing whether a terminal is there at all.

Use `nil.std.io.terminal` to detect a terminal, measure its window and
read input without waiting for a newline. These calls work in the VM,
bundled applications, LLVM JIT and hosted native executables. Cursor
movement, clearing and colour use escape sequences written to the console.

## Surface

| Paragraph | Answers |
| --- | --- |
| `is_input_terminal()` | `1` or `0` — whether input is a terminal |
| `is_output_terminal()` | `1` or `0` — whether output is a terminal |
| `terminal_columns()` | the window's width in cells |
| `terminal_rows()` | the window's height in cells |
| `begin_raw(interrupt_mode)` | takes the terminal out of line mode |
| `read_available(timeout_ms)` | the bytes typed, as text; empty on timeout |
| `end_raw()` | gives the terminal back |

Every one answers `Result<_, text>`. Nothing here faults.

`interrupt_mode` is `TERMINAL_INTERRUPT_SIGNALS_THE_PROCESS` or
`TERMINAL_INTERRUPT_ARRIVES_AS_A_KEY`.

## Reading one key, in Matrix

```matrix
read nil.std.core
read nil.std.io.terminal
read nil.std.text.string_utils

main returns number begin paragraph
    consider nil.std.io::is-output-terminal with nothing
        when Result.Ok holding 0 then begin block
            say "not a terminal"
            give 1
        end block
        otherwise say "drawing"
    end consider

    evaluate nil.std.io::begin_raw with
        interrupt_mode being nil.std.io::TERMINAL-INTERRUPT-SIGNALS-THE-PROCESS

    consider nil.std.io::read_available with timeout_ms being 2000
        when Result.Ok holding typed then begin block
            value width is nil.std.text::length with s being typed
            when width is greater than 0 then
                say formatted "first byte: {nil.std.text::byte_at with s being typed, index being 0}"
            otherwise
                say "nothing typed"
            end when
        end block
        otherwise say "the read was refused"
    end consider

    evaluate nil.std.io::end_raw with nothing
    give 0
end paragraph
```

## Four things to know before using it

**Ask about output, not input.** `is_output_terminal` is the one to check
before drawing: output is where the drawing goes. A program whose input is a
pipe and whose output is a terminal can still be drawn to; one whose output is
redirected cannot be, whatever its input says.

**Measure every frame.** The size is read at the moment of the call and nothing
caches it. A window can be resized between two frames, and a layout computed
from a stale measurement draws outside the window or leaves a band of the old
frame behind.

**A refusal is an answer.** A window that cannot be measured says so. It does
not answer 80 by 24, because a layout built on an invented measurement is wrong
in a way that looks deliberate. A caller wanting a fallback writes one, where
the person reading the strange output can find it.

**Read bytes.** A call returns up to 4,096 bytes. A multibyte character or
an escape sequence can span reads. Accumulate the bytes before decoding.
A timeout from 0 to 60,000 milliseconds returns empty text when no input
arrives. A closed terminal returns an error. The interpreter preserves a
NUL byte. Native text cannot represent it, so a native read consumes the
chunk and reports a checked error.

**Release raw mode.** Call `end_raw()` when finished. Each acquisition saves
the current terminal settings. Only the owning invocation may read or
release raw input. Normal return and runtime faults also trigger cleanup.
Forced termination can prevent restoration.

## Hosts

| Host | State |
| --- | --- |
| Linux | Verified on a private pseudo-terminal in the VM, bundle, JIT and native executable. |
| macOS | Uses the POSIX implementation. This revision awaits a macOS run. |
| Windows | Input and output detection return zero. Measurements and raw operations return a checked error. |

See [NIL-0237](../design/NIL-0237-native-djinn-io.md) for the route and
ownership tests.

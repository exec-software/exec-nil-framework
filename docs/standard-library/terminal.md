# The terminal

`nil.std.io.console` is line-oriented. `read_line` waits for a newline, `write`
goes to a buffered stream, and the host terminal echoes keys and assembles
lines for the program. That is the right shape for a filter or a script and it
makes three things impossible: reading a key before Return is pressed,
measuring the window, and knowing whether a terminal is there at all.

`nil.std.io.terminal` adds the five operations that remove that limit, and
nothing else. The reasoning is in
[NIL-0038](../design/NIL-0038-the-terminal-below-the-console.md).

```
is a terminal there  ·  how big is it  ·  take it out of line mode
read what was typed  ·  give it back
```

Everything above those is text written with `console.write`. Cursor movement,
clearing, the alternate screen and colour are escape sequences, so they are not
here; [`nil-shell`](https://github.com/exec-software/exec-nil-framework-shell)
is the framework that composes them.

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

**Read bytes, not characters.** One key press is one byte for a letter, up to
four for a letter outside ASCII, and three for an arrow — the first of which is
Escape, itself a key. Read what comes back with `nil.std.text`'s `byte_at`;
`length` counts bytes, and substring will cut a character in half. An empty
answer is a timeout and not an end of input, which is the common case in a
frame loop.

## Hosts

| Host | State |
| --- | --- |
| Linux | Implemented and tested on a pseudo-terminal (`nil.terminal-routes`). |
| macOS | The same POSIX implementation; compiled, not yet run on a Mac. |
| Windows | Every call answers with an error naming the limit. |

Interpreter-backed. The native route does not carry these yet.

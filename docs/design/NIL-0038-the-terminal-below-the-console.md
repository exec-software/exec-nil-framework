# NIL-0038: The terminal below the console

- **Status:** Implemented for POSIX, interpreter-backed. Refused on Windows,
  and the refusal names itself.
- **Scope:** Five intrinsics and the `nil.std.io` declarations over them
  (`nilstd/src/io/terminal.ny`). No change to the language, and no change to
  `nil.std.io.console`, which keeps every guarantee it had.

## Context

`nil.std.io.console` is line-oriented, and deliberately so. `read_line` waits
for a newline. `write` goes to a buffered stream. The host terminal echoes
keys and assembles lines on the program's behalf. For a filter, a script, and
almost everything a program prints, that is the right shape and the right
amount of machinery.

It is the wrong shape for anything that draws, and the limit is absolute
rather than awkward:

- A program **cannot read a key** until Return is pressed. Not "reads it
  slowly" — it cannot see `j`, or an arrow, or Escape, at all, until the person
  commits a whole line. Nothing that responds to a keystroke is expressible.
- A program **cannot measure its window**. There is no columns, no rows, and no
  notification of a resize. Nothing can be laid out, centred, wrapped or
  cleared, because there is no width to lay it out in.
- A program **cannot tell a person from a pipe**. So anything that emitted
  cursor movements would emit them into a log file, into `less`, and into a
  CI transcript.

Everything this framework might put in a terminal runs into all three at once.
A progress indicator needs the width. A menu needs the keys. A full-screen
surface needs all of it and needs to know not to try when the output is
redirected. Before this record, the honest answer to "can a NIL program draw
in a terminal" was no.

## What is added

Five questions that only the operating system can answer:

| Question | Intrinsic |
| --- | --- |
| Is a terminal there? | `terminal.is_input_terminal`, `terminal.is_output_terminal` |
| How big is it? | `terminal.columns`, `terminal.rows` |
| Take it out of line mode | `terminal.begin_raw` |
| Read what was typed | `terminal.read_available` |
| Give it back | `terminal.end_raw` |

That is the whole of it, and the boundary is drawn where the kernel is
unavoidable. `isatty`, `TIOCGWINSZ`, `tcsetattr`, `poll` and `read` cannot be
reached from NIL; nothing else here needs to be.

## What is deliberately not added

**Drawing.** Moving the cursor, clearing a region, the alternate screen,
colour, styling, scroll regions — all of it is bytes written to standard
output, and `console.write` already writes bytes. Putting an escape-sequence
vocabulary in the standard library would be putting a visual language there,
and a visual language belongs to a framework that can argue for its choices.
`nil-shell` is that framework. The split keeps the standard library at the
system call and leaves every aesthetic decision somewhere it can be rejected.

**A key type.** `read_available` answers with bytes. A key press is not a
character — a letter is one byte, a letter outside ASCII is up to four, and an
arrow is three with the first being Escape, which is also a key in its own
right. Deciding when an Escape is a key and when it is the start of a sequence
is a timing judgement with no single right answer, and it is a judgement a
drawing framework makes against its own idea of responsiveness. The standard
library would have to pick one and impose it.

**A frame loop.** `time.sleep` and `time.monotonic_milliseconds` already exist.
A loop over them is a program, not a primitive.

**An unbounded wait.** `read_available` takes a timeout, capped at 60 seconds,
and has no "wait forever" spelling. A loop that cannot time out cannot animate,
cannot notice that the window was resized, and cannot be told to stop. Making
the bounded form the only form means a program that wants to block has to say
how long it is willing to, which is the question it should be answering anyway.

## Three decisions worth the argument

### A window that cannot be measured says so

`terminal.columns` answers with an error when output is not a terminal, and
*also* when the terminal reports a size of zero — a pty nobody has sized yet.
The obvious alternative is to answer 80 by 24.

It is rejected because an invented measurement is indistinguishable from a real
one at the call site. A layout built on a guess is not approximately right; it
is wrong, and it is wrong in a way that looks deliberate to everybody reading
the output. A caller that genuinely wants a fallback can write one in a line,
and that line is then visible in the caller's own source, where the person
reading the strange-looking output will find it.

### Raw mode is restored even when the program faults

`begin_raw` captures the original attributes once and registers an exit hook
that puts them back. Without it, a program that dies in raw mode leaves the
person in a shell with no echo and no line editing, in which the recovery is to
type `reset` blind into a terminal that is not showing them what they type.
That is a bad enough outcome that it should not depend on the program having
remembered a cleanup path.

It is a safety net and not a substitute for `end_raw`: it runs at exit, so
anything the program prints while unwinding still lands in a half-owned
terminal.

Raw mode also refuses a second take rather than nesting one. Two owners in one
process would each restore the other's idea of normal, and the one that
restored last would win, which is to say the terminal's state would depend on
the order two unrelated pieces of code happened to finish in.

### Reading is refused in line mode

`read_available` is an error unless raw mode is active. The descriptor is
readable in line mode too, and reading it there would take bytes out from under
`console.read_line` — two readers quietly splitting one stream, each seeing
part of what the person typed. The refusal makes that a diagnosable error
instead of an intermittent one.

For the same reason `read_available` publishes pending output before it waits.
A frame composed for this tick has to reach the screen before the program
blocks for the next one, or every frame is shown one frame late.

### Who owns Ctrl-C is named, not flagged

`begin_raw` takes `TERMINAL_INTERRUPT_SIGNALS_THE_PROCESS` or
`TERMINAL_INTERRUPT_ARRIVES_AS_A_KEY`, rather than a boolean. The two differ in
who is responsible for the program still being stoppable, which is worth
reading at the call site. A program that takes the interrupt as a key and
forgets to offer a way out cannot be interrupted at all, and that is a decision
somebody should have to spell.

## Evidence

`tests/tools/terminal_contract.py`, registered as `nil.terminal-routes`, drives
`tests/matrix/io/terminal.matrix` twice.

On a pseudo-terminal sized 100 by 24, with `a` and an up-arrow typed into it,
the fixture reports `columns: 100`, `rows: 24`, and `bytes: 97 27 91 65`. None
of the three can be satisfied by a stub: the size is the one the harness set,
and the bytes are the keys the harness typed, arriving as four bytes for two
key presses. The harness then compares the terminal's entire output against the
fixture's own lines, byte for byte, which is the only way to witness that echo
was off — a program cannot observe the absence of its own input.

On a pipe, the same fixture reports `columns: refused`, `rows: refused`,
`raw: refused` and `read in line mode: refused`, which is the contract above
stated as behaviour.

## Status by host

| Host | State |
| --- | --- |
| Linux | Implemented and tested on a pseudo-terminal. |
| macOS | The same POSIX implementation. Compiled, not yet run on a Mac. |
| Windows | Every call answers with an error naming the limit. |

The Windows console API can do all of this — virtual terminal input, a screen
buffer query, a waitable input handle — and none of it is written yet. An
implementation reporting success without having been run would be worse than
the refusal: a caller can handle a refusal, and cannot handle a window measured
as 80 by 24 because nobody checked.

## Native backend

Interpreter-backed, like the socket, entropy and keyring routes. The native
route does not carry these yet.

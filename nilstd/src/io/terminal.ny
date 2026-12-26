@schema
@pragma once

# =============================================================================
# nil.std.io — the terminal, below the line
# =============================================================================
#
# nil.std.io.console is line-oriented, and deliberately: read_line waits for a
# newline, write goes to a buffered stream, and the host terminal echoes keys
# and assembles lines on the program's behalf. That is the right shape for a
# filter, a script and most of what a program prints.
#
# It is the wrong shape for anything that draws. A program that cannot read a
# key until Return is pressed cannot respond to one. A program that cannot
# measure its window cannot lay anything out in it. A program that cannot ask
# whether a terminal is there at all cannot tell a person from a pipe, and
# will happily write cursor movements into a log file.
#
# This module removes exactly that limit and nothing more. Five questions only
# the operating system can answer:
#
#   is a terminal there  ·  how big is it  ·  take it out of line mode
#   read what was typed  ·  give it back
#
# Everything above them is text. Moving the cursor, clearing a region, the
# alternate screen, colour, styling -- all of it is bytes written to standard
# output with console.write, so none of it is here. Drawing belongs to a
# framework; this is the boundary where the kernel is unavoidable.
#
# Interpreter-backed, POSIX only. On Windows every call answers with an error
# naming the limit rather than a measurement nobody checked; see
# docs/platform-support.md.

module nil.std.io

import nil.std.core

# -----------------------------------------------------------------------------
# Who owns the interrupt key
# -----------------------------------------------------------------------------
# Named, rather than passed as a flag, because the two modes differ in who is
# responsible for the program still being stoppable.

# Ctrl-C raises an interrupt as usual and the program stops. The right choice
# unless there is a reason: whatever else goes wrong, the person can get out.
pub const TERMINAL_INTERRUPT_SIGNALS_THE_PROCESS: i64 = 0

# Ctrl-C arrives as the byte 0x03, like any other key. A program that reads
# input this way must offer its own way out, and one that forgets to cannot be
# interrupted at all.
pub const TERMINAL_INTERRUPT_ARRIVES_AS_A_KEY: i64 = 1

# -----------------------------------------------------------------------------
# Is a terminal there
# -----------------------------------------------------------------------------

# Whether input is coming from a terminal rather than a pipe or a file.
# Answers 1 or 0.
@intrinsic("terminal.is_input_terminal")
pub fn is_input_terminal() -> Result<i64, text>

# Whether output is going to a terminal rather than a pipe or a file.
# Answers 1 or 0.
#
# This is the one to ask before drawing. Output is where the drawing goes: a
# program whose input is a pipe and whose output is still a terminal can be
# drawn to, and one whose output is redirected cannot be, whatever its input
# says.
@intrinsic("terminal.is_output_terminal")
pub fn is_output_terminal() -> Result<i64, text>

# -----------------------------------------------------------------------------
# How big is it
# -----------------------------------------------------------------------------
# Measured at the moment of the call, not cached. A window can be resized
# between two frames, and a layout computed from a stale measurement draws
# outside the window or leaves a band of the old frame behind. A drawing loop
# measures every frame; the call is a system call, not a round trip to the
# terminal.

# The window's width in character cells.
#
# An error when output is not a terminal, and also when the terminal reports
# no size at all -- a pty nobody has sized yet. Answering 80 there would be
# inventing a measurement, and a layout built on an invented one is wrong in a
# way that looks deliberate.
@intrinsic("terminal.columns")
pub fn terminal_columns() -> Result<i64, text>

# The window's height in character cells. Errors as terminal_columns does.
@intrinsic("terminal.rows")
pub fn terminal_rows() -> Result<i64, text>

# -----------------------------------------------------------------------------
# Taking the terminal, and giving it back
# -----------------------------------------------------------------------------

# Take the terminal out of line mode: no echo, no line assembly, and reads
# that answer with whatever is there instead of waiting for Return.
#
# Pass one of the TERMINAL_INTERRUPT_ constants. Pending output is published
# first, so a prompt already written is on screen before the terminal stops
# echoing.
#
# The original attributes are captured once and restored when the program
# exits, including an exit through a fault -- a program that dies in raw mode
# would otherwise leave a shell with no echo and no line editing, and the
# person has to know to type `reset` into a terminal that is not showing them
# what they type. That safety net is not a substitute for end_raw: it runs at
# exit, so anything the program prints after faulting still lands in a
# half-owned terminal.
#
# An error when input is not a terminal, and an error when raw mode is already
# active -- two owners in one process would each restore the other's idea of
# normal.
@intrinsic("terminal.begin_raw")
pub fn begin_raw(interrupt_mode: i64) -> Result<i64, text>

# Give the terminal back.
#
# Safe to call when raw mode is not active, which is what a cleanup path
# wants: it should not have to track whether the failure happened before or
# after the mode was taken.
@intrinsic("terminal.end_raw")
pub fn end_raw() -> Result<i64, text>

# Read whatever has been typed, waiting up to timeout_ms for the first byte.
#
# Answers the bytes available, as text. Empty is a timeout, not an end of
# input: a frame loop asks every frame and most frames have nothing to report.
# A terminal that closes is an error, because a drawing program must not
# mistake a closed terminal for a quiet one and keep painting into it.
#
# The content is bytes, not characters. One key press may be one byte, or four
# for a letter outside ASCII, or a six-byte escape sequence for an arrow. Read
# it with nil.std.text's byte_at and decode it deliberately; substring and
# length-as-characters will mangle it.
#
# Pending output is published before the wait, so a frame composed for this
# tick reaches the screen before the program blocks for the next one.
#
# Requires raw mode. In line mode the host has buffered input on the program's
# behalf and this would take bytes out from under console.read_line, so the
# answer is an error rather than two readers quietly splitting one stream.
#
# The timeout is 0 to 60000 milliseconds. There is no unbounded wait: a loop
# that cannot time out cannot animate, cannot notice a resize, and cannot be
# told to stop.
@intrinsic("terminal.read_available")
pub fn read_available(timeout_ms: i64) -> Result<text, text>

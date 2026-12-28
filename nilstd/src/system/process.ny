# =============================================================================
# nil.std.system.process — captured and foreground process execution
# =============================================================================
#
# Run an external program and capture what it printed and whether it succeeded.
# This is the primitive a build or management tool drives its pipeline with:
# run the compiler, run the tests, run the linker — and learn the outcome.
#
# The capture contract for run and run_wait is bounded:
#
#   - No shell.  program is executed directly and args are passed as an array,
#     never through a shell string.  There is no `sh -c`, so there is no
#     injection surface: an argument is an argument, even when it holds spaces,
#     quotes, or shell metacharacters.
#   - Output is capped.  stdout and stderr are each bounded, so a runaway child
#     cannot exhaust the runtime's memory; the cap is reported, not silently
#     truncated past the point of usefulness.
#   - The result is a record: the exit code, and the captured output.  A program
#     that cannot be started is a Result error, distinct from a program that ran
#     and exited non-zero — "could not run" and "ran and failed" are different
#     facts and the caller must be able to tell them apart.
#
# This is the bounded, portable runtime contract the system package long noted
# as pending.  It is portable across POSIX and Windows; the cap and the no-shell
# rule hold on both.
#
# Copyright MMVIII - MMXXVI Execute Software.  All rights reserved.
# =============================================================================

package nil.std.system.process

import nil.std.core

# The outcome of one process run: how it exited, and what it printed.
pub struct process_result
    # The child's exit code.  Zero is success by convention; a signal death or
    # a platform-specific code is reported as-is.
    pub exit_code: i64
    # What the child wrote to standard output, capped.
    pub stdout: text
    # What the child wrote to standard error, capped.
    pub stderr: text
end struct

# Run program with args, waiting for it to finish, and return its exit code and
# captured output.  Args are passed directly to the program — never through a
# shell — so an argument is never interpreted as syntax.
#
# timeout_ms bounds the wait: the child is killed if it has not finished within
# that many milliseconds.  Zero means no timeout — the child runs to completion,
# which is right when the child is known to finish, but a hung child then blocks
# the caller forever, so a build or management tool driving an unknown child
# should pass a deadline.  On expiry the result is a Result.Error naming the
# timeout, distinct from a program that ran and failed.
#
# Returns Result.Error when the program cannot be started at all (not found, not
# executable, the host refused) or when it overruns its timeout; a program that
# started, ran, and then failed is a Result.Ok carrying a non-zero exit_code, not
# an error.
@intrinsic("process.run")
pub fn run(program: text, args: array<text>, timeout_ms: i64) -> Result<process_result, text>
end fn

# Run program with args and no timeout, waiting for it to finish.
@intrinsic("process.run")
pub fn run_wait(program: text, args: array<text>) -> Result<process_result, text>
end fn

# Run an interactive application directly with inherited stdin, stdout and
# stderr. No capture, timeout or shell. The VM waits for its child. A normal
# exit returns that status (on POSIX, a signal returns 128 + the signal).
# An invalid argument, launch failure or wait failure returns Result.Error.
# Use run instead when the caller needs to bound execution or inspect output.
@intrinsic("process.run_foreground")
pub fn run_foreground(program: text, args: array<text>) -> Result<i64, text>
end fn

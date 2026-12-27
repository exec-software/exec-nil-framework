# NIL-0043 · Live notebook state

**Status** Implemented in nilnotebook 0.2 and the matching interpreter.
Linux development checks cover the kernel, VM and installed source kit.
This updates the ordinary cell model in [NIL-0042](NIL-0042-executable-notebooks.md).

## Context

Rerunning a measurement should reuse the object built in the preceding cell.
Replaying source also repeats file writes and global initializers. Passing
individual values through text loses shared class instances and array identity.
A debugger checkpoint belongs to a single loaded program and cannot safely
supply control flow for a different one.

## Decision

Give each kernel separate Ny and Matrix workers. The standalone interpreter
accepts --notebook as its sole argument. The worker uses private standard
streams and no listening endpoint. Bundles continue to receive program
arguments. Whole programs, textual NIL and --fresh cells run independently.

Compile successful cell sources and the proposed cell inside nested lexical
scopes with a reserved zero-argument marker between cells. The compiler
resolves names, types and shadowing. The worker parses and validates the full
module, checks that main extends its previous instructions, compares referenced
string values, declaration layouts, function signatures and global initializers,
then executes only the new suffix. It stops before the new marker with a clean
main frame and empty operand stack.

The owner retains a bounded, alias-preserving data graph using the VM's
checkpoint copier. New code receives copied globals, main locals, allocation
state and heap. It supplies its own arguments, main frame and instruction
range. Only successful capture replaces the previous graph. Public checkpoint
admission, program identity and restore checks are unchanged. Each worker
uses strict array bounds, managed collection and trapped process exits.

NBS1 frames start with the four ASCII bytes of the name. Integers are unsigned
32-bit little-endian. Requests carry module length, argument count, each
length-prefixed UTF-8 argument, then textual NIL. At most 4,096 arguments,
1 MiB of argument bytes and 32 MiB of module bytes are accepted. Replies carry
status, stdout length, stderr length and the two byte strings. Status zero
commits, one rejects the cell, and two ends the worker. Each stream is bounded
at 1 MiB. EOF closes the worker. Malformed frames and partial responses
terminate the session.

## Tradeoffs

Checking the whole prefix costs more as history grows. Each language has a
128-cell limit, 1 MiB source budget and a 16 MiB accounted state budget.
Cyclic aggregate graphs, boxed and foreign values are outside the copier's
profile. Open file, lock, database and socket resources cannot cross a cell.
A new definition set invalidates live values for that language. A compiler
failure leaves the worker untouched. An interrupted or timed-out worker loses
its data. Neither a VM rollback nor a kernel restart reverses external effects.
Untrusted code must never be run in the notebook.

## Verification

Install the kit from the matching SDK and run the Python and JavaScript
suites in [the guide](../tools/nilnotebook.md). In Live objects.ipynb, run all
cells and rerun the queue update. The count falls from 11 to 10 and the
history length grows from two to three. Confirm a bounds fault after mutation
leaves aliases and globals unchanged, a changed imported return type is
refused, and a Ny reset leaves Matrix and Python intact. Run the database
runtime, VM checkpoint and bundle contract CTests to check existing hosts.

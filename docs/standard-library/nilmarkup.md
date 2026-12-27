# nil.std.nilmarkup

Documents that are read, never run. The notation is [NIL-0037](../design/NIL-0037-nilmarkup.md).

A NILMarkup document is prose in Markdown's inline spelling, plus named blocks
for everything Markdown has no form for. Its one unusual property is that a
block of code in a document is **declared, not executed** — and a recorded
output carries the hash of the source it came from, so output that no longer
matches its source is reported as stale instead of being displayed as current.

## The guarantee

Nothing in this module executes anything. There is no execution path to reach:
not a disabled one, not a flagged one, not one behind a capability. Parsing and
rendering only move a `run` block's text around.

That is why NILData's promise —

> Loading a document never evaluates an expression, expands an environment
> variable, imports code, or runs interpolation.

— extends to documents unbroken. It holds by construction, not by care, and
`nil.nilmarkup-routes` enforces it structurally by refusing this module any
import that could start a process.

Executing a `run` block is a separate, explicit step that writes its outcome
back into the document as a `result`. That executor does not exist yet and
needs its own record (NIL-0037, open question 4). Until it does, a `result` is
written by whatever produced it, and this module's job is only to say whether
it still describes the source.

## A document

```text
nilmarkup 1

# The runtime areas

Four areas, every project.

figure
  source is "runtime-areas.effigy"
  caption is "The four runtime areas"
  alt is "Boxes: toolchain, library, void and files"
  width is 720
end figure

run python
  id is "area-table"
  source begin text
print("toolchain  library  void  files")
  end text
end run

result "area-table"
  of is "sha256:ce4a53b1…"
  status is "ok"
  output begin text
toolchain  library  void  files
  end text
end result
```

The version line comes first, as NILData's does. A document that states another
dialect is **refused**, not read with this dialect's rules and hoped for.

## Blocks

`nilmarkup 1` has three: `figure`, `run` and `result`. A block header names its
kind, and `end <kind>` at column 0 closes it.

A block's body is **NILData fields**, parsed by `nil.std.nildata`. There is one
value model and one set of escaping rules across NILData, NILHTML and this
notation.

A **known** kind at column 0 is always a block header. A paragraph cannot begin
a line with `figure`, `run` or `result` alone — that reads as an unclosed block
and is refused. The three words are reserved at column 0 and nowhere else; a
line beginning `running the tool is easy` is prose, because the first word is
`running`.

An unknown block is **refused, not rendered as prose**. Rendering it as
paragraphs would silently turn structure into text, and the author would get a
plausible-looking document with their block spelled out inside it. A header is
recognised as a block by the document closing it — a paragraph that happens to
begin with a lone word is prose, and nothing else distinguishes the two.

### Literal text

```text
  source begin text
print("hello")
  end text
```

**NILData does not have this form**, though NIL-0037 describes it as "already
in the language" — that is Matrix's `begin text`, and NILData refuses it:

```text
nildata 1
object
  source begin text
print("hello")
  end text
end object

  -> expected 'is' followed by a value at line 4
```

So this reader lifts `begin text` spans itself and re-encodes each as a quoted
NILData string before handing the body to `loads`. NILData stays the only value
model and the only escaping implementation for values; nilmarkup handles only
the literal-block *spelling* that NILData lacks. Whether NILData should gain
the form instead is noted as an open question on the record.

A literal's content is taken **verbatim and is not de-indented**. Guessing how
much of a literal's leading whitespace is decoration would change code and
output, which is the one thing a literal must not do.

A control byte inside a literal is **refused** rather than encoded: in a
document it is far more likely to be a mistake than an intention, and encoding
it would hide it.

## Reading a document

```ny
let doc = parse(source)
if not doc.ok then
    # doc.problem, and doc.problem_line in the author's own file
end if
```

| Function | Answers |
| --- | --- |
| `parse(source)` | a `document`: `ok`, `problem`, `problem_line`, `dialect`, `blocks` |
| `field_text(block, key)` | a field as text, or `""` |
| `field_number(block, key)` | a field as `i64`, or `0` |
| `check_results(doc)` | a `result_state` per run block and per orphaned result |
| `source_digest(source)` | `sha256:…` over a run block's source |
| `render_text(doc)` | the document as text |
| `dialect()` | the dialect this build reads |

A NILData error inside a block is reported against the **block's** line, and
says the inner line number is counted within the block — NILData counts lines
in the document this reader folded the body into, not in the author's file, and
a number that looks like a line they can go to but is not would be worse than
no number.

## Result states

| State | Meaning |
| --- | --- |
| `current` | the result's `of` matches the run block's source as it is now |
| `stale` | it does not. The output in the document is not output of this source |
| `no-result` | the run block has no recorded result |
| `no-digest` | a result exists but records no `of`, so it cannot be called current |
| `orphan-result` | a result whose run block is gone — output nothing produces |

`stale` reports both digests. A verdict a reader cannot check is not much of a
verdict.

An `of` that is not a `sha256:` digest is **`no-digest`, not `stale`**. Stale
means the output was produced from some source and that source has since
changed; a placeholder means it was never produced at all, and calling that
stale sends a reader looking for a change that never happened. The first real
document written in this notation used `of is "unrecorded"` to mean exactly
that, which is how the distinction was found.

## The language of a `run` block is not checked here

NIL-0037 makes the executable language set closed — NIL and Python to begin
with — and puts that set on the **executor**, which does not exist yet. This
reader records whatever language a block declares and refuses none of them.
That is deliberate, and it has a visible consequence: the first document
written in the notation declares `run shell`, which is not in the record's
starting set. That is the record's own open question 5, and a document reaching
for shell before anything else is evidence for it rather than a defect here.

## Rendering

`render_text` labels a run block **`declared and NOT run`**, so nobody reads a
rendering and takes the text beneath it for fresh output, and it labels each
result with its standing. NIL-0037 puts NILHTML, and HTML through it, as the
other target; that is not implemented here.

## Not `nil.std.markup`

`nil.std.markup` is the escaping and rendering behind the `begin markup`
literal ([NIL-0027](../design/NIL-0027-structured-markup.md)) — it is about
emitting safe markup. This module is about reading documents.

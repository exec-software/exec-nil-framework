# NIL-0037: NILMarkup, and rendering that never executes

- **Status:** Proposed. **A reader exists**: `nil.std.nilmarkup` parses
  documents, reports result staleness and renders to text, under
  `nil.nilmarkup-routes`. No executor, no NILHTML rendering, and no tool
  renders a project's pages yet. A record stays Proposed until the whole of it
  ships.
- **Scope:** A document notation for the framework, its standard library
  surface `nil.std.nilmarkup`, and its relationship to NILData and NILHTML.

## Context

The framework has a notation for data and one for pages, and none for prose.

| Notation | Purpose | Record |
| --- | --- | --- |
| NILData | configuration and settings | [NIL-0017](NIL-0017-nildata.md) |
| NILHTML | HTML templating, `<%= %>` and `<%@ %>` | nil-web |
| *(none)* | documents and prose | this record |

Markdown fills that gap today by default, and it is not sufficient for what
documents in this framework have to carry:

- **Graphics have no first-class form.** Markdown has one image construct,
  `![alt](src)`, with no caption, no figure, no sizing, no diagram, and no way
  to reference a figure from the prose. Every renderer invents its own.
- **Code blocks are inert text.** A document that explains a tool cannot show
  that tool's actual output. The output is pasted by hand, and it silently
  rots the moment the tool changes — the documentation defect this framework
  hits most often.
- **It has no version line**, so a document cannot say which dialect it is, and
  every parser disagrees about the rest.

The second gap is the one that matters most and is getting worse. A large and
growing share of this codebase is written with AI assistance, which multiplies
both the volume of documentation and the rate at which the code beneath it
moves. Hand-pasted output does not survive that.

## The tension this record has to resolve

NILData's guarantee is explicit and load-bearing:

> Loading a document never evaluates an expression, expands an environment
> variable, imports code, or runs interpolation.

The obvious way to close the second gap — code blocks that execute when the
document is rendered — contradicts that guarantee directly. It would make
reading a document an execution event, so cloning a repository and building its
documentation would run whatever the documents contain. That is the behaviour
this framework has rejected everywhere else, and it is not acceptable here
because the benefit is convenience.

## Decision

### Documents state their dialect

A document begins with a version line, as NILData does:

```text
nilmarkup 1
```

### Prose is Markdown's common inline forms

Headings, paragraphs, lists, emphasis, inline code, block quotes and links keep
Markdown's spelling. They are widely known, they are what both people and
models already produce, and there is nothing wrong with them. This notation
replaces what Markdown lacks, not what it has.

### Structure is a named block, closed by name

Everything Markdown cannot express is a block whose header names its kind and
whose body is **NILData fields**, following Matrix's prose conventions:

```text
figure
  source is "runtime-areas.effigy"
  caption is "The four runtime areas"
  alt is "Boxes: toolchain, library, void and files"
  width is 720
end figure
```

A block's body is parsed by the existing NILData value model, not by a second
grammar invented here. This is the central structural decision: one value
model, one set of escaping rules, one implementation to get right. Literal text
uses the `begin text` form already in the language, so code and output can
contain braces, quotes and closing-marker words without ambiguity.

**Correction, found by implementing this.** `begin text` is *Matrix's* form.
NILData does not have it and refuses it:

```text
nildata 1
object
  source begin text
print("hello")
  end text
end object

  -> expected 'is' followed by a value at line 4
```

while the quoted spelling of the same value loads and round-trips. The reader
therefore lifts `begin text` spans itself and re-encodes each as a quoted
NILData string before handing the body to `loads`, so NILData remains the only
value model and the only escaping implementation for values and nilmarkup
handles only the literal-block *spelling*. Whether NILData should gain the form
instead is open question 6.

### Rendering never executes

A runnable block declares code; it does not run it.

```text
run python
  id is "area-table"
  source begin text
print("hello")
  end text
end run
```

Rendering such a block **never** runs it. Execution is a separate, explicit
step — a tool invocation a person or a build chooses to make — which writes its
outcome back into the document as a recorded result:

```text
result "area-table"
  of is "sha256:9f2b…"
  status is "ok"
  output begin text
hello
  end text
end result
```

Rendering displays recorded results. It performs no execution of any kind, so
building a document is not an execution event and NILData's guarantee extends
unbroken to documents.

### A result knows what it came from

`of` is the hash of the exact source the result was produced from. A renderer
compares it with the block's current source, and when they differ it marks the
result **stale** rather than displaying it as current.

This is the point of the whole feature. Hand-pasted output rots silently; a
recorded result rots **visibly**, and a build can refuse on a stale result.
Detecting the staleness is worth more than running the code automatically,
which is what the convenient design would have bought instead.

### Execution is a declared capability

The executor runs one block at a time, against a declared language, and
language support is a closed set: **NIL framework and Python to begin with.**
Each run block carries its own limits (`timeout`, and whether network or
filesystem access is permitted at all) and a block that does not declare a
limit does not get the permissive default — it gets none. Where a block's
requirements cannot be met, the executor records a refusal as the result,
which then renders as a refusal rather than as absent output.

### Rendering targets

NILMarkup renders to NILHTML, which renders to HTML. Documentation generation
is therefore the existing page pipeline with a document front end, not a second
renderer. A direct text rendering for terminals is in scope; a direct PDF
rendering is not.

## Consequences

- **Documents become buildable artifacts** with a correctness property: the
  output they show is either current or marked stale.
- **A document's results are data in the document**, so a repository's
  documentation is readable and reviewable without a toolchain, and diffs show
  when recorded output changed.
- **Three notations share one value model.** The NILData implementation is
  already shared between compiler, interpreter, JIT and native routes; this
  reuses it rather than adding a fourth parser to keep in agreement.
- **Executing a document's code is opt-in and attributable**, never a side
  effect of reading, cloning or building it.
- **This is a notation, not a safety boundary.** Declaring a limit in a block
  does not enforce it; the executor does, and its sandboxing is a separate
  piece of work with its own record. Until that exists, execution should be
  treated as running untrusted code, because that is what it is.
- Markdown documents are not NILMarkup. Conversion is mechanical for prose and
  cannot be mechanical for the constructs Markdown never had.

## Open questions

1. **Where results are stored.** In the document, as written here, or beside it
   in a sidecar. In-document keeps the artifact self-contained and reviewable;
   a sidecar keeps prose diffs clean. This record assumes in-document and the
   question is not settled.
2. **Diagrams.** A `figure` references an image. Whether a diagram is *authored*
   in the notation, as a block describing nodes and edges, or only referenced
   as a built asset, is unresolved and is the larger half of the graphics gap.
3. **Reference and numbering.** Figures need stable identifiers to be cited from
   prose; whether numbering is authored or assigned at render time is open.
4. **The executor itself**, including its sandbox, is deliberately out of scope
   here and needs its own record before any execution ships.
6. **Whether NILData should gain `begin text`.** This record assumed it had the
   form; it does not, and the reader works around that by lifting literals and
   re-encoding them. The workaround is small and keeps one value model, but it
   does mean a literal's *spelling* is nilmarkup's business while its *value*
   is NILData's, which is one more seam than the "one implementation to get
   right" decision wanted. Giving NILData the form would remove the seam and
   would change NIL-0017's notation, so it needs that record's agreement.
7. **Whether an unknown block should be refused.** The reader refuses one,
   because rendering it as prose would silently turn structure into text. That
   makes every future block kind a breaking change for documents that use it,
   which is the usual cost of a closed set and is worth stating rather than
   discovering.
5. **Whether shell belongs in the starting language set.** Found by writing the
   first document in this notation: the commonest thing a document does is show
   a tool's own output, and a tool is invoked as a command, which NIL and
   Python do not cover. Adding shell makes the feature immediately useful for
   documentation and makes the executor's sandboxing problem considerably
   harder, since a shell command is an arbitrary process by definition. The
   starting set stays NIL and Python in this record; the question is whether
   that set is useful enough to be worth implementing first.

## Alternatives

- **Keep Markdown and add conventions.** Zero implementation cost, and it was
  rejected because conventions do not render: every consumer would still invent
  its own handling of figures and output, which is the current situation.
- **Execute at render time.** The convenient design, and the reason this record
  exists. Rejected because it makes reading a document an execution event and
  breaks NILData's guarantee for every consumer of the pipeline.
- **A general template language for documents.** NILHTML already exists for
  pages; prose documents do not need interpolation, and giving them a template
  language reintroduces evaluation-on-load through a different door.
- **Adopt an existing extended Markdown**, such as MyST or Quarto, both of which
  solve the figure and executable-output problems. Rejected because both execute
  at build time by design, and because the framework's notations are meant to
  share one value model and one implementation.

8. **Whether a block header needs a sigil.** This record describes a block as
   a name at column 0, closed by the same name. Converting a real page found
   the ambiguity that leaves: **prose wraps**, and a continuation line whose
   first word happens to be `run` or `figure` is, by that description, a block
   header. In this repository's own standards pages, a paragraph reading

       Put the cheap check first: a tripwire that fails loudly, an
       instrumented self-check, a small probe
       run against the real thing.

   failed to parse, because the author's text editor broke the line before the
   word "run". Where a paragraph wraps decided whether the document was valid.

   The reader now resolves it without a sigil: a known block word opens a
   block only when the document closes it by name, or when indented fields
   follow it. The second arm is what keeps an *unclosed* block an error rather
   than silent prose, and it rests on a block having fields. A legal block
   with no fields at all and no closer is still indistinguishable from prose,
   and the reader treats it as prose, because nothing in the document says
   otherwise.

   A sigil on the header -- some mark no prose line would start with -- would
   remove the ambiguity outright rather than inferring past it. Against that:
   every mark costs the plainness the notation is for, and the inference has
   so far cost nothing on real documents. Worth deciding before the dialect is
   fixed, because it is not a change that can be made later without breaking
   every document.

9. **Whether the dialect needs a block for tabular data.** NILMarkup 1 has
   prose, `figure`, `run` and `result`, and nothing for a table. The case that
   exposed it is this template's company roster: it is the canonical list of
   people and the roles they are credited under, every project's
   `contributors.md` is supposed to render from it, and it is three Markdown
   tables that no tool can read. Converting the page to NILMarkup left them as
   prose, so the conversion bought a single source of truth for the words and
   nothing at all for the data -- the part a tool actually needs.

   The shape is already in the notation. A `run` block carries a NILData field
   body, and so would a `data` block; the reader parses those bodies today.
   The question is not how, it is whether the dialect should own rendering a
   table, or whether tabular data belongs in a NILData document beside the
   page with the page citing it.

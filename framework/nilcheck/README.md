# nilcheck

Formatting, analysis and secret scanning for NIL source trees. Written in Ny
and Matrix, which is also the point: it is the first framework tool written in
the languages the framework ships, and it crosses between them.

## What it does today

Run it on a file or a directory. A directory is walked for `.ny` and `.matrix`
sources, skipping build output and vendored trees.

```sh
nilcheck src/
nilcheck --fix src/
nilcheck --format=ci --profile=profiles/ci.nildata src/
```

Exit status is the CI contract:

| Status | Meaning |
| --- | --- |
| 0 | clean, or only findings below the failing level |
| 1 | at least one finding at or above the failing level |
| 2 | the invocation or the profile was wrong |

A tool that exits 0 when it could not read its own profile passes CI by failing
to run, so every bad-profile case is status 2 and says which key was wrong.

### Formatting rules, with `--fix`

`style.tab-indent`, `style.trailing-whitespace`, `style.final-newline`,
`style.carriage-return`, `style.byte-order-mark`, `style.line-length`.

Every one of these is mechanical: it is about bytes, not meaning. That is a
line the formatter does not cross, because it is what makes `--fix` something
you can trust rather than something you have to review. Only leading
whitespace is rewritten, so a tab used for alignment inside a line, or inside a
string literal, is left exactly where it is.

Check and fix must agree: a file that `--fix` has rewritten passes its own
check. That is verified, not assumed.

### Secret scanning

`secret.github-token`, `secret.github-app-token`,
`secret.github-fine-grained-token`, `secret.aws-access-key`,
`secret.slack-token`, `secret.private-key`, `secret.json-web-token`,
`secret.url-credentials`, `secret.assigned-credential`.

Every rule is declared as prose rather than written as a regular expression
string, and the compiler validates the declaration. A secret-detection rule is
a security control, and a control nobody can review is a control nobody has
reviewed. Read `src/secrets.ny` and you can see what each rule looks for.

The rules over-report where they must choose. `password = "hunter2"` and
`password = "{{ vault }}"` are indistinguishable to a pattern and only one is
safe, so a human decides. Suppress one rule on one line:

```ny
const sample = "ghp_example"  # nilcheck:allow secret.github-token
```

A bare `nilcheck:allow` suppresses every rule on that line. Suppression is per
line and never per file, because a file-wide switch is how a scanner stops
being read.

## Profiles

A profile is NILData, with the same `schema is` discipline as
`nil.project.v1`. Absent keys fall back to the house defaults, so a profile
says only what it changes. A key that is present but the wrong shape is an
error rather than a fallback.

```
nildata 1
object
  schema is "nilcheck.profile.v1"
  name is "nil-ny"
  style is an object
    indentWidth is 4
    maxLineLength is 100
    allowTabIndent is false
    requireFinalNewline is true
    allowTrailingWhitespace is false
    allowCarriageReturn is false
  end object
  rules is an object
    disabled is an array
      item is "style.line-length"
    end array
  end object
end object
```

Shipped profiles are in `profiles/`: `nil-ny`, `nil-matrix`, `house-c`,
`house-rust` and `ci`. The three house profiles currently carry the same
mechanical settings because the rules implemented so far are
language-independent; they exist as separate files so that the
language-specific rules below land in the right place rather than needing the
profiles invented at that point.

**Every key in a shipped profile is a key the tool honours.** Nothing here is
aspirational. The settings a profile cannot yet express are listed below
instead, because a profile carrying a key that is silently ignored is worse
than one that does not carry it.

## Not yet implemented

These need a parser rather than a line scanner, and are deliberately absent
rather than present and ignored:

- Brace placement, including the house's modified K&R for C-family source.
- Naming rules, including snake_case for project-defined identifiers.
- Import ordering and unused-import removal.
- Package scanning for dependency advisories.
- Cross-file analytics and dead-code detection.

`--fix` will not grow to cover anything in that list without a review step. A
mechanical fix can be trusted because it cannot change meaning; a structural
one cannot.

## Building

```sh
scripts/build.sh                 # interpreted, bundled executable -- works
scripts/build.sh --native        # through the LLVM backend -- currently fails
```

The interpreted route is the primary one and is what this tool ships as.

**The native route does not currently build**, and that is a backend
limitation rather than something wrong here:

```
[NativeCodegen] native struct schema 'nil::std::collections::vec<...::Finding>'
field 'items' of type 'array<...::Finding>' has an unsupported native handle
layout
```

`vec<T>` does not lower when `T` is a struct -- any struct, not just a Matrix
record; a two-field Ny struct fails identically. A tool whose main data path is
"a list of findings" meets that immediately. Filed as NIL-0032.

Two places where this tool *did* reshape itself rather than wait, because the
cost was nil:

- A profile's disabled-rule list is one space-delimited `text` rather than a
  `vec<text>`. A rule id contains no spaces, so nothing is lost.
- The path arguments are re-read from argv where they are needed instead of
  being held in the options record. A path *can* contain a space, so the
  delimited trick would have been wrong there.

The reporting pipeline is not reshaped. Flattening findings into parallel
arrays would cost the compiler's checking that the columns agree, to satisfy a
limitation that is expected to lift.

Run interpreted, the interpreter wants its own arguments terminated first:

```sh
nilcheck -- --fix src/
```

Natively compiled there is no separator:

```sh
nilcheck --fix src/
```

That difference is the interpreter's argument convention, not a flag of this
tool.

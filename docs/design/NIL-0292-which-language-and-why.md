# NIL-0292: Which language, and why

**Status** Decided December 30, 2026. The export described in *Reading it back*
is **not built**.

## Problem

NIL carries three source languages — Ny, Matrix and Hivemind — and nothing
written down says which to reach for. The absence has a default, and the
default is wrong: a human picks the language they read most comfortably, which
optimises for the part of the work that is shrinking.

Most code is now written by an agent. The constraint that shaped language
choice — a person typing and reading every line — is no longer the common case,
and a language chosen for that case is being chosen for the exception.

## What each language is for

| language | for | how often |
| --- | --- | --- |
| **Ny** | a human writing and reading directly | some projects require it; not many |
| **Matrix** | the middle ground, readable by a person and writable by an agent | the usual choice |
| **Hivemind** | an agent writing, editing and measuring code | preferred for most new work |

Hivemind is built **for agents**, more so than Matrix is. A module is a stream
of declarations and a function holds a graph of numbered operations, so the
unit of work is one value, one call, one diagnostic — the thing an agent
actually operates on. An agent can ask who uses a value, read a compact slice
of a live frame, or insert a computation on one input **without reconstructing
the surrounding source**. In a text language that same edit is a rewrite of a
region and a re-read of everything around it.

## Decision

**New work is a mix of Matrix and Hivemind, defaulting to Hivemind.** Matrix is
chosen where a person genuinely needs to interface with the code. Ny is chosen
where a project requires it. All three call each other, which is what makes the
default safe: picking one is not a commitment for the rest of the program.

This is a decision about what to reach for first. It retires nothing — see
*Nothing is retired* below.

## The cross-calling is measured, not asserted

The Stillwater scene is **one program in three languages**, and it was built and
run on 2026-12-30 to check this record rather than to illustrate it:

```
contours.hvb  fold.hvb  landscape.hvb  main.hvb      Hivemind
erosion.matrix                                        Matrix
relief.ny     waves.ny                                Ny
```

It compiles, runs, renders a verified frame, and accepts a **hot graph edit in
the live VM** — instructions 119,534,140 → 113,924,764 across 45 operations,
same process, allocation unchanged, with the rendered image byte-identical to
its reference. A Matrix function (`erosion::path_distance`) and a Hivemind
graph node are both addressable in that one VM.

One debugger reaches either representation:

```
probe("app.hvb", "main", 5)              a Hivemind graph node
probe("app.hvb", source="math.ny", line=12)   an Ny source line
```

That is the power of NIL stated concretely: one checker, one import resolver,
one VM, one debugger, one native backend, three surfaces onto them.

## Reading it back — not built

The objection to defaulting to a binary source form is that a person cannot
read it. That objection has an answer, and the answer is a feature rather than
a compromise: **export a `.hvb` to Matrix or Ny**.

The shared pipeline is what permits it — the graph is checked by the same
checker that checks text, so emitting text from it is a rendering problem, not
a reconstruction. When a person wants to read something, it can be exported on
demand; being unable to read the stored form is therefore not a reason to avoid
storing it.

**This does not exist today.** There is no `unparse`, no `to_source`, no
emitter anywhere in `hive/` or `nilcompiler/`; `hive.author.show` and
`format_text` print runtime values, not source. Until the export is built,
choosing Hivemind does mean choosing a form a person reads through tooling
rather than directly, and this record should not be read as pretending
otherwise.

## Consequences

- An agent writing new code reaches for Hivemind first and Matrix where a human
  interface matters.
- The export above becomes load-bearing the moment the default is taken
  seriously, so it is the next thing to build rather than an eventual nicety.
- Tooling that assumes source is text — review, diff, search — meets a graph
  more often, and should be measured against one before the default spreads
  further.

## Nothing is retired

Ny is not deprecated and neither is Matrix. A language chosen less often is not
a language that failed; this records what to reach for first, at this point, for
this mix of authors. The one thing that has changed is who writes most of the
code.

## Verification

In Stillwater, set `NIL_SDK` to the matching SDK and run
`python3 -IB tools/verify_live.py --writer --djinn --production --native`.
Confirm all six cross-language call directions, then compare the original,
per-pixel and restored frames with the corresponding native renders.
The VM process should stay the same through both edits.

# NIL-0185: Name the Goblin lexer's escape byte explicitly

- **Status:** Implemented
- **Scope:** `exec-nilf-goblin`, mounted at `goblin/`

## Context

Matrix reserves `escape`. Using it as a local name in the Goblin string
scanner raised `MX0101` before the lexer or its tests could run.

## Decision

Use `escape-code` for the numeric byte following a backslash. The
[lexer](../../goblin/src/goblin/lexer.matrix) uses the same value for decoding,
checking the permitted escape set and reporting unknown escapes.
The Goblin grammar, diagnostics and decoded values stay unchanged.

## Verification

The manifest check and bundled build pass. The standalone build and
all 86 lexer and parser checks pass. Both sample scripts pass `check`,
`form` and `tokens` using the interpreter.

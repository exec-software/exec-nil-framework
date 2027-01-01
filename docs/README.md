# NIL Framework documentation

NIL Framework provides the shared compiler, runtime, library, and developer
tools for Ny and Matrix. Both languages compile to NIL and use the same VM
and native backends.

This documentation covers the 1.0 release and explicitly identified
experiments. The [v1 release profile](release/v1-profile.md) defines the candidate's
supported host and feature boundary. Some design pages describe future work;
they do not extend that profile. Report disagreements between the reference,
command-line help, and executable tests as bugs.

## Start here

- [Platform support](platform-support.md) — recorded Linux, Windows and macOS
  development coverage, checkpoint support, and remaining qualification work.
- [v1 release profile](release/v1-profile.md) — supported scope, installation,
  compatibility boundaries, and publication gates.
- [Getting started](getting-started/index.md) — build the SDK, compile a minimal
  program, and run NIL in `nilinterpreter`.
- [Tool reference](tools/index.md) — current command lines and explicit prototype
  boundaries.
- [Projects and analysis](tools/projects.md) — one configuration for checking,
  VM/native builds, running and live editor analysis.
- [Packages](tools/packages.md) — source packages from git, locked by commit
  and checked by digest.
- [Developer tooling](developer-tooling.md) — current editor support and the
  sequence toward shared workspace semantics.
- [Platform behavior](platform-behavior.md) — line endings, path separators, and
  the host differences the framework cannot reconcile.
- [Standard-library status](standard-library/index.md) — layout, maturity, and
  what is deliberately outside the core library.
- [NILData](standard-library/nildata.md) — structured data, JSON interchange and explicit NyData migration.
- [Tests beside code](tools/testing.md) — co-located suites, inline checks and VM/native execution.
- [The terminal](standard-library/terminal.md) — measuring the window, raw mode,
  and reading a key before Return. POSIX only.
- [HTTP client](standard-library/http-client.md) — requests and answers over the
  standard library's sockets, with declared, chunked and streamed bodies.
- [Desktop UI](standard-library/ui.md) — Matrix windows, layouts, controls and typed events.
- [Games](standard-library/game.md) — drawing, input and sound, from one source.
- [Examples](../examples/README.md) — small examples tied to repository fixtures.
- [Matrix](../matrix/README.md) — prose-oriented frontend, syntax, and examples.
- [Ny](../ny/README.md) — systems-language frontend and reference entry point.

## Language reference

The reference describes Ny syntax and direction. Coverage varies by feature;
do not assume every documented combination is accepted by every backend yet.

- [Lexical structure](language-reference/lexical-structure.md)
- [Types](language-reference/types.md)
- [Classes and polymorphism](language-reference/classes.md)
- [Expressions](language-reference/expressions.md)
- [Statements](language-reference/statements.md)
- [Switch statements and expressions](language-reference/switch.md)
- [Faults and cleanup](language-reference/faults.md)
- [Functions](language-reference/functions.md)
- [Effect limits on scalar functions](language-reference/effects.md)
- [Compile-time properties in Ny and Matrix](language-reference/properties.md)
- [Record, replay and compare proofs](tools/proof-records.md)
- [Annotations](language-reference/annotations.md)
- [Modules](language-reference/modules.md)
- [Traits](language-reference/traits.md)

## Architecture and design

- [Advanced implementation topics](advanced/index.md)
- [Freestanding native targets](advanced/freestanding-targets.md) — the contract
  a target with no C library links against: the entry, the runtime hooks, who
  owns memory, and what is not qualified.
- [Design documents](design/README.md)
- [NIL-0006: AI control module](design/NIL-0006-ai-module.md)
- [nypm package-manager proposal](design/nypm.md)

## Source map

The canonical component directories are directly under the project root: `nilcompiler`, `nilinterpreter`,
`nildebugger`, `nillsp`, `nilstd`, `nilaix`, `nilassembler`, `nillinker`,
`nilschema`, `nilagent`, `nilbuild`, `niltest`, `nilprofile`, and `aperture`.
The [Clang companion driver](tools/index.md#nilcc) lives in `framework/nilcc`.
Shared tooling utilities live in `common`.
First-party package experiments live under
`packages`.

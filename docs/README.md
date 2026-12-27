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

- [Source units](source-units.md) and [Djinn](djinn.md) cover component ownership, checkout, testing and packaging.

- [Platform support](platform-support.md) — recorded Linux, Windows and macOS
  development coverage, checkpoint support, and remaining qualification work.
- [v1 release profile](release/v1-profile.md) — supported scope, installation,
  compatibility boundaries, and publication gates.
- [Getting started](getting-started/index.md) — build the SDK, compile a minimal
  program, and run NIL in `nilinterpreter`.
- [Tool reference](tools/index.md) — current command lines and explicit prototype
  boundaries.
- [Projects and analysis](https://github.com/exec-software/exec-nilf-build/blob/main/docs/tools/projects.md) — one configuration for checking,
  VM/native builds, running and live editor analysis.
- [Packages](https://github.com/exec-software/exec-nilf-build/blob/main/docs/tools/packages.md) — source packages from git, locked by commit
  and checked by digest.
- [Compiler analysis and reflection](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/analysis-api.md) — diagnostics, source navigation,
  completion and workspace snapshots.
- [Developer tooling](developer-tooling.md) — current editor support and the
  sequence toward shared workspace semantics.
- [Platform behavior](platform-behavior.md) — line endings, path separators, and
  the host differences the framework cannot reconcile.
- [Standard-library status](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/index.md) — layout, maturity, and
  what is deliberately outside the core library.
- [NILData](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/nildata.md) — structured data, JSON interchange and explicit NyData migration.
- [Tests beside code](https://github.com/exec-software/exec-nilf-test/blob/main/docs/tools/testing.md) — co-located suites, inline checks and VM/native execution.
- [The terminal](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/terminal.md) — measuring the window, raw mode,
  and reading a key before Return. POSIX only.
- [HTTP client](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/http-client.md) — requests and answers over the
  standard library's sockets, with declared, chunked and streamed bodies.
- [Desktop UI](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/ui.md) — Matrix windows, layouts, controls and typed events.
- [Games](https://github.com/exec-software/exec-nilf-std/blob/main/docs/standard-library/game.md) — drawing, input and sound, from one source.
- [Examples](../examples/README.md) — small examples tied to repository fixtures.
- [Matrix](../matrix/README.md) — prose-oriented frontend, syntax, and examples.
- [Ny](../ny/README.md) — systems-language frontend and reference entry point.

## Language reference

The reference describes Ny syntax and direction. Coverage varies by feature;
do not assume every documented combination is accepted by every backend yet.

- [Lexical structure](language-reference/lexical-structure.md)
- [Types](language-reference/types.md)
- [Tuples](language-reference/tuples.md)
- [Classes and polymorphism](language-reference/classes.md)
- [Expressions](language-reference/expressions.md)
- [Statements](language-reference/statements.md)
- [Switch statements and expressions](language-reference/switch.md)
- [Faults and cleanup](language-reference/faults.md)
- [Functions](language-reference/functions.md)
- [Effect limits on scalar functions](language-reference/effects.md)
- [Compile-time properties in Ny and Matrix](language-reference/properties.md)
- [Record, replay and compare proofs](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/tools/proof-records.md)
- [Annotations](language-reference/annotations.md)
- [Modules](language-reference/modules.md)
- [Traits](language-reference/traits.md)

## Architecture and design

- [Advanced implementation topics](advanced/index.md)
- [Freestanding native targets](https://github.com/exec-software/exec-nilf-runtime-freestanding/blob/main/docs/advanced/freestanding-targets.md) — the contract
  a target with no C library links against: the entry, the runtime hooks, who
  owns memory, and what is not qualified.
- [Design documents](design/README.md)
- [NIL-0006: AI control module](design/NIL-0006-ai-module.md)
- [nypm package-manager proposal](https://github.com/exec-software/exec-nilf-build/blob/main/docs/design/nypm.md)

## Source map

The framework pins each component to a specific revision. A
[recursive checkout](getting-started/index.md#check-out-the-framework)
puts the components at the paths used by the build, examples and tests.
The SDK manual uses the guides from those same revisions. On GitHub, each
guide links to the current version in its component repository.

| Area | Source directories |
| --- | --- |
| Compiler and native tools | [`nilcompiler`](https://github.com/exec-software/exec-nilf-compiler), [`nilassembler`](https://github.com/exec-software/exec-nilf-assembler), [`nillinker`](https://github.com/exec-software/exec-nilf-linker), [`nilruntime-freestanding`](https://github.com/exec-software/exec-nilf-runtime-freestanding) |
| Execution and debugging | [`nilinterpreter`](https://github.com/exec-software/exec-nilf-interpreter), [`nildebugger`](https://github.com/exec-software/exec-nilf-debugger), [`nilagent`](https://github.com/exec-software/exec-nilf-agent) |
| Projects and tests | [`nilbuild`](https://github.com/exec-software/exec-nilf-build), [`niltest`](https://github.com/exec-software/exec-nilf-test), [`framework/nilcheck`](https://github.com/exec-software/exec-nilf-check) |
| Libraries | [`nilstd`](https://github.com/exec-software/exec-nilf-std), [`nilaix`](https://github.com/exec-software/exec-nilf-aix) |
| Editors and schemas | [`nillsp`](https://github.com/exec-software/exec-nilf-lsp), [`vscode`](https://github.com/exec-software/exec-nilf-vscode), [`nilschema`](https://github.com/exec-software/exec-nilf-schema) |
| Applications and installation | [`aperture`](https://github.com/exec-software/exec-nilf-aperture), [`goblin`](https://github.com/exec-software/exec-nilf-goblin), [`sdkinstaller`](https://github.com/exec-software/exec-nilf-sdk-installer) |

The framework repository contains the Ny and Matrix front ends, shared
utilities in `common`, the examples, package experiments in `packages`
and the integration tests.

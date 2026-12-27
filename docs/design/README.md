# NIL Framework design records

Design records describe the shared framework and its Ny and Matrix front ends.
A design document is not evidence that its command, protocol, or package ships.
Each record states its implementation status and distinguishes current source
paths from future work.

The [platform support matrix](../platform-support.md) records current development
evidence. Historical design rationale remains in each record; an implemented
feature does not by itself qualify every platform or a release package.

## Identifier conventions

| Prefix | Scope |
| --- | --- |
| `NIL-` | Shared compiler, intermediate language, runtime, library, tools, and release contracts |
| `NY-` | Ny-specific syntax and language decisions |
| `MAT-` | Matrix-specific syntax and language decisions |

Assign an unused number within the appropriate prefix. Framework records use
four digits; retained Ny feature references keep their original three-digit
numbers. The identifier belongs in a record's filename, title, and references.
An implementation in shared code does not by itself change the scope of an
older language decision. Matrix's numbered discussion lists are local lists,
not assigned architecture identifiers.

## Framework records

| Identifier | Record | Status |
| --- | --- | --- |
| NIL-0001 | [Production applications are executable conformance specifications](../../notebook/decisions/NIL-0001-production-apps-are-conformance.md) | Accepted |
| NIL-0002 | [`nilinterpreter` is the runtime command](../../notebook/decisions/NIL-0002-nilinterpreter-is-the-runtime-command.md) | Implemented |
| NIL-0003 | [Serialized NIL is a toolchain boundary](../../notebook/decisions/NIL-0003-serialized-nil-is-a-toolchain-boundary.md) | Implemented as a preview |
| NIL-0004 | [Debugger state belongs to the VM](../../notebook/decisions/NIL-0004-debugger-state-belongs-to-the-vm.md) | Implemented as a preview |
| NIL-0005 | [Generated non-void fallthrough is explicit](../../notebook/decisions/NIL-0005-generated-nonvoid-fallthrough-is-explicit.md) | Implemented and verified |
| NIL-0006 | [Opt-in AI control for NIL programs](NIL-0006-ai-module.md) | Implemented local Windows/Unix control, VM inspection and restricted same-process execution checkpoints; code hot reload remains unsupported |
| NIL-0007 | [Integer literal widths and range validation](NIL-0007-integer-literal-widths.md) | Implemented |
| NIL-0008 | [Shared project context and default analysis](NIL-0008-project-tooling.md) | Implemented initial local-project profile |
| NIL-0009 | [Workspace source snapshots for analysis](NIL-0009-workspace-analysis.md) | Implemented initial source-overlay contract |
| NIL-0010 | [Compiler bindings for source navigation](NIL-0010-semantic-source-index.md) | Implemented initial partial source index and definition navigation |
| NIL-0011 | [Completion queries at checked lexical scopes](NIL-0011-completion-queries.md) | Implemented initial value-identifier completion query |
| NIL-0012 | [Signature queries at resolved calls](NIL-0012-signature-queries.md) | Implemented initial source-backed call signatures |
| NIL-0013 | [Project-scoped references and transactional rename](NIL-0013-project-semantic-editing.md) | Proposed |
| NIL-0014 | [Explicit formatted text with original expression locations](NIL-0014-formatted-text.md) | Implemented initial scalar/text profile |
| NIL-0015 | [Structural tuples](NIL-0015-structural-tuples.md) | Implemented nonempty typed values and local destructuring |
| NIL-0016 | [Shared text patterns and collected queries](NIL-0016-patterns-and-queries.md) | Implemented initial byte-pattern and eager array-query profiles |
| NIL-0017 | [Versioned NILData and one shared value model](NIL-0017-nildata.md) | Implemented initial bounded document profile |
| NIL-0019 | [Explicit binding-reference parameters](NIL-0019-binding-reference-parameters.md) | Accepted; initial scalar/text implementation |
| NIL-0020 | [Declaration annotations as shared metadata](NIL-0020-declaration-annotations.md) | Accepted; initial scalar metadata profile |
| NIL-0021 | [Switch statements and expressions with automatic fallthrough](NIL-0021-fallthrough-switch.md) | Accepted; initial literal and payload-free enum selector profile |
| NIL-0022 | [Incremental project builds and NILData configuration](https://github.com/exec-software/exec-nilf-build/blob/main/docs/design/NIL-0022-incremental-project-builds.md) | Implemented initial local project graph and target scheduling profile |
| NIL-0023 | [Dynamic values and Boolean vocabulary](NIL-0023-dynamic-values-and-booleans.md) | Implemented |
| NIL-0024 | [Tests alongside source](https://github.com/exec-software/exec-nilf-test/blob/main/docs/design/NIL-0024-colocated-testing.md) | Implemented initial unit/integration profile |
| NIL-0025 | [Matrix desktop UI](https://github.com/exec-software/exec-nilf-std/blob/main/docs/design/NIL-0025-matrix-desktop-ui.md) | Implemented GTK4 on Linux, Win32 on Windows and AppKit on Intel/Apple Silicon macOS; release qualification remains separate |
| NIL-0026 | [Evolving the language without breaking what is written](NIL-0026-language-evolution.md) | Editions implemented in the project manifest |
| NIL-0027 | [Multiline formatted text and structured markup literals](NIL-0027-structured-markup.md) | Implemented initial multiline text and structural markup profile for Ny and Matrix; installed SDK evidence is recorded separately |
| NIL-0028 | [Durable publication and context-owned file locks](https://github.com/exec-software/exec-nilf-std/blob/main/docs/design/NIL-0028-durable-files-and-locks.md) | Implemented POSIX and Windows providers; local-NTFS Windows source and installed development checks pass; stable-release qualification separate |
| NIL-0029 | [Private directory creation, metadata verdicts, and content digests](https://github.com/exec-software/exec-nilf-std/blob/main/docs/design/NIL-0029-private-entries-and-digests.md) | Implemented POSIX ownership/mode and Windows owner-ACL profiles, with a portable digest; Windows source and installed development checks pass |
| NIL-0030 | [Reading a line without faulting at end of input](https://github.com/exec-software/exec-nilf-std/blob/main/docs/design/NIL-0030-end-of-input.md) | Implemented additive surface on every execution route; installed/release SDK qualification separate |
| NIL-0031 | [Games](https://github.com/exec-software/exec-nilf-std/blob/main/docs/design/NIL-0031-games.md) | Implemented for Linux and Windows; installed/release SDK qualification separate |
| NIL-0032 | [Source packages](https://github.com/exec-software/exec-nilf-build/blob/main/docs/design/NIL-0032-source-packages.md) | Implemented in `nilbuild` for source packages; native package artifacts are future work |
| NIL-0033 | [Checked function properties](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/design/NIL-0033-checked-properties.md) | Implemented for scalar Ny and Matrix functions in compilers built with Z3 |
| NIL-0034 | [A vector field whose element is not a scalar, on the native route](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/design/NIL-0034-native-vectors-of-structs.md) | Proposed; nothing shipped |
| NIL-0035 | [Disambiguating a name two modules both export](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/design/NIL-0035-disambiguating-imported-names.md) | Proposed; nothing shipped |
| NIL-0036 | [A multi-payload variant binds a tuple that cannot be read](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/design/NIL-0036-multi-payload-variant-patterns.md) | Proposed; nothing shipped |
| NIL-0037 | [NILMarkup, and rendering that never executes](NIL-0037-nilmarkup.md) | Proposed. The standard library can parse and render text. Execution and HTML rendering remain open. |
| NIL-0038 | [The terminal below the console](https://github.com/exec-software/exec-nilf-std/blob/main/docs/design/NIL-0038-the-terminal-below-the-console.md) | Implemented for POSIX, interpreter-backed; refused on Windows and the refusal names itself |
| NIL-0093 | [Executable context is artifact self-description](https://github.com/exec-software/exec-nilf-compiler/blob/main/docs/design/NIL-0093-executable-context.md) | Implemented within the documented inspection profile |
| NIL-0181 | [Version framework source units](NIL-0181-version-framework-source-units.md) | Implemented for source integration |
| NIL-0182 | [Public source snapshots](NIL-0182-public-source-snapshots.md) | Implemented for the first source units |
| NIL-0183 | [Experimental HTTP server defaults](https://github.com/exec-software/exec-nilf-std/blob/main/docs/design/NIL-0183-default-the-experimental-http-server-to-loopback.md) | Implemented in the standard library |
| NIL-0184 | [Scalar cast routes](NIL-0184-qualify-scalar-cast-routes.md) | Verified for the interpreter |
| NIL-0185 | [Goblin lexer identifiers](https://github.com/exec-software/exec-nilf-goblin/blob/main/docs/design/NIL-0185-lexer-escape-byte.md) | Implemented in the Goblin lexer |
| NIL-0186 | [Framework repository addresses](NIL-0186-framework-repository-addresses.md) | Implemented in SDK documentation and replay checks |

## Retained Ny feature references

These identifiers already appeared in implementation comments. Their original
standalone records are not in this repository; the links identify the code
that retains each reference. They do not expand the supported release profile.

| Identifier | Subject | Implementation |
| --- | --- | --- |
| NY-001 | Scalar annotations and return-boundary lowering | [Code generator](https://github.com/exec-software/exec-nilf-compiler/blob/main/src/codegen.cpp) |
| NY-002 | Method dispatch from declared types when checking is disabled | [Code generator](https://github.com/exec-software/exec-nilf-compiler/blob/main/src/codegen.cpp) |
| NY-003 | Floating-point text formatting | [VM](https://github.com/exec-software/exec-nilf-compiler/blob/main/src/vm.cpp) |
| NY-020 | Iterator protocol for `for-in` loops | [VM](https://github.com/exec-software/exec-nilf-compiler/blob/main/src/vm.cpp) |
| NY-050 | Constant declarations | [Parser](https://github.com/exec-software/exec-nilf-compiler/blob/main/src/parser.cpp), [AST](https://github.com/exec-software/exec-nilf-compiler/blob/main/src/ast.hpp) |

## Other design work

- [Matrix design and status](../../matrix/README.md), including the current
  [front-end plan](../../matrix/docs/front-end-plan.md).
- [nypm package-manager proposal](https://github.com/exec-software/exec-nilf-build/blob/main/docs/design/nypm.md); no `nypm` command is built. `nilbuild` implements its first three milestones as [source packages](https://github.com/exec-software/exec-nilf-build/blob/main/docs/design/NIL-0032-source-packages.md).
- [Research notebook](../../notebook/README.md) for dated implementation evidence
  and proposals that have not been assigned architecture identifiers.

## Identifier migration

The public framework naming pass on 2026-10-16 made these changes. Old spellings
appear only in this crosswalk so that earlier development notes remain traceable.

| Previous reference | Current reference |
| --- | --- |
| `NYD-0001` | `NIL-0001` |
| `Decision 0002` through `Decision 0005` | `NIL-0002` through `NIL-0005` |
| `NYG-002` | `NIL-0006` (avoids a collision with the runtime-command record) |
| `ADR 0093` | `NIL-0093` |
| `NYL-001`, `NYL-002`, `NYL-003`, `NYL-020`, `NYL-050` | `NY-001`, `NY-002`, `NY-003`, `NY-020`, `NY-050` |

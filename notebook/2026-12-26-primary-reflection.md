# Reflection for a single source unit

A package tool needs to describe one module inside a much larger compilation.
Two copies of the same source and imports returned different declaration
counts. Each reflected declaration includes its source path. A longer
checkout prefix exhausted the 1 MiB metadata allowance partway through a
dependency, even though the target module was small.

Use `nilcompiler --analyze --reflection-primary` when the unit itself is the
object of inspection. Apply the selection to canonical source identities
before assigning IDs or reserving space. IDs, parent links and annotation
owners then refer to one snapshot. Textual includes belong to the expanded
unit. Keep the complete dependency walk, diagnostics and editor bindings.

The [analysis API](../docs/analysis-api.md#primary-source-reflection) defines
the scope marker and completeness checks. Keep the ordinary all-unit mode
for clients that need the whole program. An omitted import in primary mode
is intentional. A truncated result is incomplete in either mode. Preserve
that distinction in documentation generators and package checks.

The regression loads a small annotated entry beside a large imported type.
Both Ny and Matrix should return the complete entry while the default report
shows truncation. Swapping in an invalid dependency must still fail analysis.
A second test compares the semantic index of a four-file editor workspace
with and without the selection.

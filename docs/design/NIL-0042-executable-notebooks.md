# NIL-0042 · Executable notebooks and linked notes

**Status** Optional SDK companion. Linux development checks cover real kernels
and the browser extension. Other hosts require independent qualification.
[NIL-0043](NIL-0043-live-notebook-state.md) supersedes the original per-cell
state model described below for ordinary Ny and Matrix cells in 0.2.

## Context

A research notebook needs code, results and explanations that can be rerun.
A Markdown vault connects ideas well but lacks live execution. Reimplementing
a notebook editor would also require a file format, kernel lifecycle, rich
display support and a way to exchange results with Python.

## Decision

Use JupyterLab, the standard IPython kernel and the nbformat 4 file format.
A dedicated kernelspec loads the Ny, Matrix and textual NIL cell magics.
The toolbar writes those same magics into ordinary code cells. Any Jupyter
client with the kernel can execute the saved file without our sidebar.

Invoke the SDK compiler directly with loose NIL output and run that output
in the strict interpreter. Keep only explicitly named declaration blocks
per language. Compile a replacement before recording it. Each executable
cell starts a fresh VM. Python variables, explicit string arguments and
captured output carry data between cells. Running one calculation must not
repeat a previous cell's effects.

The linked-notes panel uses the Jupyter contents service on request. It
indexes saved Markdown and Markdown cells, resolves links and aliases, and
shows backlinks. The index is local to the current page. No vault is copied,
converted or edited during indexing.

Include an installable source archive with the SDK manual. The archive
contains a fixed list of source files, notices, tests and tutorial materials.
It is sealed with the rest of the SDK payload. The SDK build needs no Python
package downloads or Node installation. A separate wheel build compiles the
frontend and installs the kernelspec and prebuilt Lab extension together.

## Tradeoffs

The kernel retains Python objects and named source declarations. NIL heap
objects, mutable locals and input streams do not persist. Each run pays
compiler and VM startup costs. Text arguments and output avoid an additional
object serialization protocol. A new runtime protocol would be needed for
full live NIL object identity. Building the source kit requires Node and npm.
Notebook code executes as the user, even with output and time limits.

## Verification

Build the SDK manual, install its notebook archive into a fresh Python
environment, and run the [tutorial](../tools/nilnotebook.md). Run the
Python and Node tests from the extracted kit. Verify a definition survives
a failed replacement, a cell error reaches the Jupyter client, and a saved
notebook reopens with rich output. In JupyterLab, change a cell's language,
index the demo workspace, follow the link to Field notes and return via its
backlink. Refresh after saving a changed tag.

# nilnotebook

Start with a Python list of screen sizes. Pass the sizes to Ny to compute the
memory needed for two frames, set a budget in Matrix, then display the result
as a Python table. The included notebook runs this experiment in five code
cells.

## Install and open

Use the [nilnotebook installation kit](../../nilnotebook/README.md).
The compiled SDK manual links to the local ZIP. The repository links to the
source directory. Building it requires Python 3.11 or later, Node.js 22.12
or later, npm and access to the Python and npm registries. An already built
wheel needs no Node installation.

From a directory containing your SDK, create a private environment. These
commands assume the SDK directory is named sdk.

~~~sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install sdk/docs/downloads/nilnotebook.zip
nilnotebook --sdk "$PWD/sdk" --demo experiments
~~~

The demo creates two files without overwriting existing notes. Omit --demo
on subsequent launches. The launcher binds JupyterLab to loopback and keeps
Jupyter authentication enabled. Automatic language-server discovery is off
for this process. Open and run only trusted code. A notebook kernel has your
account's file and process access.

## Run cells

Select **NIL + Python** when creating a notebook. Use **Shift+Enter** to
run the current cell. Select a language from the toolbar in a code cell or
type a marker as its first line.

| First line | What runs |
| --- | --- |
| Ordinary Python | Standard IPython in the current kernel |
| %%ny | Ny statements in a generated entry point |
| %%matrix | Matrix statements in a generated entry point |
| %%nil | A complete text NIL module |
| %%ny --define helpers | Named Ny declarations for later cells |
| %%matrix --program | A complete standalone Matrix program |

Both source languages accept --define and --program. Each NIL program
starts in a fresh VM. Named definitions persist per language until you
restart the kernel or run %nil_reset. Use --args followed by a Python
variable holding a list of strings to pass arguments, and --out followed
by a variable name to capture stdout. Each cell has a 30-second limit
across compilation and execution and captures up to 1 MiB per stream.

## Connect your notes

Select the chain-link icon and choose **Index workspace**. The panel reads
saved Markdown and notebook prose. Try [[Field notes|experiment log]], follow
the link in the panel, then return through **Backlinks**. Filter by #graphics
or search for a phrase. Choose **Refresh** to index saved edits.

The index supports aliases and tags in simple frontmatter. It skips code
cells, outputs, hidden folders, common build trees and notes above 2 MiB.
Large workspaces may have a partial index. No note is executed or rewritten.

See [NIL-0040](../design/NIL-0040-executable-notebooks.md) for the state and
packaging decisions.

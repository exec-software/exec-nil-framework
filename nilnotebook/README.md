# nilnotebook

Use Python, Ny, Matrix and textual NIL in one Jupyter notebook. A language
picker changes the selected code cell. **Linked notes** connects saved
Markdown and notebook prose with wiki links, tags and backlinks.

Version 0.2 needs an SDK whose nilinterpreter lists --notebook in its help.
Install the kit from the same SDK as the compiler and interpreter.

## Start a notebook

Install Python 3.11 or later, Node.js 22.12 or later with npm, and a
[host SDK](https://github.com/exec-software/exec-nil-framework#build-the-sdk).
From this directory on Linux or macOS:

~~~sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
nilnotebook --sdk /path/to/sdk --demo ./my-experiments
~~~

On Windows use py -3.12 to create the environment, then run the installed
commands from .venv\Scripts. Building from source uses npm and the checked-in
lockfile. Installing the resulting wheel needs Python and the SDK only.

The first run copies a tutorial into the chosen directory. It combines a
Ny calculation, a Matrix memory budget and a Python table. Try changing
the budget from 16 to 64 MiB. Then open **Live objects.ipynb** and rerun
the queue update to see an object change in place. Reopen the same folder
without --demo.
An existing example is never overwritten. You can also set NIL_SDK or put
nilcompiler and nilinterpreter on PATH. The CLI accepts --port and --no-browser.

**Run only trusted code.** The local Jupyter server uses its standard access
controls on loopback. Automatic language-server discovery is disabled for
this launcher so opening a notebook does not activate unrelated runtime installers. Python
and NIL programs run with your user permissions.
The notebook directory sets the file browser root, not an execution sandbox.

## Work across languages

Choose **NIL + Python** in the launcher. Python is the default. Use the
toolbar or put the language marker on the first line of a code cell.
Shift+Enter runs a cell. Restart the kernel and run all cells to reproduce
the notebook from scratch. Existing IPython sessions can also load the
magics with %load_ext nilnotebook.

~~~python
samples = ["first sample", "second sample"]
~~~

~~~ny
%%ny --define inputs
import nil.std.system.std_sys
~~~

~~~ny
%%ny --args samples --out label
println(nil::std::system::arg(0))
~~~

~~~matrix
%%matrix --out number
say 6 times 7
~~~

~~~python
print(label.strip(), int(number))
~~~

| Cell | Behavior |
| --- | --- |
| Python | Normal IPython state, plots, tables, widgets and rich display |
| %%ny or %%matrix | Keep values between cells of the same language |
| %%ny --define name or %%matrix --define name | Check and store declarations and imports for that language |
| %%ny --program or %%matrix --program | Compile a complete file independently of stored declarations |
| %%ny --fresh or %%matrix --fresh | Use named declarations in an isolated VM and leave live values untouched |
| %%nil | Run a complete textual NIL module in a separate interpreter |
| %nil_reset ny or %nil_reset matrix | Forget one language's values and definitions |
| %nil_reset | Forget both languages' values and definitions and retain Python state |

## Live values

Run these two cells, then rerun the second. The original array sees each
change made through its alias. The output advances from 11 to 12.

~~~ny
%%ny
let counts: array<i32> = [10]
let alias = counts
~~~

~~~ny
%%ny
alias[0] = alias[0] + 1
println(counts[0])
~~~

Each cell sees the last successful bindings for its language. Declaring a
name again shadows the earlier binding. Previous statements and global
initializers do not run again. A failed compile or ordinary VM fault leaves
the last successful values in place. Files, network traffic and other
external effects cannot be rolled back. Editing a named definition clears
that language's values on successful validation. An unchanged definition
or a failed replacement leaves them intact.

Values live in the kernel session. Saving an .ipynb preserves source and
displayed output. Restart the kernel and use Run All to recreate live values.
An interrupted or timed-out interpreter, excessive output or a lost connection
clears that language's live values. Named definitions remain in Python.

Each language can retain 128 successful cells, 1 MiB of wrapped source and
16 MiB of accounted VM state. Use --fresh for independent work, early returns,
boxed or cyclic object graphs, foreign values and external resources. Close
file and database handles in the cell that opens them. No interactive stdin
is supplied. Compilation and execution share a 30-second deadline. Each
output stream is limited to 1 MiB per invocation.

Use --args with a Python list or tuple of strings. Each string becomes one
program argument. Use --out to assign successful stdout to a Python string
including its trailing newline. Diagnostics on stderr remain visible.
A failed cell leaves the old value untouched.
The cell markers are standard IPython magics stored directly in the .ipynb
source. Another Jupyter client can run the same notebook with this kernel.

## Connect notes

Click the chain-link icon in the left sidebar, then **Index workspace**.
The index reads saved .md files and Markdown cells under the current Jupyter
root using the Jupyter contents service. Click a link or backlink in the
panel to open the document. Save and choose **Refresh** to pick up edits.

- Write [[Field notes]] or [[Field notes|experiment log]]. Relative paths
  and aliases work. A heading fragment resolves to its containing document.
- Filter by text or #tags, including nested tags such as #graphics/memory.
- Simple frontmatter supports title, tags and aliases as literal strings
  or lists. Duplicate targets are marked ambiguous.
- The index stays in memory. It skips hidden entries, common build folders
  and files over 2 MiB. A partial index is marked when the 500-note or
  16 MiB workspace budget or traversal limits are reached. A scan visits
  up to 150 subdirectories, 12 levels deep, and 10,000 entries.

## Build and verify

~~~sh
python -m pip install '.[test]'
python -m pytest -q tests
npm --prefix labextension test
python -m pip wheel . --no-deps --wheel-dir dist
~~~

Set NIL_SDK before running tests so the SDK and real kernel cases run.
The wheel installs a kernelspec and a prebuilt Lab extension. The example
and kernel tests use standard nbformat and nbclient to save, execute and
reopen notebooks. See the [dependency notices](THIRD_PARTY.md).

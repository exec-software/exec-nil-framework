# NIL² notes

A Matrix desktop application built with `nil.std.ui`. It shows a picture, a
multi-line editor and a list of saved notes which scrolls to the newest one.

With a current NIL SDK on `PATH`, run from this directory, because the picture
is loaded from the relative path `assets/notebook.png`:

```sh
nilbuild run
nilbuild run --target native
```

For tools built from a source checkout, add `--sdk /path/to/exec-nil-framework`
and use that checkout's `nilbuild`.

Type a note, press Tab to leave the editor, and activate **Save note**. The
button is enabled only while the draft has text. See the
[UI reference](../../../docs/standard-library/ui.md) for the API, its limits
and the display each platform needs.

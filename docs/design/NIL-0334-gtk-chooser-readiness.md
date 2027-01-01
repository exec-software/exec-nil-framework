# NIL-0334: Wait for the GTK chooser to display the selected directory

**Status** Implemented in the Linux display tests.

## Problem

The private Xvfb test answered a folder chooser as soon as GTK returned
the desired file. On GTK 4.14.5 a deep temporary directory made that
answer race with the path bar's asynchronous construction. A later poll
could fail in `gtk_box_remove` or crash. The same sequence failed in a
standalone GTK chooser without the NIL runtime. Following the physical
path behind a temporary directory alias also reproduced it.

## Decision

Put the test folder inside a named directory below the isolated home.
Wait for the selected file to match and for the parent directory's label
to appear in an active, mapped breadcrumb in the test's own dialog.
Only then send the GTK cancellation or acceptance response. Keep the
bounded polling deadline, fatal GTK criticals, exact path and target
checks, and the separate immediate dismissal of the third chooser.

## Tradeoffs

The fixture depends on the chooser presenting an active toggle with a
directory label. A GTK redesign could require a new readiness check.
The test avoids fixed delays, translation-dependent Home labels and
special cases for short paths. It does not change how applications
open folders or work around GTK defects in the shipped runtime.

## Verification

In a testing-enabled Linux build with GTK 4, Xvfb and xauth, run the
display contract with a deep temporary directory and an alias.

```sh
build=.execute/djinn-void/cmake
cmake --build "$build" --target nil_ui_runtime_tests
root="$(mktemp -d)"
mkdir -p "$root/a/b/c/d/e/f/g/h/i/real temporary files"
ln -s "$root/a/b/c/d/e/f/g/h/i/real temporary files" "$root/alias"
for directory in "$root/alias" "$(readlink -f "$root/alias")"; do
  TMPDIR="$directory" ctest --test-dir "$build" --output-on-failure \
    --no-tests=error -R '^nil\.ui-(runtime|display)$' || exit 1
done
```

Both checks must execute and pass each time. The display driver treats
GTK criticals as fatal and requires the chooser completion marker.

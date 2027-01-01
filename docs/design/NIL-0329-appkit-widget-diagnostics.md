# NIL-0329: Distinguish unknown widgets from unavailable AppKit controls

**Status** Implemented in the AppKit provider contract.

## Problem

Both `nil.ui-runtime` and `nil.ui-display` stopped at the same assertion on
Apple Silicon. The fixture used `menu` as an example of an unknown widget.
The shared `ui.v1` registry recognizes menus. AppKit reports that the
control is unavailable on macOS, which gives callers a different reason
to act than a misspelled kind would.

## Decision

Test both diagnostics against a live AppKit window. A deliberately invalid
name must produce `unknown widget kind`. A `menu` with a valid window
parent and a nonempty label must produce the macOS availability error.
Keep the shared registry and the provider's runtime behavior unchanged.

## Tradeoffs

The test records the current boundary of the AppKit implementation.
When AppKit supports menus, replace the menu rejection with a positive
creation test and retain the invalid-name case. This change does not
provide menu support.

## Verification

On a Mac with a window server session and a testing-enabled LLVM build,
run the provider explicitly, then both registered checks.

```sh
build/ci/bin/nil_ui_runtime_appkit_tests --display
ctest --test-dir build/ci --output-on-failure --no-tests=error -R '^nil\.ui-(runtime|display)$'
```

Both tests must pass. A session-less run of the runtime test alone only
checks that window creation fails without a display.

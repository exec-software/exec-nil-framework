# NIL-0328: Preserve native workspace APIs in the folder chooser SDK

**Status** Development SDK for existing hosted applications.

## Problem

The platform tools and hosted desktop candidates have different compiler
ancestry. Both expose `nil.std.io.inspect_rooted_directory` in source.
Only the hosted line lowers that operation and related workspace calls
for an LLVM program. A folder picker without those calls cannot open
a project in an existing native editor.

## Decision

Apply the GTK and standard library changes from NIL-0324 and NIL-0325
directly to hosted revision `49977115`. Preserve its native workspace
implementation, WebView extensions, portable source paths and Unicode
conversion. Only the compiler and standard library pins advance. Test
the actual GTK response, decline, immediate dismissal after a selection
and polling after teardown.

## Tradeoffs

This build qualifies the existing desktop application contract. It does
not include the separate cross-platform object and test selectors from
the platform candidate. A later common branch must run both sets of
acceptance checks. Existing applications choose their SDK explicitly.

## Verification

Build with `./djinn sdk --offline` after provisioning the pinned kit and
all source units. Verify the SDK inventory and exact revision with
`scripts/validate-sdk.py`. Run `nil.ui-display` on a private GTK display,
`io.rooted-workspace-contract` and `nil.hosted-io-abi` in an LLVM-enabled
test build. Use the installed SDK to execute both a Ny directory probe
and the Matrix dialog tests in strict VM and native modes.

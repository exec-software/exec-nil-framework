# NIL-0047: Overlapping panels in a hosted window

**Status** Implemented for Linux GTK4. Menu key names also map to Win32.

## Problem

A workspace may contain a desktop, a browser and a trusted toolbar. Its host
needs to move and resize live panels without losing page history, selection or
keyboard focus. Grids reject overlap. A native control's minimum size can
also exceed the rectangle the workspace assigns it.

## Decision

Add a free area to [the hosted UI](../standard-library/ui.md). Its children
remain ordinary widgets. A positive placement assigns a frame to a direct
child. Raising a placed child changes stacking order only. The host decides
which panel to focus and when to hide one or destroy it. Applications own
tabs, drag gestures, workspace state and desktop policy.

The provider uses the existing widget constructor with kind `free_area`
(code 21). Two checked operations extend the VM, native and JIT paths.
`ui.v1.place_widget` takes six i64 values for area, child, x, y, width and
height. `ui.v1.raise_widget` takes the child handle. Both return the usual
`Result<i64,text>` at the provider boundary. The library exposes boolean success.
The WebView ABI, navigation policy and permissions stay unchanged.

GTK uses [overlay child allocation](https://docs.gtk.org/gtk4/signal.Overlay.get-child-position.html)
and a clipped, unmeasured frame for each panel. A large child can keep its
native minimum inside that frame. The frame owns its rectangle and supplies
the allocated dimensions to the host. GTK [reorders an existing sibling](https://docs.gtk.org/gtk4/method.Widget.insert_before.html)
in place. Removing and reattaching a mounted widget would interrupt focus.
The existing [mounted view lifecycle](NIL-0044-mounted-browser-navigation.md)
still belongs to the row or column inside the frame.

An explicitly registered shortcut must reach the host while its document
has focus. GTK routes menu bindings through capture at the owning window.
The shortcut parser accepts Escape and Ctrl- or Alt-modified Left and Right.
Ordinary arrows and Shift-only selection remain available to the control.

## Tradeoffs

The extra GTK frame costs one widget per free child. Dimensions are logical
pixels after layout. A panel partly outside its parent is clipped without
changing its assigned width. Hosts should register only shortcuts they intend
to take over from a focused control. Windows and macOS report an error for
free placement. Hosts needing another layout can choose rows or grids.

## Verification

Build with GTK4, Xvfb, xauth, XTest and LLVM available. Build the compiler,
interpreter, assembler, linker, niltest, UI runtime and lifecycle tests and
WebView runtime tests with BUILD_TESTING enabled. Run from the build directory.

```sh
ctest --output-on-failure -R '^nil[.](ui-(free-area|display|intrinsic-contract|runtime)|webview-(runtime|intrinsic-contract))$'
```

The Ny test clicks the same location after raising each of two panes, then
dispatches three menu keys under a private display on VM and native routes.
Provider tests cover an oversized descendant, negative coordinates, invalid
handles, visibility, cleanup and focus with two mounted children. For a real
WebKit integration check, mount two views in overlapping rows or columns.
Type into the page, trigger the host commands, resize the page and check its
viewport. Raise the address view and verify the page retains the text and
focus until the host calls `focus-widget` on the address slot.

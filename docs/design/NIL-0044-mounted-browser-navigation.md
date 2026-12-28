# NIL-0044: Engine navigation in mounted WebViews

**Status** Implemented for Linux with a matching GTK4 provider. Optional across the v1 ABI.

## Problem

Embedded applications decide what to do with a requested URL. A browser needs
the engine to follow a link, submit a form, follow redirects and maintain
history. Turning every URL callback into a host GET loses the request method
and body. A frame request can also be mistaken for a change of the top page.

## Decision

Expose one checked operation, `webview.v1.browser(i64, i64) -> Result<text,text>`.
The runtime resolves the [optional symbol](../../common/webview_browser_v1.h)
on the configured provider after checking the execution, owner thread, live
window and command. The base v1 table and event kinds stay unchanged. The
provider owns the mode on each mounted view. Only a ready, idle child can opt
in. Closing the child ends the mode.

The external `nilwebview.browser` book exposes typed actions, history queries,
the main URI and a separate poll for main-view load and URI notifications.
The original poll still drives the UI and delivers host operation completions.
WebKit manages same-view HTTP(S) requests including child frames. Only the
main view supplies the displayed URI. No permission, popup or message-origin
policy is relaxed. A displayed URI cannot authenticate a sender.

## Tradeoffs

Older providers can still host applications. Using the new book requires a
compiler and runtime that know the operation. Unsupported hosts and absent
extensions return a checked error. The second queue requires draining and
has bounded storage. It distinguishes observations from operation results
even when a page navigates itself. The runtime checks reply shapes and copies
provider-owned text before returning it. A single digit identifies a nonempty
event packet, leaving the rest of the URI intact without delimiter escaping.

## Verification

Build `nilcompiler`, `nilinterpreter`, `nilassembler`, `nillinker` and
`nil_webview_runtime_tests` with testing enabled. From the build directory run

```sh
ctest --output-on-failure -R '^nil[.](webview-(runtime|intrinsic-contract)|ui-intrinsic-contract)$'
```

The fixtures distinguish an old library, an incompatible provider and an
extension provider. They check handle lifetime, commands, reply validation and
ABI rejection. Enable LLVM to exercise native, JIT and explicit assembly as
well as both NIL encodings and bundles. Run the companion WebView GTK browser
test separately for actual links, POST bodies, history, frames and redirects.

## Keyboard focus between mounted views

A host shortcut such as Ctrl+L can select the text in an address document
while GTK still delivers keystrokes to the browsing document. The host needs
to transfer native focus first. On Linux, `focus-widget` on a reserved slot
now asks its sole mapped, sensitive GTK child for focus and verifies the
window's focus is there or in a descendant. The application can then focus
and select its own input in the document. If the native request fails, the
host should leave the address editing state inactive.

This applies to a trusted embedded toolbar as well as a browser-mode child.
It requires no new provider capability or native handle in NIL. Looking up
the child on each request avoids retaining it across close and remount. The
tradeoff is that a provider must put one focusable child in the exclusive
slot. Ordinary container focus behavior stays unchanged.

Build `nil_ui_runtime_tests` and `nil_ui_lifecycle_tests` with GTK and Xvfb
available, then include `nil.ui-display` in the checks above. The synthetic
mount tests both orientations, hidden and disabled children, focus ownership,
close and remount. The companion WebView keyboard fixture checks two real
WebKit inputs on a private display and verifies the page stops receiving text.

## Capacity for multi-view hosts

Browser tabs share an execution with other mounted documents such as the
address bar. The original 16-window limit counted all of them, including
background tabs. Raise the shared `NILWV_MAX_WINDOWS` constant to 32. The
runtime checks the combined count before reserving a GTK slot or creating a
standalone window. Closing a view or destroying its parent releases capacity.
Hiding it leaves the view live.

The v1 table and public layouts stay the same. Existing binaries still
interoperate, with the smaller limit applying when either side enforces 16.
More live documents can consume more memory. The event budgets and the
independent limit on loaded provider libraries stay unchanged.

Run `nil.ui-display` as above. The GTK fixture creates 32 hidden entries,
checks both creation paths at capacity, then replaces individual mounts with
new mounts and a standalone window. It verifies stale handles and host
teardown. Run the companion `webview.gtk-capacity` test for real WebKit children.

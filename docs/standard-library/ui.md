# NIL² desktop UI

`read nil.std.ui` provides a Matrix desktop library with typed windows, widgets,
events and explicit model bindings. Ny programs can import the same module.
The VM and native compiler use one desktop provider per platform, each behind
the same checked boundary: a GTK4 provider on Linux and a Win32 provider on
Windows. Windows remains a development target, not a qualified release platform.
The macOS provider is AppKit. Its provider, lifecycle and interpreter/native
language-level desktop contracts pass on Intel and Apple Silicon, including
twenty installed source/binary-library desktop/input cases on each architecture.
Editor and release qualification are recorded separately. AppKit replaces the
earlier private GTK-on-macOS experiments. See [platform support](../platform-support.md).
Examples display the framework generation as **NIL²**, with **NIL^2** as the
plain-text spelling. This presentation does not change numeric release or
artifact identities in `VERSION`.

This first version supports real windows, row and column layouts, grids,
labels, buttons, text and password entries, checkboxes, radio buttons,
drop-downs, lists, sliders, progress bars, separators, multi-line text areas,
vertically scrolling areas and PNG or JPEG images, with menus, message and file
dialogs, and the clipboard. The controls added after the first release, from
password entries to the clipboard, are implemented for Linux and Windows; on
macOS creating or calling them returns an error. Application logic stays in Matrix;
the provider implements widget operations and copies events across the runtime
boundary. It does not call application code from GTK callbacks.

## Run the examples

The [counter and settings project](../../examples/projects/nil2-counter/README.md)
contains a complete event loop. Editing the name updates its greeting, the
checkbox changes the increment from one to ten, and the buttons increment,
reset and close the application.

The [notes project](../../examples/projects/nil2-notes/README.md) combines a
picture, a multi-line editor and a list which scrolls to its newest row.

With a current SDK on `PATH`, run from either project's directory:

```sh
nilbuild run
nilbuild run --target native
```

For a source checkout, pass `--sdk /absolute/path/to/exec-nil-framework` and use
the tools from that checkout's build. See the [project workflow](../tools/projects.md)
for compiler selection. Native output requires an LLVM-enabled compiler and
the host linker.

The Linux host must provide GTK4 and a working graphical session, through
X11 or Wayland. `available with nothing` checks whether the provider's required
symbols can load; it does not connect to a display. Window creation returns
`Result.Error` if the graphical session cannot be initialized. There is no
headless widget simulation or automatic package installation.

Windows needs no external toolkit. The provider is Win32 itself, so
`available with nothing` is always true there and no runtime has to be deployed
or configured; GTK is neither used nor loaded on Windows. Because USER32 and
GDI32 are called directly rather than loaded on demand, every linked program
imports them, which is why `user32.lib` and `gdi32.lib` join `ws2_32.lib` in the
Windows link lines and in the incremental build's toolchain identity.

Windows window creation still requires an interactive, visible window station.
A service session, or an SSH session with no desktop, returns a display error
before any window is created; successful provider availability alone does not
prove a desktop is usable. Win32 supplies no box or grid container, so the
provider owns the layout pass for rows, columns and grids; sizes therefore come
from measuring text with the system message font rather than from the toolkit.

macOS needs no external toolkit either. The provider is AppKit, so
`available with nothing` is always true there and GTK is neither used nor
loaded; `NIL_UI_GTK_DIRECTORY` has no meaning on macOS. Window creation
requires a window server session and returns a display error without one.
Because the provider calls Cocoa and CoreGraphics directly, every linked
program carries those frameworks, which is why they appear in the Darwin link
lines alongside the runtime.

GTK is no longer a macOS provider. The earlier private GTK profile failed its
cross-process accessibility probes; those observations do not qualify every
possible GTK configuration. AppKit is the supported source implementation.

On macOS, creation and polling must run on the process main thread, which is
where AppKit requires its windows to be used. Ordinary interpreter, JIT and
native entry routes use the main thread. The LLVM-ON display campaign verifies
the interpreter and native application cases on both architectures. DAP now
keeps the VM and its UI resources on the process main thread across source
stops. Its real GTK, Win32 and AppKit ownership/event tests pass, including
retained handles and queued events across source steps and disconnect cleanup.
Paused debug sessions do not automatically pump window events. AppKit
supplies no box or grid container, so, as on Win32, the provider owns the
layout pass and sizes come from each control's fitting size.

Hidden children reserve no layout space. A grid span preserves the child's
full requested size, and expanding tracks share available space. Containers
inherit visible descendants' expansion requests unless explicitly overridden;
cross-axis fill is independent of requesting extra major-axis space. Win32 and
AppKit share bounded integer allocation, cached measurement and iterative
placement. Native geometry assertions compare these behaviors against GTK
without requiring identical fonts or pixel measurements.

## Windows and widgets

`Window` and `Widget` are distinct records containing checked provider handles.
Use constructors to obtain them. Operations validate context ownership, kind
and lifetime; a fabricated, closed or foreign handle returns an error.
Copying a record refers to the same underlying object and does not create a
second window or widget.

| Operation | Result and behavior |
| --- | --- |
| `create-window(title, width, height)` | `Result<Window,text>`; creates a hidden window. |
| `window-root(window)` | `Widget`; the window's automatic column container. |
| `create-column(parent)`, `create-row(parent)`, `create-grid(parent)` | `Result<Widget,text>`; nested layout containers. |
| `create-label(parent, text)`, `create-button(parent, text)` | `Result<Widget,text>`; labeled controls. |
| `create-entry(parent, text)`, `create-checkbox(parent, text)` | `Result<Widget,text>`; initial entry content or checkbox label. A new checkbox is unchecked. |
| `create-text-area(parent, text)` | `Result<Widget,text>`; multi-line editable text. |
| `create-scroll-area(parent)` | `Result<Widget,text>`; a container whose children form a vertically scrolling column. |
| `create-image(parent, path, description)` | `Result<Widget,text>`; a picture loaded from a file, with the description assistive technology reads. |
| `create-password-entry(parent, text)` | `Result<Widget,text>`; an entry which hides what is typed. |
| `create-radio-button(parent, text)` | `Result<Widget,text>`; excludes the other radio buttons with the same parent. |
| `create-drop-down(parent, choices)`, `create-list(parent, lines)` | `Result<Widget,text>`; one choice from lines of text. |
| `create-slider(parent, label, minimum, maximum)` | `Result<Widget,text>`; a whole number chosen from a range. |
| `create-progress-bar(parent, label, maximum)` | `Result<Widget,text>`; starts at zero. |
| `create-separator(parent)` | `Result<Widget,text>`; a line across a column or menu, upright in a row. |
| `show-window(window)`, `close-window(window)` | `Result<boolean,text>`; present or destroy the window. |
| `set-widget-text(widget, text)`, `widget-text(widget)` | Write or read label/entry text; reading returns `Result<text,text>`. |
| `set-checked(widget, boolean)`, `widget-checked(widget)` | Checkbox, radio button or checkable menu item state; reading returns `Result<boolean,text>`. |
| `set-sensitive(widget, boolean)`, `set-visible(widget, boolean)` | Enable/disable interaction or show/hide a widget. |
| `set-margin(widget, pixels)`, `set-spacing(container, pixels)` | Equal outer margins or spacing between children. For the window root, affect its automatic column. |
| `set-expansion(widget, horizontal, vertical)` | Set the two layout expansion flags. The writes are sequential, not transactional. |
| `attach-grid(grid, child, column, row, column-span, row-span)` | Reposition an existing child of that grid; it cannot reparent a widget. |
| `set-requested-size(widget, width, height)` | Layout size of a text area, scroll area, image, drop-down, list, slider or progress bar, 0–16,384 pixels. Zero restores that side's default. |
| `set-scroll-position(area, pixels)`, `scroll-position(area)`, `scroll-limit(area)` | Set or read a scroll area's offset, and read its largest offset. |
| `set-image(image, path)`, `image-width(image)`, `image-height(image)` | Replace a picture; read its size in pixels, or zero without one. |
| `focus-widget(widget)` | Request keyboard focus, normally after showing the window. |
| `activate-widget(widget)` | Request the provider's real activation of an enabled button, checkbox, radio button or menu item. |
| `set-items(widget, lines)`, `select-item(widget, position)`, `selected-item(widget)` | Replace the lines of a drop-down or list; choose one or read which is chosen. |
| `set-control-value(widget, number)`, `control-value(widget)`, `set-control-range(widget, minimum, maximum)` | A slider's or progress bar's value and range. |
| `set-tooltip(widget, text)`, `set-placeholder(entry, text)` | A hint beside the pointer, or inside an empty entry; empty text removes it. |
| `widget-width(widget)`, `widget-height(widget)` | `Result<number,text>`; current allocation in pixels, which can be zero before layout. |

Mutation operations return `Result<boolean,text>` with `yes` on success unless
a model synchronization operation explicitly reports that no write was needed.
Inappropriate properties return errors: for example, a label has no checked
state, and a button cannot be a parent container.

Grid children initially occupy successive rows in column zero, each spanning
one cell. `attach-grid` validates the new rectangle against existing child
rectangles. When rearranging a grid, choose an order that does not temporarily
overlap another child.

### Overlapping panels on Linux

Use a free area when the application controls each panel's rectangle. The area
expands in both directions by default. Windows and macOS return a checked
error for these operations.

| Matrix operation | Ny spelling | Result |
| --- | --- | --- |
| `create-free-area(parent)` | `create_free_area` | `Result<Widget,text>` |
| `place-widget(area, child, x, y, width, height)` | `place_widget` | `Result<boolean,text>` |
| `raise-widget(child)` | `raise_widget` | `Result<boolean,text>` |

Create each panel directly under the area. A child stays hidden until placed.
The origin is the top left of the area. Positions range from −65535 through
65535 and sizes from 1 through 65535 in logical pixels. The area clips its
children. A panel clips its contents even if a control requests more space.
After layout, `widget-width` and `widget-height` report the panel frame's size.
An invalid placement leaves the previous rectangle and visibility intact.

Later children initially appear above earlier ones. Move or resize with another
placement. Raise a placed child to draw it on top and receive pointer input at
overlapping points. Neither operation transfers keyboard focus. To mount a
WebView, place an empty row or column and use it as the dedicated mount slot.
Use `focus-widget` on that slot when the application wants to transfer focus.
Hiding and showing a panel preserves its placement.

See the [Ny example](../../tests/ui/gtk_free_area.ny) and
[design decision](../design/NIL-0047-hosted-free-area.md).

### Text areas

A text area wraps long lines and scrolls vertically. `widget-text` and change
events always separate lines with a single newline, whatever the platform
stores or a user pastes, so `sync-text` and `TextModel` work as they do for an
entry. Enter inserts a line; Tab moves keyboard focus and is never typed.
Content copied from a model can still contain tabs.

Each change event carries the complete text. Consecutive changes of one text
area which the application has not read yet are delivered as the last one.

### Scroll areas

A scroll area accepts children, spacing and expansion as a column does. It asks
for the width of its content and a default height of 96 pixels: give it a
requested height, or let it expand. A requested width is a minimum. Expanding
children fill a scroll area that is taller than its content.

A position past the end shows the end. Positions are applied once new children
are laid out, so adding a row and then setting a very large position shows that
row. `scroll-position` and `scroll-limit` read the current layout, which can
take a few polls to include recent changes. Areas scroll vertically only, and
every child is a real widget which counts against the widget limit.

### Images

Pictures are PNG or JPEG files. Relative paths resolve against the process's
working directory. A picture is scaled to fit its space without changing its
proportions, and centered there. It asks for its own pixel size by default;
requesting one side sizes the other in proportion, and requesting both reserves
that box. Pictures do not shrink to fit a window, so request a size for large
ones. Resolution and orientation metadata in the file are ignored.

A file that cannot be read or decoded is an error: `create-image` then leaves
no widget, and `set-image` keeps the previous picture. `set-widget-text` and
`widget-text` change and read the description. Images need GTK 4.6 or newer on
Linux; an older GTK 4 reports an error for them and keeps every other control.

### Choices and ranges

Each line of a drop-down's or list's text is one item; build it with Matrix's
`newline`. Items count from zero. A drop-down starts at its first item. A list
starts without a selection, and `select-item` with -1 clears it. Replacing the
items starts the selection over. Lists create widgets only for visible rows on
GTK, so thousands of lines stay cheap, unlike children of a scroll area.

Choosing a radio button clears the others with the same parent. Only the chosen
one sends an event, and `set-checked` with `no` is an error: choose another.

Ranges are whole numbers from -1,000,000,000 to 1,000,000,000. Changing a range
moves the value inside it.

### Menus

| Operation | Result and behavior |
| --- | --- |
| `create-menu(window, label)` | `Result<Widget,text>`; a menu in the window's menu bar. |
| `create-menu-item(menu, label, shortcut)` | `Result<Widget,text>`; sends a click when chosen. |
| `create-menu-check(menu, label, shortcut)` | `Result<Widget,text>`; an item with a check mark, which behaves as a checkbox. |

`create-separator` with a menu as its parent divides its items. A shortcut is
made of optional modifiers `Ctrl+`, `Shift+` and `Alt+` in that order, followed
by a letter, digit, `Left`, `Right`, `F1` to `F12`, `Delete` or `Escape`.
Letters, digits and arrows require `Ctrl+` or `Alt+`. An empty shortcut means
none. Two items in one window cannot share a shortcut. GTK gives the window's
registered commands priority over the focused control, including a WebView.
Bind only keys the host should handle. Menus support text, sensitivity,
checked state and shortcuts. They cannot contain menus.

### Dialogs

| Operation | Event when it is answered |
| --- | --- |
| `show-message(window, title, message)` | `checked` is `yes` for OK. |
| `ask-confirmation(window, title, question)` | `checked` is `yes` for OK, `no` for Cancel. |
| `choose-file(window, title, file-types)` | `content` is the path to read. File types are extensions such as `"png,jpg"`, or empty for every file. |
| `choose-folder(window, title)` | GTK returns `checked = yes` with an absolute local directory in `content`. Cancel or dismiss returns `no` and empty content. Other providers return an error. |
| `choose-save-file(window, title, suggested-name)` | `content` is the path to write. |
| `dismiss-dialog(dialog)` | Closes it as if the user had declined. |

Dialogs block their window, not the program: opening one returns a `Widget`
which identifies it in the later `DialogFinished` event and to `dismiss-dialog`,
and to nothing else. A window has at most one open dialog and must be visible.
Closing the window discards its dialog without an event.

In Ny, call `choose_folder(surface, title)`. Match the returned widget
against the event target before using its content. Selecting a directory
does not grant permission to read or write it.

### Clipboard and links

`copy-to-clipboard(window, text)` replaces the clipboard.
`request-clipboard-text(window)` is answered by a `ClipboardText` event, which
is empty when the clipboard holds no text. `open-link(window, address)` opens an
`https`, `http` or `mailto` address in the user's own program for it; any other
address is an error, because it could start an arbitrary program.

Closing a window invalidates its children and queued provider events. Calling
close again is an error. Runtime teardown closes any remaining windows, but
applications should close windows explicitly when they are finished.

### Embedding a WebView on Linux

The external Matrix book `nilwebview.mount` adds `mount-view` for a
dedicated, empty row or column. Create it below the window root and use
`set-expansion`, margins and visibility on the container as usual. Configure
a trusted GTK4 provider before mounting. The provider must export the
[optional GTK4 entry point](../../common/webview_gtk4_v1.h). Other providers
can still create their own windows. An unsupported mount returns an error.

The checked intrinsic `webview.v1.mount(i64) -> Result<i64,text>` resolves
a widget handle in the calling execution on the UI thread. The runtime
passes the box privately to the provider. The application receives an
ordinary WebView handle and polls for readiness before showing it. Poll UI
events for the enclosing window separately. Closing the child makes its
slot reusable. Destroying a parent retires the mounted view and invalidates
pending operations and retained browser events.

One execution can hold up to **32 live WebViews** across mounted children and
standalone windows. Count toolbars, hidden tabs and views awaiting readiness.
At capacity a new mount returns an error and leaves its slot empty. Close a
view or destroy its parent before retrying. Hiding a tab keeps its place.
An older runtime or provider may still enforce the previous limit of 16.

### Persistent website profiles on Linux

Use the external `nilwebview.profile` book and `mount-profile-view` when
the provider supports persistent storage. The checked intrinsic is
`webview.v1.mount_profile(i64, text) -> Result<i64,text>`. It accepts the
same empty row or column as `mount` and a nonempty absolute UTF-8 directory
without NUL. The view counts toward the same 32-view limit.

For the Linux provider, prepare a private directory owned by the current
user (mode `0700`). Coordinate exclusive access across application instances
and keep the directory available for the lifetime of the session. The
provider manages its own `data/` and `cache/` inside the directory. Use one
profile per browser process. The host supplies the path independently of
page content.

Keep the application's profile lock until the provider is done with its
storage. When the host finishes or destroys the VM on the UI thread, the
runtime detaches mounted views and closes the provider before releasing
any file locks still owned by the invocation. Native context shutdown uses
the same order. The runtime cannot extend a lock you release explicitly.

An unsupported host, missing provider extension, invalid path or provider
refusal returns an error. No temporary view is substituted. An unsuccessful
request leaves an empty slot available. A successful request still requires
the ordinary readiness and close sequence. Selecting storage does not
enable browser navigation or grant any additional page permissions.

### Keyboard focus in a mounted view

Once the child is ready and shown, use `focus-widget(slot)` on its dedicated
row or column. In Ny the call is `nil::std::ui::focus_widget(slot)`. Linux
checks native keyboard focus before it reports success. A hidden or disabled
child cannot take focus. `widget-focused(slot)` reports focus within the slot.

For a shortcut that selects an address field, first transfer focus to the
trusted address slot. Only after success should the host focus and select the
field in that document. Selecting text in the DOM alone can leave keystrokes
going to the previously focused page. The address view can keep its default
embedded policy. Browser mode is independent of keyboard focus.

### Browser navigation in a mounted view

For browser applications, also read the external book `nilwebview.browser`.
After the mounted child reports `Ready`, call `enable-browser` while it is
idle. This opts in only that child until close. Ordinary applications keep
their existing host-controlled navigation. The Linux GTK4 extension lets
WebKit handle HTTP(S) links, form submissions, frames, redirects and history.
It grants no additional page permissions or new windows.

Keep pumping both the host UI and WebView `poll-event`. Drain
`poll-browser-event` until it returns `Option.None` for main-view load and
URI changes. Use `browser-uri` for the current address and `browser-can-back`
and `browser-can-forward` to update navigation controls. The actions are
`browser-back`, `browser-forward`, `browser-reload` and `browser-stop`.
Only the original WebView queue completes operations submitted by the host.
Do not infer the sender of a page message from the address bar.

The [optional browser extension](../../common/webview_browser_v1.h) uses
`webview.v1.browser(i64, i64) -> Result<text,text>`. A missing extension or
unsupported platform returns an error. The runtime maps successful actions
to `"1"`, history queries to `"0"` or `"1"`, and a URI query to the address
(which can initially be empty). An empty poll returns empty text. Otherwise
the first ASCII digit identifies the event kind and the remainder is its URI.
The book decodes this as a typed event. See [NIL-0044](../design/NIL-0044-mounted-browser-navigation.md).

### New-window links on Linux

Read the external book `nilwebview.links` and call `enable-links` after
`enable-browser` on the mounted view. Continue pumping the ordinary events.
Call `poll-link` to consume a proposed HTTP(S) address. Empty text means
there is no pending link. A provider without this feature returns a checked
error. Enabling links on one view leaves every other view unchanged.

The provider admits user-activated GET links and cancels the native
window. The application decides whether to open a panel. The runtime never
visits the address. Treat it as untrusted input.

The underlying browser command 10 returns `"1"` on success. Command 11
returns the URL directly, without a browser event digit. These commands
leave the current address, history and event queues alone. See
[NIL-0252](../design/NIL-0252-mounted-browser-links.md).

### Approved downloads on Linux

The optional `webview.v1.download(handle: i64, command: i64, transfer: i64, path: text)`
intrinsic returns `Result<text,text>`. It requires a live handle on its
own UI thread and a provider exporting `nilwebview_provider_v1_download`.
Older providers continue to work and return a checked error for this call.

| Command | Transfer | Path | Success |
| --- | --- | --- | --- |
| 1 – Enable for this view | 0 | Empty | Empty text |
| 2 – Poll one event | 0 | Empty | Provider JSON text, or empty when drained |
| 3 – Accept | Positive ID | Host-approved absolute UTF-8 path | Empty text |
| 4 – Cancel | Positive ID | Empty | Empty text |

Keep pumping the normal WebView event loop. Treat suggested filenames and
URLs as untrusted page data. Ask the user where to save the file in trusted
host UI. Only the host may supply the destination. The runtime copies each
event, leaves the JSON schema to the provider and never opens the file.
No command changes the default permissions of other views.

## Events

`poll-event(surface)` returns `Result<Option<Event>,text>`. The public
`PendingEvent` alias names `Option<Event>`, so Matrix spells this return type
`Result of PendingEvent, text`. `Option.None` means
the queue is currently empty. `Result.Error` reports a provider or resource
failure. No public null or sentinel handle represents an empty queue.

An `Event` contains `kind`, `window`, `target`, `content`, `checked`
and `position`:

| Kind | Target | Event data |
| --- | --- | --- |
| `EventKind.Clicked` | `Option.Some` containing the button or menu item | Empty content. |
| `EventKind.TextChanged` | `Option.Some` containing the entry or text area | A copy of the new text in `content`. |
| `EventKind.Toggled` | `Option.Some` containing the checkbox, radio button or menu item | The new Boolean state in `checked`. |
| `EventKind.SelectionChanged` | `Option.Some` containing the drop-down or list | The chosen item in `position`. |
| `EventKind.ValueChanged` | `Option.Some` containing the slider | The new value in `position`. |
| `EventKind.DialogFinished` | `Option.Some` containing the dialog | The answer in `checked`, and a chosen path in `content`. |
| `EventKind.ClipboardText` | `Option.None` | The clipboard's text in `content`. |
| `EventKind.Suspended`, `EventKind.Resumed` | `Option.None` | The window is no longer visible to the user, or is again. |
| `EventKind.CloseRequested` | `Option.None` | A window-manager close request. The window remains open until `close-window` is called. |

Use `event-for(event, widget)` to match a target, and `is-click`,
`is-text-change`, `is-toggle`, `is-close-request`, `is-selection-change`,
`is-value-change`, `is-dialog-result`, `is-clipboard-text`, `is-suspend` or
`is-resume` to test the kind. Fields without a meaning for a kind are empty,
`no` or zero. Consecutive selection or value changes of one control which the
application has not read yet are delivered as the last one.

A suspended window is a good moment to save work and stop animations. Windows
reports it for minimized windows. On Linux it needs GTK 4.12 and a desktop which
tells applications about it. Never rely on it to run before the program ends.

Fields are copied before the provider snapshot is released, including cleanup
when a field cannot be read. A retained event therefore describes the original
event even after another mutation or window close. Its copied target handle
can still become stale.

Polling is nonblocking and processes a bounded batch of provider work. An ordinary
event loop sleeps briefly when it receives `Option.None`; the example uses
16 milliseconds. Call UI operations from the context's creation thread and use
one UI thread in the process. Worker jobs should return application data for
that thread to apply.

## Explicit model bindings

`create-text-model(initial)` constructs a `TextModel` with a `content` field;
`create-flag-model(initial)` constructs a `FlagModel` with an `enabled` field.
Records share identity when assigned. Construct another model for independent
state.

| Operation | Behavior |
| --- | --- |
| `update-text-model(model, next-value)`, `update-flag-model(model, next-value)` | Update model state and return whether it changed. |
| `sync-text(widget, model)`, `sync-flag(widget, model)` | Read the widget, write only if different, and return `Result<boolean,text>` indicating whether a write was needed. |
| `apply-text-event(model, widget, event)`, `apply-flag-event(model, widget, event)` | Update the model only for the matching widget and event kind; return whether the model changed. |

Programmatic text and checked-state setters suppress feedback events. Model
synchronization also compares values before writing. The application decides
when to synchronize and which dependent views to refresh; this is not an
automatic subscription or asynchronous command system.

## Bounds and errors

The provider validates text as NUL-free UTF-8. A value is limited to 1 MiB;
entries additionally accept at most 16,384 Unicode scalar values, and text
areas 262,144. A drop-down or list holds at most 65,536 lines, tooltips and
placeholders 1,024 characters and a dialog 16,384. Input typed on Windows is bounded in UTF-16 units, where a line
break counts as two. One very long unbroken line can be slow to wrap. Window
dimensions are 1–16,384 pixels, margins and spacing are 0–4,096 pixels, and grid
coordinates and extents must remain within the provider's 0–65,535 range.

Each context allows 64 windows and 4,096 registered nodes, including windows.
It bounds queued events and outstanding snapshots at 4,096 each, with separate
16 MiB budgets for retained labels and event text. An image file is at most
32 MiB, 8,192 pixels on a side and 33,554,432 pixels in total, and a context
retains at most 67,108,864 decoded pixels. Queue overflow is reported
as an error rather than silently presenting a complete event stream. Handle
validation and these limits apply equally to VM and native execution.

Errors describe the failed operation or violated bound. Handle errors do not
grant access to another context's objects. GTK supplies system styling, fonts
and baseline accessibility behavior. Custom drawing, nested menus,
tabs, tables, horizontal scrolling, label wrapping, a visual designer, and
providers for other operating systems are outside this release.

## Testing

The pure model tests are colocated in `nilstd/src/ui/models.matrix` and need no
display. The `nil.std.ui.gtk.desktop` suite in `tests/ui/gtk_desktop.matrix`
exercises real controls, layouts, bindings, immutable event copies, errors and
closed handles. `nil.std.ui.desktop.controls` in `tests/ui/desktop_controls.matrix`
does so for choices, ranges, menus, dialogs and the clipboard, except on macOS.
The separate `nil.std.ui.gtk.interaction` suite checks actual
keyboard input and a window-manager close request.

`nil.ui-display` runs the desktop suites through both routes when native
compilation is enabled. On Linux it uses a private Xvfb display and X11 input
driver, without sending input to an existing desktop session. On Windows its
separate harness requires an existing interactive desktop, and posts input only
to verified test windows belonging to its private process Job. It does not use
global input injection, change focus or switch desktops. Desktop interaction cases
run sequentially with `niltest --jobs 1`; see [compiler-backed testing](../tools/testing.md)
for filtering, reports and timeouts.

The macOS harness uses a test-only library inside each owning process to send
input through its verified AppKit responder chain. It exercises the same Matrix
interaction source and records process-bound evidence without Accessibility
permissions or global input. A test compiler adapter removes that injection
before invoking the real compiler and host linker. Neither fixture is installed
in the SDK. At `5a98403`, both hosted Mac architectures pass all ten desktop and
interaction cases across the interpreter and native routes.

The same display harness checks real GTK window counts during VM pauses and
after completion, faults, resets, reloads and destruction. Native context
completion/restart releases windows, while copied text remains valid across
managed collection. CI installs the optional GTK/Xvfb dependencies so desktop
coverage is required there; local builds without them report a test skip.
The Windows harness's `--require-display` mode turns a missing desktop into a
qualification failure. Optional headless mode checks an explicitly configured
desktop before allowing a skip; any failure after starting a display fixture
remains a failure. A headless skip is not desktop qualification. Linux loader
probes separately cover GTK library selection and rejection before initialization.

/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#pragma once
#include <cstdint>
#include <memory>
#include <functional>
#include <string>
#include <vector>

namespace ny::webview { class Context; }
namespace ny::ui {
struct Result {
  std::int64_t number = 0;
  std::string text;
  std::string error;
  explicit operator bool() const noexcept { return error.empty(); }
};

// Checks provider availability without opening a display. Linux loads GTK 4;
// Windows and macOS use their linked Win32 and AppKit providers. Availability
// alone does not establish that an interactive desktop session is usable.
bool available() noexcept;

// Handles are nonzero, process-unique, and owned by one Context. No toolkit
// pointers cross this boundary. UI calls run on the context's creation thread
// and obey the selected provider's process-level UI thread requirements.
// On macOS that thread must always be the process main thread, including first
// initialization. This requirement also applies to embedded/VM/debugger hosts.
class Context {
public:
  Context();
  ~Context();
  Context(const Context &) = delete;
  Context &operator=(const Context &) = delete;
  void clear() noexcept;

  // Creates a real window with an automatic vertical root box. Explicit
  // present is set_number(window, "visible", 1); creation remains hidden.
  Result window(const std::string &title, std::int64_t width, std::int64_t height);
  // kind: column, row, grid, label, button, entry, checkbox, text_area,
  // scroll, image. Parent must be a window/container in this context. A scroll
  // area is a container: its children form a column that scrolls vertically.
  // An image's label is its accessible description; set_image supplies pixels. Grid children initially occupy successive
  // rows; grid_attach repositions an existing child of that exact grid.
  // Text is at most 1 MiB per value and 16 MiB of stored labels per context;
  // single-line entries accept at most 16384 Unicode scalar values and
  // multi-line text areas at most 262144. Text areas use "\n" line endings.
  Result widget(const std::string &kind, std::int64_t parent, const std::string &label);
  //
  // password is an entry which hides its text. select (a drop-down) and list
  // take their items from the lines of their text; at most 65536. radio
  // buttons with the same parent exclude each other. slider and progress show
  // an integer in a range; their text is the name assistive technology reads,
  // as for a separator. A menu's parent is a window, and menu_item, menu_check
  // and separator may have a menu as parent: those appear in the window's menu
  // bar and take no part in layout.
  Result grid_attach(std::int64_t grid, std::int64_t child, std::int64_t column,
                     std::int64_t row, std::int64_t column_span, std::int64_t row_span);
  // Linux free_area children are hidden until their first placement. Rectangles
  // use logical pixels. Raising a child preserves focus and mounted content.
  Result place_widget(std::int64_t area, std::int64_t child, std::int64_t x,
                      std::int64_t y, std::int64_t width, std::int64_t height);
  Result raise_widget(std::int64_t child);
  Result set_text(std::int64_t handle, const std::string &text);
  Result read_text(std::int64_t handle);
  // Loads a PNG or JPEG file into an image widget. The file is at most 32 MiB
  // and its sides at most 8192 pixels. Failure keeps the previous picture.
  Result set_image(std::int64_t handle, const std::string &path);
  // property: shortcut (menu items, such as "Ctrl+Shift+S" or "F5"), tooltip
  // (any widget), placeholder (entry and password). Empty text removes it.
  Result set_string(std::int64_t handle, const std::string &property, const std::string &text);
  // Opens a dialog which blocks the window, not the caller, and returns its
  // handle. One may be open per window, which must be visible. kind: message
  // and confirm show detail as the text; open takes comma-separated file
  // extensions, or nothing for all files; save takes a suggested file name.
  // Event 7 reports the answer. Closing the window discards the dialog.
  Result dialog(std::int64_t window, const std::string &kind, const std::string &title, const std::string &detail);
  // Closes an open dialog as if the user had declined. Event 7 still follows.
  Result dismiss_dialog(std::int64_t dialog);
  Result set_clipboard(std::int64_t window, const std::string &text);
  // Event 8 delivers the clipboard's text, empty if it holds none.
  Result request_clipboard(std::int64_t window);
  // Opens an https, http or mailto address in the user's own program for it.
  Result open_link(std::int64_t window, const std::string &address);
  // Setter flags require exactly 0/1: visible, sensitive, hexpand, vexpand,
  // checked (checkbox only). focus accepts only 1 and requests keyboard focus.
  // Bounds: spacing/margin/margin_start/margin_end/
  // margin_top/margin_bottom 0..4096; width/height 1..16384 (window only).
  // Read supports those properties, plus kind, parent, width and height
  // (allocated widget size, or requested window size before realization).
  // effective_visible/effective_sensitive include ancestor flags. focus reads
  // the window's focus target, including a compound widget's internal child.
  // request_width/request_height 0..16384 (text area, scroll area and image;
  // 0 restores the default). scroll_y sets a scroll area's offset in pixels and
  // is limited to the content once it is laid out; scroll_max reads the limit.
  // image_width/image_height read the loaded picture's pixels, or 0.
  // kind codes: window=0,column=1,row=2,grid=3,label=4,button=5,entry=6,
  // checkbox=7,text_area=8,scroll=9,image=10,password=11,select=12,radio=13,
  // slider=14,progress=15,separator=16,list=17,menu=18,menu_item=19,menu_check=20.
  // selected is a zero-based item. New items select the first one of a
  // drop-down and none (-1) of a list; only a list accepts -1. minimum, maximum
  // and value stay within +-1000000000; a bound pushes the other one and the
  // value along. checked applies to checkbox, radio (only 1) and menu_check.
  // Menus accept only sensitive and checked.
  Result set_number(std::int64_t handle, const std::string &property, std::int64_t value);
  Result read_number(std::int64_t handle, const std::string &property);
  // Button/checkbox activation uses the platform's actual control activation path.
  Result activate(std::int64_t handle);
#ifdef __linux__
  // Live debugger only. Stay on the owning thread and within this context.
  bool live_pump();
  Result live_handles(std::int64_t after, std::vector<std::int64_t> &ids);
  Result live_input(std::int64_t handle, const std::string &action,
                    const std::string &text = {}, std::int64_t number = 0);
#endif
  // Nonblocking: pumps a bounded number of platform events, then snapshots one
  // event for this window. number==0 means no event, solely in this private ABI.
  Result poll(std::int64_t window);
  // Immutable snapshot fields: kind, target, window, checked, value. Event kinds:
  // 1 button activation; 2 entry or text area changed; 3 checkbox or menu
  // check toggled, or radio button chosen; 4 close requested; 5 item selected
  // (value is its index); 6 slider moved (value); 7 dialog finished (target is
  // the dialog, checked whether it was accepted, text the chosen path);
  // 8 clipboard text; 9 window hidden by the system, which may stop the
  // program; 10 window back. 9 and 10 arrive only where the platform reports
  // them. Menu items send 1. The target of 4, 8, 9 and 10 is the window.
  // Programmatic set_text/set_number(checked) suppress change notifications.
  // Consecutive unread changes of one text area, selection or slider are delivered as the last one.
  Result event_number(std::int64_t snapshot, const std::string &field);
  Result event_text(std::int64_t snapshot);
  Result release_event(std::int64_t snapshot);
  // Removes a non-window widget and its subtree from its parent layout,
  // invalidating all descendant handles and their queued/saved events.
  // Unrelated controls and windows remain live; use close for windows.
  Result destroy_widget(std::int64_t handle);
  // Destroys a window and invalidates its descendants and queued/saved events.
  Result close(std::int64_t window);

private:
  friend class ny::webview::Context;
  // The toolkit pointer is a private, synchronous loan to the WebView
  // provider. The weak hook expires immediately when the child is closed.
  Result reserve_webview(std::int64_t parent, std::weak_ptr<std::function<void()>> close, void *&box);
  struct Impl;
  std::shared_ptr<Impl> impl_;
};
} // namespace ny::ui

/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
// macOS provider for the ui.v1 contract, built instead of the GTK provider on
// Darwin: one toolkit per platform. The observable contract is the one stated
// in ui_runtime.hpp and shared with the other providers through
// ui_runtime_shared.hpp -- identical handles, limits, error text, kind codes
// and event kinds. Only the toolkit beneath it differs.
//
// AppKit replaces the earlier GTK-on-macOS provider because a GTK process
// never runs -[NSApplication run]; AppKit answers accessibility requests from
// the main run loop, so such a process has no accessibility hierarchy at all
// and is invisible to assistive technology and to directed input.
//
// AppKit has no box or grid container either, so containers are plain views
// and this file owns the layout pass, exactly as the Win32 provider does.
#include "ui_runtime.hpp"
#include "ui_runtime_shared.hpp"
#include "ui_image.hpp"
#include "ui_layout.hpp"

#include <algorithm>
#include <atomic>
#include <cmath>
#include <deque>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#include <pthread.h>

#import <AppKit/AppKit.h>
#import <CoreGraphics/CoreGraphics.h>
#import <Foundation/Foundation.h>

namespace ny::ui {
namespace {
const char *not_on_macos = "this control or operation is not available on macOS yet";

// Control metrics. The provider owns layout, so natural sizes come from each
// control's own fitting size with the padding AppKit expects around it.
constexpr CGFloat minimum_entry_width = 120;
constexpr CGFloat control_padding = 4;

NSString *to_ns(const std::string &text) {
  NSString *value = [[NSString alloc] initWithBytes:text.data()
                                             length:static_cast<NSUInteger>(text.size())
                                           encoding:NSUTF8StringEncoding];
  return value ?: @"";
}

bool from_ns(NSString *value, std::string &out) {
  if (!value) { out.clear(); return true; }
  const char *bytes = [value UTF8String];
  if (!bytes) return false;
  // NSString may contain U+0000. Preserve its bytes so valid_text rejects it
  // instead of accepting the prefix before the first NUL.
  out.assign(bytes, [value lengthOfBytesUsingEncoding:NSUTF8StringEncoding]);
  return true;
}

bool valid_entry(NSString *value) {
  std::string text;
  return from_ns(value, text) && valid_text(text) && entry_text_fits(text);
}

// Whether an edit keeps a text area within the contract. A string never has
// more Unicode scalar values than UTF-16 units, so ordinary edits need no copy.
bool valid_area_edit(NSString *current, NSRange range, NSString *replacement) {
  if (!replacement) return true; // Attribute change only.
  std::string added;
  if (!from_ns(replacement, added) || !valid_text(added)) return false;
  if (current.length - range.length + replacement.length <= max_area_characters) return true;
  std::string result;
  return from_ns([current stringByReplacingCharactersInRange:range withString:replacement], result) &&
         area_text_fits(result);
}

// A window server session is required before any window is created, so the
// failure names the cause instead of surfacing a late AppKit error.
bool window_server_available() {
  return CGMainDisplayID() != 0;
}

struct Platform {
  std::mutex thread_mutex;
  std::thread::id ui_thread;
  bool initialized = false;
};
Platform &platform() { static Platform *value = new Platform; return *value; }

} // namespace
} // namespace ny::ui

// Flipped so layout runs top-down, matching the other providers and the
// contract's description of rows and columns.
@interface NyUiContainer : NSView
@end
@implementation NyUiContainer
- (BOOL)isFlipped { return YES; }
@end

// Each text area owns its undo history. The window's shared one would keep
// ranges of a document that set_text has since replaced.
@interface NyUiTextView : NSTextView
@property(nonatomic, strong) NSUndoManager *history;
@end
@implementation NyUiTextView
- (NSUndoManager *)undoManager {
  if (!self.history) self.history = [[NSUndoManager alloc] init];
  return self.history;
}
@end

// Validate edits before the field editor commits them, including paste and
// replacements in the middle of a string. NSString.length counts UTF-16 code
// units; the common validator counts the contract's Unicode scalar values.
@interface NyUiEntryFormatter : NSFormatter
@end
@implementation NyUiEntryFormatter
- (NSString *)stringForObjectValue:(id)object {
  return [object isKindOfClass:[NSString class]] ? object : nil;
}
- (BOOL)getObjectValue:(id *)object forString:(NSString *)string errorDescription:(NSString **)error {
  if (!ny::ui::valid_entry(string)) return NO;
  if (object) *object = string;
  return YES;
}
- (BOOL)isPartialStringValid:(NSString **)string proposedSelectedRange:(NSRangePointer)selection
              originalString:(NSString *)original originalSelectedRange:(NSRange)originalSelection
            errorDescription:(NSString **)error {
  return string && ny::ui::valid_entry(*string);
}
@end

// The delivery block is built inside Context::Impl, which is private to
// Context; a block carries that access, where naming the type here could not.
typedef void (^NyUiDeliver)(id sender, long long kind);

@interface NyUiTarget : NSObject <NSWindowDelegate, NSTextFieldDelegate, NSTextViewDelegate>
@property(nonatomic, copy) NyUiDeliver deliver;
@property(nonatomic, copy) void (^relayout)(NSWindow *);
- (void)buttonAction:(id)sender;
- (void)checkAction:(id)sender;
@end

@implementation NyUiTarget
- (void)buttonAction:(id)sender { if (self.deliver) self.deliver(sender, 1); }
- (void)checkAction:(id)sender { if (self.deliver) self.deliver(sender, 3); }
- (void)controlTextDidChange:(NSNotification *)notification {
  if (self.deliver) self.deliver(notification.object, 2);
}
- (void)textDidChange:(NSNotification *)notification {
  if (self.deliver) self.deliver(notification.object, 2);
}
- (BOOL)textView:(NSTextView *)view shouldChangeTextInRange:(NSRange)range replacementString:(NSString *)replacement {
  return ny::ui::valid_area_edit(view.string, range, replacement);
}
- (BOOL)textView:(NSTextView *)view doCommandBySelector:(SEL)command {
  // Tab moves keyboard focus, as it does from every other control.
  if (command == @selector(insertTab:)) { [view.window selectNextKeyView:nil]; return YES; }
  if (command == @selector(insertBacktab:)) { [view.window selectPreviousKeyView:nil]; return YES; }
  return NO;
}
- (BOOL)windowShouldClose:(NSWindow *)sender {
  if (self.deliver) self.deliver(sender, 4);
  // Matrix decides when to close; AppKit must not destroy a live handle.
  return NO;
}
- (void)windowDidResize:(NSNotification *)notification {
  if (self.relayout) self.relayout(notification.object);
}
@end

namespace ny::ui {

struct Context::Impl : std::enable_shared_from_this<Impl> {
  struct Node {
    Kind kind = Kind::window;
    NSWindow *window_object = nil; // Windows only.
    NSView *view = nil;            // Every node, including a window's root.
    NSView *content = nil;         // A scroll area's document view, which holds its children.
    NSTextView *text_view = nil;   // A text area's editor inside its scroll view.
    std::int64_t parent = 0, window = 0;
    std::int64_t image_width = 0, image_height = 0;
    std::int64_t scroll_max = 0;
    std::string text;
    std::map<std::string, std::int64_t> properties;
    Placement placement;
    NSRect allocation = NSZeroRect;
    unsigned suppress = 0;
    bool event_failure = false;
  };
  std::thread::id owner = std::this_thread::get_id();
  std::map<std::int64_t, Node> nodes;
  std::map<void *, std::int64_t> handles;      // view or window -> handle
  std::deque<Event> events;
  std::map<std::int64_t, Event> snapshots;
  std::size_t event_bytes = 0, snapshot_bytes = 0, text_bytes = 0;
  std::int64_t image_pixels = 0;
  std::atomic<bool> active{true};
  bool tearing_down = false;
  NyUiTarget *target = nil;

  static std::mutex &deferred_mutex() { static auto *m = new std::mutex; return *m; }
  static std::vector<std::shared_ptr<Impl>> &deferred() {
    static auto *v = new std::vector<std::shared_ptr<Impl>>; return *v;
  }
  static void drain() {
    std::vector<std::shared_ptr<Impl>> pending;
    { std::lock_guard<std::mutex> lock(deferred_mutex()); pending.swap(deferred()); }
    for (auto &item : pending) item->dispose();
  }
  Result check() {
    if (owner != std::this_thread::get_id()) return failure("context must be used on its creation thread");
    if (!active.load()) return failure("context has been closed");
    // AppKit services its windows and accessibility from the main run loop.
    if (!pthread_main_np()) return failure("AppKit must be used on the process UI thread (macOS main thread)");
    auto &p = platform();
    bool initialized;
    {
      std::lock_guard<std::mutex> lock(p.thread_mutex);
      if (p.initialized && p.ui_thread != std::this_thread::get_id())
        return failure("AppKit must be used on the process UI thread");
      initialized = p.initialized;
    }
    if (initialized) drain();
    return success();
  }
  Result initialize() {
    if (auto result = check(); !result) return result;
    auto &p = platform();
    std::lock_guard<std::mutex> lock(p.thread_mutex);
    if (p.initialized) {
      if (p.ui_thread != std::this_thread::get_id())
        return failure("AppKit must be used on the process UI thread");
      return success();
    }
    if (!window_server_available())
      return failure("AppKit could not open a display; a working macOS window server session is required");
    @autoreleasepool {
      NSApplication *application = [NSApplication sharedApplication];
      if (!application) return failure("AppKit could not create the shared application");
      // Accessory keeps the provider out of the Dock and the menu bar while
      // still giving real, answerable windows.
      [application setActivationPolicy:NSApplicationActivationPolicyAccessory];
      [application finishLaunching];
    }
    p.ui_thread = std::this_thread::get_id();
    p.initialized = true;
    return success();
  }
  Node *find(std::int64_t handle) {
    auto found = nodes.find(handle);
    return found == nodes.end() ? nullptr : &found->second;
  }
  static Result bad_handle() { return failure("unknown, closed, or foreign widget handle"); }

  std::int64_t handle_of(void *object) const {
    auto found = handles.find(object);
    return found == handles.end() ? 0 : found->second;
  }

  bool effective_sensitive(const Node &node) {
    for (const Node *current = &node;;) {
      const auto found = current->properties.find("sensitive");
      if (found != current->properties.end() && found->second == 0) return false;
      if (!current->parent) break;
      auto *next = find(current->parent);
      if (!next) break;
      current = next;
    }
    return true;
  }
  NSView *focused_view(std::int64_t window) {
    const auto *top = find(window);
    if (!top || !top->window_object) return nil;
    NSResponder *responder = top->window_object.firstResponder;
    if (!responder) return nil;
    // AppKit temporarily focuses the shared field editor, not NSTextField.
    for (const auto &[id, candidate] : nodes) {
      (void)id;
      if (candidate.window == window && candidate.kind == Kind::entry &&
          [(NSTextField *)candidate.view currentEditor] == responder) return candidate.view;
    }
    return [responder isKindOfClass:[NSView class]] ? (NSView *)responder : nil;
  }
  bool focused(const Node &node) {
    NSView *view = focused_view(node.window);
    return view && (view == node.view || [view isDescendantOf:node.view]);
  }
  void sync_sensitivity(std::int64_t window) {
    for (auto &[id, node] : nodes) {
      (void)id;
      if (node.window != window || container(node.kind)) continue;
      const bool enabled = effective_sensitive(node);
      if (!enabled && focused(node)) {
        if (auto *top = find(window)) [top->window_object makeFirstResponder:nil];
      }
      set_enabled(node, enabled);
    }
  }
  static void set_enabled(const Node &node, bool enabled) {
    if (node.kind == Kind::text_area) {
      node.text_view.editable = enabled ? YES : NO;
      node.text_view.selectable = enabled ? YES : NO;
      node.text_view.textColor = enabled ? NSColor.textColor : NSColor.disabledControlTextColor;
    } else ((NSControl *)node.view).enabled = enabled ? YES : NO;
  }
  std::int64_t scroll_position(const Node &node) const {
    const auto offset = std::llround(((NSScrollView *)node.view).contentView.bounds.origin.y);
    // Elastic scrolling briefly leaves the content's range.
    return std::max<std::int64_t>(0, std::min<std::int64_t>(offset, node.scroll_max));
  }
  void scroll_to(Node &node, std::int64_t offset) {
    @autoreleasepool {
      NSScrollView *area = (NSScrollView *)node.view;
      [area.contentView scrollToPoint:NSMakePoint(0, static_cast<CGFloat>(std::min(offset, node.scroll_max)))];
      [area reflectScrolledClipView:area.contentView];
    }
  }
  // Drops a node's accounting, handle lookups and views.
  void release(Node &node) {
    handles.erase((__bridge void *)node.view);
    if (node.text_view) { node.text_view.delegate = nil; handles.erase((__bridge void *)node.text_view); }
    text_bytes -= node.text.size();
    image_pixels -= node.image_width * node.image_height;
    node.view = nil; node.content = nil; node.text_view = nil;
  }
  bool effective_visible(const Node &node) {
    for (const Node *current = &node;;) {
      const auto found = current->properties.find("visible");
      const bool shown = current->kind == Kind::window
          ? (found != current->properties.end() && found->second != 0)
          : (found == current->properties.end() || found->second != 0);
      if (!shown) return false;
      if (!current->parent) break;
      auto *next = find(current->parent);
      if (!next) break;
      current = next;
    }
    return true;
  }

  void enqueue(std::int64_t handle, std::int64_t kind) noexcept {
    const auto mark_failure = [&] {
      if (const auto *node = find(handle))
        if (auto *window = find(node->window)) window->event_failure = true;
    };
    try {
      auto *node = find(handle);
      if (!node || node->suppress || tearing_down) return;
      if (kind != 4 && !effective_sensitive(*node)) return;
      Event event{kind, handle, node->window, 0, {}};
      if (kind == 2) {
        NSString *value = node->kind == Kind::text_area ? node->text_view.string
                                                        : ((NSTextField *)node->view).stringValue;
        if (!from_ns(value, event.text)) { mark_failure(); return; }
        if (node->kind == Kind::text_area) event.text = normalize_lines(event.text);
        if (!valid_text(event.text)) { mark_failure(); return; }
      } else if (kind == 3) {
        auto *button = ((NSButton *)node->view);
        event.checked = button.state == NSControlStateValueOn ? 1 : 0;
      }
      // Each change carries the whole text. Keep only the last of an unread run
      // so typing in a long document cannot exhaust the event text budget.
      if (kind == 2 && node->kind == Kind::text_area && !events.empty() &&
          events.back().kind == 2 && events.back().target == handle) {
        event_bytes -= events.back().text.size(); events.pop_back();
      }
      if (events.size() >= max_events || event.text.size() > max_event_text_bytes - event_bytes) {
        mark_failure(); return;
      }
      events.push_back(std::move(event));
      event_bytes += events.back().text.size();
    } catch (...) { mark_failure(); }
  }

  // ---- layout -------------------------------------------------------------
  std::vector<std::int64_t> children_of(std::int64_t handle) {
    std::vector<std::int64_t> result;
    for (const auto &[id, node] : nodes)
      if (node.parent == handle) result.push_back(id);
    return result;
  }
  std::map<std::int64_t, std::vector<std::int64_t>> layout_children_cache;
  std::map<std::int64_t, std::pair<bool, bool>> layout_expansion_cache;
  std::map<std::int64_t, NSSize> layout_natural_cache;
  std::map<std::int64_t, NSSize> layout_content_cache; // Scroll areas only.
  // Overlay scrollers float above the content; legacy ones take space.
  static CGFloat scroller_width(const Node &node) {
    return ((NSScrollView *)node.view).scrollerStyle == NSScrollerStyleLegacy
        ? std::ceil([NSScroller scrollerWidthForControlSize:NSControlSizeRegular scrollerStyle:NSScrollerStyleLegacy]) : 0;
  }
  bool layout_visible(const Node &node) const {
    const auto value = node.properties.find("visible");
    return value == node.properties.end() || value->second != 0;
  }
  const std::vector<std::int64_t> &layout_children(std::int64_t handle) const {
    static const std::vector<std::int64_t> empty;
    const auto found = layout_children_cache.find(handle);
    return found == layout_children_cache.end() ? empty : found->second;
  }
  bool expands(const Node &node, const char *axis) const {
    const auto id = handle_of((__bridge void *)node.view);
    const auto found = layout_expansion_cache.find(id);
    return found != layout_expansion_cache.end() && (axis[0] == 'h' ? found->second.first : found->second.second);
  }
  static std::int64_t requested(const Node &node, const char *name, std::int64_t fallback = 0) {
    const auto found = node.properties.find(name);
    return found == node.properties.end() || !found->second ? fallback : found->second;
  }
  std::int64_t property(const Node &node, const char *name, std::int64_t fallback = 0) {
    auto found = node.properties.find(name);
    if (found != node.properties.end()) return found->second;
    auto all = node.properties.find("margin");
    if (all != node.properties.end() && std::string(name).rfind("margin_", 0) == 0) return all->second;
    return fallback;
  }
  NSSize natural(std::int64_t handle) {
    const auto cached = layout_natural_cache.find(handle);
    if (cached != layout_natural_cache.end()) return cached->second;
    auto *node = find(handle);
    if (!node) return NSMakeSize(0, 0);
    NSSize size = NSMakeSize(0, 0);
    switch (node->kind) {
    case Kind::label:
    case Kind::button:
    case Kind::checkbox:
    case Kind::entry: {
      size = node->view.fittingSize;
      if (node->kind == Kind::entry) size.width = std::max(size.width, minimum_entry_width);
      size.width += control_padding;
      size.height += control_padding;
      break;
    }
    case Kind::text_area:
      size = NSMakeSize(requested(*node, "request_width", default_area_width),
                        requested(*node, "request_height", default_area_height));
      break;
    case Kind::image: {
      const auto extent = image_extent(node->image_width, node->image_height,
                                       requested(*node, "request_width"), requested(*node, "request_height"));
      size = NSMakeSize(extent.width, extent.height);
      break;
    }
    default: {
      const auto kids = layout_children(handle);
      const auto spacing = static_cast<CGFloat>(property(*node, "spacing"));
      if (node->kind == Kind::grid) {
        std::vector<layout::Item> columns, rows;
        for (auto id : kids) {
          const auto &child = nodes.at(id);
          const auto wanted = natural(id);
          columns.push_back({child.placement.column, child.placement.columns,
                            static_cast<layout::Pixel>(std::ceil(wanted.width)), expands(child, "hexpand")});
          rows.push_back({child.placement.row, child.placement.rows,
                         static_cast<layout::Pixel>(std::ceil(wanted.height)), expands(child, "vexpand")});
        }
        size.width = static_cast<CGFloat>(layout::arrange(columns, spacing).natural);
        size.height = static_cast<CGFloat>(layout::arrange(rows, spacing).natural);
      } else {
        const bool vertical = node->kind != Kind::row;
        for (auto id : kids) {
          const auto wanted = natural(id);
          if (vertical) { size.width = std::max(size.width, wanted.width); size.height += wanted.height; }
          else { size.height = std::max(size.height, wanted.height); size.width += wanted.width; }
        }
        if (!kids.empty()) {
          const auto gaps = spacing * (kids.size() - 1);
          if (vertical) size.height += gaps; else size.width += gaps;
        }
      }
      if (node->kind == Kind::scroll) {
        layout_content_cache.emplace(handle, size);
        size.width = std::max<CGFloat>(size.width + scroller_width(*node), requested(*node, "request_width"));
        size.height = requested(*node, "request_height", default_scroll_height);
      }
      break;
    }
    }
    if (node->kind != Kind::window) {
      size.width += property(*node, "margin_start") + property(*node, "margin_end");
      size.height += property(*node, "margin_top") + property(*node, "margin_bottom");
    }
    size.width = layout::native_extent(static_cast<layout::Pixel>(std::ceil(size.width)));
    size.height = layout::native_extent(static_cast<layout::Pixel>(std::ceil(size.height)));
    layout_natural_cache.emplace(handle, size);
    return size;
  }
  void place_one(std::int64_t handle, NSRect area, std::vector<std::pair<std::int64_t, NSRect>> &pending) {
    auto *node = find(handle);
    if (!node) return;
    const auto right = layout::native_extent(static_cast<layout::Pixel>(area.origin.x + area.size.width));
    const auto bottom = layout::native_extent(static_cast<layout::Pixel>(area.origin.y + area.size.height));
    area.origin.x = layout::native_extent(static_cast<layout::Pixel>(area.origin.x));
    area.origin.y = layout::native_extent(static_cast<layout::Pixel>(area.origin.y));
    area.size.width = std::max<CGFloat>(0, right - area.origin.x);
    area.size.height = std::max<CGFloat>(0, bottom - area.origin.y);
    if (node->kind != Kind::window) {
      area.origin.x = layout::native_extent(static_cast<layout::Pixel>(area.origin.x) + property(*node, "margin_start"));
      area.origin.y = layout::native_extent(static_cast<layout::Pixel>(area.origin.y) + property(*node, "margin_top"));
      area.size.width = right - property(*node, "margin_end") - area.origin.x;
      area.size.height = bottom - property(*node, "margin_bottom") - area.origin.y;
      if (area.size.width < 0) area.size.width = 0;
      if (area.size.height < 0) area.size.height = 0;
      node->allocation = area;
      [node->view setFrame:area];
    } else {
      node->allocation = area;
    }
    if (!container(node->kind)) return;

    NSRect inner = NSMakeRect(0, 0, area.size.width, area.size.height);
    if (node->kind == Kind::window) {
      inner.origin.x += property(*node, "margin_start");
      inner.origin.y += property(*node, "margin_top");
      inner.size.width -= property(*node, "margin_start") + property(*node, "margin_end");
      inner.size.height -= property(*node, "margin_top") + property(*node, "margin_bottom");
      [node->view setFrame:NSMakeRect(0, 0, area.size.width, area.size.height)];
    }
    if (node->kind == Kind::scroll) {
      const auto content = layout_content_cache.find(handle);
      const CGFloat height = layout::native_extent(static_cast<layout::Pixel>(
          content == layout_content_cache.end() ? 0 : std::ceil(content->second.height)));
      const auto offset = scroll_position(*node);
      node->scroll_max = static_cast<std::int64_t>(std::max<CGFloat>(0, height - inner.size.height));
      if (node->scroll_max) inner.size.width = std::max<CGFloat>(0, inner.size.width - scroller_width(*node));
      inner.size.height = std::max(inner.size.height, height);
      [node->content setFrame:inner];
      scroll_to(*node, offset);
    }
    if (inner.size.width < 0) inner.size.width = 0;
    if (inner.size.height < 0) inner.size.height = 0;

    const auto kids = layout_children(handle);
    if (kids.empty()) return;
    const auto spacing = static_cast<CGFloat>(property(*node, "spacing"));

    if (node->kind == Kind::grid) {
      std::vector<layout::Item> columns, rows;
      for (auto id : kids) {
        const auto &child = nodes.at(id);
        const auto wanted = natural(id);
        columns.push_back({child.placement.column, child.placement.columns,
                          static_cast<layout::Pixel>(std::ceil(wanted.width)), expands(child, "hexpand")});
        rows.push_back({child.placement.row, child.placement.rows,
                       static_cast<layout::Pixel>(std::ceil(wanted.height)), expands(child, "vexpand")});
      }
      const auto horizontal = layout::arrange(columns, static_cast<layout::Pixel>(spacing),
          static_cast<layout::Pixel>(inner.size.width));
      const auto vertical = layout::arrange(rows, static_cast<layout::Pixel>(spacing),
          static_cast<layout::Pixel>(inner.size.height));
      for (auto id : kids) {
        const auto &child = nodes.at(id);
        const auto left = inner.origin.x + horizontal.positions.at(static_cast<std::size_t>(child.placement.column));
        const auto top = inner.origin.y + vertical.positions.at(static_cast<std::size_t>(child.placement.row));
        const auto width = horizontal.extent(child.placement.column, child.placement.columns);
        const auto height = vertical.extent(child.placement.row, child.placement.rows);
        pending.emplace_back(id, NSMakeRect(left, top, width, height));
      }
      return;
    }

    const bool vertical = node->kind != Kind::row;
    std::vector<layout::Item> items;
    for (auto id : kids) {
      const auto &child = nodes.at(id);
      const auto wanted = natural(id);
      items.push_back({static_cast<std::int64_t>(items.size()), 1,
          static_cast<layout::Pixel>(std::ceil(vertical ? wanted.height : wanted.width)),
          expands(child, vertical ? "vexpand" : "hexpand")});
    }
    const auto axis = layout::arrange(items, static_cast<layout::Pixel>(spacing),
        static_cast<layout::Pixel>(vertical ? inner.size.height : inner.size.width));
    for (std::size_t index = 0; index < kids.size(); ++index) {
      const auto offset = axis.positions[index], length = axis.sizes[index];
      const NSRect target = vertical
          ? NSMakeRect(inner.origin.x, inner.origin.y + offset, inner.size.width, length)
          : NSMakeRect(inner.origin.x + offset, inner.origin.y, length, inner.size.height);
      pending.emplace_back(kids[index], target);
    }
  }
  void place(std::int64_t handle, NSRect area) {
    std::vector<std::pair<std::int64_t, NSRect>> pending{{handle, area}};
    while (!pending.empty()) {
      const auto next = pending.back(); pending.pop_back();
      place_one(next.first, next.second, pending);
    }
  }
  void measure_layout(std::int64_t window) {
    layout_children_cache.clear(); layout_expansion_cache.clear(); layout_natural_cache.clear(); layout_content_cache.clear();
    for (const auto &[id, node] : nodes)
      if (node.window == window && node.parent && layout_visible(node)) layout_children_cache[node.parent].push_back(id);
    // Handles increase at creation and a parent must already exist. Reverse
    // order therefore measures each descendant before its parent, without
    // recursive expansion/measurement or stack growth for deeply nested UI.
    for (auto it = nodes.rbegin(); it != nodes.rend(); ++it) {
      const auto &[id, node] = *it;
      if (node.window != window) continue;
      bool horizontal = false, vertical = false;
      for (auto child : layout_children(id)) {
        const auto &flags = layout_expansion_cache.at(child);
        horizontal = horizontal || flags.first; vertical = vertical || flags.second;
      }
      const auto flag = [&](const char *name, bool descendants) {
        const auto local = node.properties.find(name);
        return layout::expands(local == node.properties.end() ? std::nullopt : std::optional<bool>(local->second != 0),
                               layout_visible(node), descendants);
      };
      layout_expansion_cache.emplace(id, std::make_pair(flag("hexpand", horizontal), flag("vexpand", vertical)));
      (void)natural(id);
    }
  }
  void relayout(std::int64_t window) {
    auto *node = find(window);
    if (!node || node->kind != Kind::window) return;
    measure_layout(window);
    NSRect content = [node->window_object contentRectForFrameRect:node->window_object.frame];
    if (content.size.width <= 0 || content.size.height <= 0)
      content = NSMakeRect(0, 0, static_cast<CGFloat>(property(*node, "width", 1)),
                           static_cast<CGFloat>(property(*node, "height", 1)));
    place(window, NSMakeRect(0, 0, content.size.width, content.size.height));
  }

  // Built here so the block closes over a weak reference with full access to
  // Impl; the target itself never names the private type.
  NyUiTarget *make_target() {
    NyUiTarget *created = [[NyUiTarget alloc] init];
    std::weak_ptr<Impl> weak = weak_from_this();
    created.deliver = ^(id sender, long long kind) {
      auto impl = weak.lock();
      if (!impl || !impl->active.load() || impl->tearing_down) return;
      const auto handle = impl->handle_of((__bridge void *)sender);
      if (handle) impl->enqueue(handle, static_cast<std::int64_t>(kind));
    };
    created.relayout = ^(NSWindow *window) {
      auto impl = weak.lock();
      if (!impl || !impl->active.load() || impl->tearing_down) return;
      const auto handle = impl->handle_of((__bridge void *)window);
      if (handle) impl->relayout(handle);
    };
    return created;
  }

  void dispose() noexcept {
    active.store(false);
    tearing_down = true;
    @autoreleasepool {
      for (auto &entry : nodes)
        if (entry.second.kind == Kind::window && entry.second.window_object) {
          entry.second.window_object.delegate = nil;
          [entry.second.window_object close];
          entry.second.window_object = nil;
        }
      for (auto &entry : nodes) release(entry.second);
    }
    if (target) { target.deliver = nil; target = nil; }
    nodes.clear(); handles.clear();
    events.clear(); snapshots.clear();
    event_bytes = snapshot_bytes = text_bytes = 0; image_pixels = 0;
    tearing_down = false;
  }
};


// AppKit is part of the operating system, so unlike the optional GTK provider
// there is nothing to locate or verify. Reporting availability must still not
// open a display.
bool available() noexcept { return true; }

Context::Context() : impl_(std::make_shared<Impl>()) {}
Context::~Context() { clear(); }
void Context::clear() noexcept {
  if (!impl_) return;
  auto old = std::move(impl_);
  old->active.store(false);
  // A context can only be used on the main thread, so an owning thread that
  // matches is already the main thread; testing for it again only risked
  // deferring a disposal the other providers perform immediately.
  if (old->owner == std::this_thread::get_id()) old->dispose();
  else if (!old->nodes.empty()) {
    try { std::lock_guard<std::mutex> lock(Impl::deferred_mutex()); Impl::deferred().push_back(std::move(old)); }
    catch (...) { /* Callbacks hold no owning reference; a failed defer may leak windows, never free twice. */ }
  }
  try { impl_ = std::make_shared<Impl>(); } catch (...) {}
}

Result Context::window(const std::string &title, std::int64_t width, std::int64_t height) {
  if (!impl_) return failure("context allocation failed");
  if (!valid_text(title)) return failure(text_error);
  if (width < 1 || width > 16384 || height < 1 || height > 16384)
    return failure("window width and height must be between 1 and 16384");
  if (auto result = impl_->initialize(); !result) return result;
  if (title.size() > max_event_text_bytes - impl_->text_bytes) return failure("stored text limit exceeded (16 MiB per context)");
  if (impl_->nodes.size() >= max_widgets || static_cast<std::size_t>(std::count_if(impl_->nodes.begin(), impl_->nodes.end(),
        [](const auto &item) { return item.second.kind == Kind::window; })) >= max_windows)
    return failure("window or widget limit exceeded (64 windows, 4096 widgets per context)");
  const auto handle = fresh_handle();
  if (!handle) return failure("handle space exhausted");

  @autoreleasepool {
    Impl::Node node; node.kind = Kind::window; node.window = handle; node.text = title;
    node.properties = {{"width", width}, {"height", height}, {"spacing", 0}, {"visible", 0}};
    NSWindow *window = [[NSWindow alloc]
        initWithContentRect:NSMakeRect(0, 0, static_cast<CGFloat>(width), static_cast<CGFloat>(height))
                  styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable
                    backing:NSBackingStoreBuffered
                      defer:NO];
    if (!window) return failure("AppKit could not create a window");
    // Creation remains hidden: ordering front happens only for visible=1.
    window.releasedWhenClosed = NO;
    window.title = to_ns(title);
    NyUiContainer *root = [[NyUiContainer alloc]
        initWithFrame:NSMakeRect(0, 0, static_cast<CGFloat>(width), static_cast<CGFloat>(height))];
    if (!root) return failure("AppKit could not create the root layout");
    window.contentView = root;
    if (!impl_->target) impl_->target = impl_->make_target();
    window.delegate = impl_->target;
    node.window_object = window;
    node.view = root;
    try {
      impl_->nodes.emplace(handle, std::move(node));
      impl_->handles.emplace((__bridge void *)window, handle);
      impl_->handles.emplace((__bridge void *)root, handle);
      impl_->text_bytes += title.size();
      impl_->relayout(handle);
    } catch (...) {
      window.delegate = nil;
      [window close];
      auto found = impl_->nodes.find(handle);
      if (found != impl_->nodes.end()) impl_->nodes.erase(found);
      return failure("window allocation failed");
    }
  }
  return success(handle);
}

Result Context::widget(const std::string &kind, std::int64_t parent, const std::string &supplied) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  if (!valid_text(supplied)) return failure(text_error);
  if (Kind named; kind_named(kind, named) && named > Kind::image) return failure(not_on_macos);
  const std::string label = kind == "text_area" ? normalize_lines(supplied) : supplied;
  if (label.size() > max_event_text_bytes - impl_->text_bytes) return failure("stored text limit exceeded (16 MiB per context)");
  if (kind == "entry" && !entry_text_fits(label)) return failure(entry_error);
  if (kind == "text_area" && !area_text_fits(label)) return failure(area_error);
  auto *owner = impl_->find(parent);
  if (!owner) return Impl::bad_handle();
  if (!container(owner->kind)) return failure(parent_error);
  if (impl_->nodes.size() >= max_widgets) return failure("widget limit exceeded (4096 per context)");

  const auto handle = fresh_handle();
  if (!handle) return failure("handle space exhausted");

  @autoreleasepool {
    Impl::Node node; node.parent = parent; node.window = owner->window; node.text = label;
    NSString *text = to_ns(label);
    if (kind == "column" || kind == "row") {
      node.kind = kind == "column" ? Kind::column : Kind::row;
      node.view = [[NyUiContainer alloc] initWithFrame:NSZeroRect];
    } else if (kind == "grid") {
      node.kind = Kind::grid;
      node.view = [[NyUiContainer alloc] initWithFrame:NSZeroRect];
    } else if (kind == "label") {
      node.kind = Kind::label;
      NSTextField *field = [[NSTextField alloc] initWithFrame:NSZeroRect];
      field.stringValue = text;
      field.editable = NO; field.selectable = NO; field.bezeled = NO; field.drawsBackground = NO;
      node.view = field;
    } else if (kind == "button") {
      node.kind = Kind::button;
      NSButton *button = [[NSButton alloc] initWithFrame:NSZeroRect];
      button.title = text;
      button.bezelStyle = NSBezelStyleRounded;
      [button setButtonType:NSButtonTypeMomentaryPushIn];
      button.target = impl_->target;
      button.action = @selector(buttonAction:);
      node.view = button;
    } else if (kind == "entry") {
      node.kind = Kind::entry;
      NSTextField *field = [[NSTextField alloc] initWithFrame:NSZeroRect];
      field.stringValue = text;
      field.editable = YES; field.selectable = YES; field.bezeled = YES;
      field.formatter = [[NyUiEntryFormatter alloc] init];
      field.delegate = impl_->target;
      node.view = field;
    } else if (kind == "checkbox") {
      node.kind = Kind::checkbox;
      NSButton *button = [[NSButton alloc] initWithFrame:NSZeroRect];
      button.title = text;
      [button setButtonType:NSButtonTypeSwitch];
      button.target = impl_->target;
      button.action = @selector(checkAction:);
      node.view = button;
    } else if (kind == "text_area") {
      node.kind = Kind::text_area;
      NSScrollView *area = [[NSScrollView alloc] initWithFrame:NSMakeRect(0, 0, default_area_width, default_area_height)];
      area.hasVerticalScroller = YES; area.autohidesScrollers = YES; area.borderType = NSBezelBorder;
      const NSSize visible = area.contentSize;
      NSTextView *editor = [[NyUiTextView alloc] initWithFrame:NSMakeRect(0, 0, visible.width, visible.height)];
      editor.minSize = NSMakeSize(0, visible.height);
      editor.maxSize = NSMakeSize(CGFLOAT_MAX, CGFLOAT_MAX);
      editor.verticallyResizable = YES; editor.horizontallyResizable = NO;
      editor.autoresizingMask = NSViewWidthSizable;
      editor.textContainer.widthTracksTextView = YES;
      // Plain text exactly as typed: no styling and no silent substitutions.
      editor.richText = NO; editor.importsGraphics = NO; editor.allowsUndo = YES;
      editor.automaticQuoteSubstitutionEnabled = NO; editor.automaticDashSubstitutionEnabled = NO;
      editor.automaticTextReplacementEnabled = NO;
      editor.font = [NSFont systemFontOfSize:[NSFont systemFontSize]];
      editor.string = text;
      editor.delegate = impl_->target;
      area.documentView = editor;
      node.view = area; node.text_view = editor;
    } else if (kind == "scroll") {
      node.kind = Kind::scroll;
      NSScrollView *area = [[NSScrollView alloc] initWithFrame:NSZeroRect];
      area.hasVerticalScroller = YES; area.autohidesScrollers = YES;
      area.borderType = NSNoBorder; area.drawsBackground = NO;
      NyUiContainer *content = [[NyUiContainer alloc] initWithFrame:NSZeroRect];
      area.documentView = content;
      node.view = area; node.content = content;
    } else if (kind == "image") {
      node.kind = Kind::image;
      NSImageView *picture = [[NSImageView alloc] initWithFrame:NSZeroRect];
      picture.editable = NO;
      picture.imageAlignment = NSImageAlignCenter;
      picture.imageScaling = NSImageScaleProportionallyUpOrDown;
      picture.accessibilityLabel = text;
      node.view = picture;
    } else return failure(kind_error);
    if (!node.view) return failure("AppKit could not create the widget");

    if (owner->kind == Kind::grid) {
      std::vector<std::pair<std::int64_t, std::int64_t>> occupied;
      for (const auto &[id, sibling] : impl_->nodes)
        if (sibling.parent == parent && sibling.placement.column == 0)
          occupied.emplace_back(sibling.placement.row, sibling.placement.row + sibling.placement.rows);
      std::sort(occupied.begin(), occupied.end());
      for (const auto &[start, end] : occupied) {
        if (node.placement.row < start) break;
        node.placement.row = std::max(node.placement.row, end);
      }
      if (node.placement.row > 65535) return failure("grid row limit exceeded");
    }
    NSView *view = node.view;
    NSTextView *editor = node.text_view;
    try {
      [(owner->content ?: owner->view) addSubview:view];
      impl_->nodes.emplace(handle, std::move(node));
      impl_->handles.emplace((__bridge void *)view, handle);
      if (editor) impl_->handles.emplace((__bridge void *)editor, handle);
      auto &inserted = impl_->nodes.at(handle);
      if (!container(inserted.kind))
        Impl::set_enabled(inserted, impl_->effective_sensitive(inserted));
      impl_->text_bytes += label.size();
      impl_->relayout(impl_->nodes.at(handle).window);
    } catch (...) {
      [view removeFromSuperview];
      auto found = impl_->nodes.find(handle);
      if (found != impl_->nodes.end()) {
        impl_->handles.erase((__bridge void *)view);
        if (editor) impl_->handles.erase((__bridge void *)editor);
        impl_->nodes.erase(found);
      }
      return failure("widget allocation failed");
    }
  }
  return success(handle);
}

Result Context::place_widget(std::int64_t, std::int64_t, std::int64_t, std::int64_t,
                             std::int64_t, std::int64_t) {
  return failure(not_on_macos);
}
Result Context::raise_widget(std::int64_t) { return failure(not_on_macos); }

Result Context::grid_attach(std::int64_t grid, std::int64_t child, std::int64_t column,
                            std::int64_t row, std::int64_t column_span, std::int64_t row_span) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *parent = impl_->find(grid); auto *node = impl_->find(child);
  if (!parent || !node) return Impl::bad_handle();
  if (parent->kind != Kind::grid || node->parent != grid)
    return failure("grid_attach requires a child of the specified grid");
  if (column < 0 || row < 0 || column_span < 1 || row_span < 1 ||
      column > 65535 || row > 65535 || column_span > 65536 - column || row_span > 65536 - row)
    return failure("grid coordinates and spans must fit within 0..65535");
  Placement placement{column, row, column_span, row_span};
  for (const auto &[id, other] : impl_->nodes)
    if (id != child && other.parent == grid && overlaps(placement, other.placement))
      return failure("grid placement overlaps an existing child");
  node->placement = placement;
  impl_->relayout(node->window);
  return success();
}

Result Context::set_text(std::int64_t handle, const std::string &supplied) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  if (!valid_text(supplied)) return failure(text_error);
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  const std::string text = node->kind == Kind::text_area ? normalize_lines(supplied) : supplied;
  if (container(node->kind) && node->kind != Kind::window) return failure("container does not have a text property");
  if (node->kind == Kind::entry && !entry_text_fits(text)) return failure(entry_error);
  if (node->kind == Kind::text_area && !area_text_fits(text)) return failure(area_error);
  if (text.size() > max_event_text_bytes - (impl_->text_bytes - node->text.size())) return failure("stored text limit exceeded (16 MiB per context)");
  std::string copy = text;
  @autoreleasepool {
    NSString *value = to_ns(copy);
    // Programmatic writes must not raise a change event.
    ++node->suppress;
    switch (node->kind) {
    case Kind::window: node->window_object.title = value; break;
    case Kind::label:
    case Kind::entry: ((NSTextField *)node->view).stringValue = value; break;
    case Kind::button:
    case Kind::checkbox: ((NSButton *)node->view).title = value; break;
    case Kind::text_area:
      node->text_view.string = value;
      [node->text_view.undoManager removeAllActions];
      break;
    case Kind::image: ((NSImageView *)node->view).accessibilityLabel = value; break;
    default: break;
    }
    --node->suppress;
  }
  impl_->text_bytes = impl_->text_bytes - node->text.size() + copy.size();
  node->text = std::move(copy);
  if (node->kind != Kind::window) impl_->relayout(node->window);
  return success();
}

Result Context::read_text(std::int64_t handle) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (container(node->kind) && node->kind != Kind::window) return failure("container does not have a text property");
  Result result;
  @autoreleasepool {
    if (node->kind == Kind::entry) {
      if (!from_ns(((NSTextField *)node->view).stringValue, result.text))
        return failure("AppKit returned invalid text");
    } else if (node->kind == Kind::text_area) {
      if (!from_ns(node->text_view.string, result.text)) return failure("AppKit returned invalid text");
      result.text = normalize_lines(result.text);
    } else result.text = node->text;
  }
  if (!valid_text(result.text)) return failure(text_error);
  return result;
}

Result Context::set_image(std::int64_t handle, const std::string &path) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::image) return failure("set_image requires an image");
  ImageFile file;
  try { if (auto result = read_image(path, file); !result) return result; }
  catch (...) { return failure("image allocation failed"); }
  const auto retained = impl_->image_pixels - node->image_width * node->image_height;
  if (file.width * file.height > max_context_image_pixels - retained) return failure(image_budget_error);
  @autoreleasepool {
    NSData *data = [NSData dataWithBytes:file.bytes.data() length:static_cast<NSUInteger>(file.bytes.size())];
    NSBitmapImageRep *pixels = data ? [[NSBitmapImageRep alloc] initWithData:data] : nil;
    if (!pixels || pixels.pixelsWide != file.width || pixels.pixelsHigh != file.height || !pixels.CGImage)
      return failure("image file could not be decoded");
    // Layout uses pixels; ignore the resolution recorded in the file.
    const NSSize size = NSMakeSize(static_cast<CGFloat>(file.width), static_cast<CGFloat>(file.height));
    pixels.size = size;
    NSImage *image = [[NSImage alloc] initWithSize:size];
    [image addRepresentation:pixels];
    ((NSImageView *)node->view).image = image;
  }
  node->image_width = file.width; node->image_height = file.height;
  impl_->image_pixels = retained + file.width * file.height;
  impl_->relayout(node->window);
  return success();
}

// Menus, dialogs, the clipboard and the newer controls are not implemented for
// AppKit yet. They report that instead of behaving differently.
Result Context::set_string(std::int64_t, const std::string &, const std::string &) { return failure(not_on_macos); }
Result Context::dialog(std::int64_t, const std::string &, const std::string &, const std::string &) { return failure(not_on_macos); }
Result Context::dismiss_dialog(std::int64_t) { return failure(not_on_macos); }
Result Context::set_clipboard(std::int64_t, const std::string &) { return failure(not_on_macos); }
Result Context::request_clipboard(std::int64_t) { return failure(not_on_macos); }
Result Context::open_link(std::int64_t, const std::string &) { return failure(not_on_macos); }

Result Context::set_number(std::int64_t handle, const std::string &property, std::int64_t value) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (property == "focus") {
    if (value != 1) return failure("focus accepts only 1 to request keyboard focus");
    if (node->kind != Kind::button && node->kind != Kind::entry && node->kind != Kind::checkbox &&
        node->kind != Kind::text_area)
      return failure("widget cannot receive keyboard focus");
    if (!impl_->effective_sensitive(*node)) return failure("widget cannot receive keyboard focus");
    auto *window = impl_->find(node->window);
    if (!window || !window->window_object) return failure("widget cannot receive keyboard focus");
    if (![window->window_object makeFirstResponder:(node->text_view ?: node->view)])
      return failure("widget could not receive keyboard focus");
    return success();
  }
  const bool flag = property == "visible" || property == "sensitive" || property == "hexpand" || property == "vexpand" || property == "checked";
  const bool margin = property == "margin" || property == "margin_start" || property == "margin_end" || property == "margin_top" || property == "margin_bottom";
  const bool size = property == "width" || property == "height";
  const bool request = property == "request_width" || property == "request_height";
  if (!flag && !margin && !size && !request && property != "spacing" && property != "scroll_y")
    return failure("unknown or read-only numeric property");
  if (request && !accepts_size_request(node->kind)) return failure(request_error);
  if (request && (value < 0 || value > 16384)) return failure("requested width and height must be between 0 and 16384");
  if (property == "scroll_y") {
    if (node->kind != Kind::scroll) return failure(scroll_error);
    if (value < 0 || value > std::numeric_limits<std::int32_t>::max()) return failure("scroll position must be between 0 and 2147483647");
    impl_->scroll_to(*node, value);
    return success();
  }
  if (flag && value != 0 && value != 1) return failure("flag properties require exactly 0 or 1");
  if ((margin || property == "spacing") && (value < 0 || value > 4096)) return failure("margins and spacing must be between 0 and 4096");
  if (size && (node->kind != Kind::window || value < 1 || value > 16384)) return failure("width and height are window properties between 1 and 16384");
  if (property == "checked" && node->kind != Kind::checkbox) return failure("checked requires a checkbox");
  if (property == "spacing" && !container(node->kind)) return failure(spacing_error);
  node->properties[property] = value;
  if (property == "margin")
    for (const auto *side : {"margin_start", "margin_end", "margin_top", "margin_bottom"}) node->properties[side] = value;

  @autoreleasepool {
    if (property == "visible") {
      if (node->kind == Kind::window) {
        if (value) [node->window_object makeKeyAndOrderFront:nil];
        else [node->window_object orderOut:nil];
        impl_->relayout(handle);
      } else {
        node->view.hidden = value ? NO : YES;
        impl_->relayout(node->window);
      }
    } else if (property == "sensitive") {
      impl_->sync_sensitivity(node->window);
    } else if (property == "checked") {
      ++node->suppress;
      ((NSButton *)node->view).state = value ? NSControlStateValueOn : NSControlStateValueOff;
      --node->suppress;
    } else if (size) {
      NSRect frame = node->window_object.frame;
      NSRect content = NSMakeRect(frame.origin.x, frame.origin.y,
                                  static_cast<CGFloat>(node->properties.at("width")),
                                  static_cast<CGFloat>(node->properties.at("height")));
      [node->window_object setFrame:[node->window_object frameRectForContentRect:content] display:YES];
      impl_->relayout(handle);
    } else impl_->relayout(node->window);
  }
  return success();
}

Result Context::read_number(std::int64_t handle, const std::string &property) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (property == "kind") return success(static_cast<std::int64_t>(node->kind));
  if (property == "parent") return success(node->parent);
  if (property == "checked") {
    if (node->kind != Kind::checkbox) return failure("checked requires a checkbox");
    return success(((NSButton *)node->view).state == NSControlStateValueOn ? 1 : 0);
  }
  if (property == "visible") {
    if (node->kind == Kind::window) return success(node->window_object.visible ? 1 : 0);
    return success(node->view.hidden ? 0 : 1);
  }
  if (property == "effective_visible") return success(impl_->effective_visible(*node) ? 1 : 0);
  if (property == "sensitive") {
    const auto found = node->properties.find("sensitive");
    return success(found == node->properties.end() || found->second ? 1 : 0);
  }
  if (property == "effective_sensitive") return success(impl_->effective_sensitive(*node) ? 1 : 0);
  if (property == "focus") {
    return success(impl_->focused(*node) ? 1 : 0);
  }
  if (property == "width" || property == "height") {
    if (node->kind == Kind::window) {
      if (!node->window_object.visible) return success(node->properties.at(property));
      const NSRect content = [node->window_object contentRectForFrameRect:node->window_object.frame];
      return success(static_cast<std::int64_t>(property == "width" ? content.size.width : content.size.height));
    }
    return success(static_cast<std::int64_t>(property == "width" ? node->allocation.size.width
                                                                 : node->allocation.size.height));
  }
  if (property == "spacing" && !container(node->kind)) return failure(spacing_error);
  if (property == "scroll_y" || property == "scroll_max") {
    if (node->kind != Kind::scroll) return failure(scroll_error);
    return success(property == "scroll_max" ? node->scroll_max : impl_->scroll_position(*node));
  }
  if (property == "image_width" || property == "image_height") {
    if (node->kind != Kind::image) return failure("image dimensions require an image");
    return success(property == "image_width" ? node->image_width : node->image_height);
  }
  const bool request = property == "request_width" || property == "request_height";
  if (request && !accepts_size_request(node->kind)) return failure(request_error);
  if (!request && property != "spacing" && property != "hexpand" && property != "vexpand" && property != "margin" &&
      property != "margin_start" && property != "margin_end" && property != "margin_top" && property != "margin_bottom")
    return failure("unknown numeric property");
  auto found = node->properties.find(property);
  if (property == "margin") {
    const auto side_value = [&](const char *side) {
      auto item = node->properties.find(side); return item == node->properties.end() ? std::int64_t(0) : item->second;
    };
    const auto start = side_value("margin_start");
    if (start != side_value("margin_end") || start != side_value("margin_top") || start != side_value("margin_bottom"))
      return failure("margins differ; read each margin side separately");
    return success(start);
  }
  if (found != node->properties.end()) return success(found->second);
  if (property.rfind("margin_", 0) == 0) {
    auto all = node->properties.find("margin"); if (all != node->properties.end()) return success(all->second);
  }
  return success(0);
}

Result Context::activate(std::int64_t handle) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::button && node->kind != Kind::checkbox) return failure("activate requires a button or checkbox");
  if (!impl_->effective_sensitive(*node))
    return failure("cannot activate an insensitive widget or a child of an insensitive container");
  @autoreleasepool {
    // performClick: is the real activation path: it toggles a switch button
    // and sends the action exactly as a user click does.
    [((NSButton *)node->view) performClick:nil];
  }
  return success();
}

Result Context::poll(std::int64_t window) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("poll requires a window");
  @autoreleasepool {
    // Nonblocking: drain whatever AppKit already has, never wait for input.
    for (unsigned count = 0; count < 128; ++count) {
      NSEvent *event = [NSApp nextEventMatchingMask:NSEventMaskAny
                                          untilDate:[NSDate distantPast]
                                             inMode:NSDefaultRunLoopMode
                                            dequeue:YES];
      if (!event) break;
      [NSApp sendEvent:event];
    }
    // Timers and other run-loop sources deliver AppKit work that is not an
    // event, so give the run loop one bounded, nonblocking turn as well.
    [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate distantPast]];
  }
  if (node->event_failure) {
    node->event_failure = false;
    return failure("event queue limit or allocation exceeded; one or more events were lost");
  }
  auto found = std::find_if(impl_->events.begin(), impl_->events.end(),
                            [window](const auto &event) { return event.window == window; });
  if (found == impl_->events.end()) return success(0);
  if (impl_->snapshots.size() >= max_snapshots || found->text.size() > max_event_text_bytes - impl_->snapshot_bytes)
    return failure("event snapshot limit exceeded; release previously returned snapshots");
  auto handle = fresh_handle(); if (!handle) return failure("handle space exhausted");
  impl_->snapshots.emplace(handle, *found);
  impl_->snapshot_bytes += found->text.size(); impl_->event_bytes -= found->text.size();
  impl_->events.erase(found);
  return success(handle);
}

Result Context::event_number(std::int64_t snapshot, const std::string &field) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto found = impl_->snapshots.find(snapshot);
  if (found == impl_->snapshots.end()) return failure("unknown, released, or foreign event snapshot");
  const auto &event = found->second;
  if (field == "kind") return success(event.kind);
  if (field == "target") return success(event.target);
  if (field == "window") return success(event.window);
  if (field == "checked") return success(event.checked);
  if (field == "value") return success(event.value);
  return failure("event field must be kind, target, window, checked, or value");
}

Result Context::event_text(std::int64_t snapshot) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto found = impl_->snapshots.find(snapshot);
  if (found == impl_->snapshots.end()) return failure("unknown, released, or foreign event snapshot");
  return {0, found->second.text, {}};
}

Result Context::release_event(std::int64_t snapshot) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto found = impl_->snapshots.find(snapshot);
  if (found == impl_->snapshots.end()) return failure("unknown, released, or foreign event snapshot");
  impl_->snapshot_bytes -= found->second.text.size(); impl_->snapshots.erase(found);
  return success();
}

Result Context::destroy_widget(std::int64_t handle) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (node->kind == Kind::window)
    return failure("destroy_widget requires a non-window widget; use close for windows");
  auto *parent = impl_->find(node->parent);
  if (!parent || !container(parent->kind)) return failure("widget parent is no longer a live container");

  // Handles increase monotonically and children are created after their
  // parent, so one ordered pass collects the complete subtree.
  std::vector<std::int64_t> removed;
  try {
    removed.reserve(impl_->nodes.size());
    for (const auto &[id, child] : impl_->nodes)
      if (id == handle || std::binary_search(removed.begin(), removed.end(), child.parent))
        removed.push_back(id);
  } catch (...) { return failure("widget removal allocation failed"); }

  const auto window = node->window;
  impl_->tearing_down = true;
  @autoreleasepool {
    [node->view removeFromSuperview];
    for (auto it = removed.rbegin(); it != removed.rend(); ++it) {
      auto found = impl_->nodes.find(*it);
      if (found == impl_->nodes.end()) continue;
      impl_->release(found->second);
      impl_->nodes.erase(found);
    }
  }
  impl_->tearing_down = false;

  const auto targeted = [&](std::int64_t target) { return std::binary_search(removed.begin(), removed.end(), target); };
  for (auto it = impl_->events.begin(); it != impl_->events.end();) {
    if (!targeted(it->target)) { ++it; continue; }
    impl_->event_bytes -= it->text.size(); it = impl_->events.erase(it);
  }
  for (auto it = impl_->snapshots.begin(); it != impl_->snapshots.end();) {
    if (!targeted(it->second.target)) { ++it; continue; }
    impl_->snapshot_bytes -= it->second.text.size(); it = impl_->snapshots.erase(it);
  }
  impl_->relayout(window);
  return success();
}

Result Context::close(std::int64_t window) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("close requires a window");

  impl_->tearing_down = true;
  @autoreleasepool {
    node->window_object.delegate = nil;
    [node->window_object close];
    impl_->handles.erase((__bridge void *)node->window_object);
    for (auto it = impl_->nodes.begin(); it != impl_->nodes.end();) {
      if (it->second.window != window) { ++it; continue; }
      impl_->release(it->second);
      it->second.window_object = nil;
      it = impl_->nodes.erase(it);
    }
  }
  impl_->tearing_down = false;

  for (auto it = impl_->events.begin(); it != impl_->events.end();) {
    if (it->window != window) { ++it; continue; }
    impl_->event_bytes -= it->text.size(); it = impl_->events.erase(it);
  }
  for (auto it = impl_->snapshots.begin(); it != impl_->snapshots.end();) {
    if (it->second.window != window) { ++it; continue; }
    impl_->snapshot_bytes -= it->second.text.size(); it = impl_->snapshots.erase(it);
  }
  return success();
}
} // namespace ny::ui

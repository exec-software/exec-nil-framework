/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
// GTK 4 provider for the ui.v1 contract, and the Linux provider only: CMake
// selects Win32 on Windows and AppKit on macOS, so this translation unit is
// never compiled elsewhere and carries no platform conditionals.
#include "ui_runtime.hpp"
#include "ui_runtime_shared.hpp"
#include "ui_image.hpp"

#include <algorithm>
#include <atomic>
#include <cmath>
#include <deque>
#include <limits>
#include <map>
#include <mutex>
#include <stdexcept>
#include <thread>
#include <utility>
#include <vector>
#include <dlfcn.h>

namespace ny::ui {
namespace {
// This optional loader uses only GTK 4's public opaque-pointer C ABI. It does
// not reproduce toolkit object layouts or depend on the legacy generic FFI.
struct GtkWidget; struct GtkWindow; struct GtkBox; struct GtkGrid;
struct GtkLabel; struct GtkButton; struct GtkEditable; struct GtkCheckButton; struct GtkEntry;
struct GtkScrolledWindow; struct GtkTextView; struct GtkTextBuffer; struct GtkAdjustment; struct GtkPicture;
struct GObject; struct GClosure; struct GMainContext; struct GdkPaintable; struct GBytes; struct GtkOverlay;
// GtkTextIter is a caller-allocated value of 80 bytes whose fields are private.
struct GtkTextIter { alignas(16) unsigned char storage[256]; };
enum GtkOrientation { horizontal = 0, vertical = 1 };
using Callback = void (*)();
using ClosureNotify = void (*)(void *, GClosure *);
using DestroyNotify = void (*)(void *);
using TickCallback = int (*)(GtkWidget *, void *, void *);
enum ConnectFlags { connect_default = 0 };
enum ScrollPolicy { scroll_automatic = 1, scroll_never = 2, scroll_external = 3 };
enum WrapMode { wrap_word_char = 3 };



struct Api {
  bool loaded = false;
  const char *unavailable = "GTK 4 provider is unavailable; install the GTK 4 runtime";
  std::mutex thread_mutex;
  bool initialized = false;
  std::thread::id ui_thread;
#define UI_SYMBOLS(X) \
  X(int, gtk_init_check, ()) \
  X(unsigned, gtk_get_major_version, ()) \
  X(GtkWidget *, gtk_window_new, ()) \
  X(void, gtk_window_set_title, (GtkWindow *, const char *)) \
  X(void, gtk_window_set_default_size, (GtkWindow *, int, int)) \
  X(void, gtk_window_set_child, (GtkWindow *, GtkWidget *)) \
  X(void, gtk_window_present, (GtkWindow *)) \
  X(GtkWidget *, gtk_window_get_focus, (GtkWindow *)) \
  X(void, gtk_window_destroy, (GtkWindow *)) \
  X(GtkWidget *, gtk_box_new, (GtkOrientation, int)) \
  X(void, gtk_box_append, (GtkBox *, GtkWidget *)) \
  X(void, gtk_box_remove, (GtkBox *, GtkWidget *)) \
  X(void, gtk_box_set_spacing, (GtkBox *, int)) \
  X(GtkWidget *, gtk_grid_new, ()) \
  X(void, gtk_grid_attach, (GtkGrid *, GtkWidget *, int, int, int, int)) \
  X(void, gtk_grid_remove, (GtkGrid *, GtkWidget *)) \
  X(void, gtk_grid_set_row_spacing, (GtkGrid *, unsigned)) \
  X(void, gtk_grid_set_column_spacing, (GtkGrid *, unsigned)) \
  X(GtkWidget *, gtk_label_new, (const char *)) \
  X(void, gtk_label_set_text, (GtkLabel *, const char *)) \
  X(void, gtk_label_set_xalign, (GtkLabel *, float)) \
  X(GtkWidget *, gtk_button_new_with_label, (const char *)) \
  X(void, gtk_button_set_label, (GtkButton *, const char *)) \
  X(GtkWidget *, gtk_entry_new, ()) \
  X(void, gtk_entry_set_max_length, (GtkEntry *, int)) \
  X(const char *, gtk_editable_get_text, (GtkEditable *)) \
  X(void, gtk_editable_set_text, (GtkEditable *, const char *)) \
  X(GtkWidget *, gtk_check_button_new_with_label, (const char *)) \
  X(int, gtk_check_button_get_active, (GtkCheckButton *)) \
  X(void, gtk_check_button_set_active, (GtkCheckButton *, int)) \
  X(void, gtk_check_button_set_label, (GtkCheckButton *, const char *)) \
  X(GtkWidget *, gtk_scrolled_window_new, ()) \
  X(void, gtk_scrolled_window_set_policy, (GtkScrolledWindow *, int, int)) \
  X(void, gtk_scrolled_window_set_child, (GtkScrolledWindow *, GtkWidget *)) \
  X(void, gtk_scrolled_window_set_has_frame, (GtkScrolledWindow *, int)) \
  X(GtkAdjustment *, gtk_scrolled_window_get_vadjustment, (GtkScrolledWindow *)) \
  X(double, gtk_adjustment_get_value, (GtkAdjustment *)) \
  X(double, gtk_adjustment_get_upper, (GtkAdjustment *)) \
  X(double, gtk_adjustment_get_page_size, (GtkAdjustment *)) \
  X(void, gtk_adjustment_set_value, (GtkAdjustment *, double)) \
  X(unsigned, gtk_widget_add_tick_callback, (GtkWidget *, TickCallback, void *, DestroyNotify)) \
  X(void, gtk_widget_remove_tick_callback, (GtkWidget *, unsigned)) \
  X(void, gtk_widget_set_size_request, (GtkWidget *, int, int)) \
  X(GtkWidget *, gtk_text_view_new, ()) \
  X(void, gtk_text_view_set_wrap_mode, (GtkTextView *, int)) \
  X(void, gtk_text_view_set_accepts_tab, (GtkTextView *, int)) \
  X(GtkTextBuffer *, gtk_text_view_get_buffer, (GtkTextView *)) \
  X(void, gtk_text_buffer_set_text, (GtkTextBuffer *, const char *, int)) \
  X(int, gtk_text_buffer_get_char_count, (GtkTextBuffer *)) \
  X(void, gtk_text_buffer_get_bounds, (GtkTextBuffer *, GtkTextIter *, GtkTextIter *)) \
  X(char *, gtk_text_buffer_get_text, (GtkTextBuffer *, const GtkTextIter *, const GtkTextIter *, int)) \
  X(GtkWidget *, gtk_picture_new, ()) \
  X(void, gtk_picture_set_paintable, (GtkPicture *, GdkPaintable *)) \
  X(void, gtk_picture_set_alternative_text, (GtkPicture *, const char *)) \
  X(GtkWidget *, gtk_overlay_new, ()) \
  X(void, gtk_overlay_set_child, (GtkOverlay *, GtkWidget *)) \
  X(void, gtk_overlay_add_overlay, (GtkOverlay *, GtkWidget *)) \
  X(void, gtk_text_view_set_left_margin, (GtkTextView *, int)) \
  X(void, gtk_text_view_set_right_margin, (GtkTextView *, int)) \
  X(void, gtk_text_view_set_top_margin, (GtkTextView *, int)) \
  X(void, gtk_text_view_set_bottom_margin, (GtkTextView *, int)) \
  X(GBytes *, g_bytes_new, (const void *, std::size_t)) \
  X(void, g_bytes_unref, (GBytes *)) \
  X(void, g_free, (void *)) \
  X(void, g_signal_stop_emission_by_name, (void *, const char *)) \
  X(int, gtk_widget_activate, (GtkWidget *)) \
  X(void, gtk_widget_set_visible, (GtkWidget *, int)) \
  X(int, gtk_widget_get_visible, (GtkWidget *)) \
  X(int, gtk_widget_is_visible, (GtkWidget *)) \
  X(void, gtk_widget_set_sensitive, (GtkWidget *, int)) \
  X(int, gtk_widget_get_sensitive, (GtkWidget *)) \
  X(int, gtk_widget_is_sensitive, (GtkWidget *)) \
  X(int, gtk_widget_grab_focus, (GtkWidget *)) \
  X(int, gtk_widget_is_ancestor, (GtkWidget *, GtkWidget *)) \
  X(void, gtk_widget_set_hexpand, (GtkWidget *, int)) \
  X(void, gtk_widget_set_vexpand, (GtkWidget *, int)) \
  X(void, gtk_widget_set_margin_start, (GtkWidget *, int)) \
  X(void, gtk_widget_set_margin_end, (GtkWidget *, int)) \
  X(void, gtk_widget_set_margin_top, (GtkWidget *, int)) \
  X(void, gtk_widget_set_margin_bottom, (GtkWidget *, int)) \
  X(int, gtk_widget_get_width, (GtkWidget *)) \
  X(int, gtk_widget_get_height, (GtkWidget *)) \
  X(int, gtk_widget_get_realized, (GtkWidget *)) \
  X(unsigned long, g_signal_connect_data, (void *, const char *, Callback, void *, ClosureNotify, ConnectFlags)) \
  X(void, g_signal_handler_disconnect, (void *, unsigned long)) \
  X(void *, g_object_ref, (void *)) \
  X(void *, g_object_ref_sink, (void *)) \
  X(void, g_object_unref, (void *)) \
  X(int, g_main_context_iteration, (GMainContext *, int))
#define DECLARE_SYMBOL(result, name, arguments) result (*name) arguments = nullptr;
  UI_SYMBOLS(DECLARE_SYMBOL)
#undef DECLARE_SYMBOL
  void *(*gdk_texture_new_from_bytes)(GBytes *, void **) = nullptr;
  Api() noexcept {
    // Keep these libraries loaded: GTK owns process-wide types, callbacks and
    // caches which must not outlive their code. No display is opened here.
    void *gtk = dlopen("libgtk-4.so.1", RTLD_NOW | RTLD_LOCAL);
    void *object = dlopen("libgobject-2.0.so.0", RTLD_NOW | RTLD_LOCAL);
    void *glib = dlopen("libglib-2.0.so.0", RTLD_NOW | RTLD_LOCAL);
    if (!gtk || !object || !glib) return;
#define LOAD_SYMBOL(result, name, arguments) \
    name = reinterpret_cast<decltype(name)>(dlsym(gtk, #name)); \
    if (!name) name = reinterpret_cast<decltype(name)>(dlsym(object, #name)); \
    if (!name) name = reinterpret_cast<decltype(name)>(dlsym(glib, #name)); \
    if (!name) return;
    UI_SYMBOLS(LOAD_SYMBOL)
#undef LOAD_SYMBOL
    // Added in GTK 4.6. An older GTK 4 keeps every other control.
    gdk_texture_new_from_bytes = reinterpret_cast<decltype(gdk_texture_new_from_bytes)>(
        dlsym(gtk, "gdk_texture_new_from_bytes"));
    loaded = gtk_get_major_version() == 4;
  }
#undef UI_SYMBOLS
};

Api &api() { static Api *value = new Api; return *value; }
} // namespace

struct Context::Impl : std::enable_shared_from_this<Impl> {
  struct Node {
    Kind kind;
    GtkWidget *object = nullptr;
    GtkWidget *root = nullptr; // Auto-column of a window or scroll area, owned by GTK's parent tree.
    GtkWidget *view = nullptr; // A text area's GtkTextView, or an image's GtkPicture, inside the node's object.
    GtkWidget *sizer = nullptr; // An image's empty child which alone determines its size.
    void *texture = nullptr;   // An image's decoded GdkTexture; this node owns the reference.
    std::int64_t image_width = 0, image_height = 0;
    std::int64_t scroll_target = 0;
    unsigned scroll_tick = 0;
    std::int64_t parent = 0, window = 0;
    std::string text;
    std::map<std::string, std::int64_t> properties;
    std::vector<std::pair<void *, unsigned long>> signals;
    Placement placement;
    unsigned suppress = 0;
    bool event_failure = false; // Window-local: another window must not consume this error.
  };
  struct SignalData { std::weak_ptr<Impl> context; std::int64_t handle; std::int64_t kind; };
  struct ScrollData { std::weak_ptr<Impl> context; std::int64_t handle; unsigned frames; };
  std::thread::id owner = std::this_thread::get_id();
  std::map<std::int64_t, Node> nodes;
  std::deque<Event> events;
  std::map<std::int64_t, Event> snapshots;
  std::size_t event_bytes = 0, snapshot_bytes = 0;
  std::size_t text_bytes = 0;
  std::int64_t image_pixels = 0;
  std::atomic<bool> active{true};

  // Deferred teardown keeps GTK calls on its UI thread even when an embedding
  // host destroys a Context elsewhere. Each callback also holds only a weak
  // context reference, so no callback can dereference a destroyed Context.
  static std::mutex &deferred_mutex() { static auto *m = new std::mutex; return *m; }
  static std::vector<std::shared_ptr<Impl>> &deferred() { static auto *v = new std::vector<std::shared_ptr<Impl>>; return *v; }
  static void drain() {
    std::vector<std::shared_ptr<Impl>> pending;
    { std::lock_guard<std::mutex> lock(deferred_mutex()); pending.swap(deferred()); }
    for (auto &item : pending) item->dispose();
  }
  Result check() {
    if (owner != std::this_thread::get_id()) return failure("context must be used on its creation thread");
    if (!active.load()) return failure("context has been closed");
    auto &a = api();
    bool initialized;
    {
      std::lock_guard<std::mutex> lock(a.thread_mutex);
      if (a.initialized && a.ui_thread != std::this_thread::get_id())
        return failure("GTK must be used on the process UI thread");
      initialized = a.initialized;
    }
    if (initialized) drain();
    return success();
  }
  Result initialize() {
    if (auto result = check(); !result) return result;
    auto &a = api();
    if (!a.loaded) return failure(a.unavailable);
    std::lock_guard<std::mutex> lock(a.thread_mutex);
    // A different context may have initialized GTK between check() and this
    // lock. Never allow that race to create a widget on the losing thread.
    if (a.initialized) {
      if (a.ui_thread != std::this_thread::get_id())
        return failure("GTK must be used on the process UI thread");
      return success();
    }
    if (!a.gtk_init_check()) {
      return failure("GTK could not open a display; a working Wayland or X11 session is required");
    }
    a.ui_thread = std::this_thread::get_id();
    a.initialized = true;
    return success();
  }
  Node *find(std::int64_t handle) {
    auto found = nodes.find(handle);
    return found == nodes.end() ? nullptr : &found->second;
  }
  static Result bad_handle() { return failure("unknown, closed, or foreign widget handle"); }
  static void destroy_signal(void *raw, GClosure *) noexcept { delete static_cast<SignalData *>(raw); }
  static void notify(void *, void *raw) noexcept {
    auto *data = static_cast<SignalData *>(raw);
    if (auto context = data->context.lock(); context && context->active.load()) context->enqueue(data->handle, data->kind);
  }
  static int close_requested(GtkWindow *, void *raw) noexcept {
    notify(nullptr, raw);
    // Matrix decides when to close. GTK must not destroy a still-live handle.
    return 1;
  }
  static GtkWidget *content(const Node &node) { return node.root ? node.root : node.object; }
  static GtkTextBuffer *buffer(const Node &node) {
    return api().gtk_text_view_get_buffer(reinterpret_cast<GtkTextView *>(node.view));
  }
  static GtkAdjustment *scrolling(const Node &node) {
    return api().gtk_scrolled_window_get_vadjustment(reinterpret_cast<GtkScrolledWindow *>(node.object));
  }
  static bool area_text(const Node &node, std::string &text) {
    auto &a = api();
    GtkTextIter start, end;
    a.gtk_text_buffer_get_bounds(buffer(node), &start, &end);
    char *value = a.gtk_text_buffer_get_text(buffer(node), &start, &end, 1);
    if (!value) return false;
    const std::unique_ptr<char, void (*)(void *)> owned(value, a.g_free);
    text = normalize_lines(value);
    return true;
  }
  // GtkTextBuffer has no maximum length. Refuse an insertion which would pass
  // the bound before it happens, as GtkEntry does for a single line.
  static void insert_text(GtkTextBuffer *target, GtkTextIter *, const char *text, int length, void *) noexcept {
    auto &a = api();
    std::size_t added = 0;
    for (int index = 0; length < 0 ? text[index] != 0 : index < length; ++index)
      if ((static_cast<unsigned char>(text[index]) & 0xc0) != 0x80) ++added;
    if (static_cast<std::size_t>(a.gtk_text_buffer_get_char_count(target)) + added > max_area_characters)
      a.g_signal_stop_emission_by_name(target, "insert-text");
  }
  // GTK lays new children out on the next frame, so an offset requested right
  // after adding them is applied again once that layout has run. Tick
  // callbacks run before their frame's layout; the second one follows it.
  static int scroll_after_layout(GtkWidget *, void *, void *raw) noexcept {
    auto *data = static_cast<ScrollData *>(raw);
    if (++data->frames < 2) return 1;
    if (auto context = data->context.lock(); context && context->active.load())
      if (auto *node = context->find(data->handle)) {
        node->scroll_tick = 0;
        api().gtk_adjustment_set_value(scrolling(*node), static_cast<double>(node->scroll_target));
      }
    return 0;
  }
  void scroll_to(std::int64_t handle, Node &node, std::int64_t offset) {
    auto &a = api();
    auto data = std::make_unique<ScrollData>(ScrollData{weak_from_this(), handle, 0});
    if (node.scroll_tick) a.gtk_widget_remove_tick_callback(node.object, node.scroll_tick);
    node.scroll_target = offset;
    a.gtk_adjustment_set_value(scrolling(node), static_cast<double>(offset));
    node.scroll_tick = a.gtk_widget_add_tick_callback(node.object, &scroll_after_layout, data.get(),
        [](void *value) { delete static_cast<ScrollData *>(value); });
    data.release();
  }
  static std::int64_t requested(const Node &node, const char *name) {
    const auto found = node.properties.find(name);
    return found == node.properties.end() ? 0 : found->second;
  }
  static void apply_request(const Node &node) {
    auto &a = api();
    const auto width = requested(node, "request_width"), height = requested(node, "request_height");
    if (node.kind == Kind::text_area)
      a.gtk_widget_set_size_request(node.object, static_cast<int>(width ? width : default_area_width),
                                    static_cast<int>(height ? height : default_area_height));
    else if (node.kind == Kind::scroll)
      a.gtk_widget_set_size_request(node.object, width ? static_cast<int>(width) : -1,
                                    static_cast<int>(height ? height : default_scroll_height));
    else if (node.kind == Kind::image) {
      const auto extent = image_extent(node.image_width, node.image_height, width, height);
      a.gtk_widget_set_size_request(node.sizer, static_cast<int>(extent.width), static_cast<int>(extent.height));
    }
  }
  // Drops what a node holds besides its place in the widget tree.
  void release(Node &node) noexcept {
    text_bytes -= node.text.size();
    image_pixels -= node.image_width * node.image_height;
    if (node.texture) api().g_object_unref(node.texture);
    api().g_object_unref(node.object);
  }
  void connect(std::int64_t handle, const char *name, std::int64_t kind, bool closing = false) {
    auto &node = nodes.at(handle);
    auto data = std::make_unique<SignalData>(SignalData{weak_from_this(), handle, kind});
    // Reserve before GTK takes ownership, so allocation failure cannot leave an
    // untracked live signal attached to a widget being rolled back.
    node.signals.reserve(node.signals.size() + 1);
    void *source = node.kind == Kind::text_area ? static_cast<void *>(buffer(node)) : node.object;
    auto callback = closing ? reinterpret_cast<Callback>(&close_requested) : reinterpret_cast<Callback>(&notify);
    auto signal = api().g_signal_connect_data(source, name, callback, data.get(), &destroy_signal, connect_default);
    data.release();
    node.signals.emplace_back(source, signal);
  }
  void enqueue(std::int64_t handle, std::int64_t kind) noexcept {
    const auto mark_failure = [&] {
      if (const auto *node = find(handle))
        if (auto *window = find(node->window)) window->event_failure = true;
    };
    try {
      auto *node = find(handle);
      if (!node || node->suppress) return;
      Event event{kind, handle, node->window, 0, {}};
      if (kind == 2) {
        if (node->kind == Kind::text_area) {
          if (!area_text(*node, event.text)) { mark_failure(); return; }
        } else {
          const char *value = api().gtk_editable_get_text(reinterpret_cast<GtkEditable *>(node->object));
          if (!value) { mark_failure(); return; }
          event.text = value;
        }
        if (!valid_text(event.text)) { mark_failure(); return; }
      } else if (kind == 3)
        event.checked = api().gtk_check_button_get_active(reinterpret_cast<GtkCheckButton *>(node->object)) ? 1 : 0;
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
  void disconnect(Node &node) noexcept {
    for (const auto &[source, signal] : node.signals) api().g_signal_handler_disconnect(source, signal);
    node.signals.clear();
    if (node.scroll_tick) api().gtk_widget_remove_tick_callback(node.object, node.scroll_tick);
    node.scroll_tick = 0;
  }
  void dispose() noexcept {
    active.store(false);
    // Normal VM/native invocations also clear their unused UI context. Keep
    // the optional toolkit completely unloaded until a UI operation needs it.
    if (!nodes.empty()) {
      auto &a = api();
      for (auto &[id, node] : nodes) disconnect(node);
      for (auto &[id, node] : nodes) if (node.kind == Kind::window)
        a.gtk_window_destroy(reinterpret_cast<GtkWindow *>(node.object));
      for (auto &[id, node] : nodes) release(node);
    }
    nodes.clear(); events.clear(); snapshots.clear(); event_bytes = snapshot_bytes = text_bytes = 0; image_pixels = 0;
  }
};

bool available() noexcept { try { return api().loaded; } catch (...) { return false; } }
Context::Context() : impl_(std::make_shared<Impl>()) {}
Context::~Context() { clear(); }
void Context::clear() noexcept {
  if (!impl_) return;
  auto old = std::move(impl_);
  old->active.store(false);
  if (old->owner == std::this_thread::get_id()) old->dispose();
  else if (!old->nodes.empty()) {
    try { std::lock_guard<std::mutex> lock(Impl::deferred_mutex()); Impl::deferred().push_back(std::move(old)); }
    catch (...) { /* Callbacks retain weak references; an OOM may leak GTK objects but cannot use freed context data. */ }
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
  Impl::Node node; node.kind = Kind::window; node.window = handle; node.text = title;
  node.properties = {{"width", width}, {"height", height}, {"spacing", 0}};
  auto &a = api();
  node.object = a.gtk_window_new();
  if (!node.object) return failure("GTK could not create a window");
  a.g_object_ref(node.object); // gtk_window_new returns GTK's reference.
  try {
    node.root = a.gtk_box_new(vertical, 0);
    if (!node.root) throw std::runtime_error("GTK could not create the root layout");
    a.gtk_window_set_child(reinterpret_cast<GtkWindow *>(node.object), node.root);
    a.gtk_window_set_title(reinterpret_cast<GtkWindow *>(node.object), title.c_str());
    a.gtk_window_set_default_size(reinterpret_cast<GtkWindow *>(node.object), static_cast<int>(width), static_cast<int>(height));
    impl_->nodes.emplace(handle, std::move(node));
    impl_->connect(handle, "close-request", 4, true);
    impl_->text_bytes += title.size();
  } catch (...) {
    auto found = impl_->nodes.find(handle);
    GtkWidget *object = found == impl_->nodes.end() ? node.object : found->second.object;
    if (found != impl_->nodes.end()) { impl_->disconnect(found->second); impl_->nodes.erase(found); }
    a.gtk_window_destroy(reinterpret_cast<GtkWindow *>(object)); a.g_object_unref(object);
    return failure("window allocation failed");
  }
  return success(handle);
}

Result Context::widget(const std::string &kind, std::int64_t parent, const std::string &supplied) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  if (!valid_text(supplied)) return failure(text_error);
  const std::string label = kind == "text_area" ? normalize_lines(supplied) : supplied;
  if (label.size() > max_event_text_bytes - impl_->text_bytes) return failure("stored text limit exceeded (16 MiB per context)");
  if (kind == "entry" && !entry_text_fits(label)) return failure(entry_error);
  if (kind == "text_area" && !area_text_fits(label)) return failure(area_error);
  auto *owner = impl_->find(parent);
  if (!owner) return Impl::bad_handle();
  if (!container(owner->kind)) return failure(parent_error);
  if (impl_->nodes.size() >= max_widgets) return failure("widget limit exceeded (4096 per context)");
  Impl::Node node; node.parent = parent; node.window = owner->window; node.text = label;
  auto &a = api();
  if (kind == "column" || kind == "row") {
    node.kind = kind == "column" ? Kind::column : Kind::row;
    node.object = a.gtk_box_new(kind == "column" ? vertical : horizontal, 0);
  } else if (kind == "grid") { node.kind = Kind::grid; node.object = a.gtk_grid_new(); }
  else if (kind == "label") {
    node.kind = Kind::label; node.object = a.gtk_label_new(label.c_str());
    // GTK centers a label in a wide cell; every other provider starts at the edge.
    if (node.object) a.gtk_label_set_xalign(reinterpret_cast<GtkLabel *>(node.object), 0);
  }
  else if (kind == "button") { node.kind = Kind::button; node.object = a.gtk_button_new_with_label(label.c_str()); }
  else if (kind == "entry") { node.kind = Kind::entry; node.object = a.gtk_entry_new(); }
  else if (kind == "checkbox") { node.kind = Kind::checkbox; node.object = a.gtk_check_button_new_with_label(label.c_str()); }
  else if (kind == "text_area") {
    node.kind = Kind::text_area; node.object = a.gtk_scrolled_window_new();
    if (node.object) node.view = a.gtk_text_view_new();
    if (node.view) {
      auto *frame = reinterpret_cast<GtkScrolledWindow *>(node.object);
      auto *view = reinterpret_cast<GtkTextView *>(node.view);
      // Long lines wrap; the external policy stops an unbroken line from
      // widening the control instead of scrolling inside it.
      a.gtk_scrolled_window_set_policy(frame, scroll_external, scroll_automatic);
      a.gtk_scrolled_window_set_has_frame(frame, 1);
      a.gtk_scrolled_window_set_child(frame, node.view);
      a.gtk_text_view_set_wrap_mode(view, wrap_word_char);
      a.gtk_text_view_set_left_margin(view, 6); a.gtk_text_view_set_right_margin(view, 6);
      a.gtk_text_view_set_top_margin(view, 4); a.gtk_text_view_set_bottom_margin(view, 4);
      a.gtk_text_view_set_accepts_tab(view, 0); // Tab moves keyboard focus.
    }
  } else if (kind == "scroll") {
    node.kind = Kind::scroll; node.object = a.gtk_scrolled_window_new();
    if (node.object) node.root = a.gtk_box_new(vertical, 0);
    if (node.root) {
      auto *frame = reinterpret_cast<GtkScrolledWindow *>(node.object);
      a.gtk_scrolled_window_set_policy(frame, scroll_never, scroll_automatic);
      a.gtk_scrolled_window_set_child(frame, node.root);
    }
  } else if (kind == "image") {
    // GtkPicture asks for a height proportional to whatever width its
    // container offers. As an overlay it only fills the size chosen here.
    node.kind = Kind::image; node.object = a.gtk_overlay_new();
    if (node.object) node.sizer = a.gtk_box_new(vertical, 0);
    if (node.sizer) {
      a.gtk_overlay_set_child(reinterpret_cast<GtkOverlay *>(node.object), node.sizer);
      node.view = a.gtk_picture_new();
      if (node.view) a.gtk_overlay_add_overlay(reinterpret_cast<GtkOverlay *>(node.object), node.view);
    }
  }
  else return failure(kind_error);
  if (!node.object) return failure("GTK could not create the widget");
  a.g_object_ref_sink(node.object);
  if (((node.kind == Kind::text_area || node.kind == Kind::image) && !node.view) || (node.kind == Kind::scroll && !node.root)) {
    a.g_object_unref(node.object); return failure("GTK could not create the widget");
  }
  const auto handle = fresh_handle();
  if (!handle) { a.g_object_unref(node.object); return failure("handle space exhausted"); }
  try {
    if (node.kind == Kind::entry) {
      a.gtk_entry_set_max_length(reinterpret_cast<GtkEntry *>(node.object), static_cast<int>(max_entry_characters));
      a.gtk_editable_set_text(reinterpret_cast<GtkEditable *>(node.object), label.c_str());
    } else if (node.kind == Kind::text_area) {
      a.gtk_text_buffer_set_text(Impl::buffer(node), label.c_str(), static_cast<int>(label.size()));
    } else if (node.kind == Kind::image) {
      a.gtk_picture_set_alternative_text(reinterpret_cast<GtkPicture *>(node.view), label.c_str());
    }
    if (accepts_size_request(node.kind)) Impl::apply_request(node);
    if (owner->kind == Kind::grid) {
      // Reuse the first free cell in column zero. A child explicitly placed at
      // the last row must not make all the empty rows before it unusable, and
      // dynamically removed controls must not leave permanent allocation holes.
      std::vector<std::pair<std::int64_t, std::int64_t>> occupied;
      for (const auto &[id, sibling] : impl_->nodes)
        if (sibling.parent == parent && sibling.placement.column == 0)
          occupied.emplace_back(sibling.placement.row, sibling.placement.row + sibling.placement.rows);
      std::sort(occupied.begin(), occupied.end());
      for (const auto &[start, end] : occupied) {
        if (node.placement.row < start) break;
        node.placement.row = std::max(node.placement.row, end);
      }
      if (node.placement.row > 65535) { a.g_object_unref(node.object); return failure("grid row limit exceeded"); }
    }
    impl_->nodes.emplace(handle, std::move(node));
    auto &stored = impl_->nodes.at(handle);
    if (stored.kind == Kind::button) impl_->connect(handle, "clicked", 1);
    if (stored.kind == Kind::entry) impl_->connect(handle, "changed", 2);
    if (stored.kind == Kind::checkbox) impl_->connect(handle, "toggled", 3);
    if (stored.kind == Kind::text_area) {
      impl_->connect(handle, "changed", 2);
      stored.signals.reserve(stored.signals.size() + 1);
      auto *source = Impl::buffer(stored);
      stored.signals.emplace_back(source, a.g_signal_connect_data(source, "insert-text",
          reinterpret_cast<Callback>(&Impl::insert_text), nullptr, nullptr, connect_default));
    }
    if (owner->kind == Kind::grid)
      a.gtk_grid_attach(reinterpret_cast<GtkGrid *>(owner->object), stored.object, 0, static_cast<int>(stored.placement.row), 1, 1);
    else a.gtk_box_append(reinterpret_cast<GtkBox *>(Impl::content(*owner)), stored.object);
    impl_->text_bytes += label.size();
  } catch (...) {
    auto found = impl_->nodes.find(handle);
    if (found != impl_->nodes.end()) { impl_->disconnect(found->second); a.g_object_unref(found->second.object); impl_->nodes.erase(found); }
    else a.g_object_unref(node.object);
    return failure("widget allocation failed");
  }
  return success(handle);
}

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
  auto &a = api();
  a.gtk_grid_remove(reinterpret_cast<GtkGrid *>(parent->object), node->object);
  a.gtk_grid_attach(reinterpret_cast<GtkGrid *>(parent->object), node->object,
      static_cast<int>(column), static_cast<int>(row), static_cast<int>(column_span), static_cast<int>(row_span));
  node->placement = placement;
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
  // Allocate before touching GTK, keeping the operation unchanged on failure.
  std::string copy = text;
  auto &a = api();
  ++node->suppress;
  switch (node->kind) {
  case Kind::window: a.gtk_window_set_title(reinterpret_cast<GtkWindow *>(node->object), copy.c_str()); break;
  case Kind::label: a.gtk_label_set_text(reinterpret_cast<GtkLabel *>(node->object), copy.c_str()); break;
  case Kind::button: a.gtk_button_set_label(reinterpret_cast<GtkButton *>(node->object), copy.c_str()); break;
  case Kind::entry: a.gtk_editable_set_text(reinterpret_cast<GtkEditable *>(node->object), copy.c_str()); break;
  case Kind::checkbox: a.gtk_check_button_set_label(reinterpret_cast<GtkCheckButton *>(node->object), copy.c_str()); break;
  case Kind::text_area:
    a.gtk_text_buffer_set_text(Impl::buffer(*node), copy.c_str(), static_cast<int>(copy.size())); break;
  case Kind::image:
    a.gtk_picture_set_alternative_text(reinterpret_cast<GtkPicture *>(node->view), copy.c_str()); break;
  default: break;
  }
  --node->suppress;
  impl_->text_bytes = impl_->text_bytes - node->text.size() + copy.size();
  node->text = std::move(copy);
  return success();
}
Result Context::read_text(std::int64_t handle) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (container(node->kind) && node->kind != Kind::window) return failure("container does not have a text property");
  if (node->kind == Kind::text_area) {
    Result area;
    if (!Impl::area_text(*node, area.text)) return failure("GTK returned invalid text");
    if (!valid_text(area.text)) return failure(text_error);
    return area;
  }
  const char *text = node->kind == Kind::entry
      ? api().gtk_editable_get_text(reinterpret_cast<GtkEditable *>(node->object)) : node->text.c_str();
  if (!text) return failure("GTK returned invalid text");
  Result result; result.text = text;
  if (!valid_text(result.text)) return failure(text_error);
  return result;
}

Result Context::set_image(std::int64_t handle, const std::string &path) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::image) return failure("set_image requires an image");
  auto &a = api();
  if (!a.gdk_texture_new_from_bytes) return failure("images require GTK 4.6 or newer");
  ImageFile file;
  try { if (auto result = read_image(path, file); !result) return result; }
  catch (...) { return failure("image allocation failed"); }
  const auto retained = impl_->image_pixels - node->image_width * node->image_height;
  if (file.width * file.height > max_context_image_pixels - retained) return failure(image_budget_error);
  auto *bytes = a.g_bytes_new(file.bytes.data(), file.bytes.size());
  auto *texture = a.gdk_texture_new_from_bytes(bytes, nullptr);
  a.g_bytes_unref(bytes);
  if (!texture) return failure("image file could not be decoded");
  if (node->texture) a.g_object_unref(node->texture);
  node->texture = texture;
  a.gtk_picture_set_paintable(reinterpret_cast<GtkPicture *>(node->view), static_cast<GdkPaintable *>(texture));
  node->image_width = file.width; node->image_height = file.height;
  impl_->image_pixels = retained + file.width * file.height;
  Impl::apply_request(*node);
  return success();
}

Result Context::set_number(std::int64_t handle, const std::string &property, std::int64_t value) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (property == "focus") {
    if (value != 1) return failure("focus accepts only 1 to request keyboard focus");
    if (node->kind == Kind::scroll || node->kind == Kind::image) return failure("widget cannot receive keyboard focus");
    return api().gtk_widget_grab_focus(node->view ? node->view : node->object) ? success() : failure("widget cannot receive keyboard focus");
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
    impl_->scroll_to(handle, *node, value);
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
  auto &a = api(); const int number = static_cast<int>(value);
  if (request) Impl::apply_request(*node);
  else if (property == "visible") {
    if (value && node->kind == Kind::window) a.gtk_window_present(reinterpret_cast<GtkWindow *>(node->object));
    else a.gtk_widget_set_visible(node->object, number);
  } else if (property == "sensitive") a.gtk_widget_set_sensitive(node->object, number);
  else if (property == "hexpand") a.gtk_widget_set_hexpand(node->object, number);
  else if (property == "vexpand") a.gtk_widget_set_vexpand(node->object, number);
  else if (property == "checked") {
    ++node->suppress;
    a.gtk_check_button_set_active(reinterpret_cast<GtkCheckButton *>(node->object), number);
    --node->suppress;
  } else if (property == "spacing") {
    if (node->kind == Kind::grid) {
      a.gtk_grid_set_row_spacing(reinterpret_cast<GtkGrid *>(node->object), static_cast<unsigned>(number));
      a.gtk_grid_set_column_spacing(reinterpret_cast<GtkGrid *>(node->object), static_cast<unsigned>(number));
    } else a.gtk_box_set_spacing(reinterpret_cast<GtkBox *>(Impl::content(*node)), number);
  } else if (size) a.gtk_window_set_default_size(reinterpret_cast<GtkWindow *>(node->object),
      static_cast<int>(node->properties.at("width")), static_cast<int>(node->properties.at("height")));
  else if (margin) {
    GtkWidget *target = node->kind == Kind::window ? node->root : node->object;
    if (property == "margin" || property == "margin_start") a.gtk_widget_set_margin_start(target, number);
    if (property == "margin" || property == "margin_end") a.gtk_widget_set_margin_end(target, number);
    if (property == "margin" || property == "margin_top") a.gtk_widget_set_margin_top(target, number);
    if (property == "margin" || property == "margin_bottom") a.gtk_widget_set_margin_bottom(target, number);
  }
  return success();
}
Result Context::read_number(std::int64_t handle, const std::string &property) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  auto &a = api();
  if (property == "kind") return success(static_cast<std::int64_t>(node->kind));
  if (property == "parent") return success(node->parent);
  if (property == "checked") {
    if (node->kind != Kind::checkbox) return failure("checked requires a checkbox");
    return success(a.gtk_check_button_get_active(reinterpret_cast<GtkCheckButton *>(node->object)) ? 1 : 0);
  }
  if (property == "visible") return success(a.gtk_widget_get_visible(node->object) ? 1 : 0);
  if (property == "effective_visible") return success(a.gtk_widget_is_visible(node->object) ? 1 : 0);
  if (property == "sensitive") return success(a.gtk_widget_get_sensitive(node->object) ? 1 : 0);
  if (property == "effective_sensitive") return success(a.gtk_widget_is_sensitive(node->object) ? 1 : 0);
  if (property == "focus") {
    const auto *window = impl_->find(node->window);
    auto *focused = a.gtk_window_get_focus(reinterpret_cast<GtkWindow *>(window->object));
    return success(focused && (focused == node->object || a.gtk_widget_is_ancestor(focused, node->object)) ? 1 : 0);
  }
  if (property == "width" || property == "height") {
    if (node->kind == Kind::window && !a.gtk_widget_get_realized(node->object)) return success(node->properties.at(property));
    return success(property == "width" ? a.gtk_widget_get_width(node->object) : a.gtk_widget_get_height(node->object));
  }
  if (property == "spacing" && !container(node->kind)) return failure(spacing_error);
  if (property == "scroll_y" || property == "scroll_max") {
    if (node->kind != Kind::scroll) return failure(scroll_error);
    auto *range = Impl::scrolling(*node);
    const auto limit = std::max(0.0, a.gtk_adjustment_get_upper(range) - a.gtk_adjustment_get_page_size(range));
    return success(std::llround(property == "scroll_max" ? limit : std::min(limit, a.gtk_adjustment_get_value(range))));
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
  if (!api().gtk_widget_is_sensitive(node->object)) return failure("cannot activate an insensitive widget or a child of an insensitive container");
  return api().gtk_widget_activate(node->object) ? success() : failure("GTK could not activate the widget");
}
Result Context::poll(std::int64_t window) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("poll requires a window");
  for (unsigned count = 0; count < 128; ++count) if (!api().g_main_context_iteration(nullptr, 0)) break;
  if (node->event_failure) {
    node->event_failure = false;
    return failure("event queue limit or allocation exceeded; one or more events were lost");
  }
  auto found = std::find_if(impl_->events.begin(), impl_->events.end(), [window](const auto &event) { return event.window == window; });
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
  return failure("event field must be kind, target, window, or checked");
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

  // Handles increase monotonically and children are always created after their
  // parent. A single ordered pass therefore collects the complete subtree.
  // Allocate its bookkeeping before changing GTK or invalidating any handles.
  std::vector<std::int64_t> removed;
  try {
    removed.reserve(impl_->nodes.size());
    for (const auto &[id, child] : impl_->nodes)
      if (id == handle || std::binary_search(removed.begin(), removed.end(), child.parent))
        removed.push_back(id);
  } catch (...) { return failure("widget removal allocation failed"); }
  for (auto id : removed) impl_->disconnect(impl_->nodes.at(id));

  auto &a = api();
  if (parent->kind == Kind::grid)
    a.gtk_grid_remove(reinterpret_cast<GtkGrid *>(parent->object), node->object);
  else
    a.gtk_box_remove(reinterpret_cast<GtkBox *>(Impl::content(*parent)), node->object);
  // Each registered node owns a reference independent of the parent tree.
  // Disconnect first, detach only the subtree root, then release leaves before
  // parents so no callback can observe a partially invalidated subtree.
  for (auto it = removed.rbegin(); it != removed.rend(); ++it) {
    auto found = impl_->nodes.find(*it);
    impl_->release(found->second);
    impl_->nodes.erase(found);
  }
  const auto targeted = [&](std::int64_t target) { return std::binary_search(removed.begin(), removed.end(), target); };
  for (auto it = impl_->events.begin(); it != impl_->events.end();) {
    if (!targeted(it->target)) { ++it; continue; }
    impl_->event_bytes -= it->text.size(); it = impl_->events.erase(it);
  }
  for (auto it = impl_->snapshots.begin(); it != impl_->snapshots.end();) {
    if (!targeted(it->second.target)) { ++it; continue; }
    impl_->snapshot_bytes -= it->second.text.size(); it = impl_->snapshots.erase(it);
  }
  return success();
}
Result Context::close(std::int64_t window) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("close requires a window");
  for (auto &[id, child] : impl_->nodes) if (child.window == window) impl_->disconnect(child);
  api().gtk_window_destroy(reinterpret_cast<GtkWindow *>(node->object));
  for (auto it = impl_->nodes.begin(); it != impl_->nodes.end();) {
    if (it->second.window != window) { ++it; continue; }
    impl_->release(it->second); it = impl_->nodes.erase(it);
  }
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

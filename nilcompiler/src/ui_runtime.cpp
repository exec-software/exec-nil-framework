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
#include "ui_controls.hpp"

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
#include <unistd.h>

namespace ny::ui {
namespace {
// This optional loader uses only GTK 4's public opaque-pointer C ABI. It does
// not reproduce toolkit object layouts or depend on the legacy generic FFI.
struct GtkWidget; struct GtkWindow; struct GtkBox; struct GtkGrid;
struct GtkLabel; struct GtkButton; struct GtkEditable; struct GtkCheckButton; struct GtkEntry;
struct GtkScrolledWindow; struct GtkTextView; struct GtkTextBuffer; struct GtkAdjustment; struct GtkPicture;
struct GObject; struct GClosure; struct GMainContext; struct GdkPaintable; struct GBytes; struct GtkOverlay;
struct GListModel; struct GtkExpression; struct GtkDropDown; struct GtkRange; struct GtkScale; struct GtkProgressBar;
struct GtkSingleSelection; struct GtkListItemFactory; struct GtkListItem; struct GtkAccessible;
struct GMenu; struct GMenuModel; struct GMenuItem; struct GAction; struct GSimpleAction; struct GSimpleActionGroup;
struct GVariant; struct GActionMap; struct GActionGroup; struct GtkEventController; struct GtkShortcut;
struct GtkNativeDialog; struct GtkFileChooser; struct GtkFileFilter; struct GFile;
struct GdkDisplay; struct GdkClipboard; struct GAsyncResult; struct GParamSpec;
using AsyncCallback = void (*)(void *, GAsyncResult *, void *);
// Values of the toolkit's public enumerations.
constexpr unsigned no_position = 0xffffffffu;
constexpr int accessible_label = 4, purpose_password = 8, modal_with_parent = 3;
constexpr int message_info = 0, message_question = 2, buttons_ok = 1, buttons_ok_cancel = 5;
constexpr int response_accept = -3, response_ok = -5, chooser_open = 0, chooser_save = 1, phase_capture = 1;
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
enum Overflow { overflow_hidden = 1 };
// GdkRectangle is a public GTK value type, in logical pixels.
struct Rectangle { int x, y, width, height; };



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
  X(void, gtk_check_button_set_group, (GtkCheckButton *, GtkCheckButton *)) \
  X(void, gtk_entry_set_visibility, (GtkEntry *, int)) \
  X(void, gtk_entry_set_input_purpose, (GtkEntry *, int)) \
  X(void, gtk_entry_set_placeholder_text, (GtkEntry *, const char *)) \
  X(GListModel *, gtk_string_list_new, (const char *const *)) \
  X(const char *, gtk_string_object_get_string, (void *)) \
  X(GtkWidget *, gtk_drop_down_new, (GListModel *, GtkExpression *)) \
  X(void, gtk_drop_down_set_model, (GtkDropDown *, GListModel *)) \
  X(void, gtk_drop_down_set_selected, (GtkDropDown *, unsigned)) \
  X(unsigned, gtk_drop_down_get_selected, (GtkDropDown *)) \
  X(GtkSingleSelection *, gtk_single_selection_new, (GListModel *)) \
  X(void, gtk_single_selection_set_model, (GtkSingleSelection *, GListModel *)) \
  X(void, gtk_single_selection_set_autoselect, (GtkSingleSelection *, int)) \
  X(void, gtk_single_selection_set_can_unselect, (GtkSingleSelection *, int)) \
  X(void, gtk_single_selection_set_selected, (GtkSingleSelection *, unsigned)) \
  X(unsigned, gtk_single_selection_get_selected, (GtkSingleSelection *)) \
  X(GtkListItemFactory *, gtk_signal_list_item_factory_new, ()) \
  X(void, gtk_list_item_set_child, (GtkListItem *, GtkWidget *)) \
  X(GtkWidget *, gtk_list_item_get_child, (GtkListItem *)) \
  X(void *, gtk_list_item_get_item, (GtkListItem *)) \
  X(GtkWidget *, gtk_list_view_new, (GtkSingleSelection *, GtkListItemFactory *)) \
  X(const char *, g_get_prgname, ()) \
  X(void, g_set_prgname, (const char *)) \
  X(int, gtk_widget_activate_action, (GtkWidget *, const char *, const char *, ...)) \
  X(GtkWidget *, gtk_scale_new_with_range, (GtkOrientation, double, double, double)) \
  X(void, gtk_scale_set_draw_value, (GtkScale *, int)) \
  X(void, gtk_scale_set_digits, (GtkScale *, int)) \
  X(void, gtk_range_set_range, (GtkRange *, double, double)) \
  X(void, gtk_range_set_value, (GtkRange *, double)) \
  X(double, gtk_range_get_value, (GtkRange *)) \
  X(GtkWidget *, gtk_progress_bar_new, ()) \
  X(void, gtk_progress_bar_set_fraction, (GtkProgressBar *, double)) \
  X(GtkWidget *, gtk_separator_new, (GtkOrientation)) \
  X(void, gtk_accessible_update_property, (GtkAccessible *, int, ...)) \
  X(void, gtk_widget_set_tooltip_text, (GtkWidget *, const char *)) \
  X(GMenu *, g_menu_new, ()) \
  X(void, g_menu_append_submenu, (GMenu *, const char *, GMenuModel *)) \
  X(void, g_menu_append_section, (GMenu *, const char *, GMenuModel *)) \
  X(void, g_menu_append_item, (GMenu *, GMenuItem *)) \
  X(GMenuItem *, g_menu_item_new, (const char *, const char *)) \
  X(void, g_menu_item_set_attribute, (GMenuItem *, const char *, const char *, ...)) \
  X(GVariant *, g_variant_new_boolean, (int)) \
  X(GSimpleAction *, g_simple_action_new, (const char *, const void *)) \
  X(GSimpleAction *, g_simple_action_new_stateful, (const char *, const void *, GVariant *)) \
  X(void, g_simple_action_set_enabled, (GSimpleAction *, int)) \
  X(void, g_simple_action_set_state, (GSimpleAction *, GVariant *)) \
  X(GSimpleActionGroup *, g_simple_action_group_new, ()) \
  X(void, g_action_map_add_action, (GActionMap *, GAction *)) \
  X(void, g_action_map_remove_action, (GActionMap *, const char *)) \
  X(void, g_action_activate, (GAction *, GVariant *)) \
  X(void, gtk_widget_insert_action_group, (GtkWidget *, const char *, GActionGroup *)) \
  X(GtkWidget *, gtk_popover_menu_bar_new_from_model, (GMenuModel *)) \
  X(void, gtk_popover_menu_bar_set_menu_model, (GtkWidget *, GMenuModel *)) \
  X(GtkEventController *, gtk_shortcut_controller_new, ()) \
  X(void, gtk_event_controller_set_propagation_phase, (GtkEventController *, int)) \
  X(void, gtk_shortcut_controller_add_shortcut, (GtkEventController *, GtkShortcut *)) \
  X(GtkShortcut *, gtk_shortcut_new, (void *, void *)) \
  X(void *, gtk_shortcut_trigger_parse_string, (const char *)) \
  X(void *, gtk_named_action_new, (const char *)) \
  X(void, gtk_widget_add_controller, (GtkWidget *, GtkEventController *)) \
  X(void, gtk_widget_remove_controller, (GtkWidget *, GtkEventController *)) \
  X(GtkWidget *, gtk_message_dialog_new, (GtkWindow *, int, int, int, const char *, ...)) \
  X(void, gtk_message_dialog_format_secondary_text, (GtkWidget *, const char *, ...)) \
  X(void *, gtk_file_chooser_native_new, (const char *, GtkWindow *, int, const char *, const char *)) \
  X(void, gtk_file_chooser_set_current_name, (GtkFileChooser *, const char *)) \
  X(void, gtk_file_chooser_add_filter, (GtkFileChooser *, GtkFileFilter *)) \
  X(GFile *, gtk_file_chooser_get_file, (GtkFileChooser *)) \
  X(GtkFileFilter *, gtk_file_filter_new, ()) \
  X(void, gtk_file_filter_set_name, (GtkFileFilter *, const char *)) \
  X(void, gtk_file_filter_add_pattern, (GtkFileFilter *, const char *)) \
  X(void, gtk_native_dialog_set_modal, (GtkNativeDialog *, int)) \
  X(void, gtk_native_dialog_show, (GtkNativeDialog *)) \
  X(void, gtk_native_dialog_destroy, (GtkNativeDialog *)) \
  X(char *, g_file_get_path, (GFile *)) \
  X(GdkDisplay *, gtk_widget_get_display, (GtkWidget *)) \
  X(GdkClipboard *, gdk_display_get_clipboard, (GdkDisplay *)) \
  X(void, gdk_clipboard_set_text, (GdkClipboard *, const char *)) \
  X(void, gdk_clipboard_read_text_async, (GdkClipboard *, void *, AsyncCallback, void *)) \
  X(char *, gdk_clipboard_read_text_finish, (GdkClipboard *, GAsyncResult *, void **)) \
  X(void, gtk_show_uri, (GtkWindow *, const char *, std::uint32_t)) \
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
  X(void, gtk_overlay_remove_overlay, (GtkOverlay *, GtkWidget *)) \
  X(void, gtk_widget_set_overflow, (GtkWidget *, Overflow)) \
  X(void, gtk_widget_queue_allocate, (GtkWidget *)) \
  X(void, gtk_widget_insert_before, (GtkWidget *, GtkWidget *, GtkWidget *)) \
  X(void *, g_object_get_data, (void *, const char *)) \
  X(void, g_object_set_data_full, (void *, const char *, void *, DestroyNotify)) \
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
  X(GtkWidget *, gtk_widget_get_first_child, (GtkWidget *)) \
  X(GtkWidget *, gtk_widget_get_next_sibling, (GtkWidget *)) \
  X(int, gtk_widget_get_mapped, (GtkWidget *)) \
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
  int (*gtk_window_is_suspended)(GtkWindow *) = nullptr;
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
    // Added in GTK 4.12. Without it no suspend events are sent.
    gtk_window_is_suspended = reinterpret_cast<decltype(gtk_window_is_suspended)>(dlsym(gtk, "gtk_window_is_suspended"));
    loaded = gtk_get_major_version() == 4;
  }
#undef UI_SYMBOLS
};

Api &api() { static Api *value = new Api; return *value; }

// Keep allocation data with the GTK frame. Layout may run during teardown
// as the backing NIL handles and their Context are being retired.
constexpr auto rectangle_key = "nil-ui-free-rectangle";
Rectangle *frame_rectangle(GtkWidget *frame) noexcept {
  return static_cast<Rectangle *>(api().g_object_get_data(frame, rectangle_key));
}
int position_frame(GtkOverlay *, GtkWidget *frame, Rectangle *allocation, void *) noexcept {
  auto *rect = frame_rectangle(frame);
  if (!rect || !rect->width) return 0;
  *allocation = *rect;
  return 1;
}
} // namespace

struct Context::Impl : std::enable_shared_from_this<Impl> {
  struct Node {
    Kind kind;
    GtkWidget *object = nullptr;
    GtkWidget *frame = nullptr; // Direct free area children only. Owned by the GTK tree.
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
    std::weak_ptr<std::function<void()>> close_webview;
    unsigned suppress = 0;
    bool event_failure = false; // Window-local: another window must not consume this error.
    GtkSingleSelection *selection = nullptr; // A list's selection, owned by its view.
    Range range;
    std::string shortcut;
    bool in_menu = false;              // A separator whose parent is a menu.
    // Window only. The menu bar exists once the window has a menu.
    GtkWidget *menu_bar = nullptr;
    GSimpleActionGroup *actions = nullptr;
    GtkEventController *shortcuts = nullptr;
    bool menus_changed = false, suspended = false;
  };
  struct Dialog { std::int64_t window; void *object; bool native; };
  struct SignalData { std::weak_ptr<Impl> context; std::int64_t handle; std::int64_t kind; };
  struct ScrollData { std::weak_ptr<Impl> context; std::int64_t handle; unsigned frames; };
  std::thread::id owner = std::this_thread::get_id();
  std::map<std::int64_t, Node> nodes;
  std::map<std::int64_t, Dialog> dialogs;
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
    // Desktops find a window's icon and launcher by this name.
    if (!a.g_get_prgname()) {
      char path[4096];
      const auto length = readlink("/proc/self/exe", path, sizeof path);
      const std::string program(path, length > 0 ? static_cast<std::size_t>(length) : 0);
      if (!program.empty()) a.g_set_prgname(program.substr(program.rfind('/') + 1).c_str());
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
  // Signals which pass one more argument before the user data.
  static void notify_detail(void *, void *, void *raw) noexcept { notify(nullptr, raw); }
  static void notify_suspended(GtkWindow *window, GParamSpec *, void *raw) noexcept {
    auto *data = static_cast<SignalData *>(raw);
    auto context = data->context.lock();
    auto *node = context && context->active.load() ? context->find(data->handle) : nullptr;
    if (!node) return;
    // A window also counts as suspended before it is first mapped.
    const bool now = api().gtk_window_is_suspended(window) != 0 && api().gtk_widget_get_visible(node->object);
    if (now != node->suspended) { node->suspended = now; context->enqueue(data->handle, now ? 9 : 10); }
  }
  static void setup_row(void *, GtkListItem *item, void *) noexcept {
    auto &a = api();
    auto *label = a.gtk_label_new("");
    a.gtk_label_set_xalign(reinterpret_cast<GtkLabel *>(label), 0);
    a.gtk_list_item_set_child(item, label);
  }
  static void bind_row(void *, GtkListItem *item, void *) noexcept {
    auto &a = api();
    const char *text = a.gtk_string_object_get_string(a.gtk_list_item_get_item(item));
    a.gtk_label_set_text(reinterpret_cast<GtkLabel *>(a.gtk_list_item_get_child(item)), text ? text : "");
  }
  static GListModel *string_list(const std::string &text) {
    const auto items = split_items(text);
    std::vector<const char *> pointers;
    pointers.reserve(items.size() + 1);
    for (const auto &item : items) pointers.push_back(item.c_str());
    pointers.push_back(nullptr);
    return api().gtk_string_list_new(pointers.data());
  }
  static std::int64_t selected(const Node &node) {
    const auto position = node.kind == Kind::select
        ? api().gtk_drop_down_get_selected(reinterpret_cast<GtkDropDown *>(node.object))
        : api().gtk_single_selection_get_selected(node.selection);
    return position == no_position ? -1 : static_cast<std::int64_t>(position);
  }
  static void apply_range(const Node &node) {
    auto &a = api();
    const auto &range = node.range;
    if (node.kind == Kind::slider) {
      a.gtk_range_set_range(reinterpret_cast<GtkRange *>(node.object), static_cast<double>(range.minimum), static_cast<double>(range.maximum));
      a.gtk_range_set_value(reinterpret_cast<GtkRange *>(node.object), static_cast<double>(range.value));
    } else {
      const auto span = range.maximum - range.minimum;
      a.gtk_progress_bar_set_fraction(reinterpret_cast<GtkProgressBar *>(node.object),
          span ? static_cast<double>(range.value - range.minimum) / static_cast<double>(span) : 0);
    }
  }
  static void apply_name(const Node &node) {
    api().gtk_accessible_update_property(reinterpret_cast<GtkAccessible *>(node.object), accessible_label, node.text.c_str(), -1);
  }

  // ---- menus --------------------------------------------------------------
  // Every item is an action of its window. The menu bar is a model of those
  // actions, rebuilt before the next event is read when anything changed.
  static std::string action_name(std::int64_t handle) { return "h" + std::to_string(handle); }
  static std::string menu_label(const std::string &text) { // "_" marks a mnemonic.
    std::string result;
    for (const char letter : text) { if (letter == '_') result.push_back('_'); result.push_back(letter); }
    return result;
  }
  static std::string accelerator(const Shortcut &shortcut) {
    std::string result;
    if (shortcut.control) result += "<Control>";
    if (shortcut.shift) result += "<Shift>";
    if (shortcut.alt) result += "<Alt>";
    if (shortcut.key == Shortcut::erase) return result + "Delete";
    if (shortcut.key == Shortcut::escape) return result + "Escape";
    if (shortcut.key == Shortcut::left) return result + "Left";
    if (shortcut.key == Shortcut::right) return result + "Right";
    if (const int number = shortcut.function_number()) return result + "F" + std::to_string(number);
    const char key = static_cast<char>(shortcut.key);
    return result + (key >= 'A' && key <= 'Z' ? static_cast<char>(key - 'A' + 'a') : key);
  }
  Result add_menu_bar(Node &window) {
    if (window.menu_bar) return success();
    auto &a = api();
    auto *model = a.g_menu_new();
    auto *bar = a.gtk_popover_menu_bar_new_from_model(reinterpret_cast<GMenuModel *>(model));
    a.g_object_unref(model);
    auto *outer = a.gtk_box_new(vertical, 0);
    auto *actions = a.g_simple_action_group_new();
    a.gtk_widget_insert_action_group(window.object, "nil", reinterpret_cast<GActionGroup *>(actions));
    a.gtk_box_append(reinterpret_cast<GtkBox *>(outer), bar);
    a.g_object_ref(window.root);
    a.gtk_window_set_child(reinterpret_cast<GtkWindow *>(window.object), nullptr);
    a.gtk_widget_set_vexpand(window.root, 1);
    a.gtk_box_append(reinterpret_cast<GtkBox *>(outer), window.root);
    a.g_object_unref(window.root);
    a.gtk_window_set_child(reinterpret_cast<GtkWindow *>(window.object), outer);
    window.menu_bar = bar; window.actions = actions;
    return success();
  }
  bool item_enabled(const Node &node) {
    const auto *menu = find(node.parent);
    return requested(node, "insensitive") == 0 && (!menu || requested(*menu, "insensitive") == 0);
  }
  void rebuild_menus(std::int64_t handle, Node &window) {
    if (!window.menus_changed) return;
    window.menus_changed = false;
    auto &a = api();
    if (window.shortcuts) a.gtk_widget_remove_controller(window.object, window.shortcuts);
    window.shortcuts = a.gtk_shortcut_controller_new();
    // Capture explicitly registered commands at the owning window before
    // a focused editor or WebView can treat the same keys as local input.
    a.gtk_event_controller_set_propagation_phase(window.shortcuts, phase_capture);
    auto *bar = a.g_menu_new();
    for (const auto &[menu_id, menu] : nodes) {
      if (menu.kind != Kind::menu || menu.window != handle) continue;
      auto *items = a.g_menu_new();
      auto *section = a.g_menu_new();
      const auto end_section = [&] {
        a.g_menu_append_section(items, nullptr, reinterpret_cast<GMenuModel *>(section));
        a.g_object_unref(section);
      };
      for (auto it = nodes.upper_bound(menu_id); it != nodes.end(); ++it) {
        const auto &node = it->second;
        if (node.parent != menu_id) continue;
        if (node.in_menu) { end_section(); section = a.g_menu_new(); continue; }
        const auto action = "nil." + action_name(it->first);
        auto *item = a.g_menu_item_new(menu_label(node.text).c_str(), action.c_str());
        if (const auto shortcut = parse_shortcut(node.shortcut)) {
          const auto keys = accelerator(*shortcut);
          a.g_menu_item_set_attribute(item, "accel", "s", keys.c_str());
          a.gtk_shortcut_controller_add_shortcut(window.shortcuts, a.gtk_shortcut_new(
              a.gtk_shortcut_trigger_parse_string(keys.c_str()), a.gtk_named_action_new(action.c_str())));
        }
        a.g_menu_append_item(section, item);
        a.g_object_unref(item);
      }
      end_section();
      a.g_menu_append_submenu(bar, menu_label(menu.text).c_str(), reinterpret_cast<GMenuModel *>(items));
      a.g_object_unref(items);
    }
    a.gtk_widget_add_controller(window.object, window.shortcuts);
    a.gtk_popover_menu_bar_set_menu_model(window.menu_bar, reinterpret_cast<GMenuModel *>(bar));
    a.g_object_unref(bar);
  }

  // ---- dialogs ------------------------------------------------------------
  void push(Event event, std::int64_t window) noexcept {
    auto *node = find(window);
    try {
      if (events.size() < max_events && valid_text(event.text) && event.text.size() <= max_event_text_bytes - event_bytes) {
        events.push_back(std::move(event));
        event_bytes += events.back().text.size();
        return;
      }
    } catch (...) {}
    if (node) node->event_failure = true;
  }
  static void close_dialog(const Dialog &dialog) noexcept {
    auto &a = api();
    if (dialog.native) { a.gtk_native_dialog_destroy(static_cast<GtkNativeDialog *>(dialog.object)); a.g_object_unref(dialog.object); }
    else a.gtk_window_destroy(static_cast<GtkWindow *>(dialog.object));
  }
  void finish_dialog(std::int64_t handle, bool accepted, std::string path) noexcept {
    const auto found = dialogs.find(handle);
    if (found == dialogs.end()) return;
    const auto dialog = found->second;
    dialogs.erase(found); // First: closing a dialog can signal a response.
    push(Event{7, handle, dialog.window, accepted ? 1 : 0, std::move(path)}, dialog.window);
    close_dialog(dialog);
  }
  static void dialog_response(void *object, int response, void *raw) noexcept {
    auto *data = static_cast<SignalData *>(raw);
    const auto context = data->context.lock();
    if (!context || !context->active.load() || !context->dialogs.count(data->handle)) return;
    auto &a = api();
    const bool accepted = response == response_ok || response == response_accept;
    std::string path;
    if (accepted && context->dialogs.at(data->handle).native) {
      GFile *file = a.gtk_file_chooser_get_file(static_cast<GtkFileChooser *>(object));
      char *chosen = file ? a.g_file_get_path(file) : nullptr;
      try { if (chosen) path = chosen; } catch (...) {}
      if (chosen) a.g_free(chosen);
      if (file) a.g_object_unref(file);
      context->finish_dialog(data->handle, !path.empty(), std::move(path));
    } else context->finish_dialog(data->handle, accepted, {});
  }
  static void clipboard_ready(void *source, GAsyncResult *result, void *raw) noexcept {
    const std::unique_ptr<SignalData> data(static_cast<SignalData *>(raw));
    char *text = api().gdk_clipboard_read_text_finish(static_cast<GdkClipboard *>(source), result, nullptr);
    if (const auto context = data->context.lock(); context && context->active.load() && context->find(data->handle)) {
      try { context->push(Event{8, data->handle, data->handle, 0, normalize_lines(text ? text : "")}, data->handle); } catch (...) {}
    }
    if (text) api().g_free(text);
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
    else if (node.kind == Kind::list)
      a.gtk_widget_set_size_request(node.object, static_cast<int>(width ? width : default_list_width),
                                    static_cast<int>(height ? height : default_list_height));
    else if (has_range(node.kind) || node.kind == Kind::select)
      a.gtk_widget_set_size_request(node.object, width ? static_cast<int>(width) : has_range(node.kind) ? static_cast<int>(default_range_width) : -1,
                                    height ? static_cast<int>(height) : -1);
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
    if (node.actions) api().g_object_unref(node.actions);
    api().g_object_unref(node.object);
  }
  void connect(std::int64_t handle, const char *name, std::int64_t kind, bool closing = false) {
    auto &node = nodes.at(handle);
    auto data = std::make_unique<SignalData>(SignalData{weak_from_this(), handle, kind});
    // Reserve before GTK takes ownership, so allocation failure cannot leave an
    // untracked live signal attached to a widget being rolled back.
    node.signals.reserve(node.signals.size() + 1);
    void *source = node.kind == Kind::text_area ? static_cast<void *>(buffer(node))
        : node.selection ? static_cast<void *>(node.selection) : node.object;
    auto callback = closing ? reinterpret_cast<Callback>(&close_requested)
        : kind == 9 ? reinterpret_cast<Callback>(&notify_suspended)
        : kind == 5 || menu_entry(node.kind) ? reinterpret_cast<Callback>(&notify_detail) : reinterpret_cast<Callback>(&notify);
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
      } else if (kind == 3 && node->kind == Kind::menu_check) {
        // Connecting to an action replaces its default toggling.
        event.checked = node->properties["checked"] ? 0 : 1;
        node->properties["checked"] = event.checked;
        api().g_simple_action_set_state(reinterpret_cast<GSimpleAction *>(node->object), api().g_variant_new_boolean(static_cast<int>(event.checked)));
      } else if (kind == 3) {
        event.checked = api().gtk_check_button_get_active(reinterpret_cast<GtkCheckButton *>(node->object)) ? 1 : 0;
        if (node->kind == Kind::radio && !event.checked) return; // The newly chosen button reports.
      } else if (kind == 5) event.value = selected(*node);
      else if (kind == 6) {
        event.value = std::llround(api().gtk_range_get_value(reinterpret_cast<GtkRange *>(node->object)));
        if (event.value == node->range.value) return;
        node->range.value = event.value;
      }
      // Each change carries the whole text. Keep only the last of an unread run
      // so typing in a long document cannot exhaust the event text budget.
      if (replaces_last(kind, node->kind) && !events.empty() &&
          events.back().kind == kind && events.back().target == handle) {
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
    // Retire the native child, pending browser work and copied events before
    // GTK detaches this container. This also covers ancestor destruction.
    if (auto close = node.close_webview.lock()) (*close)();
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
      for (const auto &item : std::exchange(dialogs, {})) close_dialog(item.second);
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
    if (a.gtk_window_is_suspended) impl_->connect(handle, "notify::suspended", 9);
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

Result Context::reserve_webview(std::int64_t parent, std::weak_ptr<std::function<void()>> close, void *&box) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *owner = impl_->find(parent);
  if (!owner) return Impl::bad_handle();
  if (owner->kind != Kind::column && owner->kind != Kind::row)
    return failure("a WebView needs a UI row or column");
  if (!owner->close_webview.expired() || std::any_of(impl_->nodes.begin(), impl_->nodes.end(),
      [parent](const auto &item) { return item.second.parent == parent; }))
    return failure("a WebView needs an empty container");
  owner->close_webview = std::move(close);
  box = owner->object;
  return success();
}

Result Context::widget(const std::string &kind, std::int64_t parent, const std::string &supplied) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  if (!valid_text(supplied)) return failure(text_error);
  Kind named;
  if (!kind_named(kind, named)) return failure(kind_error);
  const std::string label = named == Kind::text_area || has_items(named) ? normalize_lines(supplied) : supplied;
  if (label.size() > max_event_text_bytes - impl_->text_bytes) return failure("stored text limit exceeded (16 MiB per context)");
  if (auto result = check_content(named, label); !result) return result;
  auto *owner = impl_->find(parent);
  if (!owner) return Impl::bad_handle();
  if (auto result = check_parent(named, owner->kind); !result) return result;
  if (!owner->close_webview.expired()) return failure("container belongs to a mounted WebView");
  if (impl_->nodes.size() >= max_widgets) return failure("widget limit exceeded (4096 per context)");
  Impl::Node node; node.parent = parent; node.window = owner->window; node.text = label;
  auto &a = api();
  if (kind == "column" || kind == "row") {
    node.kind = kind == "column" ? Kind::column : Kind::row;
    node.object = a.gtk_box_new(kind == "column" ? vertical : horizontal, 0);
  } else if (kind == "grid") { node.kind = Kind::grid; node.object = a.gtk_grid_new(); }
  else if (named == Kind::free_area) {
    node.kind = named;
    node.object = a.gtk_overlay_new();
    if (node.object) {
      a.gtk_widget_set_overflow(node.object, overflow_hidden);
      a.gtk_widget_set_hexpand(node.object, 1);
      a.gtk_widget_set_vexpand(node.object, 1);
      a.g_signal_connect_data(node.object, "get-child-position", reinterpret_cast<Callback>(&position_frame),
                              nullptr, nullptr, connect_default);
    }
  } else if (kind == "label") {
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
  else if (kind == "password") {
    node.kind = Kind::password; node.object = a.gtk_entry_new();
    if (node.object) {
      a.gtk_entry_set_visibility(reinterpret_cast<GtkEntry *>(node.object), 0);
      a.gtk_entry_set_input_purpose(reinterpret_cast<GtkEntry *>(node.object), purpose_password);
    }
  } else if (kind == "radio") {
    node.kind = Kind::radio; node.object = a.gtk_check_button_new_with_label(label.c_str());
    for (const auto &[id, sibling] : impl_->nodes)
      if (node.object && sibling.parent == parent && sibling.kind == Kind::radio) {
        a.gtk_check_button_set_group(reinterpret_cast<GtkCheckButton *>(node.object), reinterpret_cast<GtkCheckButton *>(sibling.object));
        break;
      }
  } else if (kind == "select") {
    node.kind = Kind::select; node.object = a.gtk_drop_down_new(Impl::string_list(label), nullptr);
  } else if (kind == "list") {
    // Rows exist only while they are visible, so a long list stays cheap.
    node.kind = Kind::list; node.object = a.gtk_scrolled_window_new();
    node.selection = a.gtk_single_selection_new(nullptr);
    auto *factory = a.gtk_signal_list_item_factory_new();
    a.g_signal_connect_data(factory, "setup", reinterpret_cast<Callback>(&Impl::setup_row), nullptr, nullptr, connect_default);
    a.g_signal_connect_data(factory, "bind", reinterpret_cast<Callback>(&Impl::bind_row), nullptr, nullptr, connect_default);
    a.gtk_single_selection_set_autoselect(node.selection, 0);
    a.gtk_single_selection_set_can_unselect(node.selection, 1);
    auto *model = Impl::string_list(label);
    a.gtk_single_selection_set_model(node.selection, model);
    a.g_object_unref(model);
    a.gtk_single_selection_set_selected(node.selection, no_position);
    node.view = a.gtk_list_view_new(node.selection, factory);
    auto *frame = reinterpret_cast<GtkScrolledWindow *>(node.object);
    a.gtk_scrolled_window_set_policy(frame, scroll_automatic, scroll_automatic);
    a.gtk_scrolled_window_set_has_frame(frame, 1);
    a.gtk_scrolled_window_set_child(frame, node.view);
  } else if (kind == "slider") {
    node.kind = Kind::slider; node.object = a.gtk_scale_new_with_range(horizontal, 0, 100, 1);
    if (node.object) {
      a.gtk_scale_set_digits(reinterpret_cast<GtkScale *>(node.object), 0);
      a.gtk_scale_set_draw_value(reinterpret_cast<GtkScale *>(node.object), 0);
    }
  } else if (kind == "progress") { node.kind = Kind::progress; node.object = a.gtk_progress_bar_new(); }
  else if (kind == "separator" || kind == "menu") {
    // Inside menus nothing is drawn by this widget; it only stands for the node.
    node.kind = named; node.in_menu = owner->kind == Kind::menu;
    node.object = a.gtk_separator_new(owner->kind == Kind::row ? vertical : horizontal);
  } else {
    node.kind = named; node.object = nullptr;
    const auto name = "pending";
    node.object = reinterpret_cast<GtkWidget *>(named == Kind::menu_check
        ? a.g_simple_action_new_stateful(name, nullptr, a.g_variant_new_boolean(0)) : a.g_simple_action_new(name, nullptr));
  }
  if (!node.object) return failure("GTK could not create the widget");
  const bool action = node.kind == Kind::menu_item || node.kind == Kind::menu_check;
  if (!action) a.g_object_ref_sink(node.object); // An action starts with an ordinary reference.
  if (((node.kind == Kind::text_area || node.kind == Kind::image) && !node.view) || (node.kind == Kind::scroll && !node.root)) {
    a.g_object_unref(node.object); return failure("GTK could not create the widget");
  }
  const auto handle = fresh_handle();
  if (!handle) { a.g_object_unref(node.object); return failure("handle space exhausted"); }
  try {
    if (text_entry(node.kind)) {
      a.gtk_entry_set_max_length(reinterpret_cast<GtkEntry *>(node.object), static_cast<int>(max_entry_characters));
      a.gtk_editable_set_text(reinterpret_cast<GtkEditable *>(node.object), label.c_str());
    } else if (node.kind == Kind::text_area) {
      a.gtk_text_buffer_set_text(Impl::buffer(node), label.c_str(), static_cast<int>(label.size()));
    } else if (node.kind == Kind::image) {
      a.gtk_picture_set_alternative_text(reinterpret_cast<GtkPicture *>(node.view), label.c_str());
    }
    if (has_range(node.kind) || (node.kind == Kind::separator && !node.in_menu)) Impl::apply_name(node);
    if (accepts_size_request(node.kind)) Impl::apply_request(node);
    const bool menu = node.in_menu || menu_entry(node.kind);
    if (menu) {
      if (auto result = impl_->add_menu_bar(impl_->nodes.at(node.window)); !result) { a.g_object_unref(node.object); return result; }
      if (action) { // Named after the handle, which did not exist above.
        a.g_object_unref(node.object);
        node.object = reinterpret_cast<GtkWidget *>(node.kind == Kind::menu_check
            ? a.g_simple_action_new_stateful(Impl::action_name(handle).c_str(), nullptr, a.g_variant_new_boolean(0))
            : a.g_simple_action_new(Impl::action_name(handle).c_str(), nullptr));
      }
    }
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
    if (text_entry(stored.kind)) impl_->connect(handle, "changed", 2);
    if (stored.kind == Kind::checkbox || stored.kind == Kind::radio) impl_->connect(handle, "toggled", 3);
    if (has_items(stored.kind)) impl_->connect(handle, "notify::selected", 5);
    if (stored.kind == Kind::slider) impl_->connect(handle, "value-changed", 6);
    if (action) {
      impl_->connect(handle, "activate", stored.kind == Kind::menu_check ? 3 : 1);
      a.g_action_map_add_action(reinterpret_cast<GActionMap *>(impl_->nodes.at(stored.window).actions), reinterpret_cast<GAction *>(stored.object));
    }
    if (stored.kind == Kind::text_area) {
      impl_->connect(handle, "changed", 2);
      stored.signals.reserve(stored.signals.size() + 1);
      auto *source = Impl::buffer(stored);
      stored.signals.emplace_back(source, a.g_signal_connect_data(source, "insert-text",
          reinterpret_cast<Callback>(&Impl::insert_text), nullptr, nullptr, connect_default));
    }
    if (menu) {
      impl_->nodes.at(stored.window).menus_changed = true;
      if (action) a.g_simple_action_set_enabled(reinterpret_cast<GSimpleAction *>(stored.object), impl_->item_enabled(stored));
    } else if (owner->kind == Kind::grid)
      a.gtk_grid_attach(reinterpret_cast<GtkGrid *>(owner->object), stored.object, 0, static_cast<int>(stored.placement.row), 1, 1);
    else if (owner->kind == Kind::free_area) {
      // Overlay children don't contribute to their parent's minimum. A second
      // overlay provides an exact clip and hit target even if a control or a
      // mounted native child needs more space than the allotted rectangle.
      auto rect = std::make_unique<Rectangle>();
      stored.frame = a.gtk_overlay_new();
      if (!stored.frame) throw std::runtime_error("GTK could not create a free area frame");
      a.g_object_set_data_full(stored.frame, rectangle_key, rect.release(),
                               [](void *data) { delete static_cast<Rectangle *>(data); });
      a.gtk_widget_set_visible(stored.frame, 0);
      a.gtk_widget_set_overflow(stored.frame, overflow_hidden);
      a.gtk_overlay_add_overlay(reinterpret_cast<GtkOverlay *>(stored.frame), stored.object);
      a.gtk_overlay_add_overlay(reinterpret_cast<GtkOverlay *>(owner->object), stored.frame);
    } else a.gtk_box_append(reinterpret_cast<GtkBox *>(Impl::content(*owner)), stored.object);
    impl_->text_bytes += label.size();
  } catch (...) {
    auto found = impl_->nodes.find(handle);
    if (found != impl_->nodes.end()) { impl_->disconnect(found->second); a.g_object_unref(found->second.object); impl_->nodes.erase(found); }
    else a.g_object_unref(node.object);
    return failure("widget allocation failed");
  }
  return success(handle);
}

Result Context::place_widget(std::int64_t area, std::int64_t child, std::int64_t x,
                             std::int64_t y, std::int64_t width, std::int64_t height) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *parent = impl_->find(area); auto *node = impl_->find(child);
  if (!parent || !node) return Impl::bad_handle();
  if (parent->kind != Kind::free_area || node->parent != area || !node->frame)
    return failure("place_widget requires a direct child of the specified free area");
  if (x < -65535 || x > 65535 || y < -65535 || y > 65535 ||
      width < 1 || width > 65535 || height < 1 || height > 65535)
    return failure("free area coordinates must be within -65535..65535 and sizes within 1..65535");
  auto &a = api();
  *frame_rectangle(node->frame) = {static_cast<int>(x), static_cast<int>(y),
                                   static_cast<int>(width), static_cast<int>(height)};
  a.gtk_widget_set_visible(node->frame, a.gtk_widget_get_visible(node->object));
  a.gtk_widget_queue_allocate(parent->object);
  return success();
}

Result Context::raise_widget(std::int64_t child) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(child);
  if (!node) return Impl::bad_handle();
  if (!node->frame || !frame_rectangle(node->frame)->width)
    return failure("raise_widget requires a placed direct child of a free area");
  auto &a = api();
  // Reorder in place. Removing then re-adding would unmap a focused WebView.
  if (a.gtk_widget_get_next_sibling(node->frame))
    a.gtk_widget_insert_before(node->frame, impl_->nodes.at(node->parent).object, nullptr);
  return success();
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
  const std::string text = node->kind == Kind::text_area || has_items(node->kind) ? normalize_lines(supplied) : supplied;
  if (container(node->kind) && node->kind != Kind::window) return failure("container does not have a text property");
  if (auto result = check_content(node->kind, text); !result) return result;
  if (text.size() > max_event_text_bytes - (impl_->text_bytes - node->text.size())) return failure("stored text limit exceeded (16 MiB per context)");
  // Allocate before touching GTK, keeping the operation unchanged on failure.
  std::string copy = text;
  auto &a = api();
  ++node->suppress;
  switch (node->kind) {
  case Kind::window: a.gtk_window_set_title(reinterpret_cast<GtkWindow *>(node->object), copy.c_str()); break;
  case Kind::label: a.gtk_label_set_text(reinterpret_cast<GtkLabel *>(node->object), copy.c_str()); break;
  case Kind::button: a.gtk_button_set_label(reinterpret_cast<GtkButton *>(node->object), copy.c_str()); break;
  case Kind::entry: case Kind::password: a.gtk_editable_set_text(reinterpret_cast<GtkEditable *>(node->object), copy.c_str()); break;
  case Kind::checkbox: case Kind::radio: a.gtk_check_button_set_label(reinterpret_cast<GtkCheckButton *>(node->object), copy.c_str()); break;
  case Kind::text_area:
    a.gtk_text_buffer_set_text(Impl::buffer(*node), copy.c_str(), static_cast<int>(copy.size())); break;
  case Kind::image:
    a.gtk_picture_set_alternative_text(reinterpret_cast<GtkPicture *>(node->view), copy.c_str()); break;
  case Kind::select: case Kind::list: {
    auto *model = Impl::string_list(copy);
    if (node->kind == Kind::select) a.gtk_drop_down_set_model(reinterpret_cast<GtkDropDown *>(node->object), model);
    else {
      a.gtk_single_selection_set_model(node->selection, model);
      a.gtk_single_selection_set_selected(node->selection, no_position);
    }
    a.g_object_unref(model);
    break;
  }
  default: break;
  }
  --node->suppress;
  impl_->text_bytes = impl_->text_bytes - node->text.size() + copy.size();
  node->text = std::move(copy);
  if (has_range(node->kind) || (node->kind == Kind::separator && !node->in_menu)) Impl::apply_name(*node);
  if (menu_entry(node->kind)) impl_->nodes.at(node->window).menus_changed = true;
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
  const char *text = text_entry(node->kind)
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

Result Context::set_string(std::int64_t handle, const std::string &property, const std::string &text) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  if (!valid_text(text)) return failure(text_error);
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (node->in_menu) return failure(menu_property_error);
  if (auto result = check_string(node->kind, property, text); !result) return result;
  auto &a = api();
  if (property == "tooltip") a.gtk_widget_set_tooltip_text(node->object, text.empty() ? nullptr : text.c_str());
  else if (property == "placeholder") a.gtk_entry_set_placeholder_text(reinterpret_cast<GtkEntry *>(node->object), text.empty() ? nullptr : text.c_str());
  else {
    for (const auto &[id, other] : impl_->nodes)
      if (!text.empty() && id != handle && other.window == node->window && other.shortcut == text) return failure(shortcut_used_error);
    node->shortcut = text;
    impl_->nodes.at(node->window).menus_changed = true;
  }
  return success();
}

Result Context::dialog(std::int64_t window, const std::string &kind, const std::string &title, const std::string &detail) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  DialogRequest request;
  if (auto result = check_dialog(kind, title, detail, request); !result) return result;
  auto &a = api();
  if (node->kind != Kind::window || !a.gtk_widget_get_visible(node->object) ||
      std::any_of(impl_->dialogs.begin(), impl_->dialogs.end(), [&](const auto &item) { return item.second.window == window; }))
    return failure(dialog_window_error);
  const auto handle = fresh_handle(); if (!handle) return failure("handle space exhausted");
  auto *owner = reinterpret_cast<GtkWindow *>(node->object);
  Impl::Dialog dialog{window, nullptr, request.kind == DialogKind::open || request.kind == DialogKind::save};
  if (dialog.native) {
    const bool saving = request.kind == DialogKind::save;
    dialog.object = a.gtk_file_chooser_native_new(title.c_str(), owner, saving ? chooser_save : chooser_open, nullptr, nullptr);
    if (!dialog.object) return failure("GTK could not create the dialog");
    auto *chooser = static_cast<GtkFileChooser *>(dialog.object);
    if (saving && !detail.empty()) a.gtk_file_chooser_set_current_name(chooser, detail.c_str());
    if (!request.extensions.empty()) {
      auto *filter = a.gtk_file_filter_new();
      std::string name;
      for (const auto &extension : request.extensions) {
        std::string pattern = "*."; // Both cases of each letter, as file systems here distinguish them.
        for (const char letter : extension) {
          const bool alphabetic = letter > '9';
          if (alphabetic) { pattern += '['; pattern += static_cast<char>(letter | 32); pattern += static_cast<char>(letter & ~32); pattern += ']'; }
          else pattern += letter;
        }
        a.gtk_file_filter_add_pattern(filter, pattern.c_str());
        name += (name.empty() ? "*." : ", *.") + extension;
      }
      a.gtk_file_filter_set_name(filter, name.c_str());
      a.gtk_file_chooser_add_filter(chooser, filter);
      a.g_object_unref(filter);
    }
    a.gtk_native_dialog_set_modal(static_cast<GtkNativeDialog *>(dialog.object), 1);
  } else {
    const bool asking = request.kind == DialogKind::confirm;
    auto *box = a.gtk_message_dialog_new(owner, modal_with_parent, asking ? message_question : message_info,
                                         asking ? buttons_ok_cancel : buttons_ok, "%s", title.c_str());
    if (!box) return failure("GTK could not create the dialog");
    if (!detail.empty()) a.gtk_message_dialog_format_secondary_text(box, "%s", detail.c_str());
    dialog.object = box;
  }
  try {
    auto data = std::make_unique<Impl::SignalData>(Impl::SignalData{impl_, handle, 7});
    impl_->dialogs.emplace(handle, dialog);
    a.g_signal_connect_data(dialog.object, "response", reinterpret_cast<Callback>(&Impl::dialog_response), data.get(), &Impl::destroy_signal, connect_default);
    data.release();
  } catch (...) { impl_->dialogs.erase(handle); Impl::close_dialog(dialog); return failure("dialog allocation failed"); }
  if (dialog.native) a.gtk_native_dialog_show(static_cast<GtkNativeDialog *>(dialog.object));
  else a.gtk_window_present(static_cast<GtkWindow *>(dialog.object));
  return success(handle);
}
Result Context::dismiss_dialog(std::int64_t dialog) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  if (!impl_->dialogs.count(dialog)) return failure(dialog_handle_error);
  impl_->finish_dialog(dialog, false, {});
  return success();
}
Result Context::set_clipboard(std::int64_t window, const std::string &text) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  if (!valid_text(text)) return failure(text_error);
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("the clipboard requires a window");
  auto &a = api();
  a.gdk_clipboard_set_text(a.gdk_display_get_clipboard(a.gtk_widget_get_display(node->object)), text.c_str());
  return success();
}
Result Context::request_clipboard(std::int64_t window) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("the clipboard requires a window");
  auto &a = api();
  auto data = std::make_unique<Impl::SignalData>(Impl::SignalData{impl_, window, 8});
  a.gdk_clipboard_read_text_async(a.gdk_display_get_clipboard(a.gtk_widget_get_display(node->object)), nullptr, &Impl::clipboard_ready, data.release());
  return success();
}
Result Context::open_link(std::int64_t window, const std::string &address) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("opening a link requires a window");
  if (auto result = check_link(address); !result) return result;
  api().gtk_show_uri(reinterpret_cast<GtkWindow *>(node->object), address.c_str(), 0);
  return success();
}

Result Context::set_number(std::int64_t handle, const std::string &property, std::int64_t value) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (node->in_menu || menu_entry(node->kind)) {
    if (value != 0 && value != 1) return failure("flag properties require exactly 0 or 1");
    if (property == "checked" && node->kind == Kind::menu_check) {
      node->properties["checked"] = value;
      api().g_simple_action_set_state(reinterpret_cast<GSimpleAction *>(node->object), api().g_variant_new_boolean(static_cast<int>(value)));
      return success();
    }
    if (property != "sensitive") return failure(property == "checked" ? checked_error : menu_property_error);
    node->properties["insensitive"] = 1 - value;
    for (auto &[id, item] : impl_->nodes)
      if ((id == handle || item.parent == handle) && (item.kind == Kind::menu_item || item.kind == Kind::menu_check))
        api().g_simple_action_set_enabled(reinterpret_cast<GSimpleAction *>(item.object), impl_->item_enabled(item));
    return success();
  }
  if (property == "selected") {
    if (!has_items(node->kind)) return failure(selection_error);
    if (value < (node->kind == Kind::list ? -1 : 0) || value >= count_items(node->text)) return failure("selected is outside the items");
    const auto position = value < 0 ? no_position : static_cast<unsigned>(value);
    ++node->suppress;
    if (node->kind == Kind::select) api().gtk_drop_down_set_selected(reinterpret_cast<GtkDropDown *>(node->object), position);
    else {
      api().gtk_single_selection_set_selected(node->selection, position);
      if (value >= 0) api().gtk_widget_activate_action(node->view, "list.scroll-to-item", "u", position);
    }
    --node->suppress;
    return success();
  }
  if (range_property(property)) {
    if (!has_range(node->kind)) return failure(range_error);
    if (auto result = change_range(node->range, property, value); !result) return result;
    ++node->suppress; Impl::apply_range(*node); --node->suppress;
    return success();
  }
  if (property == "focus") {
    if (value != 1) return failure("focus accepts only 1 to request keyboard focus");
    if (node->kind == Kind::scroll || node->kind == Kind::image || node->kind == Kind::progress || node->kind == Kind::separator)
      return failure("widget cannot receive keyboard focus");
    if (!node->close_webview.expired()) {
      // Only a reserved row/column can delegate focus. Borrow the direct
      // child for this call so closing or remounting never leaves a pointer
      // in the UI context. The DOM selection alone cannot move GTK focus.
      auto &a = api();
      auto *child = a.gtk_widget_get_first_child(node->object);
      if (!child || a.gtk_widget_get_next_sibling(child) ||
          !a.gtk_widget_get_mapped(child) || !a.gtk_widget_is_sensitive(child) ||
          !a.gtk_widget_grab_focus(child))
        return failure("mounted WebView cannot receive keyboard focus");
      const auto *window = impl_->find(node->window);
      auto *focused = a.gtk_window_get_focus(reinterpret_cast<GtkWindow *>(window->object));
      if (!focused || (focused != child && !a.gtk_widget_is_ancestor(focused, child)))
        return failure("mounted WebView did not receive keyboard focus");
      return success();
    }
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
  if (property == "checked" && !has_checked(node->kind)) return failure(checked_error);
  if (property == "checked" && node->kind == Kind::radio && !value) return failure("choose another radio button to clear this one");
  if (property == "spacing" && (!container(node->kind) || node->kind == Kind::free_area)) return failure(spacing_error);
  node->properties[property] = value;
  if (property == "margin")
    for (const auto *side : {"margin_start", "margin_end", "margin_top", "margin_bottom"}) node->properties[side] = value;
  auto &a = api(); const int number = static_cast<int>(value);
  if (request) Impl::apply_request(*node);
  else if (property == "visible") {
    if (value && node->kind == Kind::window) impl_->rebuild_menus(handle, *node);
    if (value && node->kind == Kind::window) a.gtk_window_present(reinterpret_cast<GtkWindow *>(node->object));
    else a.gtk_widget_set_visible(node->object, number);
    if (node->frame) a.gtk_widget_set_visible(node->frame, number && frame_rectangle(node->frame)->width);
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
  if (property == "selected") return has_items(node->kind) ? success(Impl::selected(*node)) : failure(selection_error);
  if (range_property(property)) {
    if (!has_range(node->kind)) return failure(range_error);
    return success(property == "minimum" ? node->range.minimum : property == "maximum" ? node->range.maximum : node->range.value);
  }
  if (node->in_menu || menu_entry(node->kind)) {
    if (property == "sensitive") return success(1 - Impl::requested(*node, "insensitive"));
    if (property == "effective_sensitive") return success(impl_->item_enabled(*node) ? 1 : 0);
    if (property == "checked" && node->kind == Kind::menu_check) return success(Impl::requested(*node, "checked"));
    return failure(property == "checked" ? checked_error : menu_property_error);
  }
  if (property == "checked") {
    if (!has_checked(node->kind)) return failure(checked_error);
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
    auto *allocation = node->frame ? node->frame : node->object;
    return success(property == "width" ? a.gtk_widget_get_width(allocation) : a.gtk_widget_get_height(allocation));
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
  if (!activatable(node->kind)) return failure(activate_error);
  if (menu_entry(node->kind)) {
    if (!impl_->item_enabled(*node)) return failure("cannot activate an insensitive widget or a child of an insensitive container");
    api().g_action_activate(reinterpret_cast<GAction *>(node->object), nullptr);
    return success();
  }
  if (!api().gtk_widget_is_sensitive(node->object)) return failure("cannot activate an insensitive widget or a child of an insensitive container");
  return api().gtk_widget_activate(node->object) ? success() : failure("GTK could not activate the widget");
}
#ifdef __linux__
bool Context::live_pump() {
  if (!impl_ || impl_->nodes.empty() || !impl_->check()) return false;
  // Paint and deliver native signals without consuming the application's
  // queued events. The VM can be stopped at a frame boundary indefinitely.
  for (unsigned n = 0; n < 64 && api().g_main_context_iteration(nullptr, 0); ++n) {}
  return true;
}

Result Context::live_handles(std::int64_t after, std::vector<std::int64_t> &ids) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto it = impl_->nodes.upper_bound(after);
  for (; it != impl_->nodes.end() && ids.size() < 32; ++it) ids.push_back(it->first);
  return success(it != impl_->nodes.end());
}

Result Context::live_input(std::int64_t handle, const std::string &action,
                           const std::string &text, std::int64_t number) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle);
  if (!node) return Impl::bad_handle();
  for (const auto &[id, dialog] : impl_->dialogs)
    if (dialog.window == node->window) return failure("window is blocked by a dialog");
  const auto visible = read_number(menu_entry(node->kind) ? node->window : handle, "effective_visible");
  if (!visible || !visible.number) return failure("widget is hidden");
  const auto enabled = read_number(handle, "effective_sensitive");
  if (!enabled || !enabled.number) return failure("widget is disabled");
  if (action == "click") return activate(handle);
  if (action == "focus") return set_number(handle, "focus", 1);
  if (action == "select" && has_items(node->kind)) {
    if (number == Impl::selected(*node)) return success();
    if (auto result = set_number(handle, "selected", number); !result) return result;
    impl_->enqueue(handle, 5);
  } else if (action == "slide" && node->kind == Kind::slider) {
    if (number < node->range.minimum || number > node->range.maximum)
      return failure("value outside the slider range");
    api().gtk_range_set_value(reinterpret_cast<GtkRange *>(node->object), static_cast<double>(number));
  } else if ((action == "fill" || action == "type") &&
             (text_entry(node->kind) || node->kind == Kind::text_area)) {
    auto previous = read_text(handle);
    if (!previous) return previous;
    auto contents = action == "type" ? previous.text + text : text;
    if (contents == previous.text) return success();
    if (auto result = set_text(handle, contents); !result) return result;
    // Ordinary setters suppress signals. One user edit delivers one complete
    // changed value, without the transient empty GTK replacement event.
    impl_->enqueue(handle, 2);
  } else return failure("input action does not match widget kind");
  return success();
}
#endif
Result Context::poll(std::int64_t window) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("poll requires a window");
  impl_->rebuild_menus(window, *node);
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
  const bool menu = node->in_menu || menu_entry(node->kind);
  if (!parent || (!menu && !container(parent->kind))) return failure("widget parent is no longer a live container");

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
  if (menu) {
    auto &window = impl_->nodes.at(node->window);
    window.menus_changed = true;
    for (auto id : removed)
      if (const auto kind = impl_->nodes.at(id).kind; kind == Kind::menu_item || kind == Kind::menu_check)
        a.g_action_map_remove_action(reinterpret_cast<GActionMap *>(window.actions), Impl::action_name(id).c_str());
  } else if (parent->kind == Kind::grid)
    a.gtk_grid_remove(reinterpret_cast<GtkGrid *>(parent->object), node->object);
  else if (node->frame)
    a.gtk_overlay_remove_overlay(reinterpret_cast<GtkOverlay *>(parent->object), node->frame);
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
  for (auto it = impl_->dialogs.begin(); it != impl_->dialogs.end();) {
    if (it->second.window != window) { ++it; continue; }
    const auto dialog = it->second;
    it = impl_->dialogs.erase(it);
    Impl::close_dialog(dialog);
  }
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

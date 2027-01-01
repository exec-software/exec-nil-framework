/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#include "ui_runtime.hpp"
#ifdef NIL_UI_MOUNT_FIXTURE
#include "webview_runtime.hpp"
#include <array>
#endif
#include "ui_layout_provider_contract.hpp"
#include "ui_content_provider_contract.hpp"
#include "ui_controls_provider_contract.hpp"
#include "ui_registry_observer.hpp"

#include <chrono>
#include <cstdlib>
#include <iostream>
#include <memory>
#include <optional>
#include <stdexcept>
#include <string>
#include <thread>
#if defined(__APPLE__)
#include <filesystem>
#endif

namespace {
int checks = 0;
void require(bool condition, const std::string &message) {
  ++checks;
  if (!condition) throw std::runtime_error(message);
}
#if defined(_WIN32)
std::optional<std::wstring> environment_value(const wchar_t *name) {
  SetLastError(ERROR_SUCCESS);
  const DWORD required = GetEnvironmentVariableW(name, nullptr, 0);
  if (!required) {
    const auto error = GetLastError();
    require(error == ERROR_SUCCESS || error == ERROR_ENVVAR_NOT_FOUND, "read loader environment");
    return error == ERROR_ENVVAR_NOT_FOUND ? std::nullopt : std::optional<std::wstring>(L"");
  }
  std::wstring value(required, L'\0');
  const DWORD length = GetEnvironmentVariableW(name, value.data(), required);
  require(length < required, "loader environment changed while reading");
  value.resize(length);
  return value;
}
std::wstring dll_directory() {
  std::wstring value(32768, L'\0');
  SetLastError(ERROR_SUCCESS);
  const DWORD length = GetDllDirectoryW(static_cast<DWORD>(value.size()), value.data());
  require(length < value.size() && (length || GetLastError() == ERROR_SUCCESS), "read process DLL directory");
  value.resize(length);
  return value;
}
#endif
std::int64_t ok(const ny::ui::Result &result) {
  require(static_cast<bool>(result), result.error);
  return result.number;
}
void rejected(const ny::ui::Result &result, const std::string &message) {
  require(!result && result.error.find(message) != std::string::npos,
      "expected rejection containing '" + message + "', got '" + result.error + "'");
}
std::int64_t wait_event(ny::ui::Context &context, std::int64_t window) {
  const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
  while (std::chrono::steady_clock::now() < deadline) {
    const auto event = ok(context.poll(window));
    if (event) return event;
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
  }
  throw std::runtime_error("timed out waiting for GTK activation event");
}
void basic_validation() {
  ny::ui::Context context;
  rejected(context.window("invalid", 0, 100), "between 1 and 16384");
  rejected(context.window("invalid", 100, 16385), "between 1 and 16384");
  rejected(context.window(std::string("bad\0title", 9), 100, 100), "without NUL");
  rejected(context.window(std::string("\xc0\x80", 2), 100, 100), "UTF-8");
  rejected(context.window(std::string("\xed\xa0\x80", 3), 100, 100), "UTF-8");
  rejected(context.window(std::string("\xf4\x90\x80\x80", 4), 100, 100), "UTF-8");
  rejected(context.window(std::string(1048577, 'x'), 100, 100), "1048576");
  rejected(context.read_text(1), "foreign");
  rejected(context.destroy_widget(1), "foreign");
  rejected(context.set_number(-1, "checked", 1), "foreign");
  rejected(context.event_text(1), "snapshot");
  rejected(context.release_event(1), "snapshot");
  ny::ui::Result wrong_thread;
  std::thread worker([&] { wrong_thread = context.poll(1); }); worker.join();
  rejected(wrong_thread, "creation thread");
}

void no_display() {
#if defined(__linux__)
  // This mode is deliberately independent of the developer's desktop.
  unsetenv("WAYLAND_DISPLAY");
  setenv("DISPLAY", ":65534", 1);
  setenv("GDK_BACKEND", "x11", 1);
#elif defined(_WIN32)
  // GTK must refuse an unsupported backend even on a desktop-capable runner.
  // This changes only this test process, never product/provider environment.
  require(_wputenv_s(L"GDK_BACKEND", L"nil-test-no-display") == 0,
          "configure isolated unavailable display");
#elif defined(__APPLE__)
  require(setenv("GDK_BACKEND", "nil-test-no-display", 1) == 0,
          "configure isolated unavailable macOS display");
#endif
  ny::ui::Context context;
  auto result = context.window("unavailable display", 300, 200);
  rejected(result, ny::ui::available() ? "display" : "provider");
}

#if defined(__APPLE__)
int (*preloaded_initialized)() = nullptr;
void preload_mixed_provider() {
  const char *path = std::getenv("NIL_UI_GTK_TEST_PRELOAD_GTK");
  require(path && *path && std::filesystem::path(path).is_absolute(), "mixed probe requires absolute original GTK");
  const auto original = std::filesystem::canonical(path);
  require(std::filesystem::is_regular_file(original), "mixed probe original GTK must be regular");
  void *library = dlopen(original.c_str(), RTLD_NOW | RTLD_LOCAL);
  require(library != nullptr, "preload original GTK dependency graph");
  void *symbol = dlsym(library, "gtk_is_initialized");
  Dl_info info{};
  require(symbol && dladdr(symbol, &info) && info.dli_fname &&
          std::filesystem::equivalent(original, info.dli_fname), "preloaded GTK symbol origin must match");
  preloaded_initialized = reinterpret_cast<decltype(preloaded_initialized)>(symbol);
  require(!preloaded_initialized(), "mixed fixture must not initialize GTK");
  const char *directory = std::getenv("NIL_UI_GTK_DIRECTORY");
  require(directory && *directory && std::filesystem::path(directory).is_absolute(), "mixed probe selected directory must be absolute");
  const auto selected_gtk = std::filesystem::canonical(std::filesystem::path(directory) / "libgtk-4.1.dylib");
  const auto selected_object = std::filesystem::canonical(std::filesystem::path(directory) / "libgobject-2.0.0.dylib");
  const auto selected_glib = std::filesystem::canonical(std::filesystem::path(directory) / "libglib-2.0.0.dylib");
  require(std::filesystem::equivalent(original, selected_gtk) && std::filesystem::is_regular_file(selected_glib),
          "mixed fixture must select the same GTK and a real alternate GLib file");
  Dl_info object_info{}, glib_info{};
  void *object_symbol = dlsym(library, "g_object_ref");
  void *glib_symbol = dlsym(library, "g_main_context_iteration");
  require(object_symbol && dladdr(object_symbol, &object_info) && object_info.dli_fname &&
          std::filesystem::equivalent(selected_object, object_info.dli_fname),
          "mixed fixture must keep GTK's actual GObject dependency");
  require(glib_symbol && dladdr(glib_symbol, &glib_info) && glib_info.dli_fname &&
          !std::filesystem::equivalent(selected_glib, glib_info.dli_fname),
          "mixed fixture must actually differ from GTK's loaded GLib dependency");
  // Retain this handle: unloading registered toolkit types would be unsafe.
}

void worker_first() {
  require(ny::ui::available(), "real provider is required for worker-first initialization test");
  UiRegistryObserver registry;
  require(!registry.initialized(), "symbol-only availability must not initialize GTK");
  ny::ui::Result result;
  std::thread worker([&] {
    ny::ui::Context context;
    result = context.window("Forbidden first worker window", 120, 80);
  });
  worker.join();
  rejected(result, "macOS main thread");
  require(!registry.initialized(), "worker refusal must happen before gtk_init_check");
  ny::ui::Context main;
  const auto handle = ok(main.window("Main-thread initialization", 120, 80));
  require(registry.initialized(), "main thread must actually initialize GTK after worker refusal");
  require(registry.count() == 1, "main-thread initialization creates exactly one real window");
  ok(main.close(handle));
  require(registry.count() == 0, "worker-first test must leave no GTK windows");
}

std::optional<std::string> environment_value(const char *name) {
  if (const char *value = std::getenv(name)) return std::string(value);
  return std::nullopt;
}
#endif

void noninteractive_display() {
#if defined(_WIN32)
  require(ny::ui::available(), "real GTK 4 provider is required for the noninteractive display probe");
  // Independently verify this negative control is actually running on a
  // noninteractive station; it must not pass by disabling the GDK backend.
  require(_wputenv_s(L"GDK_BACKEND", L"win32") == 0, "select the real Windows backend");
  const HMODULE user = GetModuleHandleW(L"user32.dll");
  require(user != nullptr, "GTK loaded User32");
  using Station = HWINSTA (WINAPI *)();
  using Information = BOOL (WINAPI *)(HANDLE, int, PVOID, DWORD, LPDWORD);
  const auto station = reinterpret_cast<Station>(GetProcAddress(user, "GetProcessWindowStation"));
  const auto information = reinterpret_cast<Information>(GetProcAddress(user, "GetUserObjectInformationW"));
  require(station && information, "window station query APIs available");
  USEROBJECTFLAGS flags{};
  DWORD required = 0;
  const auto current = station(); // Borrowed; never close or change it.
  require(current && information(current, UOI_FLAGS, &flags, sizeof(flags), &required),
          "independent window station query succeeded");
  require(required <= sizeof(flags) && !(flags.dwFlags & WSF_VISIBLE),
          "negative display probe must run on an actual noninteractive window station");
  const auto msvc = GetModuleHandleW(L"gtk-4-1.dll");
  const auto mingw = GetModuleHandleW(L"libgtk-4-1.dll");
  require((msvc != nullptr) != (mingw != nullptr), "one loaded GTK runtime for initialization observation");
  const auto initialized = reinterpret_cast<int (*)()>(GetProcAddress(msvc ? msvc : mingw, "gtk_is_initialized"));
  require(initialized != nullptr && !initialized(), "GTK must start uninitialized");
  for (int attempt = 0; attempt < 3; ++attempt) {
    ny::ui::Context context;
    rejected(context.window("Unsupported service desktop", 300, 200), "interactive Windows window station is required");
    require(!initialized(), "unsupported station must be rejected before GTK initialization");
  }
  require(ny::ui::available(), "display rejection must not misreport the installed provider as unavailable");
#else
  throw std::runtime_error("--noninteractive-display requires Windows");
#endif
}

void subtree_lifetime_tests(ny::ui::Context &context) {
  const auto window = ok(context.window("Dynamic widget lifecycle", 320, 240));
  const auto elsewhere = ok(context.window("Unrelated window", 160, 100));
  const auto unrelated = ok(context.widget("checkbox", elsewhere, "Keep this event"));
  ok(context.activate(unrelated));
  const auto unrelated_snapshot = wait_event(context, elsewhere);

  const auto sibling = ok(context.widget("checkbox", window, "Keep this sibling"));
  const auto subtree = ok(context.widget("column", window, ""));
  const auto nested = ok(context.widget("row", subtree, ""));
  const auto checkbox = ok(context.widget("checkbox", nested, "Remove this control"));
  const auto label = ok(context.widget("label", nested, "Remove this label"));
  ok(context.activate(sibling));
  const auto sibling_snapshot = wait_event(context, window);
  ok(context.activate(checkbox));
  const auto removed_snapshot = wait_event(context, window);
  // Leave a second event queued on each side of the removal boundary.
  ok(context.activate(checkbox));
  ok(context.activate(sibling));
  rejected(context.destroy_widget(window), "use close for windows");
  require(ok(context.event_number(removed_snapshot, "target")) == checkbox,
      "rejected window destruction must preserve descendant snapshots");
  ny::ui::Context other_context;
  rejected(other_context.destroy_widget(subtree), "foreign");
  ok(context.destroy_widget(subtree));
  for (auto handle : {subtree, nested, checkbox, label}) {
    rejected(context.read_number(handle, "kind"), "closed");
    rejected(context.destroy_widget(handle), "closed");
    rejected(context.widget("label", handle, "Stale parent"), "closed");
  }
  rejected(context.event_number(removed_snapshot, "target"), "snapshot");
  rejected(context.release_event(removed_snapshot), "snapshot");
  require(ok(context.event_number(sibling_snapshot, "target")) == sibling,
      "sibling event snapshots survive subtree removal");
  require(ok(context.event_number(unrelated_snapshot, "target")) == unrelated,
      "another window's event snapshots survive subtree removal");
  const auto queued_sibling = wait_event(context, window);
  require(ok(context.event_number(queued_sibling, "target")) == sibling,
      "only events targeting removed descendants are discarded");
  require(ok(context.poll(window)) == 0, "removed subtree must not retain queued events");
  ok(context.release_event(queued_sibling));
  ok(context.release_event(sibling_snapshot));
  ok(context.release_event(unrelated_snapshot));
  const auto replacement = ok(context.widget("column", window, ""));
  require(replacement != subtree, "removed subtree handle must never be reused");
  ok(context.widget("entry", replacement, "Replacement control"));
  ok(context.destroy_widget(replacement));
  // The surviving window/root can still create and dispatch controls.
  ok(context.activate(sibling));
  const auto final_sibling = wait_event(context, window);
  require(ok(context.event_number(final_sibling, "target")) == sibling, "surviving sibling remains interactive");
  ok(context.release_event(final_sibling));
  ok(context.close(window));
  require(context.read_text(unrelated).text == "Keep this event", "closing one window preserves another");
  ok(context.close(elsewhere));

  const auto grid_window = ok(context.window("Dynamic grid lifecycle", 200, 140));
  const auto grid = ok(context.widget("grid", grid_window, ""));
  const auto last = ok(context.widget("label", grid, "Last row"));
  ok(context.grid_attach(grid, last, 0, 65535, 1, 1));
  const auto first = ok(context.widget("column", grid, ""));
  ok(context.widget("label", first, "Nested grid child"));
  // The explicit last row must leave room for automatic placement at row zero.
  rejected(context.grid_attach(grid, last, 0, 0, 1, 1), "overlaps");
  ok(context.destroy_widget(first));
  const auto replacement_first = ok(context.widget("label", grid, "First row reused"));
  rejected(context.grid_attach(grid, last, 0, 0, 1, 1), "overlaps");
  ok(context.destroy_widget(replacement_first));
  ok(context.grid_attach(grid, last, 0, 0, 1, 65536));
  rejected(context.widget("label", grid, "No free rows"), "grid row limit");
  ok(context.destroy_widget(last));
  ok(context.widget("label", grid, "Recovered all grid rows"));
  ok(context.destroy_widget(grid));
  ok(context.close(grid_window));
}

void event_overflow_tests(ny::ui::Context &context) {
  const auto crowded = ok(context.window("Crowded event queue", 180, 100));
  const auto quiet = ok(context.window("Quiet event queue", 180, 100));
  const auto toggle = ok(context.widget("checkbox", crowded, "Fill event queue"));
  for (int index = 0; index < 4097; ++index) ok(context.activate(toggle));
  require(ok(context.poll(quiet)) == 0, "a quiet window must not consume another window's lost-event error");
  rejected(context.poll(crowded), "events were lost");
  ok(context.destroy_widget(toggle));
  require(ok(context.poll(crowded)) == 0, "removing a control releases its queued events");
  const auto recovered = ok(context.widget("checkbox", quiet, "Recovered event queue"));
  ok(context.activate(recovered));
  const auto event = wait_event(context, quiet);
  require(ok(context.event_number(event, "target")) == recovered, "event queue recovers after subtree removal");
  ok(context.release_event(event));
  ok(context.close(crowded));
  ok(context.close(quiet));
}

template <typename Ready>
void await_layout(ny::ui::Context &ui, std::int64_t window, Ready ready, const char *message) {
  const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
  do {
    require(ok(ui.poll(window)) == 0, "layout changes must not synthesize control events");
    if (ready()) return;
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
  } while (std::chrono::steady_clock::now() < deadline);
  throw std::runtime_error(message);
}

void free_area_tests(ny::ui::Context &ui) {
  const auto window = ok(ui.window("Free area geometry", 480, 320));
  const auto area = ok(ui.widget("free_area", window, ""));
  require(ok(ui.read_number(area, "kind")) == 21, "free area kind code");
  ok(ui.set_number(area, "vexpand", 1));
  const auto panel = ok(ui.widget("column", area, ""));
  const auto image = ok(ui.widget("image", panel, "Oversized request"));
  ok(ui.set_number(image, "request_width", 800));
  ok(ui.set_number(image, "request_height", 600));
  const auto sibling = ok(ui.widget("row", area, ""));
  const auto toggle = ok(ui.widget("checkbox", sibling, "Keep alive"));
  require(ok(ui.read_number(panel, "parent")) == area, "free area owns its direct child");
  rejected(ui.set_number(area, "spacing", 2), "spacing");
  rejected(ui.place_widget(window, area, 0, 0, 10, 10), "free area");
  rejected(ui.place_widget(area, image, 0, 0, 10, 10), "free area");
  rejected(ui.raise_widget(image), "free area");
  ny::ui::Context other;
  rejected(other.place_widget(area, panel, 0, 0, 10, 10), "foreign");
  rejected(other.raise_widget(panel), "foreign");
  for (auto coordinate : {-65536LL, 65536LL, 0x100000001LL}) {
    rejected(ui.place_widget(area, panel, coordinate, 0, 10, 10), "coordinates");
    rejected(ui.place_widget(area, panel, 0, coordinate, 10, 10), "coordinates");
  }
  for (auto size : {-1LL, 0LL, 65536LL, 0x100000001LL}) {
    rejected(ui.place_widget(area, panel, 0, 0, size, 10), "coordinates");
    rejected(ui.place_widget(area, panel, 0, 0, 10, size), "coordinates");
  }
  // Exercise the inclusive limits before mapping, without drawing a huge surface.
  ok(ui.place_widget(area, sibling, -65535, 65535, 1, 65535));
  ok(ui.place_widget(area, sibling, 65535, -65535, 65535, 1));
  ok(ui.place_widget(area, sibling, 16, 12, 190, 56));
  ok(ui.set_number(panel, "visible", 1));
  ok(ui.set_number(window, "visible", 1));
  await_layout(ui, window, [&] { return ok(ui.read_number(sibling, "width")) == 190; },
      "free area did not allocate a placed sibling");
  require(!ok(ui.read_number(panel, "effective_visible")) && !ok(ui.read_number(image, "effective_visible")),
      "a failed placement must not expose an unplaced subtree");
  ok(ui.set_number(panel, "visible", 0));
  ok(ui.place_widget(area, panel, -7, -5, 174, 89));
  require(!ok(ui.read_number(panel, "effective_visible")), "placement preserves explicit hiding");
  ok(ui.set_number(panel, "visible", 1));
  const auto allocated = [&](int width, int height) {
    return ok(ui.read_number(panel, "width")) == width && ok(ui.read_number(panel, "height")) == height;
  };
  await_layout(ui, window, [&] { return allocated(174, 89); },
      "a descendant's minimum request must not enlarge a placed panel");
  ok(ui.place_widget(area, panel, 16, 12, 131, 74));
  rejected(ui.place_widget(area, panel, 0, 0, 0, 70), "coordinates");
  await_layout(ui, window, [&] { return allocated(131, 74); },
      "a rejected placement must preserve the last accepted rectangle");
  ok(ui.destroy_widget(panel));
  rejected(ui.raise_widget(panel), "closed");
  rejected(ui.place_widget(area, panel, 0, 0, 10, 10), "closed");
  rejected(ui.read_number(image, "width"), "closed");
  ok(ui.activate(toggle));
  const auto snapshot = wait_event(ui, window);
  require(ok(ui.event_number(snapshot, "target")) == toggle, "surviving free-area sibling still dispatches");
  ok(ui.destroy_widget(area));
  rejected(ui.release_event(snapshot), "snapshot");
  rejected(ui.raise_widget(sibling), "closed");
  ok(ui.close(window));
}

#if defined(NIL_UI_MOUNT_FIXTURE) || defined(__linux__)
template <typename Function>
Function gtk_observer_symbol(void *library, const char *name) {
  const auto symbol = reinterpret_cast<Function>(dlsym(library, name));
  require(symbol != nullptr, std::string("missing GTK observer symbol ") + name);
  return symbol;
}
#endif

#if defined(__linux__)
// Only the private Xvfb driver supplies a selection. Work entirely inside this
// process's GTK registry, without sending keyboard or pointer input.
void folder_dialog_tests(const std::string &path) {
  require(!path.empty() && path.front() == '/', "folder fixture must be absolute");
  ny::ui::Context ui;
  const std::string title = "NIL folder test owner";
  const auto window = ok(ui.window(title, 400, 240));
  ok(ui.set_number(window, "visible", 1));
  std::unique_ptr<void, int (*)(void *)> gtk(dlopen("libgtk-4.so.1", RTLD_NOLOAD | RTLD_NOW), dlclose);
  require(bool(gtk), "observe the already loaded GTK provider");
  const auto list = gtk_observer_symbol<void *(*)()>(gtk.get(), "gtk_window_get_toplevels");
  const auto count = gtk_observer_symbol<unsigned (*)(void *)>(gtk.get(), "g_list_model_get_n_items");
  const auto item = gtk_observer_symbol<void *(*)(void *, unsigned)>(gtk.get(), "g_list_model_get_item");
  const auto unref = gtk_observer_symbol<void (*)(void *)>(gtk.get(), "g_object_unref");
  const auto mapped = gtk_observer_symbol<int (*)(void *)>(gtk.get(), "gtk_widget_get_mapped");
  const auto name = gtk_observer_symbol<const char *(*)(void *)>(gtk.get(), "gtk_window_get_title");
  const auto owner = gtk_observer_symbol<void *(*)(void *)>(gtk.get(), "gtk_window_get_transient_for");
  const auto chooser_type = gtk_observer_symbol<std::size_t (*)()>(gtk.get(), "gtk_file_chooser_dialog_get_type");
  const auto is_type = gtk_observer_symbol<int (*)(void *, std::size_t)>(gtk.get(), "g_type_check_instance_is_a");
  const auto action = gtk_observer_symbol<int (*)(void *)>(gtk.get(), "gtk_file_chooser_get_action");
  const auto file = gtk_observer_symbol<void *(*)(const char *)>(gtk.get(), "g_file_new_for_path");
  const auto equal = gtk_observer_symbol<int (*)(void *, void *)>(gtk.get(), "g_file_equal");
  const auto select = gtk_observer_symbol<int (*)(void *, void *, void **)>(gtk.get(), "gtk_file_chooser_set_file");
  const auto selection = gtk_observer_symbol<void *(*)(void *)>(gtk.get(), "gtk_file_chooser_get_file");
  const auto respond = gtk_observer_symbol<void (*)(void *, int)>(gtk.get(), "gtk_dialog_response");
  using Object = std::unique_ptr<void, void (*)(void *)>;
  Object target(file(path.c_str()), unref);
  require(bool(target), "open folder fixture");
  for (const bool accept : {false, true}) {
    const std::string prompt = accept ? "NIL choose directory" : "NIL cancel directory";
    const auto dialog = ok(ui.dialog(window, "folder", prompt, ""));
    Object chooser(nullptr, unref);
    await_layout(ui, window, [&] {
      auto *windows = list();
      for (unsigned i = 0; i < count(windows); ++i) {
        Object candidate(item(windows, i), unref);
        auto *w = candidate.get();
        if (!w || !mapped(w) || !is_type(w, chooser_type()) || !name(w) || prompt != name(w)) continue;
        auto *parent = owner(w);
        require(parent && mapped(parent) && name(parent) && title == name(parent), "folder chooser owner");
        require(action(w) == 2, "expected GTK_FILE_CHOOSER_ACTION_SELECT_FOLDER");
        chooser = std::move(candidate);
        return true;
      }
      return false;
    }, "timed out waiting for this test's GTK folder chooser");
    require(select(chooser.get(), target.get(), nullptr), "select the folder fixture");
    await_layout(ui, window, [&] {
      Object selected(selection(chooser.get()), unref);
      return selected && equal(selected.get(), target.get());
    }, "timed out selecting the folder fixture");
    respond(chooser.get(), accept ? -3 : -6); // GTK_RESPONSE_ACCEPT or GTK_RESPONSE_CANCEL
    const auto event = wait_event(ui, window);
    require(ok(ui.event_number(event, "kind")) == 7 && ok(ui.event_number(event, "target")) == dialog,
        "folder response must target the active dialog");
    require(ok(ui.event_number(event, "checked")) == (accept ? 1 : 0), "folder response acceptance");
    const auto text = ui.event_text(event);
    ok(text);
    require(text.text == (accept ? path : ""), "only an accepted folder returns the exact absolute path");
    ok(ui.release_event(event));
    rejected(ui.dismiss_dialog(dialog), "unknown or finished dialog");
    require(ok(ui.poll(window)) == 0, "folder selection should answer only once");
  }
  // The first poll after reopening and immediately dismissing a third native
  // chooser previously crashed while GTK delivered a filesystem callback.
  const auto third = ok(ui.dialog(window, "folder", "NIL dismiss directory", ""));
  ok(ui.dismiss_dialog(third));
  const auto event = wait_event(ui, window);
  require(ok(ui.event_number(event, "kind")) == 7 && ok(ui.event_number(event, "target")) == third &&
          ok(ui.event_number(event, "checked")) == 0, "immediate dismissal must decline the third chooser");
  const auto text = ui.event_text(event);
  ok(text);
  require(text.text.empty(), "immediate dismissal returns no stale folder");
  ok(ui.release_event(event));
  for (int i = 0; i < 30; ++i) {
    require(ok(ui.poll(window)) == 0, "a finished chooser must stay silent");
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
  }
  ok(ui.close(window));
  std::cout << "GTK folder chooser contract passed\n";
}
#endif

#ifdef NIL_UI_MOUNT_FIXTURE
void mounted_free_area_tests() {
  ny::ui::Context ui;
  ny::webview::Context first, second;
  const auto host = ok(ui.window("Free area mounted focus", 400, 240));
  const auto area = ok(ui.widget("free_area", host, ""));
  ok(ui.set_number(area, "vexpand", 1));
  const auto mount = [&](ny::webview::Context &views, std::int64_t slot) {
    const auto configured = views.configure(NIL_UI_MOUNT_FIXTURE);
    require(bool(configured), configured.error);
    const auto child = views.mount(ui, slot);
    require(bool(child), child.error);
    require(bool(views.show(child.number)), "show child mounted under free area");
    ok(ui.place_widget(area, slot, 10, 10, 220, 64));
    return child.number;
  };
  const auto back = ok(ui.widget("column", area, ""));
  const auto back_view = mount(first, back);
  const auto front = ok(ui.widget("column", area, ""));
  const auto front_view = mount(second, front);
  ok(ui.set_number(host, "visible", 1));
  await_layout(ui, host, [&] {
    return ok(ui.read_number(back, "width")) == 220 && ok(ui.read_number(front, "height")) == 64;
  }, "overlapping mounted children must receive their requested allocations");
  ok(ui.set_number(back, "focus", 1));

  // Ask GTK which of the two overlapping entries would receive a pointer
  // event. No input is injected. Run before other test windows are created.
  require(UiRegistryObserver().count() == 1, "expected just the mounted test window");
  std::unique_ptr<void, int (*)(void *)> gtk(dlopen("libgtk-4.so.1", RTLD_NOLOAD | RTLD_NOW), dlclose);
  require(bool(gtk), "observe the already loaded GTK provider");
  const auto list = gtk_observer_symbol<void *(*)()>(gtk.get(), "gtk_window_get_toplevels");
  const auto item = gtk_observer_symbol<void *(*)(void *, unsigned)>(gtk.get(), "g_list_model_get_item");
  const auto unref = gtk_observer_symbol<void (*)(void *)>(gtk.get(), "g_object_unref");
  const auto child = gtk_observer_symbol<void *(*)(void *)>(gtk.get(), "gtk_window_get_child");
  const auto pick = gtk_observer_symbol<void *(*)(void *, double, double, int)>(gtk.get(), "gtk_widget_pick");
  std::unique_ptr<void, void (*)(void *)> window(item(list(), 0), unref);
  require(bool(window), "observe mounted test window");
  const auto target = [&] { return pick(child(window.get()), 50, 24, 0); };
  const auto initial = target();
  require(initial != nullptr, "mounted child must accept pointer input");
  ok(ui.raise_widget(back));
  ok(ui.raise_widget(back));
  await_layout(ui, host, [&] {
    const auto raised = target();
    return raised && raised != initial;
  }, "raising the lower mounted child must change the GTK pointer target");
  require(ok(ui.read_number(back, "focus")) == 1, "raising a focused mount preserves keyboard focus");
  // A minimum-size entry may extend beyond its narrow frame. It must no
  // longer win hit testing outside the clip. Re-expanding keeps it on top.
  ok(ui.place_widget(area, back, 34, 10, 6, 64));
  await_layout(ui, host, [&] {
    return ok(ui.read_number(back, "width")) == 6 && target() == initial;
  }, "a clipped mount must let the underlying child receive outside clicks");
  ok(ui.place_widget(area, back, 10, 10, 220, 64));
  await_layout(ui, host, [&] {
    return ok(ui.read_number(back, "width")) == 220 && target() && target() != initial;
  }, "resizing a mount must preserve its stacking order");
  ok(ui.raise_widget(front));
  await_layout(ui, host, [&] { return target() == initial; },
      "raising the other child must restore the original GTK pointer target");
  require(ok(ui.read_number(back, "focus")) == 1, "raising a sibling must not steal focus");
  ok(ui.destroy_widget(back));
  require(!first.show(back_view) && bool(second.show(front_view)), "destroying one panel closes only its mounted child");
  ok(ui.set_number(front, "focus", 1));
  ok(ui.close(host));
  require(!second.show(front_view), "closing the window closes the surviving mount");
}

constexpr const char *profile_directory = "/tmp/nil profile-\xcf\x80";

void mounted_profile_tests() {
  ny::ui::Context ui;
  ny::webview::Context legacy, profiles;
  require(bool(legacy.configure(NIL_UI_LEGACY_MOUNT_FIXTURE)), "configure ordinary mount provider");
  require(bool(profiles.configure(NIL_UI_MOUNT_FIXTURE)), "configure profile provider");
  const auto host = ok(ui.window("Website profile lifetime", 320, 240));
  const auto slot = ok(ui.widget("row", host, ""));
  const auto unsupported = legacy.mount_profile(ui, slot, profile_directory);
  require(!unsupported && unsupported.error.find("does not support GTK4 website profiles") != std::string::npos,
          "legacy provider must not fall back to an ordinary mount");
  const auto ordinary = legacy.mount(ui, slot);
  require(ordinary && !profiles.mount_profile(ui, slot, profile_directory),
          "a failed profile request leaves a slot reusable and ordinary mounts remain exclusive");
  require(bool(legacy.close(ordinary.number)), "close ordinary child");
  const auto rejected = profiles.mount_profile(ui, slot, "/tmp/other");
  require(!rejected && !rejected.number && rejected.error.find("synthetic profile refused") != std::string::npos,
          "provider error returned through profile ABI");
  const auto view = profiles.mount_profile(ui, slot, profile_directory);
  require(view && profiles.show(view.number) && !legacy.show(view.number),
          "UTF-8 profile retry returns a handle owned by the requesting context");
  require(!profiles.mount(ui, slot) && !profiles.mount_profile(ui, slot, profile_directory) &&
          !ui.widget("label", slot, "busy"), "profile mount holds an exclusive slot");
  profiles.clear();
  const auto replacement = legacy.mount(ui, slot);
  require(replacement && replacement.number != view.number, "clearing the profile context releases its slot");
  ok(ui.close(host));
  require(!legacy.show(replacement.number), "closing the host retires the replacement");
}

void mounted_capacity_tests() {
  ny::ui::Context ui;
  ny::webview::Context views;
  const auto configured = views.configure(NIL_UI_MOUNT_FIXTURE);
  require(bool(configured), configured.error);
  const auto host = ok(ui.window("Mounted view capacity", 400, 260));
  std::array<std::int64_t, 32> slots{}, handles{};
  for (std::size_t i = 0; i < slots.size(); ++i) {
    slots[i] = ok(ui.widget("column", host, ""));
    const auto view = i % 2 ? views.mount_profile(ui, slots[i], profile_directory) : views.mount(ui, slots[i]);
    require(bool(view) && view.number > 0, "mount hidden child: " + view.error);
    handles[i] = view.number;
  }
  const auto extra = ok(ui.widget("column", host, ""));
  const auto at_limit = [](const ny::webview::Result &result) {
    require(!result && result.error.find("window limit reached") != std::string::npos,
            "33rd WebView must fail at the runtime limit");
  };
  at_limit(views.mount(ui, extra));
  at_limit(views.mount_profile(ui, extra, profile_directory));
  at_limit(views.window("Overflow", 320, 200));
  require(bool(views.close(handles[11])) && !views.show(handles[11]), "close retires one handle");
  const auto replacement = views.mount_profile(ui, extra, profile_directory);
  require(bool(replacement) && replacement.number != handles[11] && bool(views.show(replacement.number)),
          "a refused mount leaves its slot reusable");
  ok(ui.destroy_widget(slots[13]));
  require(!views.show(handles[13]) && bool(views.show(handles.back())), "destroy retires just its mount");
  const auto standalone = views.window("Shared capacity", 320, 200);
  require(bool(standalone), "destroy frees capacity for a standalone window");
  at_limit(views.mount(ui, slots[11]));
  require(bool(views.close(standalone.number)) && bool(views.mount(ui, slots[11])),
          "standalone close frees capacity for the original slot");
  ok(ui.close(host));
  require(!views.show(handles.back()) && !views.show(replacement.number), "host close retires all mounts");
}

void mounted_focus_tests() {
  ny::ui::Context ui;
  ny::webview::Context views;
  const auto configured = views.configure(NIL_UI_MOUNT_FIXTURE);
  require(bool(configured), configured.error);
  const auto host = ok(ui.window("Mounted focus", 400, 260));
  const auto previous = ok(ui.widget("entry", host, "previous"));
  ok(ui.set_number(host, "visible", 1));
  for (const auto *kind : {"column", "row"}) {
    const auto slot = ok(ui.widget(kind, host, ""));
    rejected(ui.set_number(slot, "focus", 1), "cannot receive");
    for (int pass = 0; pass != 2; ++pass) {
      ok(ui.set_number(previous, "focus", 1));
      const auto view = views.mount(ui, slot);
      require(bool(view), view.error);
      rejected(ui.set_number(slot, "focus", 1), "cannot receive");
      require(bool(views.show(view.number)), "show mounted child");
      ok(ui.set_number(slot, "sensitive", 0));
      rejected(ui.set_number(slot, "focus", 1), "cannot receive");
      require(ok(ui.read_number(previous, "focus")) == 1, "failed request keeps prior focus");
      ok(ui.set_number(slot, "sensitive", 1));
      ok(ui.set_number(slot, "focus", 1));
      require(ok(ui.read_number(slot, "focus")) == 1, "mount owns focus through its child");
      require(ok(ui.read_number(previous, "focus")) == 0, "focus leaves previous input");
      require(bool(views.close(view.number)), "close mounted child");
      rejected(ui.set_number(slot, "focus", 1), "cannot receive");
    }
  }
  ok(ui.close(host));
}
#endif

void display_tests() {
  require(ny::ui::available(), "GTK 4 provider is required for --display tests");
#ifdef NIL_UI_MOUNT_FIXTURE
  mounted_free_area_tests();
#endif
  ny::ui::Context context;
  free_area_tests(context);
  auto window = ok(context.window("NIL UI provider contract", 420, 320));
  require(window > 0, "window must have a nonzero handle");
  require(ok(context.read_number(window, "visible")) == 0, "window must start hidden");
  require(ok(context.read_number(window, "width")) == 420, "hidden window width");
  require(ok(context.read_number(window, "height")) == 320, "hidden window height");
  auto column = ok(context.widget("column", window, ""));
  auto row = ok(context.widget("row", column, ""));
  auto label = ok(context.widget("label", row, "NIL — Matrix ✓"));
  auto entry = ok(context.widget("entry", column, "naïve 🌍"));
  auto checkbox = ok(context.widget("checkbox", column, "Enabled"));
  auto button = ok(context.widget("button", column, "Apply"));
  auto grid = ok(context.widget("grid", column, ""));
  auto first = ok(context.widget("label", grid, "First"));
  auto second = ok(context.widget("label", grid, "Second"));
  require(ok(context.read_number(entry, "kind")) == 6, "entry kind code");
  require(ok(context.read_number(entry, "parent")) == column, "parent identity");
  require(context.read_text(entry).text == "naïve 🌍", "entry text UTF-8 roundtrip");
  require(context.read_text(label).text == "NIL — Matrix ✓", "label text UTF-8 roundtrip");
  rejected(context.widget("unsupported", column, ""), "widget kind");
  rejected(context.widget("button", label, "bad parent"), "parent must");
  rejected(context.set_text(row, "not text"), "container");
  rejected(context.widget("entry", column, std::string(16385, 'a')), "16384");
  rejected(context.set_text(entry, std::string(16385, 'a')), "16384");
  rejected(context.set_text(entry, std::string("bad\0entry", 9)), "without NUL");
  rejected(context.set_text(entry, std::string("\xf0\x80", 2)), "UTF-8");
  require(context.read_text(entry).text == "naïve 🌍", "rejected setter must preserve text");
  rejected(context.set_number(checkbox, "checked", 2), "exactly 0 or 1");
  require(ok(context.read_number(checkbox, "checked")) == 0, "invalid Boolean must not mutate");
  rejected(context.set_number(label, "checked", 1), "checkbox");
  rejected(context.read_number(label, "checked"), "checkbox");
  rejected(context.set_number(label, "width", 100), "window properties");
  rejected(context.set_number(button, "spacing", 5), "spacing requires");
  rejected(context.set_number(column, "margin", -1), "between 0 and 4096");
  rejected(context.set_number(column, "unknown", 1), "unknown");
  rejected(context.read_number(column, "unknown"), "unknown");
  rejected(context.set_number(entry, "focus", 0), "only 1");
  ok(context.set_number(column, "spacing", 8));
  require(ok(context.read_number(column, "spacing")) == 8, "container spacing");
  ok(context.set_number(column, "margin_start", 3));
  rejected(context.read_number(column, "margin"), "margins differ");
  ok(context.set_number(column, "margin", 12));
  require(ok(context.read_number(column, "margin_start")) == 12, "uniform margin overrides earlier side");
  require(ok(context.read_number(column, "margin")) == 12, "uniform margin read");
  ok(context.set_number(entry, "hexpand", 1));
  require(ok(context.read_number(entry, "hexpand")) == 1, "expansion property");
  ok(context.grid_attach(grid, second, 1, 0, 1, 1));
  rejected(context.grid_attach(grid, first, 1, 0, 1, 1), "overlaps");
  rejected(context.grid_attach(grid, first, 65535, 0, 2, 1), "coordinates");
  rejected(context.grid_attach(grid, button, 3, 0, 1, 1), "child of");

#ifdef NIL_UI_MOUNT_FIXTURE
  mounted_profile_tests();
  mounted_capacity_tests();
  mounted_focus_tests();
#endif
  // Setters update actual toolkit state without feeding back user change events.
  ok(context.set_text(entry, "Matrix"));
  ok(context.set_number(checkbox, "checked", 1));
  require(context.read_text(entry).text == "Matrix", "programmatic entry update");
  require(ok(context.read_number(checkbox, "checked")) == 1, "programmatic checkbox update");
  require(ok(context.poll(window)) == 0, "programmatic setters must suppress feedback");
  ok(context.set_number(window, "visible", 1));
  ok(context.set_number(entry, "focus", 1));
  for (int index = 0; index < 20; ++index) {
    require(ok(context.poll(window)) == 0, "window rendering should not synthesize control events");
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
  }
  require(ok(context.read_number(entry, "width")) > 0, "GTK must allocate entry width");
  require(ok(context.read_number(entry, "focus")) == 1, "entry focus includes its internal text widget");
  require(ok(context.read_number(label, "focus")) == 0, "unfocused label does not own focus");
  ok(context.set_number(checkbox, "focus", 1));
  require(ok(context.read_number(checkbox, "focus")) == 1, "focus moves to a checkbox");
  require(ok(context.read_number(entry, "focus")) == 0, "entry loses logical focus after transfer");
  require(ok(context.read_number(button, "visible")) == 1, "button local visibility");
  require(ok(context.read_number(button, "effective_visible")) == 1, "shown ancestors make button effectively visible");
  ok(context.set_number(column, "visible", 0));
  require(ok(context.read_number(button, "visible")) == 1, "hidden ancestor preserves local visibility flag");
  require(ok(context.read_number(button, "effective_visible")) == 0, "hidden ancestor suppresses effective visibility");
  rejected(context.set_number(button, "effective_visible", 1), "read-only");
  ok(context.set_number(column, "visible", 1));

  ok(context.activate(checkbox));
  auto snapshot = wait_event(context, window);
  require(ok(context.event_number(snapshot, "kind")) == 3, "real checkbox activation event");
  require(ok(context.event_number(snapshot, "checked")) == 0, "checkbox toggles from active to false");
  require(ok(context.event_number(snapshot, "target")) == checkbox, "event identifies checkbox");
  require(ok(context.event_number(snapshot, "window")) == window, "event identifies window");
  ok(context.set_number(checkbox, "checked", 1));
  require(ok(context.event_number(snapshot, "checked")) == 0, "snapshot survives later state changes");
  rejected(context.event_number(snapshot, "unknown"), "event field");
  ok(context.release_event(snapshot));
  rejected(context.release_event(snapshot), "released");
  rejected(context.event_text(snapshot), "released");

  ok(context.set_number(button, "sensitive", 0));
  rejected(context.activate(button), "insensitive");
  ok(context.set_number(button, "sensitive", 1));
  ok(context.set_number(column, "sensitive", 0));
  require(ok(context.read_number(button, "sensitive")) == 1, "insensitive ancestor preserves local sensitivity flag");
  require(ok(context.read_number(button, "effective_sensitive")) == 0, "insensitive ancestor suppresses effective sensitivity");
  rejected(context.set_number(button, "effective_sensitive", 1), "read-only");
  rejected(context.activate(button), "insensitive container");
  rejected(context.activate(checkbox), "insensitive container");
  require(ok(context.poll(window)) == 0, "disabled ancestor must prevent activation events");
  ok(context.set_number(column, "sensitive", 1));
  ok(context.activate(button));
  snapshot = wait_event(context, window);
  require(ok(context.event_number(snapshot, "kind")) == 1, "real button activation event");
  require(ok(context.event_number(snapshot, "target")) == button, "button event target");
  require(context.event_text(snapshot).text.empty(), "button event has no invented text");

  ny::ui::Context other;
  rejected(other.read_text(entry), "foreign");
  rejected(other.event_text(snapshot), "foreign");
  ny::ui::Result thread_error;
  std::thread foreign_thread([&] {
    ny::ui::Context foreign_context;
    thread_error = foreign_context.window("Wrong thread", 100, 100);
  }); foreign_thread.join();
  rejected(thread_error, "process UI thread");

  subtree_lifetime_tests(context);
  event_overflow_tests(context);

  ok(context.close(window));
  rejected(context.close(window), "closed");
  rejected(context.read_text(entry), "closed");
  rejected(context.event_text(snapshot), "snapshot");
  const auto replacement = ok(context.window("Fresh handles", 200, 100));
  require(replacement != window, "closed handles must never be reused");
  context.clear();
  rejected(context.poll(replacement), "closed");

#if defined(__linux__) || defined(_WIN32) || defined(__APPLE__)
  // Observe GTK's actual top-level registry across normal and deferred teardown.
  UiRegistryObserver registry;
  const auto baseline = registry.count();
  for (int index = 0; index < 8; ++index) {
    auto owner = std::make_unique<ny::ui::Context>();
    const auto owned_window = ok(owner->window("Lifetime check", 150, 100));
    ok(owner->widget("button", owned_window, "Callback lifetime"));
    require(registry.count() == baseline + 1, "real GTK window registration");
    if (index % 2) {
      std::thread destroy_elsewhere([moved = std::move(owner)]() mutable { moved.reset(); });
      destroy_elsewhere.join();
      // Any subsequent call on the process UI thread drains deferred teardown.
      rejected(context.read_text(-1), "foreign");
    } else owner.reset();
    require(registry.count() == baseline, "context teardown must release GTK top-level windows");
  }
#endif
}
} // namespace

int main(int argc, char **argv) {
  try {
    require(argc <= 2, "usage: ui_runtime_tests [--no-display|--display|--provider-present|--provider-absent|--noninteractive-display|--darwin-worker-first|--darwin-mixed-provider]");
    const std::string mode = argc == 2 ? argv[1] : "--no-display";
    require(mode == "--no-display" || mode == "--display" ||
            mode == "--provider-present" || mode == "--provider-absent" ||
            mode == "--noninteractive-display" || mode == "--darwin-worker-first" ||
            mode == "--darwin-mixed-provider", "unknown UI test mode");
#if !defined(__APPLE__)
    if (mode == "--darwin-worker-first" || mode == "--darwin-mixed-provider")
      throw std::runtime_error("Darwin UI test modes require macOS");
#endif
#if defined(_WIN32)
    const auto path_before = environment_value(L"PATH");
    const auto runtime_before = environment_value(L"NIL_UI_GTK_DIRECTORY");
    const auto dll_before = dll_directory();
#elif defined(__APPLE__)
    const auto path_before = environment_value("PATH");
    const auto runtime_before = environment_value("NIL_UI_GTK_DIRECTORY");
    const auto loader_before = environment_value("DYLD_LIBRARY_PATH");
    if (mode == "--darwin-mixed-provider") preload_mixed_provider();
#endif
    basic_validation();
    if (mode == "--display") {
      display_tests();
      ui_layout_provider_contract(require);
      ui_content_provider_contract(require);
      ui_controls_provider_contract(require);
#if defined(__linux__)
      if (const auto *folder = std::getenv("NIL_UI_TEST_FOLDER")) folder_dialog_tests(folder);
#endif
    }
    else if (mode == "--no-display") no_display();
    else if (mode == "--noninteractive-display") noninteractive_display();
    else if (mode == "--darwin-worker-first") {
#if defined(__APPLE__)
      worker_first();
#else
      throw std::runtime_error("--darwin-worker-first requires macOS");
#endif
    }
    else {
      const bool available = ny::ui::available();
      if (!available && mode == "--provider-present") {
        ny::ui::Context context;
        throw std::runtime_error(context.window("Provider diagnostic", 100, 100).error);
      }
      require(available == (mode == "--provider-present"), "provider availability must match the selected runtime");
      if (mode == "--provider-absent" || mode == "--darwin-mixed-provider") {
        ny::ui::Context context;
        rejected(context.window("Missing provider", 100, 100), mode == "--darwin-mixed-provider"
            ? "missing or mismatched macOS symbol" : "provider is unavailable");
      }
#if defined(__APPLE__)
      if (mode == "--darwin-mixed-provider")
        require(preloaded_initialized && !preloaded_initialized(), "mixed provider must fail before GTK initialization");
      if (mode == "--darwin-mixed-provider") {
        const auto selected = std::filesystem::canonical(std::filesystem::path(std::getenv("NIL_UI_GTK_DIRECTORY")) / "libglib-2.0.0.dylib");
        void *existing = dlopen(selected.c_str(), RTLD_NOLOAD | RTLD_NOW | RTLD_LOCAL);
        Dl_info info{};
        void *symbol = existing ? dlsym(existing, "g_main_context_iteration") : nullptr;
        require(!existing || (symbol && dladdr(symbol, &info) && info.dli_fname &&
                !std::filesystem::equivalent(selected, info.dli_fname)),
                "mixed provider preflight must not load the alternate GLib file");
      }
#endif
    }
#if defined(_WIN32)
    require(environment_value(L"PATH") == path_before, "provider must preserve PATH");
    require(environment_value(L"NIL_UI_GTK_DIRECTORY") == runtime_before, "provider must preserve runtime selection");
    require(dll_directory() == dll_before, "provider must preserve the process DLL directory");
#elif defined(__APPLE__)
    require(environment_value("PATH") == path_before, "provider must preserve PATH");
    require(environment_value("NIL_UI_GTK_DIRECTORY") == runtime_before, "provider must preserve runtime selection");
    require(environment_value("DYLD_LIBRARY_PATH") == loader_before, "provider must preserve loader environment");
#endif
    std::cout << "UI runtime: " << checks << " checks passed (" << mode << ")\n";
    return 0;
  } catch (const std::exception &error) {
    std::cerr << "UI runtime test failure: " << error.what() << '\n';
    return 1;
  }
}

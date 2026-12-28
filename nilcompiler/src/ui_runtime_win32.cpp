/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
// Windows provider for the ui.v1 contract, built instead of the GTK provider
// on Windows: one toolkit per platform. The observable contract is the one
// stated in ui_runtime.hpp and shared with the GTK provider through
// ui_runtime_shared.hpp -- identical handles, limits, error text, kind codes
// and event kinds. Only the toolkit beneath it differs.
//
// Win32 has no box or grid container, so containers are real child windows of
// a private class and this file owns the layout pass that USER32 does not
// provide. Keeping containers as windows is what makes visibility and
// sensitivity inherit, and clipping behave, the way the contract describes.
#include "ui_runtime.hpp"
#include "ui_runtime_shared.hpp"
#include "ui_image.hpp"
#include "ui_controls.hpp"
#include "ui_layout.hpp"

#include <algorithm>
#include <atomic>
#include <deque>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <utility>
#include <vector>

#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <commctrl.h>
#include <commdlg.h>
#include <objbase.h>
#include <shellapi.h>
#include <wincodec.h>

namespace ny::ui {
namespace {

const wchar_t window_class[] = L"NyUi.Window";
const wchar_t container_class[] = L"NyUi.Container";

// Control metrics. Win32 reports no natural size for a control, so the
// provider measures text with the message font and adds the padding the
// system themes expect. These are layout inputs, not contract values.
constexpr int button_padding_x = 24, button_padding_y = 10;
constexpr int label_padding_x = 2, label_padding_y = 4;
constexpr int entry_padding_x = 10, entry_padding_y = 8;
constexpr int entry_minimum_width = 120;
constexpr int checkbox_box_width = 20;

std::wstring to_wide(const std::string &text) {
  if (text.empty()) return {};
  const int size = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text.data(),
                                       static_cast<int>(text.size()), nullptr, 0);
  if (size <= 0) return {};
  std::wstring wide(static_cast<std::size_t>(size), L'\0');
  if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text.data(),
                           static_cast<int>(text.size()), wide.data(), size))
    return {};
  return wide;
}

// Returns false rather than a lossy string: callers report invalid text.
bool to_utf8(const std::wstring &wide, std::string &out) {
  if (wide.empty()) { out.clear(); return true; }
  const int size = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide.data(),
                                       static_cast<int>(wide.size()), nullptr, 0, nullptr, nullptr);
  if (size <= 0) return false;
  std::string text(static_cast<std::size_t>(size), '\0');
  if (!WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide.data(), static_cast<int>(wide.size()),
                           text.data(), size, nullptr, nullptr))
    return false;
  out = std::move(text);
  return true;
}

std::string window_text(HWND window) {
  const int length = GetWindowTextLengthW(window);
  if (length <= 0) return {};
  std::wstring wide(static_cast<std::size_t>(length) + 1, L'\0');
  const int copied = GetWindowTextW(window, wide.data(), length + 1);
  wide.resize(copied < 0 ? 0 : static_cast<std::size_t>(copied));
  std::string text;
  return to_utf8(wide, text) ? text : std::string{};
}

// A multi-line EDIT control breaks lines only at "\r\n".
std::wstring area_wide(const std::string &text) {
  std::string lines;
  lines.reserve(text.size());
  for (const char byte : text) {
    if (byte == '\n') lines.push_back('\r');
    lines.push_back(byte);
  }
  return to_wide(lines);
}

// Windows Imaging Component is part of the operating system. Loading it on
// first use keeps COM and codec libraries out of every program's link line.
// The result is an opaque bitmap already blended with the window background,
// because the halftone scaling used for painting has no alpha channel.
HBITMAP decode_image(std::string &bytes, std::int64_t width, std::int64_t height) {
  static const GUID factory_class{0xcacaf262, 0x9370, 0x4615, {0xa1, 0x3b, 0x9f, 0x55, 0x39, 0xda, 0x4c, 0x0a}};
  static const GUID factory_interface{0xec5ec8a9, 0xc395, 0x4314, {0x9c, 0x77, 0x54, 0xd7, 0xa9, 0x35, 0xff, 0x70}};
  static const GUID premultiplied{0x6fddc324, 0x4e03, 0x4bfe, {0xb1, 0x85, 0x3d, 0x77, 0x76, 0x8d, 0xc9, 0x10}};
  static const HMODULE ole = LoadLibraryExW(L"ole32.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
  if (!ole) return nullptr;
  using Initialize = HRESULT (WINAPI *)(LPVOID, DWORD);
  using Uninitialize = void (WINAPI *)();
  using Create = HRESULT (WINAPI *)(REFCLSID, LPUNKNOWN, DWORD, REFIID, LPVOID *);
  const auto initialize = reinterpret_cast<Initialize>(reinterpret_cast<void *>(GetProcAddress(ole, "CoInitializeEx")));
  const auto uninitialize = reinterpret_cast<Uninitialize>(reinterpret_cast<void *>(GetProcAddress(ole, "CoUninitialize")));
  const auto create = reinterpret_cast<Create>(reinterpret_cast<void *>(GetProcAddress(ole, "CoCreateInstance")));
  if (!initialize || !uninitialize || !create) return nullptr;
  // A host may already have chosen another apartment; COM is usable then too.
  const bool initialized = SUCCEEDED(initialize(nullptr, COINIT_APARTMENTTHREADED));
  IWICImagingFactory *factory = nullptr;
  IWICStream *stream = nullptr;
  IWICBitmapDecoder *decoder = nullptr;
  IWICBitmapFrameDecode *frame = nullptr;
  IWICFormatConverter *converter = nullptr;
  HBITMAP bitmap = nullptr;
  const auto decode = [&] {
    if (FAILED(create(factory_class, nullptr, CLSCTX_INPROC_SERVER, factory_interface,
                      reinterpret_cast<void **>(&factory)))) return;
    if (FAILED(factory->CreateStream(&stream)) ||
        FAILED(stream->InitializeFromMemory(reinterpret_cast<BYTE *>(bytes.data()), static_cast<DWORD>(bytes.size()))) ||
        FAILED(factory->CreateDecoderFromStream(stream, nullptr, WICDecodeMetadataCacheOnDemand, &decoder)) ||
        FAILED(decoder->GetFrame(0, &frame)) || FAILED(factory->CreateFormatConverter(&converter)) ||
        FAILED(converter->Initialize(frame, premultiplied, WICBitmapDitherTypeNone, nullptr, 0.0,
                                     WICBitmapPaletteTypeCustom))) return;
    UINT actual_width = 0, actual_height = 0;
    if (FAILED(converter->GetSize(&actual_width, &actual_height)) || actual_width != width || actual_height != height)
      return;
    BITMAPINFO info{};
    info.bmiHeader.biSize = sizeof info.bmiHeader;
    info.bmiHeader.biWidth = static_cast<LONG>(width);
    info.bmiHeader.biHeight = -static_cast<LONG>(height); // Top-down rows.
    info.bmiHeader.biPlanes = 1; info.bmiHeader.biBitCount = 32; info.bmiHeader.biCompression = BI_RGB;
    void *pixels = nullptr;
    HBITMAP created = CreateDIBSection(nullptr, &info, DIB_RGB_COLORS, &pixels, nullptr, 0);
    if (!created) return;
    const auto stride = static_cast<UINT>(width) * 4, total = stride * static_cast<UINT>(height);
    if (FAILED(converter->CopyPixels(nullptr, stride, total, static_cast<BYTE *>(pixels)))) { DeleteObject(created); return; }
    const COLORREF color = GetSysColor(COLOR_BTNFACE);
    const unsigned background[] = {GetBValue(color), GetGValue(color), GetRValue(color)};
    auto *pixel = static_cast<BYTE *>(pixels);
    for (UINT index = 0; index < total; index += 4) {
      const unsigned rest = 255u - pixel[index + 3];
      for (UINT channel = 0; channel < 3; ++channel)
        pixel[index + channel] = static_cast<BYTE>((std::min)(255u, pixel[index + channel] + (background[channel] * rest + 127) / 255));
      pixel[index + 3] = 255;
    }
    bitmap = created;
  };
  decode();
  if (converter) converter->Release();
  if (frame) frame->Release();
  if (decoder) decoder->Release();
  if (stream) stream->Release();
  if (factory) factory->Release();
  if (initialized) uninitialize();
  return bitmap;
}

// A noninteractive station (a service, or an SSH session without a desktop)
// cannot create a window at all. Refuse before the first CreateWindowExW so
// the failure names the cause instead of surfacing a generic Win32 error.
bool interactive_window_station() noexcept {
  const HWINSTA station = GetProcessWindowStation();
  if (!station) return false;
  USEROBJECTFLAGS flags{};
  DWORD needed = 0;
  if (!GetUserObjectInformationW(station, UOI_FLAGS, &flags, sizeof flags, &needed)) return false;
  return (flags.dwFlags & WSF_VISIBLE) != 0;
}

// Functions of system libraries which most programs never need. Loading them
// on first use keeps them out of every program's link line.
template <class Function> Function system_function(const wchar_t *library, const char *name) {
  const HMODULE loaded = LoadLibraryExW(library, nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32); // Stays loaded.
  return loaded ? reinterpret_cast<Function>(reinterpret_cast<void *>(GetProcAddress(loaded, name))) : nullptr;
}

// Sliders, progress bars and tooltips. An application manifest may select a
// newer version of this library than the one in the system directory.
bool common_controls() {
  static const bool ready = [] {
    const HMODULE library = LoadLibraryW(L"comctl32.dll");
    const auto initialize = library ? reinterpret_cast<BOOL (WINAPI *)(const INITCOMMONCONTROLSEX *)>(
        reinterpret_cast<void *>(GetProcAddress(library, "InitCommonControlsEx"))) : nullptr;
    const INITCOMMONCONTROLSEX classes{sizeof classes, ICC_BAR_CLASSES | ICC_PROGRESS_CLASS};
    return initialize && initialize(&classes);
  }();
  return ready;
}

// A control or menu shows "&" as an underline unless it is doubled.
std::wstring plain_label(const std::string &text) {
  std::string result;
  for (const char letter : text) { if (letter == '&') result.push_back('&'); result.push_back(letter); }
  return to_wide(result);
}
bool labeled(Kind kind) { return kind == Kind::button || kind == Kind::checkbox || kind == Kind::radio; }

constexpr UINT dialog_finished = WM_APP + 0x51;

// A system dialog runs its own message loop until it is answered. It gets a
// thread, so that the program continues as it does on the other platforms.
struct DialogJob {
  DialogRequest request;
  HWND owner = nullptr;
  std::int64_t handle = 0, window = 0;
  bool accepted = false;
  std::wstring path;
  HANDLE thread = nullptr;
  DWORD thread_id = 0;

  static DWORD WINAPI run(void *raw) {
    auto *job = static_cast<DialogJob *>(raw);
    job->show();
    PostMessageW(job->owner, dialog_finished, 0, static_cast<LPARAM>(job->handle));
    return 0;
  }
  void show() {
    const auto title = to_wide(request.title);
    if (request.kind == DialogKind::message || request.kind == DialogKind::confirm) {
      const bool asking = request.kind == DialogKind::confirm;
      const auto text = to_wide(request.detail);
      accepted = MessageBoxW(owner, text.c_str(), title.c_str(),
                             (asking ? MB_OKCANCEL | MB_ICONQUESTION : MB_OK | MB_ICONINFORMATION) | MB_SETFOREGROUND) == IDOK;
      return;
    }
    const auto initialize = system_function<HRESULT (WINAPI *)(LPVOID, DWORD)>(L"ole32.dll", "CoInitializeEx");
    const auto uninitialize = system_function<void (WINAPI *)()>(L"ole32.dll", "CoUninitialize");
    const bool saving = request.kind == DialogKind::save;
    const auto choose = system_function<BOOL (WINAPI *)(LPOPENFILENAMEW)>(L"comdlg32.dll", saving ? "GetSaveFileNameW" : "GetOpenFileNameW");
    if (!choose) return;
    const bool initialized = initialize && SUCCEEDED(initialize(nullptr, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE));
    std::wstring buffer(32768, L'\0'), filter;
    if (saving) { const auto name = to_wide(request.detail); std::copy(name.begin(), name.end(), buffer.begin()); }
    if (!request.extensions.empty()) {
      std::string patterns;
      for (const auto &extension : request.extensions) patterns += (patterns.empty() ? "*." : ";*.") + extension;
      filter = to_wide(patterns) + L'\0' + to_wide(patterns) + L'\0';
    }
    OPENFILENAMEW options{};
    options.lStructSize = sizeof options; options.hwndOwner = owner;
    options.lpstrFile = buffer.data(); options.nMaxFile = static_cast<DWORD>(buffer.size());
    options.lpstrTitle = title.empty() ? nullptr : title.c_str();
    options.lpstrFilter = filter.empty() ? nullptr : filter.c_str();
    options.Flags = OFN_EXPLORER | OFN_NOCHANGEDIR | OFN_HIDEREADONLY | (saving ? OFN_OVERWRITEPROMPT : OFN_FILEMUSTEXIST);
    accepted = choose(&options) != FALSE;
    if (accepted) path = buffer.c_str();
    if (initialized && uninitialize) uninitialize();
  }
  // Declines whatever dialog the thread shows, including one which a dialog
  // opened in turn, such as the question about replacing a file.
  void cancel() const {
    EnumThreadWindows(thread_id, [](HWND window, LPARAM) -> BOOL {
      if (IsWindowVisible(window)) {
        PostMessageW(window, WM_COMMAND, IDCANCEL, 0);
        PostMessageW(window, WM_CLOSE, 0, 0);
      }
      return TRUE;
    }, 0);
  }
  bool finished() const { return WaitForSingleObject(thread, 0) == WAIT_OBJECT_0; }
  // The dialog's thread sends messages to its owner, so answer those meanwhile.
  void join() const {
    while (!finished()) {
      cancel();
      MsgWaitForMultipleObjects(1, &thread, FALSE, 10, QS_SENDMESSAGE);
      MSG message;
      PeekMessageW(&message, nullptr, 0, 0, PM_NOREMOVE | (QS_SENDMESSAGE << 16));
    }
  }
  ~DialogJob() { if (thread) CloseHandle(thread); }
};

struct Platform {
  std::mutex thread_mutex;
  std::thread::id ui_thread;
  bool initialized = false;
  bool registered = false;
  HFONT font = nullptr;

  // Message font, so measured text matches what the controls actually render.
  HFONT message_font() {
    if (font) return font;
    NONCLIENTMETRICSW metrics{};
    metrics.cbSize = sizeof metrics;
    if (SystemParametersInfoW(SPI_GETNONCLIENTMETRICS, sizeof metrics, &metrics, 0))
      font = CreateFontIndirectW(&metrics.lfMessageFont);
    if (!font) font = static_cast<HFONT>(GetStockObject(DEFAULT_GUI_FONT));
    return font;
  }
};
Platform &platform() { static Platform *value = new Platform; return *value; }

SIZE measure(const std::wstring &text) {
  SIZE size{0, 0};
  const HDC screen = GetDC(nullptr);
  if (!screen) return size;
  const HDC memory = CreateCompatibleDC(screen);
  if (memory) {
    const HGDIOBJ previous = SelectObject(memory, platform().message_font());
    // An empty string still needs the font's line height for row sizing.
    const wchar_t *measured = text.empty() ? L"Ag" : text.c_str();
    const int length = text.empty() ? 2 : static_cast<int>(text.size());
    if (text.find(L'\n') == std::wstring::npos) GetTextExtentPoint32W(memory, measured, length, &size);
    else { // A static control breaks lines, which a text extent ignores.
      RECT bounds{0, 0, 0, 0};
      DrawTextW(memory, measured, length, &bounds, DT_CALCRECT | DT_NOPREFIX | DT_LEFT | DT_EXPANDTABS);
      size = SIZE{bounds.right, bounds.bottom};
    }
    if (text.empty()) size.cx = 0;
    SelectObject(memory, previous);
    DeleteDC(memory);
  }
  ReleaseDC(nullptr, screen);
  return size;
}

} // namespace

struct Context::Impl : std::enable_shared_from_this<Impl> {
  struct Node {
    Kind kind = Kind::window;
    HWND object = nullptr;
    HWND root = nullptr; // Automatic vertical container child of a window or scroll area.
    HBITMAP bitmap = nullptr; // An image's decoded pixels.
    std::int64_t scroll_y = 0;
    std::int64_t parent = 0, window = 0;
    std::int64_t image_width = 0, image_height = 0;
    std::int64_t scroll_max = 0;
    std::string text;
    std::map<std::string, std::int64_t> properties;
    Placement placement;
    RECT allocation{0, 0, 0, 0};
    unsigned suppress = 0;
    bool event_failure = false;
    Range range;
    std::string shortcut;
    std::int64_t selected = -1; // Last reported item, or whether a radio button is chosen.
    bool in_menu = false;       // A separator whose parent is a menu.
    WORD command = 0;           // A menu item's identifier in its window's menu.
    // Window only. The menu bar exists once the window has a menu.
    HMENU menu_bar = nullptr;
    HACCEL accelerators = nullptr;
    HWND tooltips = nullptr;
    WORD last_command = 0xff; // Enter and Escape arrive as the commands 1 and 2.
    bool menus_changed = false, minimized = false;
  };
  std::thread::id owner = std::this_thread::get_id();
  std::map<std::int64_t, Node> nodes;
  std::map<HWND, std::int64_t> handles;
  std::map<std::int64_t, std::int64_t> focus_targets; // window handle -> widget handle
  std::map<std::int64_t, std::unique_ptr<DialogJob>> dialogs;
  std::deque<Event> events;
  std::map<std::int64_t, Event> snapshots;
  std::size_t event_bytes = 0, snapshot_bytes = 0, text_bytes = 0;
  std::int64_t image_pixels = 0;
  std::atomic<bool> active{true};
  bool tearing_down = false;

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
    auto &p = platform();
    bool initialized;
    {
      std::lock_guard<std::mutex> lock(p.thread_mutex);
      if (p.initialized && p.ui_thread != std::this_thread::get_id())
        return failure("Win32 windows must be used on the process UI thread");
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
        return failure("Win32 windows must be used on the process UI thread");
      return success();
    }
    if (!interactive_window_station())
      return failure("Win32 could not open a display; an interactive Windows window station is required (noninteractive service and SSH desktops are unsupported)");
    if (!p.registered) {
      WNDCLASSEXW description{};
      description.cbSize = sizeof description;
      description.lpfnWndProc = &window_proc;
      description.hInstance = GetModuleHandleW(nullptr);
      description.hCursor = LoadCursorW(nullptr, MAKEINTRESOURCEW(32512)); // IDC_ARROW
      description.hbrBackground = reinterpret_cast<HBRUSH>(COLOR_BTNFACE + 1);
      description.hIcon = LoadIconW(description.hInstance, MAKEINTRESOURCEW(1)); // The program's own, if it has one.
      if (!description.hIcon) description.hIcon = LoadIconW(nullptr, MAKEINTRESOURCEW(32512));
      description.lpszClassName = window_class;
      if (!RegisterClassExW(&description) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS)
        return failure("Win32 could not register the window class");
      description.lpszClassName = container_class;
      if (!RegisterClassExW(&description) && GetLastError() != ERROR_CLASS_ALREADY_EXISTS)
        return failure("Win32 could not register the container class");
      p.registered = true;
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

  HWND container_window(const Node &node) const { return node.root ? node.root : node.object; }
  std::int64_t handle_of(HWND window) const {
    auto found = handles.find(window);
    return found == handles.end() ? 0 : found->second;
  }

  bool effective_sensitive(const Node &node) {
    if (!IsWindowEnabled(node.object)) return false;
    for (auto parent = node.parent; parent;) {
      auto *owner = find(parent);
      if (!owner) break;
      if (!IsWindowEnabled(owner->object)) return false;
      parent = owner->parent;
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
      Event event{kind, handle, node->window, 0, {}};
      if (kind == 2) {
        event.text = window_text(node->object);
        if (node->kind == Kind::text_area) event.text = normalize_lines(event.text);
        if (!valid_text(event.text)) { mark_failure(); return; }
      } else if (kind == 3 && node->kind == Kind::menu_check) {
        node->properties["checked"] = event.checked = node->properties["checked"] ? 0 : 1;
        find(node->window)->menus_changed = true;
      } else if (kind == 3) {
        event.checked = SendMessageW(node->object, BM_GETCHECK, 0, 0) == BST_CHECKED ? 1 : 0;
        if (node->kind == Kind::radio) {
          if (!event.checked || node->selected == 1) return; // Clicking the chosen button changes nothing.
          choose_radio(handle, *node);
        }
      } else if (kind == 5) {
        event.value = current_item(*node);
        if (event.value == node->selected) return;
        node->selected = event.value;
      } else if (kind == 6) {
        event.value = SendMessageW(node->object, TBM_GETPOS, 0, 0);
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

  // ---- choices and ranges -------------------------------------------------
  static std::int64_t current_item(const Node &node) {
    return static_cast<int>(SendMessageW(node.object, node.kind == Kind::select ? CB_GETCURSEL : LB_GETCURSEL, 0, 0));
  }
  static void fill_items(Node &node) {
    const bool select = node.kind == Kind::select;
    const auto items = split_items(node.text);
    SendMessageW(node.object, WM_SETREDRAW, FALSE, 0);
    SendMessageW(node.object, select ? CB_RESETCONTENT : LB_RESETCONTENT, 0, 0);
    SendMessageW(node.object, select ? CB_INITSTORAGE : LB_INITSTORAGE, items.size(), static_cast<LPARAM>(node.text.size() * 2));
    for (const auto &item : items)
      SendMessageW(node.object, select ? CB_ADDSTRING : LB_ADDSTRING, 0, reinterpret_cast<LPARAM>(to_wide(item).c_str()));
    if (select && !items.empty()) SendMessageW(node.object, CB_SETCURSEL, 0, 0);
    SendMessageW(node.object, WM_SETREDRAW, TRUE, 0);
    InvalidateRect(node.object, nullptr, TRUE);
    node.selected = current_item(node);
  }
  void choose_radio(std::int64_t handle, Node &chosen) {
    for (auto &[id, node] : nodes) {
      if (node.parent != chosen.parent || node.kind != Kind::radio) continue;
      node.selected = id == handle ? 1 : 0;
      SendMessageW(node.object, BM_SETCHECK, id == handle ? BST_CHECKED : BST_UNCHECKED, 0);
      // Tab reaches the chosen button only; arrow keys move within the group.
      const auto style = GetWindowLongPtrW(node.object, GWL_STYLE);
      SetWindowLongPtrW(node.object, GWL_STYLE, id == handle ? style | WS_TABSTOP : style & ~LONG_PTR(WS_TABSTOP));
    }
  }
  static void apply_range(const Node &node) {
    const bool slider = node.kind == Kind::slider;
    const auto &range = node.range;
    if (slider) {
      SendMessageW(node.object, TBM_SETRANGEMIN, FALSE, static_cast<LPARAM>(range.minimum));
      SendMessageW(node.object, TBM_SETRANGEMAX, FALSE, static_cast<LPARAM>(range.maximum));
      SendMessageW(node.object, TBM_SETPAGESIZE, 0, static_cast<LPARAM>((std::max)(std::int64_t(1), (range.maximum - range.minimum) / 10)));
      SendMessageW(node.object, TBM_SETPOS, TRUE, static_cast<LPARAM>(range.value));
    } else {
      SendMessageW(node.object, PBM_SETRANGE32, static_cast<WPARAM>(range.minimum), static_cast<LPARAM>(range.maximum));
      SendMessageW(node.object, PBM_SETPOS, static_cast<WPARAM>(range.value), 0);
    }
  }

  // ---- menus --------------------------------------------------------------
  // The menu bar is rebuilt before the next event is read when anything changed.
  bool item_enabled(const Node &node) {
    const auto *menu = find(node.parent);
    return !requested(node, "insensitive") && (!menu || !requested(*menu, "insensitive"));
  }
  static ACCEL accelerator(const Shortcut &shortcut, WORD command) {
    ACCEL result{};
    result.fVirt = static_cast<BYTE>(FVIRTKEY | (shortcut.control ? FCONTROL : 0) | (shortcut.shift ? FSHIFT : 0) | (shortcut.alt ? FALT : 0));
    switch (shortcut.key) {
      case Shortcut::erase: result.key = VK_DELETE; break;
      case Shortcut::escape: result.key = VK_ESCAPE; break;
      case Shortcut::left: result.key = VK_LEFT; break;
      case Shortcut::right: result.key = VK_RIGHT; break;
      default:
        const int number = shortcut.function_number();
        result.key = static_cast<WORD>(number ? VK_F1 + number - 1 : shortcut.key);
    }
    result.cmd = command;
    return result;
  }
  void rebuild_menus(std::int64_t handle, Node &window) {
    if (!window.menus_changed) return;
    window.menus_changed = false;
    const HMENU bar = CreateMenu();
    std::vector<ACCEL> keys;
    for (const auto &[menu_id, menu] : nodes) {
      if (menu.kind != Kind::menu || menu.window != handle) continue;
      const HMENU popup = CreatePopupMenu();
      for (auto it = nodes.upper_bound(menu_id); it != nodes.end(); ++it) {
        const auto &node = it->second;
        if (node.parent != menu_id) continue;
        if (node.in_menu) { AppendMenuW(popup, MF_SEPARATOR, 0, nullptr); continue; }
        auto label = plain_label(node.text);
        if (const auto shortcut = parse_shortcut(node.shortcut)) {
          label += L'\t' + to_wide(node.shortcut);
          keys.push_back(accelerator(*shortcut, node.command));
        }
        AppendMenuW(popup, MF_STRING | (item_enabled(node) ? MF_ENABLED : MF_GRAYED) |
                    (requested(node, "checked") ? MF_CHECKED : MF_UNCHECKED), node.command, label.c_str());
      }
      AppendMenuW(bar, MF_POPUP | (requested(menu, "insensitive") ? MF_GRAYED : MF_ENABLED),
                  reinterpret_cast<UINT_PTR>(popup), plain_label(menu.text).c_str());
    }
    const HMENU old = window.menu_bar;
    window.menu_bar = bar;
    SetMenu(window.object, bar);
    if (old) DestroyMenu(old);
    if (window.accelerators) DestroyAcceleratorTable(window.accelerators);
    window.accelerators = keys.empty() ? nullptr : CreateAcceleratorTableW(keys.data(), static_cast<int>(keys.size()));
  }
  void choose_command(std::int64_t window, WORD command) {
    for (const auto &[id, node] : nodes)
      if (node.window == window && node.command == command && command) {
        if (item_enabled(node)) enqueue(id, node.kind == Kind::menu_check ? 3 : 1);
        return;
      }
  }
  bool set_tooltip(Node &window, const Node &node, const std::string &text) {
    if (!common_controls()) return false;
    if (!window.tooltips) {
      window.tooltips = CreateWindowExW(WS_EX_TOPMOST, TOOLTIPS_CLASSW, nullptr, WS_POPUP | TTS_NOPREFIX | TTS_ALWAYSTIP,
          CW_USEDEFAULT, CW_USEDEFAULT, CW_USEDEFAULT, CW_USEDEFAULT, window.object, nullptr, GetModuleHandleW(nullptr), nullptr);
      if (!window.tooltips) return false;
      SendMessageW(window.tooltips, TTM_SETMAXTIPWIDTH, 0, 400);
    }
    auto wide = to_wide(text);
    TTTOOLINFOW info{};
    info.cbSize = TTTOOLINFOW_V1_SIZE; // Accepted by every version of the library.
    info.uFlags = TTF_IDISHWND | TTF_SUBCLASS; info.hwnd = window.object;
    info.uId = reinterpret_cast<UINT_PTR>(node.object); info.lpszText = wide.data();
    SendMessageW(window.tooltips, TTM_DELTOOLW, 0, reinterpret_cast<LPARAM>(&info));
    return text.empty() || SendMessageW(window.tooltips, TTM_ADDTOOLW, 0, reinterpret_cast<LPARAM>(&info));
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
  void finish_dialog(std::int64_t handle) noexcept {
    const auto found = dialogs.find(handle);
    if (found == dialogs.end()) return;
    const auto job = std::move(found->second);
    dialogs.erase(found);
    WaitForSingleObject(job->thread, INFINITE); // It posted its last message already.
    std::string path;
    const bool readable = !job->accepted || to_utf8(job->path, path);
    push(Event{7, handle, job->window, job->accepted && readable ? 1 : 0, std::move(path)}, job->window);
  }
  void discard_dialogs(std::int64_t window) noexcept { // Zero means every window.
    for (auto it = dialogs.begin(); it != dialogs.end();) {
      if (window && it->second->window != window) { ++it; continue; }
      const auto job = std::move(it->second);
      it = dialogs.erase(it);
      job->join();
    }
  }

  // ---- layout -------------------------------------------------------------
  // Win32 provides no natural size and no box/grid, so the provider computes
  // both. Children of a container are its nodes in handle order, which is
  // creation order because handles increase monotonically.
  std::vector<std::int64_t> children_of(std::int64_t handle) {
    std::vector<std::int64_t> result;
    for (const auto &[id, node] : nodes)
      if (node.parent == handle) result.push_back(id);
    return result;
  }
  std::map<std::int64_t, std::vector<std::int64_t>> layout_children_cache;
  std::map<std::int64_t, std::pair<bool, bool>> layout_expansion_cache;
  std::map<std::int64_t, SIZE> layout_natural_cache;
  std::map<std::int64_t, SIZE> layout_content_cache; // Scroll areas only.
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
    const auto id = handle_of(node.object);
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
  static LONG native_pixel(layout::Pixel value) { return static_cast<LONG>(layout::native_extent(value)); }
  SIZE natural(std::int64_t handle) {
    const auto cached = layout_natural_cache.find(handle);
    if (cached != layout_natural_cache.end()) return cached->second;
    auto *node = find(handle);
    if (!node) return SIZE{0, 0};
    SIZE size{0, 0};
    switch (node->kind) {
    case Kind::label: {
      const auto text = measure(to_wide(node->text));
      size = SIZE{text.cx + label_padding_x, text.cy + label_padding_y};
      break;
    }
    case Kind::button: {
      const auto text = measure(to_wide(node->text));
      size = SIZE{text.cx + button_padding_x, text.cy + button_padding_y};
      break;
    }
    case Kind::checkbox: case Kind::radio: {
      const auto text = measure(to_wide(node->text));
      size = SIZE{text.cx + checkbox_box_width + label_padding_x, text.cy + label_padding_y};
      break;
    }
    case Kind::select: {
      LONG widest = 0;
      for (const auto &item : split_items(node->text)) {
        widest = (std::max)(widest, measure(to_wide(item)).cx);
        if (widest > 400) { widest = 400; break; }
      }
      const auto line = static_cast<LONG>(SendMessageW(node->object, CB_GETITEMHEIGHT, static_cast<WPARAM>(-1), 0));
      size = SIZE{static_cast<LONG>(requested(*node, "request_width", (std::max)(LONG(80), widest + GetSystemMetrics(SM_CXVSCROLL) + entry_padding_x + 4))),
                  line + 2 * GetSystemMetrics(SM_CYFIXEDFRAME)};
      break;
    }
    case Kind::list:
      size = SIZE{static_cast<LONG>(requested(*node, "request_width", default_list_width)),
                  static_cast<LONG>(requested(*node, "request_height", default_list_height))};
      break;
    case Kind::slider: case Kind::progress:
      size = SIZE{static_cast<LONG>(requested(*node, "request_width", default_range_width)),
                  static_cast<LONG>(requested(*node, "request_height", node->kind == Kind::slider ? 28 : 18))};
      break;
    case Kind::separator: size = SIZE{2, 2}; break;
    case Kind::password: case Kind::entry: {
      const auto text = measure(to_wide(node->kind == Kind::entry ? node->text : std::string()));
      size = SIZE{(std::max)(static_cast<LONG>(entry_minimum_width), text.cx + entry_padding_x),
                  text.cy + entry_padding_y};
      break;
    }
    case Kind::text_area:
      size = SIZE{static_cast<LONG>(requested(*node, "request_width", default_area_width)),
                  static_cast<LONG>(requested(*node, "request_height", default_area_height))};
      break;
    case Kind::image: {
      const auto extent = image_extent(node->image_width, node->image_height,
                                       requested(*node, "request_width"), requested(*node, "request_height"));
      size = SIZE{static_cast<LONG>(extent.width), static_cast<LONG>(extent.height)};
      break;
    }
    default: {
      const auto kids = layout_children(handle);
      const auto spacing = static_cast<LONG>(property(*node, "spacing"));
      if (node->kind == Kind::grid) {
        std::vector<layout::Item> columns, rows;
        for (auto id : kids) {
          const auto &child = nodes.at(id);
          const auto wanted = natural(id);
          columns.push_back({child.placement.column, child.placement.columns,
                            static_cast<layout::Pixel>(wanted.cx), expands(child, "hexpand")});
          rows.push_back({child.placement.row, child.placement.rows,
                         static_cast<layout::Pixel>(wanted.cy), expands(child, "vexpand")});
        }
        size.cx = native_pixel(layout::arrange(columns, spacing).natural);
        size.cy = native_pixel(layout::arrange(rows, spacing).natural);
      } else {
        const bool vertical = node->kind != Kind::row;
        for (auto id : kids) {
          const auto wanted = natural(id);
          if (vertical) { size.cx = (std::max)(size.cx, wanted.cx); size.cy = native_pixel(layout::Pixel(size.cy) + wanted.cy); }
          else { size.cy = (std::max)(size.cy, wanted.cy); size.cx = native_pixel(layout::Pixel(size.cx) + wanted.cx); }
        }
        if (!kids.empty()) {
          const auto gaps = spacing * static_cast<LONG>(kids.size() - 1);
          if (vertical) size.cy = native_pixel(layout::Pixel(size.cy) + gaps); else size.cx = native_pixel(layout::Pixel(size.cx) + gaps);
        }
      }
      if (node->kind == Kind::scroll) {
        layout_content_cache.emplace(handle, size);
        const auto bar = layout::Pixel(GetSystemMetrics(SM_CXVSCROLL));
        size.cx = (std::max)(native_pixel(layout::Pixel(size.cx) + bar), static_cast<LONG>(requested(*node, "request_width")));
        size.cy = static_cast<LONG>(requested(*node, "request_height", default_scroll_height));
      }
      break;
    }
    }
    if (node->kind != Kind::window) {
      size.cx = native_pixel(layout::Pixel(size.cx) + property(*node, "margin_start") + property(*node, "margin_end"));
      size.cy = native_pixel(layout::Pixel(size.cy) + property(*node, "margin_top") + property(*node, "margin_bottom"));
    }
    layout_natural_cache.emplace(handle, size);
    return size;
  }
  void place_one(std::int64_t handle, RECT area, std::vector<std::pair<std::int64_t, RECT>> &pending) {
    auto *node = find(handle);
    if (!node) return;
    if (node->kind != Kind::window) {
      area.left = native_pixel(layout::Pixel(area.left) + property(*node, "margin_start"));
      area.right -= static_cast<LONG>(property(*node, "margin_end"));
      area.top = native_pixel(layout::Pixel(area.top) + property(*node, "margin_top"));
      area.bottom -= static_cast<LONG>(property(*node, "margin_bottom"));
      if (area.right < area.left) area.right = area.left;
      if (area.bottom < area.top) area.bottom = area.top;
      node->allocation = area;
      // A drop-down's height includes the list it opens.
      SetWindowPos(node->object, nullptr, area.left, area.top, area.right - area.left,
                   area.bottom - area.top + (node->kind == Kind::select ? 240 : 0), SWP_NOZORDER | SWP_NOACTIVATE);
      // The picture is scaled to the whole area, so a resize repaints all of it.
      if (node->kind == Kind::image) InvalidateRect(node->object, nullptr, TRUE);
    } else {
      node->allocation = area;
    }
    if (!container(node->kind)) return;

    // Containers lay out in their own client coordinates.
    RECT inner{0, 0, area.right - area.left, area.bottom - area.top};
    if (node->kind == Kind::window) {
      inner.left += static_cast<LONG>(property(*node, "margin_start"));
      inner.right -= static_cast<LONG>(property(*node, "margin_end"));
      inner.top += static_cast<LONG>(property(*node, "margin_top"));
      inner.bottom -= static_cast<LONG>(property(*node, "margin_bottom"));
      if (node->root)
        SetWindowPos(node->root, nullptr, 0, 0, area.right - area.left, area.bottom - area.top,
                     SWP_NOZORDER | SWP_NOACTIVATE);
    }
    if (node->kind == Kind::scroll) {
      const auto content = layout_content_cache.find(handle);
      const LONG height = content == layout_content_cache.end() ? 0 : content->second.cy;
      const bool overflow = height > inner.bottom;
      const LONG page = inner.bottom;
      node->scroll_max = overflow ? height - page : 0;
      node->scroll_y = (std::min)(node->scroll_y, node->scroll_max);
      SCROLLINFO info{};
      info.cbSize = sizeof info; info.fMask = SIF_ALL;
      info.nMax = overflow ? height - 1 : 0;
      info.nPage = static_cast<UINT>(overflow ? page : 1); info.nPos = static_cast<int>(node->scroll_y);
      SetScrollInfo(node->object, SB_VERT, &info, TRUE);
      if (overflow) inner.right -= GetSystemMetrics(SM_CXVSCROLL);
      inner.right = (std::max)(inner.right, LONG(0));
      inner.bottom = (std::max)(inner.bottom, height);
      SetWindowPos(node->root, nullptr, 0, -static_cast<int>(node->scroll_y), inner.right, inner.bottom,
                   SWP_NOZORDER | SWP_NOACTIVATE);
    }
    if (inner.right < inner.left) inner.right = inner.left;
    if (inner.bottom < inner.top) inner.bottom = inner.top;

    const auto kids = layout_children(handle);
    if (kids.empty()) return;
    const auto spacing = static_cast<LONG>(property(*node, "spacing"));

    if (node->kind == Kind::grid) {
      std::vector<layout::Item> columns, rows;
      for (auto id : kids) {
        const auto &child = nodes.at(id);
        const auto wanted = natural(id);
        columns.push_back({child.placement.column, child.placement.columns,
                          static_cast<layout::Pixel>(wanted.cx), expands(child, "hexpand")});
        rows.push_back({child.placement.row, child.placement.rows,
                       static_cast<layout::Pixel>(wanted.cy), expands(child, "vexpand")});
      }
      const auto horizontal = layout::arrange(columns, static_cast<layout::Pixel>(spacing),
          static_cast<layout::Pixel>(inner.right - inner.left));
      const auto vertical = layout::arrange(rows, static_cast<layout::Pixel>(spacing),
          static_cast<layout::Pixel>(inner.bottom - inner.top));
      for (auto id : kids) {
        const auto &child = nodes.at(id);
        const auto left = inner.left + horizontal.positions.at(static_cast<std::size_t>(child.placement.column));
        const auto top = inner.top + vertical.positions.at(static_cast<std::size_t>(child.placement.row));
        const auto width = horizontal.extent(child.placement.column, child.placement.columns);
        const auto height = vertical.extent(child.placement.row, child.placement.rows);
        pending.emplace_back(id, RECT{native_pixel(left), native_pixel(top),
                       native_pixel(left + width), native_pixel(top + height)});
      }
      return;
    }

    const bool vertical = node->kind != Kind::row;
    std::vector<layout::Item> items;
    for (auto id : kids) {
      const auto &child = nodes.at(id);
      const auto wanted = natural(id);
      items.push_back({static_cast<std::int64_t>(items.size()), 1,
          static_cast<layout::Pixel>(vertical ? wanted.cy : wanted.cx),
          expands(child, vertical ? "vexpand" : "hexpand")});
    }
    const auto axis = layout::arrange(items, static_cast<layout::Pixel>(spacing),
        static_cast<layout::Pixel>(vertical ? inner.bottom - inner.top : inner.right - inner.left));
    for (std::size_t index = 0; index < kids.size(); ++index) {
      const auto offset = axis.positions[index], length = axis.sizes[index];
      const RECT target = vertical
          ? RECT{inner.left, native_pixel(inner.top + offset), inner.right, native_pixel(inner.top + offset + length)}
          : RECT{native_pixel(inner.left + offset), inner.top, native_pixel(inner.left + offset + length), inner.bottom};
      pending.emplace_back(kids[index], target);
    }
  }
  void place(std::int64_t handle, RECT area) {
    std::vector<std::pair<std::int64_t, RECT>> pending{{handle, area}};
    while (!pending.empty()) {
      const auto next = pending.back(); pending.pop_back();
      place_one(next.first, next.second, pending);
    }
  }
  void measure_layout(std::int64_t window) {
    layout_children_cache.clear(); layout_expansion_cache.clear(); layout_natural_cache.clear(); layout_content_cache.clear();
    for (const auto &[id, node] : nodes)
      if (node.window == window && node.parent && !node.in_menu && !menu_entry(node.kind) && layout_visible(node)) layout_children_cache[node.parent].push_back(id);
    // Handles increase at creation and a parent must already exist. Reverse
    // order therefore measures each descendant before its parent, without
    // recursive expansion/measurement or stack growth for deeply nested UI.
    for (auto it = nodes.rbegin(); it != nodes.rend(); ++it) {
      const auto &[id, node] = *it;
      if (node.window != window || node.in_menu || menu_entry(node.kind)) continue;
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
    RECT client{};
    if (!GetClientRect(node->object, &client) || (client.right == 0 && client.bottom == 0))
      client = RECT{0, 0, static_cast<LONG>(property(*node, "width", 1)),
                    static_cast<LONG>(property(*node, "height", 1))};
    place(window, client);
  }

  std::int64_t scroll_position(const Node &node) const { return node.scroll_y; }
  void scroll_to(Node &node, std::int64_t offset) {
    offset = (std::max)(std::int64_t(0), (std::min)(offset, node.scroll_max));
    if (offset == node.scroll_y) return;
    node.scroll_y = offset;
    SCROLLINFO info{};
    info.cbSize = sizeof info; info.fMask = SIF_POS; info.nPos = static_cast<int>(offset);
    SetScrollInfo(node.object, SB_VERT, &info, TRUE);
    SetWindowPos(node.root, nullptr, 0, -static_cast<int>(offset), 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE);
  }
  // Keyboard navigation must not move focus to a control scrolled out of view.
  void reveal(std::int64_t handle) {
    const auto *target = find(handle);
    if (!target) return;
    for (auto parent = target->parent; parent;) {
      auto *area = find(parent);
      if (!area) return;
      if (area->kind == Kind::scroll) {
        RECT bounds{};
        GetClientRect(target->object, &bounds);
        MapWindowPoints(target->object, area->root, reinterpret_cast<POINT *>(&bounds), 2);
        const auto page = static_cast<std::int64_t>(area->allocation.bottom - area->allocation.top);
        if (bounds.top < area->scroll_y || bounds.bottom - bounds.top > page) scroll_to(*area, bounds.top);
        else if (bounds.bottom > area->scroll_y + page) scroll_to(*area, bounds.bottom - page);
      }
      parent = area->parent;
    }
  }
  static LONG scroll_line() { return measure(L"Ag").cy + label_padding_y; }
  void scroll_command(Node &node, WORD command) {
    const auto page = (std::max)(std::int64_t(1), std::int64_t(node.allocation.bottom - node.allocation.top));
    switch (command) {
    case SB_LINEUP: scroll_to(node, node.scroll_y - scroll_line()); break;
    case SB_LINEDOWN: scroll_to(node, node.scroll_y + scroll_line()); break;
    case SB_PAGEUP: scroll_to(node, node.scroll_y - page); break;
    case SB_PAGEDOWN: scroll_to(node, node.scroll_y + page); break;
    case SB_TOP: scroll_to(node, 0); break;
    case SB_BOTTOM: scroll_to(node, node.scroll_max); break;
    case SB_THUMBTRACK: case SB_THUMBPOSITION: {
      // The message carries only 16 bits of the position.
      SCROLLINFO info{};
      info.cbSize = sizeof info; info.fMask = SIF_TRACKPOS;
      if (GetScrollInfo(node.object, SB_VERT, &info)) scroll_to(node, info.nTrackPos);
      break;
    }
    default: break;
    }
  }
  static void paint_image(const Node &node) {
    PAINTSTRUCT paint{};
    const HDC target = BeginPaint(node.object, &paint);
    if (target && node.bitmap) {
      RECT client{};
      GetClientRect(node.object, &client);
      const auto frame = image_frame(node.image_width, node.image_height, client.right, client.bottom);
      if (const HDC memory = CreateCompatibleDC(target)) {
        const HGDIOBJ previous = SelectObject(memory, node.bitmap);
        SetStretchBltMode(target, HALFTONE);
        SetBrushOrgEx(target, 0, 0, nullptr);
        StretchBlt(target, static_cast<int>(frame.x + 0.5), static_cast<int>(frame.y + 0.5),
                   static_cast<int>(frame.width + 0.5), static_cast<int>(frame.height + 0.5), memory, 0, 0,
                   static_cast<int>(node.image_width), static_cast<int>(node.image_height), SRCCOPY);
        SelectObject(memory, previous);
        DeleteDC(memory);
      }
    }
    EndPaint(node.object, &paint);
  }
  // Drops what a node holds besides its window.
  void release(Node &node) noexcept {
    text_bytes -= node.text.size();
    image_pixels -= node.image_width * node.image_height;
    if (node.bitmap) DeleteObject(node.bitmap);
    node.bitmap = nullptr;
    if (node.accelerators) DestroyAcceleratorTable(node.accelerators);
    node.accelerators = nullptr; // Its window destroys the menu bar.
  }

  // WM_COMMAND is delivered to a control's immediate parent, so windows and
  // containers share this procedure and each services its own children.
  // These are members for the same reason the GTK provider's callbacks are:
  // Context::Impl is private, so a free function cannot name it.
  static LRESULT CALLBACK window_proc(HWND window, UINT message, WPARAM first, LPARAM second) {
    auto *impl = reinterpret_cast<Impl *>(GetWindowLongPtrW(window, GWLP_USERDATA));
    if (impl && impl->active.load() && !impl->tearing_down) {
      switch (message) {
      case WM_COMMAND: {
        const auto control = reinterpret_cast<HWND>(second);
        const auto notification = HIWORD(first);
        if (!control) { // From the menu bar, or one of its shortcuts.
          impl->choose_command(impl->handle_of(window), LOWORD(first));
          return 0;
        }
        const auto handle = impl->handle_of(control);
        if (handle) {
          auto *node = impl->find(handle);
          if (node) {
            if (notification == BN_CLICKED && node->kind == Kind::button) impl->enqueue(handle, 1);
            else if (notification == BN_CLICKED && (node->kind == Kind::checkbox || node->kind == Kind::radio)) impl->enqueue(handle, 3);
            else if (notification == EN_CHANGE && (text_entry(node->kind) || node->kind == Kind::text_area)) impl->enqueue(handle, 2);
            else if (notification == CBN_SELCHANGE && has_items(node->kind)) impl->enqueue(handle, 5); // Also LBN_SELCHANGE.
          }
        }
        return 0;
      }
      case WM_CLOSE: {
        // Matrix decides when to close; Win32 must not destroy a live handle.
        const auto handle = impl->handle_of(window);
        if (auto *node = impl->find(handle)) {
          // A multi-line EDIT control can post WM_CLOSE to its parent, which
          // is a layout container here and not a request to close the window.
          if (node->kind == Kind::window && window == node->object) impl->enqueue(handle, 4);
          return 0;
        }
        break;
      }
      case WM_HSCROLL: {
        const auto handle = second ? impl->handle_of(reinterpret_cast<HWND>(second)) : 0;
        const auto *node = impl->find(handle);
        if (node && node->kind == Kind::slider) { impl->enqueue(handle, 6); return 0; }
        break;
      }
      case dialog_finished: impl->finish_dialog(static_cast<std::int64_t>(second)); return 0;
      case WM_VSCROLL: {
        auto *node = impl->find(impl->handle_of(window));
        if (node && node->kind == Kind::scroll && window == node->object && !second) {
          impl->scroll_command(*node, LOWORD(first));
          return 0;
        }
        break;
      }
      case WM_MOUSEWHEEL: {
        // DefWindowProc passes the wheel to the parent, so an area which has
        // nothing to scroll leaves the message to an enclosing one.
        auto *node = impl->find(impl->handle_of(window));
        if (node && node->kind == Kind::scroll && node->scroll_max) {
          UINT lines = 3;
          SystemParametersInfoW(SPI_GETWHEELSCROLLLINES, 0, &lines, 0);
          const std::int64_t step = lines == WHEEL_PAGESCROLL ? node->allocation.bottom - node->allocation.top
                                                              : std::int64_t(lines) * scroll_line();
          impl->scroll_to(*node, node->scroll_y - GET_WHEEL_DELTA_WPARAM(first) * step / WHEEL_DELTA);
          return 0;
        }
        break;
      }
      case WM_PAINT: {
        auto *node = impl->find(impl->handle_of(window));
        if (node && node->kind == Kind::image) { paint_image(*node); return 0; }
        break;
      }
      case WM_SIZE: {
        const auto handle = impl->handle_of(window);
        if (handle) {
          auto *node = impl->find(handle);
          // Only the top level relayouts. The root container maps to the same
          // handle, and laying out resizes it, so reacting here too would
          // re-enter relayout without end.
          if (node && node->kind == Kind::window && window == node->object) {
            const bool minimized = first == SIZE_MINIMIZED;
            if (minimized != node->minimized) { node->minimized = minimized; impl->enqueue(handle, minimized ? 9 : 10); }
            if (!minimized) impl->relayout(handle);
          }
        }
        break;
      }
      case WM_SETFOCUS: {
        const auto handle = impl->handle_of(window);
        if (handle) {
          auto *node = impl->find(handle);
          if (node && node->kind != Kind::window) impl->focus_targets[node->window] = handle;
        }
        break;
      }
      default: break;
      }
    }
    return DefWindowProcW(window, message, first, second);
  }

  // Controls are standard classes, so their notifications already reach the
  // parent; only focus tracking needs the control's own messages.
  static LRESULT CALLBACK control_proc(HWND control, UINT message, WPARAM first, LPARAM second) {
    const auto original = reinterpret_cast<WNDPROC>(GetWindowLongPtrW(control, GWLP_USERDATA));
    if (message == WM_SETFOCUS) {
      const HWND parent = GetParent(control);
      if (parent)
        if (auto *impl = reinterpret_cast<Impl *>(GetWindowLongPtrW(parent, GWLP_USERDATA)))
          if (impl->active.load() && !impl->tearing_down) {
            const auto handle = impl->handle_of(control);
            if (handle)
              if (auto *node = impl->find(handle)) {
                impl->focus_targets[node->window] = handle;
                impl->reveal(handle);
              }
          }
    }
    if (message == WM_GETDLGCODE && original && second) {
      // A multi-line EDIT control claims every key. Leave Tab and Escape to
      // the dialog manager so keyboard focus can always leave it.
      const auto *key = reinterpret_cast<const MSG *>(second);
      if (key->message == WM_KEYDOWN && (key->wParam == VK_TAB || key->wParam == VK_ESCAPE))
        return CallWindowProcW(original, control, message, first, second) & ~LRESULT(DLGC_WANTALLKEYS | DLGC_WANTTAB);
    }
    return original ? CallWindowProcW(original, control, message, first, second)
                    : DefWindowProcW(control, message, first, second);
  }

  void dispose() noexcept {
    active.store(false);
    discard_dialogs(0);
    tearing_down = true;
    for (auto &[id, node] : nodes)
      if (node.kind == Kind::window && node.object) {
        SetWindowLongPtrW(node.object, GWLP_USERDATA, 0);
        DestroyWindow(node.object);
      }
    for (auto &[id, node] : nodes) release(node);
    nodes.clear(); handles.clear(); focus_targets.clear();
    events.clear(); snapshots.clear();
    event_bytes = snapshot_bytes = text_bytes = 0; image_pixels = 0;
    tearing_down = false;
  }
};

namespace {

bool keyboard_message(UINT message) {
  return message == WM_KEYDOWN || message == WM_KEYUP || message == WM_CHAR ||
         message == WM_SYSKEYDOWN || message == WM_SYSKEYUP || message == WM_SYSCHAR ||
         message == WM_DEADCHAR || message == WM_SYSDEADCHAR;
}

bool focusable(Kind kind) {
  return labeled(kind) || text_entry(kind) || has_items(kind) || kind == Kind::text_area || kind == Kind::slider;
}

} // namespace

// The Windows provider is part of the operating system, so unlike the optional
// GTK provider there is nothing to locate or verify. Reporting availability
// must still not open a display.
bool available() noexcept { return true; }

Context::Context() : impl_(std::make_shared<Impl>()) {}
Context::~Context() { clear(); }
void Context::clear() noexcept {
  if (!impl_) return;
  auto old = std::move(impl_);
  old->active.store(false);
  if (old->owner == std::this_thread::get_id()) old->dispose();
  else if (!old->nodes.empty()) {
    try { std::lock_guard<std::mutex> lock(Impl::deferred_mutex()); Impl::deferred().push_back(std::move(old)); }
    catch (...) { /* Windows owns the HWNDs; a failed defer may leak them but never frees context data twice. */ }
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

  // Creation remains hidden: WS_VISIBLE is set only by visible=1.
  RECT frame{0, 0, static_cast<LONG>(width), static_cast<LONG>(height)};
  AdjustWindowRectEx(&frame, WS_OVERLAPPEDWINDOW, FALSE, 0);
  node.object = CreateWindowExW(0, window_class, to_wide(title).c_str(), WS_OVERLAPPEDWINDOW,
                                CW_USEDEFAULT, CW_USEDEFAULT, frame.right - frame.left,
                                frame.bottom - frame.top, nullptr, nullptr,
                                GetModuleHandleW(nullptr), nullptr);
  if (!node.object) return failure("Win32 could not create a window");
  node.root = CreateWindowExW(WS_EX_CONTROLPARENT, container_class, L"",
                              WS_CHILD | WS_VISIBLE | WS_CLIPCHILDREN,
                              0, 0, static_cast<int>(width), static_cast<int>(height), node.object,
                              nullptr, GetModuleHandleW(nullptr), nullptr);
  if (!node.root) {
    DestroyWindow(node.object);
    return failure("Win32 could not create the root layout");
  }
  try {
    const HWND object = node.object, root = node.root;
    impl_->nodes.emplace(handle, std::move(node));
    impl_->handles.emplace(object, handle);
    impl_->handles.emplace(root, handle);
    SetWindowLongPtrW(object, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(impl_.get()));
    SetWindowLongPtrW(root, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(impl_.get()));
    impl_->text_bytes += title.size();
    impl_->relayout(handle);
  } catch (...) {
    auto found = impl_->nodes.find(handle);
    HWND object = found == impl_->nodes.end() ? node.object : found->second.object;
    if (found != impl_->nodes.end()) {
      impl_->handles.erase(found->second.object);
      impl_->handles.erase(found->second.root);
      impl_->nodes.erase(found);
    }
    if (object) { SetWindowLongPtrW(object, GWLP_USERDATA, 0); DestroyWindow(object); }
    return failure("window allocation failed");
  }
  return success(handle);
}

Result Context::widget(const std::string &kind, std::int64_t parent, const std::string &supplied) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  if (!valid_text(supplied)) return failure(text_error);
  Kind named;
  if (!kind_named(kind, named)) return failure(kind_error);
  if (named == Kind::free_area) return failure("free area placement is unavailable on Windows");
  const std::string label = named == Kind::text_area || has_items(named) ? normalize_lines(supplied) : supplied;
  if (label.size() > max_event_text_bytes - impl_->text_bytes) return failure("stored text limit exceeded (16 MiB per context)");
  if (auto result = check_content(named, label); !result) return result;
  auto *owner = impl_->find(parent);
  if (!owner) return Impl::bad_handle();
  if (auto result = check_parent(named, owner->kind); !result) return result;
  if (impl_->nodes.size() >= max_widgets) return failure("widget limit exceeded (4096 per context)");

  Impl::Node node; node.parent = parent; node.window = owner->window; node.text = label;
  const HWND host = impl_->container_window(*owner);
  if (owner->kind == Kind::menu || named == Kind::menu) {
    // Menu entries are not windows. The window's menu bar is built from them.
    const auto handle = fresh_handle();
    if (!handle) return failure("handle space exhausted");
    auto &window = impl_->nodes.at(owner->window);
    node.kind = named; node.in_menu = named == Kind::separator;
    if (named == Kind::menu_item || named == Kind::menu_check) {
      if (window.last_command == 0xefff) return failure("a window creates at most 61184 menu items"); // Above are system commands.
      node.command = ++window.last_command;
    }
    try { impl_->nodes.emplace(handle, std::move(node)); } catch (...) { return failure("widget allocation failed"); }
    impl_->text_bytes += label.size();
    window.menus_changed = true;
    return success(handle);
  }
  const auto wide = labeled(named) ? plain_label(label) : to_wide(label);
  const DWORD common = WS_CHILD | WS_VISIBLE;
  const HINSTANCE instance = GetModuleHandleW(nullptr);
  if (kind == "column" || kind == "row") {
    node.kind = kind == "column" ? Kind::column : Kind::row;
    node.object = CreateWindowExW(WS_EX_CONTROLPARENT, container_class, L"",
                                  common | WS_CLIPCHILDREN, 0, 0, 0, 0, host, nullptr, instance, nullptr);
  } else if (kind == "grid") {
    node.kind = Kind::grid;
    node.object = CreateWindowExW(WS_EX_CONTROLPARENT, container_class, L"",
                                  common | WS_CLIPCHILDREN, 0, 0, 0, 0, host, nullptr, instance, nullptr);
  } else if (kind == "label") {
    node.kind = Kind::label;
    node.object = CreateWindowExW(0, L"STATIC", wide.c_str(), common | SS_LEFT | SS_NOPREFIX, 0, 0, 0, 0, host, nullptr, instance, nullptr);
  } else if (kind == "button") {
    node.kind = Kind::button;
    node.object = CreateWindowExW(0, L"BUTTON", wide.c_str(), common | BS_PUSHBUTTON | WS_TABSTOP, 0, 0, 0, 0, host, nullptr, instance, nullptr);
  } else if (kind == "entry") {
    node.kind = Kind::entry;
    node.object = CreateWindowExW(WS_EX_CLIENTEDGE, L"EDIT", wide.c_str(),
                                  common | ES_LEFT | ES_AUTOHSCROLL | WS_TABSTOP, 0, 0, 0, 0, host, nullptr, instance, nullptr);
  } else if (kind == "checkbox") {
    node.kind = Kind::checkbox;
    node.object = CreateWindowExW(0, L"BUTTON", wide.c_str(), common | BS_AUTOCHECKBOX | WS_TABSTOP, 0, 0, 0, 0, host, nullptr, instance, nullptr);
  } else if (kind == "text_area") {
    node.kind = Kind::text_area;
    node.object = CreateWindowExW(WS_EX_CLIENTEDGE, L"EDIT", L"",
                                  common | ES_LEFT | ES_MULTILINE | ES_AUTOVSCROLL | ES_WANTRETURN | WS_VSCROLL | WS_TABSTOP,
                                  0, 0, 0, 0, host, nullptr, instance, nullptr);
  } else if (kind == "scroll") {
    node.kind = Kind::scroll;
    node.object = CreateWindowExW(WS_EX_CONTROLPARENT, container_class, L"", common | WS_CLIPCHILDREN | WS_VSCROLL,
                                  0, 0, 0, 0, host, nullptr, instance, nullptr);
    if (node.object)
      node.root = CreateWindowExW(WS_EX_CONTROLPARENT, container_class, L"", common | WS_CLIPCHILDREN,
                                  0, 0, 0, 0, node.object, nullptr, instance, nullptr);
    if (node.object && !node.root) { DestroyWindow(node.object); node.object = nullptr; }
  } else if (kind == "image") {
    node.kind = Kind::image;
    node.object = CreateWindowExW(0, container_class, wide.c_str(), common, 0, 0, 0, 0, host, nullptr, instance, nullptr);
  } else {
    node.kind = named;
    const wchar_t *name = nullptr;
    DWORD style = common, extended = 0;
    switch (named) {
    case Kind::password: name = L"EDIT"; extended = WS_EX_CLIENTEDGE; style |= ES_LEFT | ES_AUTOHSCROLL | ES_PASSWORD | WS_TABSTOP; break;
    case Kind::radio: name = L"BUTTON"; style |= BS_AUTORADIOBUTTON | WS_TABSTOP; break;
    case Kind::select: name = L"COMBOBOX"; style |= CBS_DROPDOWNLIST | WS_VSCROLL | WS_TABSTOP; break;
    case Kind::list: name = L"LISTBOX"; extended = WS_EX_CLIENTEDGE; style |= LBS_NOTIFY | LBS_NOINTEGRALHEIGHT | WS_VSCROLL | WS_TABSTOP; break;
    case Kind::slider: name = TRACKBAR_CLASSW; style |= TBS_HORZ | TBS_NOTICKS | WS_TABSTOP; break;
    case Kind::progress: name = PROGRESS_CLASSW; break;
    default: name = L"STATIC"; style |= owner->kind == Kind::row ? SS_ETCHEDVERT : SS_ETCHEDHORZ; break;
    }
    if (has_range(named) && !common_controls()) return failure("the Windows common controls library is unavailable");
    node.object = CreateWindowExW(extended, name, has_items(named) ? L"" : wide.c_str(), style, 0, 0, 0, 0, host, nullptr, instance, nullptr);
  }
  if (!node.object) return failure("Win32 could not create the widget");

  const auto handle = fresh_handle();
  if (!handle) { DestroyWindow(node.object); return failure("handle space exhausted"); }
  try {
    SendMessageW(node.object, WM_SETFONT, reinterpret_cast<WPARAM>(platform().message_font()), TRUE);
    if (has_items(node.kind)) Impl::fill_items(node);
    if (has_range(node.kind)) Impl::apply_range(node);
    if (node.kind == Kind::radio) SendMessageW(node.object, BM_SETDONTCLICK, TRUE, 0); // Focus alone is not a choice.
    if (text_entry(node.kind)) SendMessageW(node.object, EM_SETLIMITTEXT, max_entry_characters, 0);
    if (node.kind == Kind::text_area) {
      SendMessageW(node.object, EM_SETLIMITTEXT, max_area_characters, 0);
      SetWindowTextW(node.object, area_wide(label).c_str());
    }
    if (owner->kind == Kind::grid) {
      std::vector<std::pair<std::int64_t, std::int64_t>> occupied;
      for (const auto &[id, sibling] : impl_->nodes)
        if (sibling.parent == parent && sibling.placement.column == 0)
          occupied.emplace_back(sibling.placement.row, sibling.placement.row + sibling.placement.rows);
      std::sort(occupied.begin(), occupied.end());
      for (const auto &[start, end] : occupied) {
        if (node.placement.row < start) break;
        node.placement.row = (std::max)(node.placement.row, end);
      }
      if (node.placement.row > 65535) { DestroyWindow(node.object); return failure("grid row limit exceeded"); }
    }
    const HWND object = node.object, content = node.root;
    const bool track_focus = focusable(node.kind);
    const bool is_container = container(node.kind) || node.kind == Kind::image;
    impl_->nodes.emplace(handle, std::move(node));
    impl_->handles.emplace(object, handle);
    // A control's WM_COMMAND is delivered to its immediate parent, which for
    // anything inside a row, column or grid is that container rather than the
    // window. Without the context here those notifications are dropped.
    if (is_container) SetWindowLongPtrW(object, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(impl_.get()));
    if (content) {
      impl_->handles.emplace(content, handle);
      SetWindowLongPtrW(content, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(impl_.get()));
    }
    if (track_focus) {
      // Keep the original procedure in the control's user data; the provider
      // only needs WM_SETFOCUS, and every other message stays untouched.
      const auto original = GetWindowLongPtrW(object, GWLP_WNDPROC);
      SetWindowLongPtrW(object, GWLP_USERDATA, original);
      SetWindowLongPtrW(object, GWLP_WNDPROC, reinterpret_cast<LONG_PTR>(&Impl::control_proc));
    }
    impl_->text_bytes += label.size();
    impl_->relayout(impl_->nodes.at(handle).window);
  } catch (...) {
    auto found = impl_->nodes.find(handle);
    if (found != impl_->nodes.end()) {
      impl_->handles.erase(found->second.object);
      if (found->second.root) impl_->handles.erase(found->second.root);
      DestroyWindow(found->second.object);
      impl_->nodes.erase(found);
    } else DestroyWindow(node.object);
    return failure("widget allocation failed");
  }
  return success(handle);
}

Result Context::place_widget(std::int64_t, std::int64_t, std::int64_t, std::int64_t,
                             std::int64_t, std::int64_t) {
  return failure("free area placement is unavailable on Windows");
}
Result Context::raise_widget(std::int64_t) { return failure("free area placement is unavailable on Windows"); }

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
  const std::string text = node->kind == Kind::text_area || has_items(node->kind) ? normalize_lines(supplied) : supplied;
  if (container(node->kind) && node->kind != Kind::window) return failure("container does not have a text property");
  if (auto result = check_content(node->kind, text); !result) return result;
  if (text.size() > max_event_text_bytes - (impl_->text_bytes - node->text.size())) return failure("stored text limit exceeded (16 MiB per context)");
  std::string copy = text;
  const bool stored = has_items(node->kind) || node->in_menu || menu_entry(node->kind);
  const auto wide = node->kind == Kind::text_area ? area_wide(copy) : labeled(node->kind) ? plain_label(copy) : to_wide(copy);
  // Programmatic writes must not raise a change event.
  ++node->suppress;
  const BOOL changed = stored || SetWindowTextW(node->object, wide.c_str());
  --node->suppress;
  if (!changed) return failure("Win32 could not set the widget text");
  impl_->text_bytes = impl_->text_bytes - node->text.size() + copy.size();
  node->text = std::move(copy);
  if (has_items(node->kind)) { ++node->suppress; Impl::fill_items(*node); --node->suppress; }
  if (stored && !has_items(node->kind)) { impl_->nodes.at(node->window).menus_changed = true; return success(); }
  if (node->kind != Kind::window) impl_->relayout(node->window);
  return success();
}

Result Context::read_text(std::int64_t handle) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (container(node->kind) && node->kind != Kind::window) return failure("container does not have a text property");
  Result result;
  if (text_entry(node->kind) || node->kind == Kind::text_area) {
    const int length = GetWindowTextLengthW(node->object);
    std::wstring wide(static_cast<std::size_t>(length < 0 ? 0 : length) + 1, L'\0');
    const int copied = GetWindowTextW(node->object, wide.data(), length + 1);
    wide.resize(copied < 0 ? 0 : static_cast<std::size_t>(copied));
    if (!to_utf8(wide, result.text)) return failure("Win32 returned invalid text");
    if (node->kind == Kind::text_area) result.text = normalize_lines(result.text);
  } else result.text = node->text;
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
  const HBITMAP bitmap = decode_image(file.bytes, file.width, file.height);
  if (!bitmap) return failure("image file could not be decoded");
  if (node->bitmap) DeleteObject(node->bitmap);
  node->bitmap = bitmap;
  node->image_width = file.width; node->image_height = file.height;
  impl_->image_pixels = retained + file.width * file.height;
  impl_->relayout(node->window);
  InvalidateRect(node->object, nullptr, TRUE);
  return success();
}

Result Context::set_string(std::int64_t handle, const std::string &property, const std::string &text) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  if (!valid_text(text)) return failure(text_error);
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (node->in_menu) return failure(menu_property_error);
  if (auto result = check_string(node->kind, property, text); !result) return result;
  auto &window = impl_->nodes.at(node->window);
  if (property == "tooltip") {
    if (!impl_->set_tooltip(window, *node, text)) return failure("Win32 could not set the tooltip");
  } else if (property == "placeholder") {
    // Shown by the themed controls that an application manifest selects.
    SendMessageW(node->object, 0x1501 /* EM_SETCUEBANNER */, TRUE, reinterpret_cast<LPARAM>(to_wide(text).c_str()));
  } else {
    for (const auto &[id, other] : impl_->nodes)
      if (!text.empty() && id != handle && other.window == node->window && other.shortcut == text) return failure(shortcut_used_error);
    node->shortcut = text;
    window.menus_changed = true;
  }
  return success();
}

Result Context::dialog(std::int64_t window, const std::string &kind, const std::string &title, const std::string &detail) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  DialogRequest request;
  if (auto result = check_dialog(kind, title, detail, request); !result) return result;
  if (node->kind != Kind::window || !IsWindowVisible(node->object) ||
      std::any_of(impl_->dialogs.begin(), impl_->dialogs.end(), [&](const auto &item) { return item.second->window == window; }))
    return failure(dialog_window_error);
  const auto handle = fresh_handle(); if (!handle) return failure("handle space exhausted");
  try {
    auto job = std::make_unique<DialogJob>();
    job->request = std::move(request); job->owner = node->object; job->handle = handle; job->window = window;
    auto *started = job.get();
    impl_->dialogs.emplace(handle, std::move(job));
    started->thread = CreateThread(nullptr, 0, &DialogJob::run, started, 0, &started->thread_id);
    if (!started->thread) { impl_->dialogs.erase(handle); return failure("Win32 could not create the dialog"); }
  } catch (...) { impl_->dialogs.erase(handle); return failure("dialog allocation failed"); }
  return success(handle);
}
Result Context::dismiss_dialog(std::int64_t dialog) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  const auto found = impl_->dialogs.find(dialog);
  if (found == impl_->dialogs.end()) return failure(dialog_handle_error);
  found->second->join();
  impl_->finish_dialog(dialog); // Its posted message then finds nothing to do.
  return success();
}
Result Context::set_clipboard(std::int64_t window, const std::string &text) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  if (!valid_text(text)) return failure(text_error);
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("the clipboard requires a window");
  const auto wide = area_wide(normalize_lines(text)); // Other programs expect "\r\n".
  const auto bytes = (wide.size() + 1) * sizeof(wchar_t);
  const HGLOBAL memory = GlobalAlloc(GMEM_MOVEABLE, bytes);
  void *target = memory ? GlobalLock(memory) : nullptr;
  if (!target) { if (memory) GlobalFree(memory); return failure("clipboard allocation failed"); }
  std::copy_n(reinterpret_cast<const char *>(wide.c_str()), bytes, static_cast<char *>(target));
  GlobalUnlock(memory);
  if (!OpenClipboard(node->object)) { GlobalFree(memory); return failure("another program is using the clipboard"); }
  EmptyClipboard();
  const bool stored = SetClipboardData(CF_UNICODETEXT, memory) != nullptr; // Windows owns the memory then.
  CloseClipboard();
  if (!stored) { GlobalFree(memory); return failure("Win32 could not set the clipboard"); }
  return success();
}
Result Context::request_clipboard(std::int64_t window) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("the clipboard requires a window");
  if (!OpenClipboard(node->object)) return failure("another program is using the clipboard");
  std::string text;
  bool readable = true;
  if (const HANDLE data = GetClipboardData(CF_UNICODETEXT))
    if (const auto *wide = static_cast<const wchar_t *>(GlobalLock(data))) {
      try { // The data need not be terminated.
        const auto limit = GlobalSize(data) / sizeof(wchar_t);
        std::size_t length = 0;
        while (length < limit && wide[length]) ++length;
        readable = to_utf8(std::wstring(wide, length), text);
        text = normalize_lines(text);
      } catch (...) { readable = false; }
      GlobalUnlock(data);
    }
  CloseClipboard();
  if (!readable) return failure("the clipboard's text is invalid or too large");
  impl_->push(Event{8, window, window, 0, std::move(text)}, window);
  return success();
}
Result Context::open_link(std::int64_t window, const std::string &address) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("opening a link requires a window");
  if (auto result = check_link(address); !result) return result;
  const auto execute = system_function<HINSTANCE (WINAPI *)(HWND, LPCWSTR, LPCWSTR, LPCWSTR, LPCWSTR, INT)>(L"shell32.dll", "ShellExecuteW");
  if (!execute || reinterpret_cast<INT_PTR>(execute(node->object, L"open", to_wide(address).c_str(), nullptr, nullptr, SW_SHOWNORMAL)) <= 32)
    return failure("Windows could not open the link");
  return success();
}

Result Context::set_number(std::int64_t handle, const std::string &property, std::int64_t value) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (node->in_menu || menu_entry(node->kind)) {
    if (value != 0 && value != 1) return failure("flag properties require exactly 0 or 1");
    if (property == "checked" && node->kind == Kind::menu_check) node->properties["checked"] = value;
    else if (property == "sensitive") node->properties["insensitive"] = 1 - value;
    else return failure(property == "checked" ? checked_error : menu_property_error);
    impl_->nodes.at(node->window).menus_changed = true;
    return success();
  }
  if (property == "selected") {
    if (!has_items(node->kind)) return failure(selection_error);
    if (value < (node->kind == Kind::list ? -1 : 0) || value >= count_items(node->text)) return failure("selected is outside the items");
    SendMessageW(node->object, node->kind == Kind::select ? CB_SETCURSEL : LB_SETCURSEL, static_cast<WPARAM>(value), 0); // Sends no notification.
    node->selected = value;
    return success();
  }
  if (range_property(property)) {
    if (!has_range(node->kind)) return failure(range_error);
    if (auto result = change_range(node->range, property, value); !result) return result;
    Impl::apply_range(*node);
    return success();
  }
  if (property == "focus") {
    if (value != 1) return failure("focus accepts only 1 to request keyboard focus");
    if (!focusable(node->kind)) return failure("widget cannot receive keyboard focus");
    if (!impl_->effective_sensitive(*node)) return failure("widget cannot receive keyboard focus");
    impl_->focus_targets[node->window] = handle;
    SetFocus(node->object);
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
  if (property == "checked" && !has_checked(node->kind)) return failure(checked_error);
  if (property == "checked" && node->kind == Kind::radio) {
    if (!value) return failure("choose another radio button to clear this one");
    impl_->choose_radio(handle, *node);
    return success();
  }
  if (property == "spacing" && !container(node->kind)) return failure(spacing_error);
  node->properties[property] = value;
  if (property == "margin")
    for (const auto *side : {"margin_start", "margin_end", "margin_top", "margin_bottom"}) node->properties[side] = value;

  if (property == "visible") {
    ShowWindow(node->object, value ? (node->kind == Kind::window && IsIconic(node->object) ? SW_RESTORE : SW_SHOW) : SW_HIDE);
    if (value && node->kind == Kind::window) {
      impl_->rebuild_menus(handle, *node);
      SetForegroundWindow(node->object);
      impl_->relayout(handle);
    } else impl_->relayout(node->window);
  } else if (property == "sensitive") {
    EnableWindow(node->object, value ? TRUE : FALSE);
  } else if (property == "checked") {
    ++node->suppress;
    SendMessageW(node->object, BM_SETCHECK, value ? BST_CHECKED : BST_UNCHECKED, 0);
    --node->suppress;
  } else if (size) {
    RECT frame{0, 0, static_cast<LONG>(node->properties.at("width")), static_cast<LONG>(node->properties.at("height"))};
    AdjustWindowRectEx(&frame, static_cast<DWORD>(GetWindowLongPtrW(node->object, GWL_STYLE)), FALSE, 0);
    SetWindowPos(node->object, nullptr, 0, 0, frame.right - frame.left, frame.bottom - frame.top,
                 SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE);
    impl_->relayout(handle);
  } else impl_->relayout(node->window);
  return success();
}

Result Context::read_number(std::int64_t handle, const std::string &property) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(handle); if (!node) return Impl::bad_handle();
  if (property == "kind") return success(static_cast<std::int64_t>(node->kind));
  if (property == "parent") return success(node->parent);
  if (property == "selected") return has_items(node->kind) ? success(Impl::current_item(*node)) : failure(selection_error);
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
    return success(SendMessageW(node->object, BM_GETCHECK, 0, 0) == BST_CHECKED ? 1 : 0);
  }
  if (property == "visible")
    return success((GetWindowLongPtrW(node->object, GWL_STYLE) & WS_VISIBLE) ? 1 : 0);
  if (property == "effective_visible") return success(IsWindowVisible(node->object) ? 1 : 0);
  if (property == "sensitive") return success(IsWindowEnabled(node->object) ? 1 : 0);
  if (property == "effective_sensitive") return success(impl_->effective_sensitive(*node) ? 1 : 0);
  if (property == "focus") {
    auto found = impl_->focus_targets.find(node->window);
    if (found == impl_->focus_targets.end()) return success(0);
    if (found->second == handle) return success(1);
    auto *target = impl_->find(found->second);
    // A compound widget's internal child counts as the widget's own focus.
    return success(target && node->object && IsChild(node->object, target->object) ? 1 : 0);
  }
  if (property == "width" || property == "height") {
    if (node->kind == Kind::window) {
      RECT client{};
      if (!IsWindowVisible(node->object) || !GetClientRect(node->object, &client) ||
          (client.right == 0 && client.bottom == 0))
        return success(node->properties.at(property));
      return success(property == "width" ? client.right - client.left : client.bottom - client.top);
    }
    return success(property == "width" ? node->allocation.right - node->allocation.left
                                       : node->allocation.bottom - node->allocation.top);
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
  if (!activatable(node->kind)) return failure(activate_error);
  if (menu_entry(node->kind)) {
    if (!impl_->item_enabled(*node)) return failure("cannot activate an insensitive widget or a child of an insensitive container");
    SendMessageW(impl_->nodes.at(node->window).object, WM_COMMAND, node->command, 0);
    return success();
  }
  if (!impl_->effective_sensitive(*node))
    return failure("cannot activate an insensitive widget or a child of an insensitive container");
  // BM_CLICK is the real activation path: it toggles an auto checkbox and
  // notifies the parent exactly as a user click does.
  SendMessageW(node->object, BM_CLICK, 0, 0);
  return success();
}

Result Context::poll(std::int64_t window) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("poll requires a window");
  impl_->rebuild_menus(window, *node);
  MSG message;
  for (unsigned count = 0; count < 128; ++count) {
    if (!PeekMessageW(&message, nullptr, 0, 0, PM_REMOVE)) break;
    // Real keystrokes are delivered by the system straight to the focused
    // control, so that is what the dialog manager and the control each expect
    // to see. Input addressed to the top level instead -- which is how a
    // caller drives a window it does not type into -- is retargeted here to
    // the focused control, because GTK routes such input through the toplevel
    // and the contract is written against that behaviour.
    if (keyboard_message(message.message) && message.hwnd == node->object) {
      const auto target = impl_->focus_targets.find(window);
      if (target != impl_->focus_targets.end())
        if (auto *focused = impl_->find(target->second); focused && focused->object)
          message.hwnd = focused->object;
    }
    if (node->accelerators && (message.hwnd == node->object || IsChild(node->object, message.hwnd)) &&
        TranslateAcceleratorW(node->object, node->accelerators, &message)) continue;
    // Tab order, arrow groups and the activations that go with them are the
    // dialog manager's work on Win32, where GTK does it inside the toolkit.
    if (IsDialogMessageW(node->object, &message)) continue;
    TranslateMessage(&message);
    DispatchMessageW(&message);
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
  const bool menu = node->in_menu || menu_entry(node->kind);
  if (!parent || (!menu && !container(parent->kind))) return failure("widget parent is no longer a live container");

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
  const HWND root = node->object;
  // DestroyWindow takes the descendants with it; ignore their notifications.
  impl_->tearing_down = true;
  for (auto id : removed)
    if (auto *child = impl_->find(id)) {
      impl_->handles.erase(child->object);
      if (child->root) impl_->handles.erase(child->root);
    }
  if (menu) impl_->nodes.at(window).menus_changed = true;
  else DestroyWindow(root);
  impl_->tearing_down = false;

  for (auto it = removed.rbegin(); it != removed.rend(); ++it) {
    auto found = impl_->nodes.find(*it);
    if (found == impl_->nodes.end()) continue;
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
  auto focus = impl_->focus_targets.find(window);
  if (focus != impl_->focus_targets.end() && targeted(focus->second)) impl_->focus_targets.erase(focus);
  impl_->relayout(window);
  return success();
}

Result Context::close(std::int64_t window) {
  if (!impl_) return failure("context allocation failed");
  if (auto result = impl_->check(); !result) return result;
  auto *node = impl_->find(window); if (!node) return Impl::bad_handle();
  if (node->kind != Kind::window) return failure("close requires a window");

  const HWND object = node->object;
  impl_->discard_dialogs(window);
  impl_->tearing_down = true;
  for (const auto &[id, child] : impl_->nodes)
    if (child.window == window) {
      impl_->handles.erase(child.object);
      if (child.root) impl_->handles.erase(child.root);
    }
  SetWindowLongPtrW(object, GWLP_USERDATA, 0);
  DestroyWindow(object);
  impl_->tearing_down = false;

  for (auto it = impl_->nodes.begin(); it != impl_->nodes.end();) {
    if (it->second.window != window) { ++it; continue; }
    impl_->release(it->second);
    it = impl_->nodes.erase(it);
  }
  for (auto it = impl_->events.begin(); it != impl_->events.end();) {
    if (it->window != window) { ++it; continue; }
    impl_->event_bytes -= it->text.size(); it = impl_->events.erase(it);
  }
  for (auto it = impl_->snapshots.begin(); it != impl_->snapshots.end();) {
    if (it->second.window != window) { ++it; continue; }
    impl_->snapshot_bytes -= it->second.text.size(); it = impl_->snapshots.erase(it);
  }
  impl_->focus_targets.erase(window);
  return success();
}
} // namespace ny::ui

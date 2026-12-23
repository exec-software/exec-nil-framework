/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
// nil.std.game on Windows: a Win32 window with WGL and WASAPI. OpenGL and COM
// load on first use, so other programs gain no dependency.
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef UNICODE
#define UNICODE
#endif
#include "game_platform.hpp"

#include <windows.h>
#include <windowsx.h>
#include <imm.h>
#include <audioclient.h>
#include <mmdeviceapi.h>

#include <algorithm>
#include <atomic>
#include <thread>
#include <utility>

namespace ny::game {
namespace {
constexpr std::size_t text_limit = 16384;

bool utf8(const std::wstring &wide, std::string &text) {
  if (wide.empty()) { text.clear(); return true; }
  const int size = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide.data(), int(wide.size()), nullptr, 0, nullptr, nullptr);
  if (size <= 0 || std::size_t(size) > text_limit) return false;
  text.resize(std::size_t(size));
  return WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide.data(), int(wide.size()), text.data(), size, nullptr, nullptr) == size;
}

std::wstring wide(const std::string &text) {
  std::wstring result(std::size_t(MultiByteToWideChar(CP_UTF8, 0, text.data(), int(text.size()), nullptr, 0)), L'\0');
  if (!result.empty()) MultiByteToWideChar(CP_UTF8, 0, text.data(), int(text.size()), &result[0], int(result.size()));
  return result;
}

struct Wgl {
  HMODULE library = nullptr;
  HGLRC(WINAPI *create)(HDC) = nullptr;
  BOOL(WINAPI *destroy)(HGLRC) = nullptr;
  BOOL(WINAPI *current)(HDC, HGLRC) = nullptr;
  PROC(WINAPI *find)(LPCSTR) = nullptr;
  bool ready = false;
  template <typename Function> bool get(Function &function, const char *name) {
    function = reinterpret_cast<Function>(reinterpret_cast<void *>(GetProcAddress(library, name)));
    return function != nullptr;
  }
  Wgl() {
    library = LoadLibraryW(L"opengl32.dll");
    ready = library && get(create, "wglCreateContext") && get(destroy, "wglDeleteContext") &&
            get(current, "wglMakeCurrent") && get(find, "wglGetProcAddress");
  }
};
Wgl &wgl() { static Wgl all; return all; }

// Observe pending text when the input method exposes it. Leave committed
// text to the normal WM_IME_CHAR -> WM_CHAR path so it is delivered once.
struct InputMethod {
  HMODULE library = LoadLibraryW(L"imm32.dll");
  template <typename T> T get(const char *name) {
    return library ? reinterpret_cast<T>(reinterpret_cast<void *>(GetProcAddress(library, name))) : nullptr;
  }
  decltype(&ImmGetContext) context = get<decltype(context)>("ImmGetContext");
  decltype(&ImmReleaseContext) release = get<decltype(release)>("ImmReleaseContext");
  decltype(&ImmGetCompositionStringW) read = get<decltype(read)>("ImmGetCompositionStringW");
  bool available() const { return context && release && read; }
};
InputMethod &input_method() { static InputMethod api; return api; }

std::string key_name(WPARAM key) {
  if (key >= 'A' && key <= 'Z') return std::string(1, char(key + 32));
  if (key >= '0' && key <= '9') return std::string(1, char(key));
  if (key >= VK_F1 && key <= VK_F12) return "f" + std::to_string(key - VK_F1 + 1);
  switch (key) {
  case VK_LEFT: return "left"; case VK_RIGHT: return "right"; case VK_UP: return "up"; case VK_DOWN: return "down";
  case VK_HOME: return "home"; case VK_END: return "end"; case VK_PRIOR: return "pageup"; case VK_NEXT: return "pagedown";
  case VK_SPACE: return "space"; case VK_RETURN: return "enter"; case VK_ESCAPE: return "escape"; case VK_TAB: return "tab";
  case VK_BACK: return "backspace"; case VK_DELETE: return "delete"; case VK_SHIFT: return "shift";
  case VK_CONTROL: return "control"; case VK_MENU: return "alt";
  }
  return {};
}

const wchar_t *const window_class = L"NILFrameworkGame";

// Windows 10 1607 and later; looked up so that older systems still run games.
template <typename Function> Function user(const char *name) {
  return reinterpret_cast<Function>(reinterpret_cast<void *>(GetProcAddress(GetModuleHandleW(L"user32.dll"), name)));
}

class WindowsPlatform final : public Platform {
public:
  ~WindowsPlatform() override {
    stop_sound();
    if (context_) { wgl().current(nullptr, nullptr); wgl().destroy(context_); }
    if (device_) ReleaseDC(window_, device_);
    if (window_) { SetWindowLongPtrW(window_, GWLP_USERDATA, 0); DestroyWindow(window_); }
    if (previous_) user<HANDLE(WINAPI *)(HANDLE)>("SetThreadDpiAwarenessContext")(previous_);
  }

  bool open(const std::string &title, int width, int height, std::string &error) {
    if (!wgl().ready) { error = "games on Windows need OpenGL"; return false; }
    const auto instance = GetModuleHandleW(nullptr);
    WNDCLASSW kind{};
    kind.style = CS_OWNDC; kind.lpfnWndProc = &receive; kind.hInstance = instance; kind.lpszClassName = window_class;
    kind.hCursor = LoadCursorW(nullptr, reinterpret_cast<LPCWSTR>(IDC_ARROW));
    kind.hIcon = LoadIconW(instance, MAKEINTRESOURCEW(1)); // the program's own icon, when it has one
    RegisterClassW(&kind); // Already registered is fine.

    // The game draws every pixel itself, so Windows must not enlarge its
    // picture on a scaled screen, which would blur it. Only this thread's
    // windows change; an application's own controls stay as they were.
    if (auto aware = user<HANDLE(WINAPI *)(HANDLE)>("SetThreadDpiAwarenessContext"))
      previous_ = aware(reinterpret_cast<HANDLE>(-4)); // DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    window_ = CreateWindowW(window_class, wide(title).c_str(), WS_OVERLAPPEDWINDOW, CW_USEDEFAULT, CW_USEDEFAULT,
                            640, 480, nullptr, nullptr, instance, nullptr);
    if (!window_) { error = "there is no desktop to open a window on"; return false; }
    SetWindowLongPtrW(window_, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(this));
    // As large as the canvas, enlarged as Windows enlarges everything on this
    // screen, or as large as fits.
    const auto dpi_of = user<UINT(WINAPI *)(HWND)>("GetDpiForWindow");
    const UINT dpi = dpi_of ? dpi_of(window_) : 96;
    density_ = dpi ? dpi / 96.0 : 1.0;
    MONITORINFO screen{}; screen.cbSize = sizeof screen;
    GetMonitorInfoW(MonitorFromWindow(window_, MONITOR_DEFAULTTONEAREST), &screen);
    const RECT &area = screen.rcWork;
    const double room_x = std::max(320L, area.right - area.left) * 0.9, room_y = std::max(240L, area.bottom - area.top) * 0.85;
    const double fit = std::min({density_, room_x / width, room_y / height});
    RECT frame{0, 0, std::max(64, int(width * fit)), std::max(64, int(height * fit))};
    const auto adjust = user<BOOL(WINAPI *)(LPRECT, DWORD, BOOL, DWORD, UINT)>("AdjustWindowRectExForDpi");
    if (!adjust || !adjust(&frame, WS_OVERLAPPEDWINDOW, FALSE, 0, dpi))
      AdjustWindowRect(&frame, WS_OVERLAPPEDWINDOW, FALSE);
    SetWindowPos(window_, nullptr, 0, 0, frame.right - frame.left, frame.bottom - frame.top, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE);
    device_ = GetDC(window_);

    // A modern context and smooth edges can only be asked for through an old
    // context, and a window accepts one pixel format, so a helper window asks.
    using CreateContext = HGLRC(WINAPI *)(HDC, HGLRC, const int *);
    using ChooseFormat = BOOL(WINAPI *)(HDC, const int *, const FLOAT *, UINT, int *, UINT *);
    using SwapInterval = BOOL(WINAPI *)(int);
    CreateContext create = nullptr; ChooseFormat choose = nullptr; SwapInterval interval = nullptr;
    PIXELFORMATDESCRIPTOR basic{};
    basic.nSize = sizeof basic; basic.nVersion = 1; basic.dwFlags = PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER;
    basic.iPixelType = PFD_TYPE_RGBA; basic.cColorBits = 32; basic.cAlphaBits = 8;
    if (HWND helper = CreateWindowW(window_class, L"", WS_OVERLAPPEDWINDOW, 0, 0, 16, 16, nullptr, nullptr, instance, nullptr)) {
      HDC device = GetDC(helper);
      if (SetPixelFormat(device, ChoosePixelFormat(device, &basic), &basic)) {
        if (HGLRC old = wgl().create(device)) {
          wgl().current(device, old);
          create = find<CreateContext>("wglCreateContextAttribsARB");
          choose = find<ChooseFormat>("wglChoosePixelFormatARB");
          interval = find<SwapInterval>("wglSwapIntervalEXT");
          wgl().current(nullptr, nullptr); wgl().destroy(old);
        }
      }
      ReleaseDC(helper, device); DestroyWindow(helper);
    }
    int format = 0; UINT count = 0;
    const int smooth[] = {0x2001, 1, 0x2010, 1, 0x2011, 1, 0x2013, 0x202B, 0x2014, 32, 0x2041, 1, 0x2042, 4, 0};
    if (!choose || !choose(device_, smooth, nullptr, 1, &format, &count) || !count) format = ChoosePixelFormat(device_, &basic);
    const int wanted[] = {0x2091, 3, 0x2092, 3, 0x9126, 1, 0};
    if (create && SetPixelFormat(device_, format, &basic)) context_ = create(device_, nullptr, wanted);
    if (!context_ || !wgl().current(device_, context_)) { error = "games need a graphics driver with OpenGL 3.3"; return false; }
    if (interval) interval(1);
    ShowWindow(window_, SW_SHOWNORMAL);
    SetForegroundWindow(window_);
    return true;
  }

  void poll(std::vector<Input> &events, bool wait) override {
    // Synchronous window messages can arrive outside the pump. Also wake for
    // queued messages already seen by another Windows API on this thread.
    if (wait && events_.empty() && !redraw_)
      MsgWaitForMultipleObjectsEx(0, nullptr, 250, QS_ALLINPUT, MWMO_INPUTAVAILABLE);
    MSG message;
    while (PeekMessageW(&message, nullptr, 0, 0, PM_REMOVE)) { TranslateMessage(&message); DispatchMessageW(&message); }
    events.insert(events.end(), events_.begin(), events_.end());
    events_.clear();
    if (redraw_ && !minimized_) events.push_back({Input::Kind::redraw});
    redraw_ = false;
  }
  bool surface(int &width, int &height, bool &) override {
    RECT area{}; GetClientRect(window_, &area);
    width = area.right; height = area.bottom;
    return !minimized_;
  }
  double density() override { return density_; }
  void text_input(bool enabled) override {
    editing_ = enabled;
    if (!enabled) { high_ = 0; composing_ = false; }
  }
  bool write_clipboard(const std::string &text) override {
    if (text.size() > text_limit) return false;
    // CF_UNICODETEXT uses CRLF. Prepare the complete allocation before
    // opening the clipboard so a conversion failure leaves it intact.
    std::wstring value;
    for (const auto ch : wide(text)) {
      if (ch == L'\n' && (value.empty() || value.back() != L'\r')) value += L'\r';
      value += ch;
    }
    const auto size = (value.size() + 1) * sizeof(wchar_t);
    HGLOBAL memory = GlobalAlloc(GMEM_MOVEABLE, size);
    if (!memory) return false;
    if (auto *target = static_cast<wchar_t *>(GlobalLock(memory))) {
      std::copy_n(value.c_str(), value.size() + 1, target);
      GlobalUnlock(memory);
      if (OpenClipboard(window_)) {
        const bool stored = EmptyClipboard() && SetClipboardData(CF_UNICODETEXT, memory);
        CloseClipboard();
        if (stored) return true; // The system now owns the allocation.
      }
    }
    GlobalFree(memory);
    return false;
  }
  bool read_clipboard(std::string &text) override {
    text.clear();
    std::wstring value;
    value.reserve(text_limit); // No allocation while the clipboard is open.
    if (!OpenClipboard(window_)) return false;
    bool terminated = false;
    if (HANDLE data = GetClipboardData(CF_UNICODETEXT)) {
      const auto units = GlobalSize(data) / sizeof(wchar_t);
      if (const auto *source = static_cast<const wchar_t *>(GlobalLock(data))) {
        for (std::size_t i = 0; i < units; ++i) {
          if (!source[i]) { terminated = true; break; }
          if (source[i] == L'\r' && i + 1 < units && source[i + 1] == L'\n') continue;
          if (value.size() == text_limit) break;
          value += source[i];
        }
        GlobalUnlock(data);
      }
    }
    CloseClipboard();
    return terminated && utf8(value, text);
  }
  void present() override { SwapBuffers(device_); }
  void *function(const char *name) override {
    if (auto *found = find<void *>(name)) return found;
    return reinterpret_cast<void *>(GetProcAddress(wgl().library, name));
  }
  bool embedded() const override { return false; }

  bool start_sound(Mixer mixer, void *context) override {
    playing_ = true;
    sound_ = std::thread([this, mixer, context] { play(mixer, context); });
    return true;
  }
  void stop_sound() override { playing_ = false; if (sound_.joinable()) sound_.join(); }

private:
  template <typename Function> static Function find(const char *name) {
    const auto found = reinterpret_cast<std::intptr_t>(wgl().find(name));
    // Some drivers answer 1, 2, 3 or -1 for a function they lack.
    return found >= -1 && found <= 3 ? nullptr : reinterpret_cast<Function>(found);
  }

  void play(Mixer mixer, void *context) {
    const HMODULE com = LoadLibraryW(L"ole32.dll");
    if (!com) return;
    const auto initialize = reinterpret_cast<HRESULT(WINAPI *)(void *, DWORD)>(reinterpret_cast<void *>(GetProcAddress(com, "CoInitializeEx")));
    const auto uninitialize = reinterpret_cast<void(WINAPI *)()>(reinterpret_cast<void *>(GetProcAddress(com, "CoUninitialize")));
    const auto create = reinterpret_cast<HRESULT(WINAPI *)(const GUID &, void *, DWORD, const GUID &, void **)>(
        reinterpret_cast<void *>(GetProcAddress(com, "CoCreateInstance")));
    if (!initialize || !uninitialize || !create || FAILED(initialize(nullptr, 0))) return;
    const GUID enumerator_class{0xBCDE0395, 0xE52F, 0x467C, {0x8E, 0x3D, 0xC4, 0x57, 0x92, 0x91, 0x69, 0x2E}};
    const GUID enumerator_id{0xA95664D2, 0x9614, 0x4F35, {0xA7, 0x46, 0xDE, 0x8D, 0xB6, 0x36, 0x17, 0xE6}};
    const GUID client_id{0x1CB9AD4C, 0xDBFA, 0x4C32, {0xB1, 0x78, 0xC2, 0xF5, 0x68, 0xA7, 0x03, 0xB2}};
    const GUID render_id{0xF294ACFC, 0x3146, 0x4483, {0xA7, 0xBF, 0xAD, 0xDC, 0xA7, 0xC2, 0x60, 0xE2}};
    WAVEFORMATEX format{};
    format.wFormatTag = 3; format.nChannels = 2; format.nSamplesPerSec = 48000; format.wBitsPerSample = 32;
    format.nBlockAlign = 8; format.nAvgBytesPerSec = 48000 * 8;
    // Headphones can come and go; every pass plays on the device of that moment.
    while (playing_) {
      IMMDeviceEnumerator *enumerator = nullptr; IMMDevice *device = nullptr; IAudioClient *client = nullptr; IAudioRenderClient *render = nullptr;
      const HANDLE ready = CreateEventW(nullptr, FALSE, FALSE, nullptr);
      UINT32 size = 0;
      // Shared mode, woken by the event, with Windows converting the format.
      const DWORD flags = 0x00040000 | 0x80000000 | 0x08000000;
      const bool started = ready && SUCCEEDED(create(enumerator_class, nullptr, 1, enumerator_id, reinterpret_cast<void **>(&enumerator))) &&
          SUCCEEDED(enumerator->GetDefaultAudioEndpoint(eRender, eConsole, &device)) &&
          SUCCEEDED(device->Activate(client_id, 1, nullptr, reinterpret_cast<void **>(&client))) &&
          SUCCEEDED(client->Initialize(AUDCLNT_SHAREMODE_SHARED, flags, 400000, 0, &format, nullptr)) &&
          SUCCEEDED(client->SetEventHandle(ready)) && SUCCEEDED(client->GetBufferSize(&size)) &&
          SUCCEEDED(client->GetService(render_id, reinterpret_cast<void **>(&render))) && SUCCEEDED(client->Start());
      while (started && playing_) {
        WaitForSingleObject(ready, 100);
        UINT32 queued = 0; BYTE *samples = nullptr;
        if (FAILED(client->GetCurrentPadding(&queued))) break;
        if (queued >= size) continue;
        if (FAILED(render->GetBuffer(size - queued, &samples))) break;
        mixer(context, reinterpret_cast<float *>(samples), size - queued);
        render->ReleaseBuffer(size - queued, 0);
      }
      if (started) client->Stop();
      if (render) render->Release();
      if (client) client->Release();
      if (device) device->Release();
      if (enumerator) enumerator->Release();
      if (ready) CloseHandle(ready);
      for (int wait = 0; wait < 20 && playing_; ++wait) Sleep(50);
    }
    uninitialize();
  }

  void preview(std::string value = {}) {
    if (value.empty() && !composing_) return;
    composing_ = !value.empty();
    events_.push_back({Input::Kind::preedit, std::move(value)});
  }
  bool update_composition() {
    auto &ime = input_method();
    const auto context = ime.context(window_);
    if (!context) return false;
    const int bytes = ime.read(context, GCS_COMPSTR, nullptr, 0);
    std::wstring value;
    bool ok = bytes >= 0 && bytes % sizeof(wchar_t) == 0 && std::size_t(bytes) <= text_limit * sizeof(wchar_t);
    if (ok && bytes) {
      value.resize(std::size_t(bytes) / sizeof(wchar_t));
      ok = ime.read(context, GCS_COMPSTR, value.data(), DWORD(bytes)) == bytes;
    }
    ime.release(window_, context);
    std::string text;
    if (!ok || !utf8(value, text)) { preview(); return false; }
    preview(std::move(text));
    return true;
  }

  // WM_CHAR delivers UTF-16 code units. Never leak half a surrogate pair
  // across a focus change or encode an isolated surrogate as a character.
  void character(unsigned code, LPARAM details) {
    wchar_t units[2] = {wchar_t(code), 0};
    int length = 1;
    if (code >= 0xd800 && code <= 0xdbff) { high_ = wchar_t(code); return; }
    if (code >= 0xdc00 && code <= 0xdfff) {
      if (!high_) return;
      units[0] = high_; units[1] = wchar_t(code); length = 2;
    } else if (code >= 0x10000 && code <= 0x10ffff) {
      units[0] = wchar_t(0xd800 + ((code - 0x10000) >> 10));
      units[1] = wchar_t(0xdc00 + (code & 0x3ff)); length = 2;
    }
    high_ = 0;
    if (code < 32 || (code >= 127 && code < 160) || code > 0x10ffff) return;
    char bytes[4];
    const int size = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, units, length, bytes, sizeof bytes, nullptr, nullptr);
    if (size <= 0) return;
    Input input{Input::Kind::text};
    const unsigned repeats = std::clamp<unsigned>(LOWORD(details), 1, 4096);
    for (unsigned i = 0; i < repeats; ++i) input.name.append(bytes, std::size_t(size));
    events_.push_back(std::move(input));
  }

  void pointer(LPARAM where) {
    Input input; input.kind = Input::Kind::pointer;
    input.x = GET_X_LPARAM(where); input.y = GET_Y_LPARAM(where); input.down = held_;
    events_.push_back(input);
  }
  void end_capture() {
    // ReleaseCapture can synchronously deliver WM_CAPTURECHANGED. Mark the
    // gesture finished first so a normal release never becomes a cancellation.
    held_ = false;
    if (GetCapture() == window_) ReleaseCapture();
  }
  // F11, or Alt+Enter, fills the screen without a frame, and returns.
  void toggle_full_screen() {
    if (!full_) {
      saved_.length = sizeof saved_;
      MONITORINFO screen{}; screen.cbSize = sizeof screen;
      if (!GetWindowPlacement(window_, &saved_) || !GetMonitorInfoW(MonitorFromWindow(window_, MONITOR_DEFAULTTONEAREST), &screen)) return;
      full_ = true;
      SetWindowLongPtrW(window_, GWL_STYLE, WS_POPUP | WS_VISIBLE);
      const RECT &all = screen.rcMonitor;
      SetWindowPos(window_, HWND_TOP, all.left, all.top, all.right - all.left, all.bottom - all.top, SWP_FRAMECHANGED);
    } else {
      full_ = false;
      SetWindowLongPtrW(window_, GWL_STYLE, WS_OVERLAPPEDWINDOW | WS_VISIBLE);
      SetWindowPlacement(window_, &saved_);
      SetWindowPos(window_, nullptr, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED);
    }
  }
  void tell(Input::Kind kind) { Input input; input.kind = kind; events_.push_back(input); }

  static LRESULT CALLBACK receive(HWND window, UINT message, WPARAM first, LPARAM second) {
    auto *self = reinterpret_cast<WindowsPlatform *>(GetWindowLongPtrW(window, GWLP_USERDATA));
    if (!self) return DefWindowProcW(window, message, first, second);
    switch (message) {
    case WM_CLOSE: self->tell(Input::Kind::close); return 0; // The game closes its own window.
    case WM_IME_STARTCOMPOSITION:
      if (self->editing_ && input_method().available()) return 0;
      break;
    case WM_IME_COMPOSITION:
      if (self->editing_ && input_method().available()) {
        if (!second || (second & GCS_RESULTSTR)) self->preview();
        if ((second & GCS_COMPSTR) && self->update_composition() && !(second & GCS_RESULTSTR)) return 0;
      }
      break;
    case WM_IME_ENDCOMPOSITION:
      self->preview();
      break;
    case WM_CHAR:
      self->character(unsigned(first), second);
      return 0;
    case WM_UNICHAR:
      if (first == UNICODE_NOCHAR) return TRUE;
      self->high_ = 0;
      if (first <= 0x10ffff && (first < 0xd800 || first > 0xdfff)) self->character(unsigned(first), second);
      return 0;
    case WM_KEYDOWN: case WM_KEYUP: case WM_SYSKEYDOWN: case WM_SYSKEYUP: {
      const bool down = message == WM_KEYDOWN || message == WM_SYSKEYDOWN;
      const bool alt_enter = first == VK_RETURN && message == WM_SYSKEYDOWN;
      if (first == VK_F11 || alt_enter || (first == VK_RETURN && message == WM_SYSKEYUP)) {
        if (down && !(second & (1L << 30))) self->toggle_full_screen(); // not when held
        return 0;
      }
      Input input; input.name = key_name(first); input.down = down;
      if (!input.name.empty()) {
        const unsigned repeats = down ? std::clamp<unsigned>(LOWORD(second), 1, 4096) : 1;
        self->events_.insert(self->events_.end(), repeats, input);
      }
      // Alt+F4 and the other system shortcuts keep working; Alt alone and F10
      // would otherwise stop the game to show a menu it does not have.
      if ((message == WM_SYSKEYDOWN || message == WM_SYSKEYUP) && first != VK_MENU && first != VK_F10) break;
      return 0;
    }
    case WM_MOUSEWHEEL: {
      // Wheel messages carry screen coordinates and may report a fraction
      // of one notch. Preserve the fraction for precision touchpads.
      POINT at{GET_X_LPARAM(second), GET_Y_LPARAM(second)};
      if (ScreenToClient(window, &at)) {
        Input input{Input::Kind::scroll};
        input.x = at.x; input.y = at.y;
        input.lines = -double(GET_WHEEL_DELTA_WPARAM(first)) / WHEEL_DELTA;
        self->events_.push_back(input);
      }
      return 0;
    }
    case WM_LBUTTONDOWN:
      SetCapture(window);
      self->held_ = GetCapture() == window;
      if (self->held_) self->pointer(second);
      else self->tell(Input::Kind::cancel);
      return 0;
    case WM_LBUTTONUP:
      if (self->held_) { self->end_capture(); self->pointer(second); }
      return 0;
    case WM_MOUSEMOVE: self->pointer(second); return 0;
    case WM_CAPTURECHANGED:
      if (self->held_) { self->held_ = false; self->tell(Input::Kind::cancel); }
      return 0;
    case WM_CANCELMODE:
      if (self->held_) { self->end_capture(); self->tell(Input::Kind::cancel); }
      break;
    case WM_KILLFOCUS: self->high_ = 0; self->preview(); self->end_capture(); self->tell(Input::Kind::cancel); return 0;
    case WM_PAINT: {
      // Validate now so PeekMessage can finish draining the queue. The canvas
      // paints the entire client area once, after dispatch returns.
      PAINTSTRUCT paint{};
      BeginPaint(window, &paint);
      EndPaint(window, &paint);
      self->redraw_ = true;
      return 0;
    }
    case WM_SIZE:
      if ((first == SIZE_MINIMIZED) != self->minimized_) {
        self->minimized_ = !self->minimized_;
        if (self->minimized_) { self->high_ = 0; self->preview(); self->end_capture(); }
        self->tell(self->minimized_ ? Input::Kind::suspend : Input::Kind::resume);
      }
      self->redraw_ = true;
      return 0;
    case WM_ERASEBKGND: return 1;
    case 0x02E0: // WM_DPICHANGED: moved to a screen of another density
      if (LOWORD(first)) self->density_ = LOWORD(first) / 96.0;
      self->redraw_ = true;
      if (!self->full_) {
        const auto *suggested = reinterpret_cast<const RECT *>(second);
        SetWindowPos(window, nullptr, suggested->left, suggested->top, suggested->right - suggested->left,
                     suggested->bottom - suggested->top, SWP_NOZORDER | SWP_NOACTIVATE);
      }
      return 0;
    }
    return DefWindowProcW(window, message, first, second);
  }

  HWND window_ = nullptr;
  HDC device_ = nullptr;
  HGLRC context_ = nullptr;
  std::vector<Input> events_;
  wchar_t high_ = 0;
  bool editing_ = false, composing_ = false;
  bool held_ = false, minimized_ = false, full_ = false, redraw_ = false;
  double density_ = 1.0;
  WINDOWPLACEMENT saved_{};
  HANDLE previous_ = nullptr; // this thread's scaling before the game
  std::atomic<bool> playing_{false};
  std::thread sound_;
};
} // namespace

bool platform_available() { return wgl().ready; }
std::unique_ptr<Platform> open_platform(const std::string &title, int width, int height, std::string &error) {
  auto platform = std::make_unique<WindowsPlatform>();
  if (!platform->open(title, width, height, error)) return nullptr;
  return platform;
}
} // namespace ny::game

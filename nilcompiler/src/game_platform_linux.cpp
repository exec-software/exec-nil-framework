/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
// nil.std.game on Linux: an X11 window, which Wayland desktops show through
// XWayland, with EGL and ALSA. Libraries load on first use, so programs and
// build machines without them are unaffected. The declarations below are the
// parts of those stable ABIs used here.
#include "game_platform.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <clocale>
#include <cstdlib>
#include <cstring>
#include <cwchar>
#include <dlfcn.h>
#include <fstream>
#include <mutex>
#include <poll.h>
#include <thread>
#include <utility>

namespace ny::game {
namespace {
using XID = unsigned long;
using Atom = unsigned long;
struct Display;
struct XVisualInfo { void *visual; unsigned long id; int screen, depth, kind; unsigned long red, green, blue; int colors, bits; };
struct XSetWindowAttributes {
  XID background_pixmap; unsigned long background_pixel; XID border_pixmap; unsigned long border_pixel;
  int bit_gravity, win_gravity, backing_store; unsigned long backing_planes, backing_pixel; int save_under;
  long event_mask, do_not_propagate_mask; int override_redirect; XID colormap, cursor;
};
struct XClassHint { const char *name, *type; };
struct XStyles { unsigned short count; unsigned long *styles; };
struct XIMText {
  unsigned short length; unsigned long *feedback; int wide;
  union { const char *bytes; const wchar_t *characters; } string;
};
struct XPreeditDraw { int caret, first, length; XIMText *text; };
template <typename Return> struct XCallback { void *data; Return (*callback)(void *, void *, void *); };
struct XAny { int type; unsigned long serial; int sent; Display *display; XID window; };
// Key, button, motion and crossing events share this beginning.
struct XPointer { XAny any; XID root, child; unsigned long time; int x, y, x_root, y_root; unsigned state, detail; };
struct XConfigure { XAny any; XID window; int x, y, width, height; };
struct XProperty { XAny any; Atom atom; };
struct XClient { XAny any; Atom message; int format; long data[5]; };
struct XSelectionRequest { XAny any; XID requestor; Atom selection, target, property; unsigned long time; };
struct XSelection { XAny any; Atom selection, target, property; unsigned long time; };
struct XError { int type; Display *display; XID resource; unsigned long serial; unsigned char error, request, minor; };
using ErrorHandler = int (*)(Display *, XError *);
union XEvent {
  int type; XAny any; XPointer pointer; XConfigure configure; XProperty property; XClient client;
  XSelectionRequest request; XSelection selection; long room[24];
};
enum { KeyPress = 2, KeyRelease = 3, ButtonPress = 4, ButtonRelease = 5, MotionNotify = 6, FocusIn = 9, FocusOut = 10,
       Expose = 12, UnmapNotify = 18, MapNotify = 19, ConfigureNotify = 22, PropertyNotify = 28,
       SelectionClear = 29, SelectionRequest = 30, SelectionNotify = 31, ClientMessage = 33 };
constexpr Atom resource_manager = 23; // XA_RESOURCE_MANAGER
constexpr std::size_t text_limit = 16384;

using SoundMessage = void (*)(const char *, int, const char *, int, const char *, ...);
void ignore_message(const char *, int, const char *, int, const char *, ...) {}

struct Libraries {
  void *x11 = nullptr, *egl = nullptr, *gl = nullptr, *alsa = nullptr;
#define NIL_X11_FUNCTIONS(X) \
  X(Display *, XOpenDisplay, (const char *)) X(int, XCloseDisplay, (Display *)) X(XID, XDefaultRootWindow, (Display *)) \
  X(int, XDefaultScreen, (Display *)) X(int, XDisplayWidth, (Display *, int)) X(int, XDisplayHeight, (Display *, int)) \
  X(XVisualInfo *, XGetVisualInfo, (Display *, long, XVisualInfo *, int *)) X(int, XFree, (void *)) \
  X(XID, XCreateColormap, (Display *, XID, void *, int)) \
  X(XID, XCreateWindow, (Display *, XID, int, int, unsigned, unsigned, unsigned, int, unsigned, void *, unsigned long, XSetWindowAttributes *)) \
  X(int, XDestroyWindow, (Display *, XID)) X(int, XMapWindow, (Display *, XID)) X(int, XPending, (Display *)) \
  X(int, XNextEvent, (Display *, XEvent *)) X(int, XPeekEvent, (Display *, XEvent *)) X(int, XFlush, (Display *)) \
  X(int, XConnectionNumber, (Display *)) X(Atom, XInternAtom, (Display *, const char *, int)) \
  X(int, XSetWMProtocols, (Display *, XID, Atom *, int)) X(int, XSetClassHint, (Display *, XID, XClassHint *)) \
  X(int, XChangeProperty, (Display *, XID, Atom, Atom, int, int, const unsigned char *, int)) \
  X(int, XSetSelectionOwner, (Display *, Atom, XID, unsigned long)) X(XID, XGetSelectionOwner, (Display *, Atom)) \
  X(int, XConvertSelection, (Display *, Atom, Atom, Atom, XID, unsigned long)) \
  X(int, XCheckTypedWindowEvent, (Display *, XID, int, XEvent *)) \
  X(ErrorHandler, XSetErrorHandler, (ErrorHandler)) X(int, XSync, (Display *, int)) \
  X(unsigned long, XLookupKeysym, (XPointer *, int)) X(int, XSelectInput, (Display *, XID, long)) \
  X(int, XkbSetDetectableAutoRepeat, (Display *, int, int *)) \
  X(int, XLookupString, (XPointer *, char *, int, unsigned long *, void *)) \
  X(char *, XSetLocaleModifiers, (const char *)) X(void *, XOpenIM, (Display *, void *, char *, char *)) \
  X(char *, XGetIMValues, (void *, ...)) X(void *, XVaCreateNestedList, (int, ...)) \
  X(int, XCloseIM, (void *)) X(void *, XCreateIC, (void *, ...)) X(void, XDestroyIC, (void *)) \
  X(void, XSetICFocus, (void *)) X(void, XUnsetICFocus, (void *)) X(char *, Xutf8ResetIC, (void *)) \
  X(int, XFilterEvent, (XEvent *, XID)) X(int, Xutf8LookupString, (void *, XPointer *, char *, int, unsigned long *, int *)) \
  X(int, XGetWindowProperty, (Display *, XID, Atom, long, long, int, Atom, Atom *, int *, unsigned long *, unsigned long *, unsigned char **)) \
  X(int, XSendEvent, (Display *, XID, int, long, XEvent *))
#define NIL_EGL_FUNCTIONS(X) \
  X(void *, eglGetDisplay, (void *)) X(unsigned, eglInitialize, (void *, int *, int *)) X(unsigned, eglTerminate, (void *)) \
  X(unsigned, eglBindAPI, (unsigned)) X(unsigned, eglChooseConfig, (void *, const int *, void **, int, int *)) \
  X(unsigned, eglGetConfigAttrib, (void *, void *, int, int *)) \
  X(void *, eglCreateWindowSurface, (void *, void *, XID, const int *)) X(void *, eglCreateContext, (void *, void *, void *, const int *)) \
  X(unsigned, eglMakeCurrent, (void *, void *, void *, void *)) X(unsigned, eglSwapBuffers, (void *, void *)) \
  X(unsigned, eglSwapInterval, (void *, int)) X(unsigned, eglDestroyContext, (void *, void *)) \
  X(unsigned, eglDestroySurface, (void *, void *)) X(void *, eglGetProcAddress, (const char *))
#define NIL_ALSA_FUNCTIONS(X) \
  X(int, snd_pcm_open, (void **, const char *, int, int)) \
  X(int, snd_pcm_set_params, (void *, int, int, unsigned, unsigned, int, unsigned)) \
  X(long, snd_pcm_writei, (void *, const void *, unsigned long)) X(int, snd_pcm_recover, (void *, int, int)) \
  X(int, snd_pcm_drop, (void *)) X(int, snd_pcm_close, (void *)) \
  X(int, snd_lib_error_set_handler, (SoundMessage))
#define NIL_DECLARE(type, name, parameters) type(*name) parameters = nullptr;
  NIL_X11_FUNCTIONS(NIL_DECLARE)
  NIL_EGL_FUNCTIONS(NIL_DECLARE)
  NIL_ALSA_FUNCTIONS(NIL_DECLARE)
#undef NIL_DECLARE
  bool ready = false, sound = false;

  Libraries() {
    x11 = dlopen("libX11.so.6", RTLD_NOW | RTLD_LOCAL);
    egl = dlopen("libEGL.so.1", RTLD_NOW | RTLD_LOCAL);
    gl = dlopen("libGL.so.1", RTLD_NOW | RTLD_LOCAL);
    alsa = dlopen("libasound.so.2", RTLD_NOW | RTLD_LOCAL);
    ready = x11 && egl; sound = alsa != nullptr;
#define NIL_LOAD(type, name, parameters) if (ready && !(name = reinterpret_cast<decltype(name)>(dlsym(library, #name)))) ready = false;
    { void *library = x11; NIL_X11_FUNCTIONS(NIL_LOAD) }
    { void *library = egl; NIL_EGL_FUNCTIONS(NIL_LOAD) }
#undef NIL_LOAD
#define NIL_LOAD(type, name, parameters) if (sound && !(name = reinterpret_cast<decltype(name)>(dlsym(alsa, #name)))) sound = false;
    NIL_ALSA_FUNCTIONS(NIL_LOAD)
#undef NIL_LOAD
    if (sound) snd_lib_error_set_handler(&ignore_message);
  }
};
Libraries &libraries() { static Libraries all; return all; }

std::string key_name(unsigned long symbol) {
  if (symbol >= 'A' && symbol <= 'Z') return std::string(1, char(symbol + 32));
  if ((symbol >= 'a' && symbol <= 'z') || (symbol >= '0' && symbol <= '9')) return std::string(1, char(symbol));
  if (symbol >= 0xffbe && symbol <= 0xffc9) return "f" + std::to_string(symbol - 0xffbd);
  switch (symbol) {
  case 0xff51: return "left"; case 0xff52: return "up"; case 0xff53: return "right"; case 0xff54: return "down";
  case 0xff50: return "home"; case 0xff57: return "end"; case 0xff55: return "pageup"; case 0xff56: return "pagedown";
  case 0x20: return "space"; case 0xff0d: case 0xff8d: return "enter"; case 0xff1b: return "escape";
  case 0xff09: return "tab"; case 0xff08: return "backspace"; case 0xffff: return "delete";
  case 0xffe1: case 0xffe2: return "shift"; case 0xffe3: case 0xffe4: return "control"; case 0xffe9: case 0xffea: return "alt";
  }
  return {};
}

class LinuxPlatform final : public Platform {
public:
  ~LinuxPlatform() override {
    stop_sound();
    auto &api = libraries();
    if (egl_) {
      api.eglMakeCurrent(egl_, nullptr, nullptr, nullptr);
      if (context_) api.eglDestroyContext(egl_, context_);
      if (surface_) api.eglDestroySurface(egl_, surface_);
      api.eglTerminate(egl_);
    }
    if (ic_) api.XDestroyIC(ic_);
    if (im_) api.XCloseIM(im_);
    if (window_) api.XDestroyWindow(display_, window_);
    if (display_) api.XCloseDisplay(display_);
  }

  bool open(const std::string &title, int width, int height, std::string &error) {
    auto &api = libraries();
    if (!api.ready) { error = "games on Linux need the X11 and EGL libraries"; return false; }
    display_ = api.XOpenDisplay(nullptr);
    if (!display_) { error = "there is no graphical session to open a window in"; return false; }
    egl_ = api.eglGetDisplay(display_);
    if (!egl_ || !api.eglInitialize(egl_, nullptr, nullptr)) { egl_ = nullptr; error = "the graphics driver cannot start"; return false; }
    // Desktop OpenGL where the driver has it, otherwise OpenGL ES.
    for (const bool es : {false, true}) {
      if (!es && !api.gl) continue;
      for (const int samples : {4, 0}) {
        const int wanted[] = {0x3033, 4, 0x3040, es ? 0x40 : 0x8, 0x3024, 8, 0x3023, 8, 0x3022, 8,
                              0x3032, samples ? 1 : 0, 0x3031, samples, 0x3038};
        int count = 0;
        if (!api.eglBindAPI(es ? 0x30A0 : 0x30A2) || !api.eglChooseConfig(egl_, wanted, &config_, 1, &count) || !count) continue;
        const int desktop[] = {0x3098, 3, 0x30FB, 3, 0x30FD, 1, 0x3038}, embedded[] = {0x3098, 3, 0x3038};
        context_ = api.eglCreateContext(egl_, config_, nullptr, es ? embedded : desktop);
        if (context_) { embedded_ = es; break; }
      }
      if (context_) break;
    }
    if (!context_) { error = "games need a graphics driver with OpenGL 3.3 or OpenGL ES 3.0"; return false; }

    int id = 0, count = 0;
    api.eglGetConfigAttrib(egl_, config_, 0x302E, &id);
    XVisualInfo match{}; match.id = unsigned(id);
    auto *visual = api.XGetVisualInfo(display_, 1, &match, &count);
    if (!visual || !count) { error = "the display has no suitable color format"; return false; }
    const int screen = api.XDefaultScreen(display_);
    const XID root = api.XDefaultRootWindow(display_);
    api.XSelectInput(display_, root, 1L << 22 /* PropertyChangeMask */);
    density_ = desktop_density();
    // The window starts as large as the canvas, enlarged as the desktop
    // enlarges everything on a dense screen, or as large as fits.
    const double fit = std::min({density_, api.XDisplayWidth(display_, screen) * 0.9 / width, api.XDisplayHeight(display_, screen) * 0.85 / height});
    width_ = std::max(64, int(width * fit)); height_ = std::max(64, int(height * fit));
    XSetWindowAttributes attributes{};
    attributes.colormap = api.XCreateColormap(display_, root, visual->visual, 0);
    // Selecting both button edges and motion gives X11 an implicit pointer
    // grab, including drags and releases outside this window.
    attributes.event_mask = 0x1 | 0x2 | 0x4 | 0x8 | 0x40 | 0x8000 /* ExposureMask */ | 0x20000 | 0x200000;
    window_ = api.XCreateWindow(display_, root, 0, 0, unsigned(width_), unsigned(height_), 0, visual->depth, 1, visual->visual,
                                0x8 | 0x800 | 0x2000, &attributes);
    api.XFree(visual);
    if (!window_) { error = "the window cannot be created"; return false; }
    // Request actual key-up reports on this connection. Otherwise X11 may
    // split the synthetic up/down pair of a held key across two polls.
    int detectable = 0;
    api.XkbSetDetectableAutoRepeat(display_, 1, &detectable);
    detectable_ = detectable != 0;
    // Use the desktop input method without changing the program's C locale.
    if (!api.XSetLocaleModifiers(nullptr)) api.XSetLocaleModifiers("");
    im_ = api.XOpenIM(display_, nullptr, nullptr, nullptr);
    if (!im_) {
      // A remote session may inherit XMODIFIERS without its input server.
      // Use Xlib's local compose tables, then restore the desktop setting.
      api.XSetLocaleModifiers("@im=none");
      im_ = api.XOpenIM(display_, nullptr, nullptr, nullptr);
      api.XSetLocaleModifiers("");
    }
    if (im_) {
      // The local compose table and some input servers only provide commits.
      // Prefer a client-drawn preview if the input method advertises it.
      XStyles *available = nullptr;
      if (!api.XGetIMValues(im_, "queryInputStyle", &available, nullptr) && available) {
        for (unsigned i = 0; i < available->count && !ic_; ++i) {
          const auto style = available->styles[i];
          if (style != (0x0002 | 0x0400) && style != (0x0002 | 0x0800)) continue;
          void *attributes = api.XVaCreateNestedList(0, "preeditStartCallback", &start_, "preeditDoneCallback", &done_,
                                                     "preeditDrawCallback", &draw_, "preeditCaretCallback", &caret_, nullptr);
          if (!attributes) continue;
          ic_ = api.XCreateIC(im_, "inputStyle", style, "clientWindow", window_, "focusWindow", window_,
                              "preeditAttributes", attributes, nullptr);
          api.XFree(attributes);
        }
        api.XFree(available);
      }
      if (!ic_) {
        constexpr unsigned long style = 0x0008 | 0x0400; // XIMPreeditNothing | XIMStatusNothing
        ic_ = api.XCreateIC(im_, "inputStyle", style, "clientWindow", window_, "focusWindow", window_, nullptr);
      }
    }
    const Atom utf8 = api.XInternAtom(display_, "UTF8_STRING", 0), name = api.XInternAtom(display_, "_NET_WM_NAME", 0);
    utf8_ = utf8;
    clipboard_ = api.XInternAtom(display_, "CLIPBOARD", 0);
    targets_ = api.XInternAtom(display_, "TARGETS", 0);
    plain_ = api.XInternAtom(display_, "text/plain;charset=utf-8", 0);
    plain_text_ = api.XInternAtom(display_, "text/plain", 0);
    transfer_ = api.XInternAtom(display_, "_NIL_CLIPBOARD_TEXT", 0);
    api.XChangeProperty(display_, window_, name, utf8, 8, 0, reinterpret_cast<const unsigned char *>(title.data()), int(title.size()));
    api.XChangeProperty(display_, window_, 39 /* WM_NAME */, utf8, 8, 0, reinterpret_cast<const unsigned char *>(title.data()), int(title.size()));
    // The program's name lets desktops match the window to its launcher.
    std::string program;
    std::ifstream("/proc/self/comm") >> program;
    XClassHint hint{program.c_str(), program.c_str()};
    api.XSetClassHint(display_, window_, &hint);
    delete_ = api.XInternAtom(display_, "WM_DELETE_WINDOW", 0);
    api.XSetWMProtocols(display_, window_, &delete_, 1);
    surface_ = api.eglCreateWindowSurface(egl_, config_, window_, nullptr);
    if (!surface_ || !api.eglMakeCurrent(egl_, surface_, surface_, context_)) { error = "the window cannot show graphics"; return false; }
    api.eglSwapInterval(egl_, 1);
    api.XMapWindow(display_, window_);
    api.XFlush(display_);
    return true;
  }

  void poll(std::vector<Input> &events, bool wait) override {
    auto &api = libraries();
    if (wait && !api.XPending(display_)) {
      pollfd ready{api.XConnectionNumber(display_), POLLIN, 0};
      ::poll(&ready, 1, 250);
    }
    // One full redraw covers all exposed regions and size changes in this batch.
    bool redraw = false, settings_changed = false;
    while (api.XPending(display_)) {
      XEvent event; api.XNextEvent(display_, &event);
      // On older servers coalesce an adjacent synthetic up/down pair.
      if (!detectable_ && event.type == KeyRelease && api.XPending(display_)) {
        XEvent next; api.XPeekEvent(display_, &next);
        if (next.type == KeyPress && next.pointer.detail == event.pointer.detail && next.pointer.time == event.pointer.time)
          api.XNextEvent(display_, &event);
      }
      if (editing_ && ic_) {
        const bool filtered = api.XFilterEvent(&event, 0);
        preview(events);
        if (filtered) continue;
      }
      switch (event.type) {
      case KeyPress: case KeyRelease: {
        // F11 is the desktop's own key for full screen, so it is not the game's.
        const auto symbol = api.XLookupKeysym(&event.pointer, 0);
        if (symbol == 0xffc8) {
          if (event.type == KeyPress && !full_key_) toggle_full_screen();
          full_key_ = event.type == KeyPress;
          break;
        }
        const auto name = key_name(symbol);
        if (!name.empty()) { Input input{Input::Kind::key}; input.name = name; input.down = event.type == KeyPress; events.push_back(input); }
        if (event.type == KeyPress) commit(events, event.pointer);
        break;
      }
      case ButtonPress: case ButtonRelease:
        if (event.type == ButtonPress && (event.pointer.detail == 4 || event.pointer.detail == 5)) {
          Input input{Input::Kind::scroll};
          input.x = event.pointer.x; input.y = event.pointer.y;
          input.lines = event.pointer.detail == 4 ? -1.0 : 1.0;
          events.push_back(input);
          break;
        }
        if (event.pointer.detail != 1 || (event.type == ButtonRelease && !held_)) break;
        held_ = event.type == ButtonPress; pointer(events, event); break;
      case MotionNotify: pointer(events, event); break;
      case FocusIn: if (ic_ && editing_) api.XSetICFocus(ic_); break;
      case FocusOut: reset_composition(); held_ = full_key_ = false; events.push_back({Input::Kind::cancel}); break;
      case Expose: redraw = true; break;
      case ConfigureNotify:
        if (width_ != event.configure.width || height_ != event.configure.height) {
          width_ = event.configure.width; height_ = event.configure.height;
          redraw = true;
        }
        break;
      case UnmapNotify: reset_composition(); held_ = full_key_ = false; mapped_ = false; events.push_back({Input::Kind::suspend}); break;
      case MapNotify:
        if (!mapped_) events.push_back({Input::Kind::resume});
        mapped_ = true;
        redraw = true;
        break;
      case PropertyNotify: if (event.property.atom == resource_manager) settings_changed = true; break;
      case SelectionClear:
        // A new copy may already have reclaimed ownership.
        if (event.selection.selection == clipboard_ && api.XGetSelectionOwner(display_, clipboard_) != window_)
          copied_.clear();
        break;
      case SelectionRequest: respond(event.request); break;
      case ClientMessage: if (Atom(event.client.data[0]) == delete_) events.push_back({Input::Kind::close}); break;
      }
    }
    if (settings_changed) {
      const double next = desktop_density();
      if (next != density_) { density_ = next; redraw = true; }
    }
    if (redraw && mapped_) events.push_back({Input::Kind::redraw});
  }
  double density() override { return density_; }
  bool write_clipboard(const std::string &text) override {
    if (text.size() > text_limit) return false;
    auto &api = libraries();
    std::string copy(text);
    api.XSetSelectionOwner(display_, clipboard_, window_, 0);
    if (api.XGetSelectionOwner(display_, clipboard_) != window_) return false;
    copied_.swap(copy);
    return true;
  }
  bool read_clipboard(std::string &text) override {
    text.clear();
    auto &api = libraries();
    const auto owner = api.XGetSelectionOwner(display_, clipboard_);
    if (!owner) return false;
    if (owner == window_) { text = copied_; return true; }

    // A distinct requestor prevents a late reply to a timed-out paste from
    // satisfying a later one. Only pull its SelectionNotify from the queue.
    const auto receiver = api.XCreateWindow(display_, api.XDefaultRootWindow(display_), 0, 0, 1, 1,
                                             0, 0, 2 /* InputOnly */, nullptr, 0, nullptr);
    if (!receiver) return false;
    struct Receiver {
      Display *display; XID window;
      ~Receiver() { libraries().XDestroyWindow(display, window); }
    } cleanup{display_, receiver};
    using Clock = std::chrono::steady_clock;
    const auto deadline = Clock::now() + std::chrono::milliseconds(250);
    for (const auto target : {utf8_, plain_, plain_text_}) {
      api.XConvertSelection(display_, clipboard_, target, transfer_, receiver, 0);
      api.XFlush(display_);
      while (Clock::now() < deadline) {
        XEvent reply{};
        if (!api.XCheckTypedWindowEvent(display_, receiver, SelectionNotify, &reply)) {
          pollfd fd{api.XConnectionNumber(display_), POLLIN, 0};
          const auto left = std::chrono::duration_cast<std::chrono::milliseconds>(deadline - Clock::now()).count();
          if (left <= 0 || ::poll(&fd, 1, int(left)) <= 0) return false;
          continue;
        }
        if (reply.selection.selection != clipboard_ || reply.selection.target != target) continue;
        if (!reply.selection.property) break; // Try the next text flavor.
        if (reply.selection.property != transfer_) return false;
        Atom type = 0;
        int format = 0;
        unsigned long size = 0, extra = 0;
        unsigned char *data = nullptr;
        const int status = api.XGetWindowProperty(display_, receiver, transfer_, 0, text_limit / 4, 1, 0,
                                                  &type, &format, &size, &extra, &data);
        std::unique_ptr<void, decltype(api.XFree)> bytes(data, api.XFree);
        if (status || extra || format != 8 || size > text_limit || (!data && size) ||
            (type != utf8_ && type != plain_ && type != plain_text_)) return false;
        if (size) text.assign(reinterpret_cast<const char *>(data), size);
        return true;
      }
    }
    return false;
  }
  void text_input(bool enabled) override {
    if (editing_ == enabled) return;
    editing_ = enabled;
    if (ic_ && enabled) libraries().XSetICFocus(ic_);
    else reset_composition();
  }
  bool surface(int &width, int &height, bool &) override { width = width_; height = height_; return mapped_; }
  void present() override { libraries().eglSwapBuffers(egl_, surface_); }
  void *function(const char *name) override {
    auto &api = libraries();
    if (auto *found = api.eglGetProcAddress(name)) return found;
    return api.gl ? dlsym(api.gl, name) : nullptr;
  }
  bool embedded() const override { return embedded_; }

  bool start_sound(Mixer mixer, void *context) override {
    auto &api = libraries();
    // Format 14 is 32 bit floating, access 3 interleaved; 40 ms of buffer.
    if (!api.sound || api.snd_pcm_open(&pcm_, "default", 0, 0) < 0) { pcm_ = nullptr; return false; }
    if (api.snd_pcm_set_params(pcm_, 14, 3, 2, 48000, 1, 40000) < 0) { api.snd_pcm_close(pcm_); pcm_ = nullptr; return false; }
    playing_ = true;
    sound_ = std::thread([this, mixer, context] {
      auto &api = libraries();
      float samples[480 * 2];
      while (playing_) {
        mixer(context, samples, 480);
        const long written = api.snd_pcm_writei(pcm_, samples, 480);
        if (written < 0 && api.snd_pcm_recover(pcm_, int(written), 1) < 0) break;
      }
    });
    return true;
  }
  void stop_sound() override {
    playing_ = false;
    if (sound_.joinable()) sound_.join();
    if (pcm_) { libraries().snd_pcm_drop(pcm_); libraries().snd_pcm_close(pcm_); pcm_ = nullptr; }
  }

private:
  // XIM supplies partial edits indexed in characters, not UTF-8 bytes.
  // Keep its intermediate line separate from ordinary text commits.
  void replace_preview(const XPreeditDraw &change) {
    if (change.first < 0 || change.length < 0 || std::size_t(change.first) > composition_.size() ||
        std::size_t(change.length) > composition_.size() - std::size_t(change.first)) return;
    std::wstring replacement;
    if (const auto *text = change.text) {
      if (text->length > text_limit || (!text->wide && !text->string.bytes) ||
          (text->wide && !text->string.characters)) return; // Feedback-only update.
      if (text->wide) replacement.assign(text->string.characters, text->length);
      else {
        std::mbstate_t state{};
        const char *next = text->string.bytes;
        for (unsigned i = 0; i < text->length; ++i) {
          wchar_t scalar;
          const auto count = std::mbrtowc(&scalar, next, MB_CUR_MAX, &state);
          if (!count || count > MB_CUR_MAX) return;
          replacement += scalar;
          next += count;
        }
      }
    }
    if (composition_.size() - std::size_t(change.length) + replacement.size() > text_limit) return;
    composition_.replace(std::size_t(change.first), std::size_t(change.length), replacement);
    changed_ = true;
  }
  void preview(std::vector<Input> &events) {
    if (!changed_) return;
    changed_ = false;
    Input input{Input::Kind::preedit};
    auto &out = input.name;
    for (unsigned code : composition_) {
      if (code > 0x10ffff || (code >= 0xd800 && code <= 0xdfff)) { out.clear(); break; }
      if (code < 0x80) out += char(code);
      else {
        const int count = code < 0x800 ? 1 : code < 0x10000 ? 2 : 3;
        out += char((count == 1 ? 0xc0 : count == 2 ? 0xe0 : 0xf0) | (code >> (6 * count)));
        for (int part = count - 1; part >= 0; --part) out += char(0x80 | ((code >> (6 * part)) & 63));
      }
      if (out.size() > text_limit) { out.clear(); break; }
    }
    events.push_back(std::move(input));
  }

  void respond(const XSelectionRequest &request) {
    if (request.any.sent || request.any.window != window_ || request.selection != clipboard_ || !request.requestor) return;
    auto &api = libraries();
    XEvent reply{};
    reply.selection.any.type = SelectionNotify;
    reply.selection.any.display = display_;
    reply.selection.any.window = request.requestor;
    reply.selection.selection = request.selection;
    reply.selection.target = request.target;
    reply.selection.time = request.time;
    const Atom property = request.property ? request.property : request.target;

    // The peer may close its window between requesting and receiving text.
    // Xlib normally terminates the process on that asynchronous BadWindow.
    // Scope the trap to our two requests, forwarding other clients' errors.
    static std::mutex lock;
    static std::atomic<ErrorHandler> previous;
    static thread_local Display *responding;
    std::lock_guard<std::mutex> guard(lock);
    api.XSync(display_, 0);
    responding = display_;
    previous = api.XSetErrorHandler([](Display *display, XError *event) {
      if (display == responding && (event->request == 18 /* ChangeProperty */ || event->request == 25 /* SendEvent */))
        return 0;
      const auto handler = previous.load();
      return handler ? handler(display, event) : 0;
    });
    if (request.target == targets_) {
      const Atom offered[] = {targets_, utf8_, plain_, plain_text_};
      api.XChangeProperty(display_, request.requestor, property, 4 /* XA_ATOM */, 32, 0,
                          reinterpret_cast<const unsigned char *>(offered), 4);
      reply.selection.property = property;
    } else if (request.target == utf8_ || request.target == plain_ || request.target == plain_text_) {
      api.XChangeProperty(display_, request.requestor, property, request.target, 8, 0,
                          reinterpret_cast<const unsigned char *>(copied_.data()), int(copied_.size()));
      reply.selection.property = property;
    }
    api.XSendEvent(display_, request.requestor, 0, 0, &reply);
    api.XSync(display_, 0);
    api.XSetErrorHandler(previous.load());
    responding = nullptr;
  }

  void reset_composition() {
    if (!ic_) return;
    auto &api = libraries();
    if (auto *pending = api.Xutf8ResetIC(ic_)) api.XFree(pending);
    api.XUnsetICFocus(ic_);
    composition_.clear();
    changed_ = false;
  }

  void commit(std::vector<Input> &events, XPointer &key) {
    // Leave Control, Alt and Super combinations for shortcuts. AltGr uses
    // the layout's level switch (normally Mod5), so it still produces text.
    if (key.state & (4 | 8 | 64)) return;
    auto &api = libraries();
    unsigned long symbol = 0;
    char buffer[64];
    Input input{Input::Kind::text};
    if (ic_) {
      int status = 0;
      int size = api.Xutf8LookupString(ic_, &key, buffer, sizeof buffer, &symbol, &status);
      preview(events);
      if (status == -1 /* XBufferOverflow */) {
        if (size <= 0 || size > 16384) return;
        input.name.resize(std::size_t(size));
        size = api.Xutf8LookupString(ic_, &key, input.name.data(), size, &symbol, &status);
        preview(events);
        if (size <= 0 || std::size_t(size) > input.name.size()) return;
        input.name.resize(std::size_t(size));
      } else if (size > 0 && std::size_t(size) <= sizeof buffer) input.name.assign(buffer, std::size_t(size));
      if (status != 2 /* XLookupChars */ && status != 4 /* XLookupBoth */) return;
    } else {
      // XLookupString resolves the keyboard layout but returns Latin-1.
      if (api.XLookupString(&key, buffer, sizeof buffer, &symbol, nullptr) != 1) return;
      const auto byte = static_cast<unsigned char>(buffer[0]);
      if (byte < 128) input.name.push_back(char(byte));
      else if (byte >= 160) {
        input.name.push_back(char(0xc0 | (byte >> 6)));
        input.name.push_back(char(0x80 | (byte & 63)));
      }
    }
    if (!input.name.empty() && static_cast<unsigned char>(input.name[0]) >= 32 && input.name[0] != 127)
      events.push_back(std::move(input));
  }

  // XResourceManagerString is a snapshot at XOpenDisplay. Read the root
  // property directly so changing Xft.dpi wakes an already open canvas.
  double desktop_density() {
    auto &api = libraries();
    Atom type = 0;
    int format = 0;
    unsigned long length = 0, remainder = 0;
    unsigned char *data = nullptr;
    api.XGetWindowProperty(display_, api.XDefaultRootWindow(display_), resource_manager, 0, 65536, 0,
                           31 /* XA_STRING */, &type, &format, &length, &remainder, &data);
    const char *resources = format == 8 ? reinterpret_cast<const char *>(data) : nullptr;
    const char *found = resources ? std::strstr(resources, "Xft.dpi:") : nullptr;
    const double dpi = found ? std::atof(found + 8) : 96;
    if (data) api.XFree(data);
    return dpi > 96 && dpi < 960 ? dpi / 96 : 1.0;
  }
  void toggle_full_screen() {
    auto &api = libraries();
    XEvent request{};
    request.client.any.type = ClientMessage; request.client.any.window = window_;
    request.client.message = api.XInternAtom(display_, "_NET_WM_STATE", 0); request.client.format = 32;
    request.client.data[0] = 2; // toggle
    request.client.data[1] = long(api.XInternAtom(display_, "_NET_WM_STATE_FULLSCREEN", 0));
    request.client.data[3] = 1; // asked for by the user
    // SubstructureRedirectMask | SubstructureNotifyMask, as the window manager expects.
    api.XSendEvent(display_, api.XDefaultRootWindow(display_), 0, (1L << 20) | (1L << 19), &request);
    api.XFlush(display_);
  }
  void pointer(std::vector<Input> &events, const XEvent &event) {
    Input input{Input::Kind::pointer};
    input.x = event.pointer.x; input.y = event.pointer.y; input.down = held_;
    events.push_back(input);
  }
  Display *display_ = nullptr;
  void *im_ = nullptr, *ic_ = nullptr;
  std::wstring composition_;
  bool changed_ = false;
  XCallback<int> start_{this, [](void *, void *data, void *) {
    static_cast<LinuxPlatform *>(data)->composition_.clear();
    return int(text_limit);
  }};
  XCallback<void> done_{this, [](void *, void *data, void *) {
    auto &self = *static_cast<LinuxPlatform *>(data);
    self.composition_.clear();
    self.changed_ = true;
  }};
  XCallback<void> draw_{this, [](void *, void *data, void *details) {
    auto &self = *static_cast<LinuxPlatform *>(data);
    try {
      if (details) self.replace_preview(*static_cast<XPreeditDraw *>(details));
    } catch (...) { self.composition_.clear(); self.changed_ = true; }
  }};
  XCallback<void> caret_{this, [](void *, void *, void *) {}};
  bool editing_ = false, detectable_ = false, full_key_ = false;
  void *egl_ = nullptr, *config_ = nullptr, *context_ = nullptr, *surface_ = nullptr, *pcm_ = nullptr;
  XID window_ = 0;
  Atom delete_ = 0;
  Atom clipboard_ = 0, targets_ = 0, utf8_ = 0, plain_ = 0, plain_text_ = 0, transfer_ = 0;
  std::string copied_;
  int width_ = 0, height_ = 0;
  double density_ = 1.0;
  bool embedded_ = false, mapped_ = true, held_ = false;
  std::atomic<bool> playing_{false};
  std::thread sound_;
};
} // namespace

bool platform_available() { return libraries().ready; }
std::unique_ptr<Platform> open_platform(const std::string &title, int width, int height, std::string &error) {
  auto platform = std::make_unique<LinuxPlatform>();
  if (!platform->open(title, width, height, error)) return nullptr;
  return platform;
}
} // namespace ny::game

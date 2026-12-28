/* Synthetic ABI peer, never a browser provider. SPDX-License-Identifier: MIT */
#define NILWEBVIEW_PROVIDER_BUILD
#include "../common/webview_provider_v1.h"
#include "../common/webview_browser_v1.h"
#include "../common/webview_folder_v1.h"
#include "../common/webview_microphone_v1.h"
#include "../common/webview_preview_v1.h"
#include "../common/webview_screenshot_v1.h"
#include "../common/webview_window_control_v1.h"
#if defined(__linux__) && defined(NILWV_FIXTURE_BROWSER)
#include <dlfcn.h>
#include <map>
#include "../common/webview_gtk4_v1.h"
#endif
#include <atomic>
#include <cstdint>
#include <deque>
#include <string>
#include <utility>
#include <vector>

struct SyntheticWindow {
  bool open = false, event = false;
  std::int64_t kind = NILWV_EVENT_READY, operation = 0;
  std::string payload, detail, control;
#ifdef NILWV_FIXTURE_BROWSER
  std::int64_t window_state = NILWV_WINDOW_STATE_CAN_KEEP_ABOVE;
  std::int64_t microphone_state = NILWV_MICROPHONE_IDLE;
  bool microphone_renewable = false, microphone_renew_pending = false;
  bool enabled = false;
  std::vector<std::string> history;
  std::size_t position = 0;
  std::deque<std::pair<std::int64_t, std::string>> pending;
  std::string reported_uri;

  void location_changed() {
    for (auto kind : {NILWV_BROWSER_STARTED, NILWV_BROWSER_COMMITTED, NILWV_BROWSER_FINISHED})
      pending.emplace_back(kind, history.at(position));
  }
#endif
};
struct nilwv_context_v1 : SyntheticWindow {
#if defined(__linux__) && defined(NILWV_FIXTURE_BROWSER)
  // Mounted GTK entries and the standalone synthetic window (17) share
  // a context. Leave capacity enforcement to the runtime under test.
  std::map<std::int64_t, void *> children;
  std::int64_t next_child = 18;
  void (*visible)(void *, int) = nullptr;
  void (*unparent)(void *) = nullptr;
  ~nilwv_context_v1() {
    for (const auto &child : children) unparent(child.second);
  }
#endif
};
namespace {
std::atomic<std::int64_t> contexts{0}, releases{0};
void ok(nilwv_result_v1 *r, std::int64_t value = 1) { *r = {sizeof(*r), 0, value, {nullptr, 0}}; }
void bad(nilwv_result_v1 *r) { static const char text[] = "synthetic invalid handle"; *r = {sizeof(*r), NILWV_E_HANDLE, 0, {text, sizeof(text)-1}}; }
void probe(nilwv_result_v1 *r) { ok(r); }
void create(nilwv_context_v1 **c, nilwv_result_v1 *r) { *c = new nilwv_context_v1; ++contexts; ok(r); }
void destroy(nilwv_context_v1 *c) { delete c; --contexts; }
void window(nilwv_context_v1 *c, nilwv_text_v1, std::int64_t, std::int64_t, nilwv_result_v1 *r) {
  if (c->open) { bad(r); return; }
  static_cast<SyntheticWindow &>(*c) = {};
  c->open = c->event = true; c->kind = NILWV_EVENT_READY; ok(r, 17);
}
void show(nilwv_context_v1 *c, std::int64_t w, nilwv_result_v1 *r) {
#if defined(__linux__) && defined(NILWV_FIXTURE_BROWSER)
  const auto child = c->children.find(w);
  if (child != c->children.end()) { c->visible(child->second, 1); ok(r); return; }
#endif
  if (!c->open || w != 17) { bad(r); return; }
  ok(r);
}
void navigate(nilwv_context_v1 *c, std::int64_t w, nilwv_text_v1 url, nilwv_result_v1 *r) {
  if (!c->open || w != 17) { bad(r); return; }
  c->event = true; c->kind = NILWV_EVENT_NAVIGATION_COMPLETED; c->operation = 31; c->payload = "\"about:blank\""; ok(r, 31);
#ifdef NILWV_FIXTURE_BROWSER
  if (c->enabled) {
    if (!c->history.empty()) c->history.resize(c->position + 1);
    c->history.emplace_back(url.data, url.size);
    c->position = c->history.size() - 1;
    c->location_changed();
    c->payload = "\"" + c->history.back() + "\"";
  }
#else
  (void)url;
#endif
}
void script(nilwv_context_v1 *c, std::int64_t w, nilwv_text_v1 body, nilwv_result_v1 *r) {
  if (!c->open || w != 17) { bad(r); return; }
  c->event = true; c->kind = NILWV_EVENT_SCRIPT_COMPLETED; c->operation = 32;
  const std::string value(body.data, body.size);
  c->control = value;
  c->payload = value == "bad-json" ? "{invalid" : "{\"answer\":42}";
#ifdef NILWV_FIXTURE_BROWSER
  if (value == "test-microphone-grant" && c->microphone_state == NILWV_MICROPHONE_ARMED)
    c->microphone_state = NILWV_MICROPHONE_GRANTED;
#endif
  if (value == "surrogate") c->payload = "\"\\ud800\"";
  if (value == "deep33" || value == "deep64" || value == "deep65") {
    const auto depth = value == "deep33" ? 33 : value == "deep64" ? 64 : 65;
    c->payload = std::string(depth, '[') + "0" + std::string(depth, ']');
  }
  if (value == "bad-message") { c->kind = NILWV_EVENT_PAGE_MESSAGE; c->operation = 0; c->payload.clear(); }
  c->detail = value == "bad-text" ? std::string("\xc0\xaf", 2) : "";
  ok(r, 32);
}
void poll(nilwv_context_v1 *c, std::int64_t w, nilwv_result_v1 *r) {
  if (!c->open || w != 17) { bad(r); return; } ok(r, c->event ? 19 : 0);
}
void number(nilwv_context_v1 *c, std::int64_t e, nilwv_text_v1 property, nilwv_result_v1 *r) {
  if (!c->event || e != 19) { bad(r); return; }
  const std::string field(property.data, property.size);
  if (field == "window") ok(r,17);
  else if (field == "kind") ok(r,c->kind);
  else if (field == "sequence") ok(r,1);
  else if (field == "operation") ok(r,c->operation);
  else if (field == "value_kind") ok(r,c->payload.empty() ? NILWV_VALUE_NONE : NILWV_VALUE_JSON);
  else if (field == "source_kind") ok(r,c->control == "bad-origin" ? NILWV_SOURCE_NATIVE_ORIGIN : c->control == "bad-url" ? NILWV_SOURCE_NATIVE_URL : 0);
  else if (field == "frame_kind") ok(r,c->control == "bad-frame" ? NILWV_FRAME_MAIN : 0);
  else if (field == "failure_kind") ok(r,0);
  else bad(r);
}
void text(nilwv_context_v1 *c, std::int64_t e, nilwv_text_v1 property, nilwv_result_v1 *r) {
  if (!c->event || e != 19) { bad(r); return; }
  const std::string field(property.data, property.size);
  ok(r,0);
  if (field == "payload_json") r->text = {c->payload.data(), c->payload.size()};
  else if (field == "detail") r->text = {c->detail.data(), c->detail.size()};
  else if (field != "source_url" && field != "source_origin") bad(r);
}
void release(nilwv_context_v1 *c, std::int64_t e, nilwv_result_v1 *r) {
  if (!c->event || e != 19) { bad(r); return; }
  c->event = false; c->payload.assign("released storage"); c->detail.assign("released storage"); ++releases; ok(r);
}
void close(nilwv_context_v1 *c, std::int64_t w, nilwv_result_v1 *r) {
#if defined(__linux__) && defined(NILWV_FIXTURE_BROWSER)
  const auto child = c->children.find(w);
  if (child != c->children.end()) {
    c->unparent(child->second);
    c->children.erase(child);
    ok(r); return;
  }
#endif
  if (!c->open || w != 17) { bad(r); return; }
  c->open = c->event = false; ok(r);
}
const nilwv_api_v1 api{
#ifdef NILWV_FIXTURE_BAD_ABI
  2,
#else
  NILWV_ABI_V1,
#endif
  sizeof(nilwv_api_v1), 0, "synthetic", "test-only", probe, create, destroy,
  window, show, navigate, navigate, script, poll, number, text, release, close};
}
extern "C" NILWV_EXPORT const nilwv_api_v1 *NILWV_CALL
nilwebview_provider_v1_get_api(std::uint32_t version, std::uint32_t size) {
  return version == NILWV_ABI_V1 && size <= sizeof(api) ? &api : nullptr;
}
extern "C" NILWV_EXPORT std::int64_t nilwebview_fixture_live_contexts() { return contexts; }
extern "C" NILWV_EXPORT std::int64_t nilwebview_fixture_releases() { return releases; }

#ifdef NILWV_FIXTURE_BROWSER
#if defined(__linux__)
extern "C" NILWV_EXPORT void NILWV_CALL nilwebview_provider_v1_mount_gtk4(
    nilwv_context_v1 *c, void *box, nilwv_result_v1 *r) {
  static void *gtk = dlopen("libgtk-4.so.1", RTLD_NOLOAD | RTLD_NOW | RTLD_LOCAL);
  if (!gtk || !box) { bad(r); return; }
  auto entry = reinterpret_cast<void *(*)()>(dlsym(gtk, "gtk_entry_new"));
  auto append = reinterpret_cast<void (*)(void *, void *)>(dlsym(gtk, "gtk_box_append"));
  c->visible = reinterpret_cast<decltype(c->visible)>(dlsym(gtk, "gtk_widget_set_visible"));
  c->unparent = reinterpret_cast<decltype(c->unparent)>(dlsym(gtk, "gtk_widget_unparent"));
  if (!entry || !append || !c->visible || !c->unparent) { bad(r); return; }
  const auto handle = c->next_child++;
  auto *child = entry();
  c->children.emplace(handle, child);
  c->visible(child, 0);
  append(box, child);
  ok(r, handle);
}
#endif
// Synthetic window 17 stands in for a mounted view without requiring GTK.
extern "C" NILWV_EXPORT void NILWV_CALL nilwebview_provider_v1_browser(
    nilwv_context_v1 *c, std::int64_t w, std::int64_t command, nilwv_result_v1 *r) {
  if (!c->open || w != 17 || (!c->enabled && command != NILWV_BROWSER_ENABLE)) {
    bad(r); return;
  }
  ok(r);
  const auto text = [&](std::int64_t number, const std::string &uri) {
    c->reported_uri = uri;
    r->number = number;
    r->text = {c->reported_uri.data(), c->reported_uri.size()};
  };
  // evaluate_function selects individual malformed replies for contract tests.
  if (c->control == "unexpected-text") { text(1, "unexpected"); return; }
  if (c->control == "unexpected-number") { ok(r, 7); return; }
  if (c->control == "empty-event") { ok(r, NILWV_BROWSER_STARTED); return; }
  if (c->control == "unknown-event") { text(7, "https://example.test"); return; }
  if (c->control == "stray-uri") { text(0, "https://example.test"); return; }
  if (c->control == "bad-utf8") { text(0, "\xc0\xaf"); return; }
  if (c->control == "nul-uri") { text(0, std::string("a\0b", 3)); return; }
  if (c->control == "oversize") { r->text = {"x", NILWV_MAX_TEXT_BYTES + 1}; return; }
  if (c->control == "null-data") { r->text = {nullptr, 2}; return; }
  switch (command) {
  case NILWV_BROWSER_ENABLE:
    c->enabled = true; break;
  case NILWV_BROWSER_BACK:
    if (!c->position) { bad(r); return; }
    --c->position; c->location_changed(); break;
  case NILWV_BROWSER_FORWARD:
    if (c->position + 1 >= c->history.size()) { bad(r); return; }
    ++c->position; c->location_changed(); break;
  case NILWV_BROWSER_RELOAD:
    if (c->history.empty()) { bad(r); return; }
    c->location_changed(); break;
  case NILWV_BROWSER_STOP:
    break;
  case NILWV_BROWSER_CAN_BACK:
    ok(r, c->position != 0); break;
  case NILWV_BROWSER_CAN_FORWARD:
    ok(r, c->position + 1 < c->history.size()); break;
  case NILWV_BROWSER_POLL:
    if (c->pending.empty()) { ok(r, 0); break; }
    text(c->pending.front().first, c->pending.front().second);
    c->pending.pop_front();
    break;
  case NILWV_BROWSER_URI:
    text(0, c->history.empty() ? "" : c->history.at(c->position)); break;
  default:
    // An invalid command must be rejected before entering the provider.
    ok(r);
  }
}

// This operation has no UI and opens no file. The title selects a
// synthetic path, cancellation, or malformed payload for the snapshot test.
extern "C" NILWV_EXPORT void NILWV_CALL
nilwebview_provider_v1_select_file(nilwv_context_v1 *context, std::int64_t handle,
                                  nilwv_text_v1 title, nilwv_text_v1, nilwv_result_v1 *out) {
  if (!context || !context->open || handle != 17 || context->event) { bad(out); return; }
  const std::string mode(title.data ? title.data : "", title.size);
  context->kind = NILWV_EVENT_FILE_SELECTION_COMPLETED;
  context->operation = 42;
  context->payload = mode == "cancel" ? "null" : mode == "malformed" ? "[]" : R"("/fixture/file.txt")";
  context->detail.clear();
  context->event = true;
  ok(out, context->operation);
}

extern "C" NILWV_EXPORT void NILWV_CALL
nilwebview_provider_v1_preview(nilwv_context_v1 *context, std::int64_t handle,
                              std::int64_t command, nilwv_text_v1 input, nilwv_result_v1 *out) {
  if (!context || !context->open || handle != 17) { bad(out); return; }
  const std::string argument(input.data ? input.data : "", input.size);
  switch (command) {
  case NILWV_PREVIEW_SNAPSHOT_BEGIN:
    context->detail = "44";
    break;
  case NILWV_PREVIEW_SNAPSHOT_POLL:
    context->detail = argument == "99" ? R"({"status":"ready","width":4096,"height":4096,"bytes":8})"
                                      : R"({"status":"ready","width":3,"height":1,"bytes":8})";
    break;
  case NILWV_PREVIEW_SNAPSHOT_READ:
    context->detail = argument == "99:0" ? "AB=C" : "iVBORw0KGgo=";
    break;
  case NILWV_PREVIEW_INSPECT_BEGIN:
    context->detail = "57";
    break;
  case NILWV_PREVIEW_INSPECT_POLL:
    if (argument == "99") context->detail = R"({"status":"unknown","url":""})";
    else if (argument == "98")
      context->detail = R"({"status":"ready","url":")" + std::string(NILWV_PREVIEW_INSPECT_MAX_REPLY, 'z') + R"json("})json";
    else if (argument == "56") context->detail = R"({"status":"pending"})";
    else context->detail = R"({"status":"ready","url":"http://127.0.0.1:8123","title":"Preview","text":"Fixture","truncated":false,"messages":0,"problems":[]})";
    break;
  case NILWV_PREVIEW_INSPECT_CANCEL:
  case NILWV_PREVIEW_SNAPSHOT_CANCEL:
    context->detail.clear();
    break;
  default: bad(out); return;
  }
  ok(out, 0);
  out->text = {context->detail.data(), context->detail.size()};
}

extern "C" NILWV_EXPORT void NILWV_CALL
nilwebview_provider_v1_screenshot(nilwv_context_v1 *context, std::int64_t handle,
                                  std::int64_t command, nilwv_text_v1 input, nilwv_result_v1 *out) {
  if (!context || !context->open || handle != 17) { bad(out); return; }
  const std::string argument(input.data ? input.data : "", input.size);
  switch (command) {
  case NILWV_SCREENSHOT_PROBE: context->detail = "available"; break;
  case NILWV_SCREENSHOT_BEGIN: context->detail = "74"; break;
  case NILWV_SCREENSHOT_POLL:
    context->detail = argument == "99" ? R"({"status":"ready","width":4096,"height":4096,"bytes":100})"
                                      : R"({"status":"ready","width":16,"height":8,"bytes":100})";
    break;
  case NILWV_SCREENSHOT_READ: context->detail = argument == "99:0" ? "AB=C" : "iVBORw0KGgo="; break;
  case NILWV_SCREENSHOT_CANCEL: context->detail.clear(); break;
  default: bad(out); return;
  }
  ok(out, 0);
  out->text = {context->detail.data(), context->detail.size()};
}

extern "C" NILWV_EXPORT void NILWV_CALL
nilwebview_provider_v1_microphone(nilwv_context_v1 *context, std::int64_t handle,
                                 std::int64_t command, nilwv_text_v1, nilwv_result_v1 *out) {
  if (!context || !context->open || handle != 17) { bad(out); return; }
  switch (command) {
  case NILWV_MICROPHONE_RENEWAL_SUPPORTED:
    if (context->control == "legacy-microphone") { bad(out); return; }
    ok(out, 1);
    return;
  case NILWV_MICROPHONE_ARM:
  case NILWV_MICROPHONE_ARM_SESSION:
  case NILWV_MICROPHONE_ARM_RENEWABLE_SESSION:
    if (context->microphone_state != NILWV_MICROPHONE_IDLE ||
        (command == NILWV_MICROPHONE_ARM_RENEWABLE_SESSION && context->control == "legacy-microphone")) {
      bad(out);
      return;
    }
    context->microphone_state = NILWV_MICROPHONE_ARMED;
    context->microphone_renewable = command == NILWV_MICROPHONE_ARM_RENEWABLE_SESSION;
    break;
  case NILWV_MICROPHONE_RENEW_SESSION:
    if (!context->microphone_renewable || context->microphone_state != NILWV_MICROPHONE_GRANTED) {
      bad(out);
      return;
    }
    if (context->control == "bad-microphone-renewal") { ok(out, NILWV_MICROPHONE_ENDED); return; }
    context->microphone_renew_pending = !context->microphone_renew_pending;
    if (context->microphone_renew_pending) { ok(out, NILWV_MICROPHONE_RENEW_PENDING); return; }
    break;
  case NILWV_MICROPHONE_REVOKE:
    context->microphone_state = NILWV_MICROPHONE_ENDED;
    break;
  case NILWV_MICROPHONE_QUERY:
    break;
  default:
    bad(out);
    return;
  }
  ok(out, context->microphone_state);
}

extern "C" NILWV_EXPORT void NILWV_CALL
nilwebview_provider_v1_window_control(nilwv_context_v1 *context, std::int64_t handle,
                                    std::int64_t command, nilwv_result_v1 *out) {
  if (!context || !context->open || handle != 17) { bad(out); return; }
  switch (command) {
  case NILWV_WINDOW_QUERY_PRESENTATION:
    ok(out, context->control == "bad-presentation" ? -1 : context->control == "unmapped-window" ? 0 : 27);
    return;
  case NILWV_WINDOW_QUERY_CLIENT_CHROME:
    if (context->control == "legacy-window-control") { bad(out); return; }
    ok(out, context->control == "unsupported-chrome" ? 0 : 1);
    return;
  case NILWV_WINDOW_QUERY_STATE:
    ok(out, context->control == "bad-window-state" ? 64 : context->window_state);
    return;
  case NILWV_WINDOW_MINIMIZE: context->window_state |= NILWV_WINDOW_STATE_MINIMIZED; break;
  case NILWV_WINDOW_MAXIMIZE: context->window_state |= NILWV_WINDOW_STATE_MAXIMIZED; break;
  case NILWV_WINDOW_UNMAXIMIZE: context->window_state &= ~NILWV_WINDOW_STATE_MAXIMIZED; break;
  case NILWV_WINDOW_FULLSCREEN: context->window_state |= NILWV_WINDOW_STATE_FULLSCREEN; break;
  case NILWV_WINDOW_UNFULLSCREEN: context->window_state &= ~NILWV_WINDOW_STATE_FULLSCREEN; break;
  case NILWV_WINDOW_KEEP_ABOVE: context->window_state |= NILWV_WINDOW_STATE_ABOVE; break;
  case NILWV_WINDOW_CLEAR_ABOVE: context->window_state &= ~NILWV_WINDOW_STATE_ABOVE; break;
  case NILWV_WINDOW_DECORATE: context->window_state |= NILWV_WINDOW_STATE_DECORATED; break;
  case NILWV_WINDOW_UNDECORATE: context->window_state &= ~NILWV_WINDOW_STATE_DECORATED; break;
  case NILWV_WINDOW_FIX_SIZE:
  case NILWV_WINDOW_ALLOW_RESIZE:
  case NILWV_WINDOW_CLEAR_BACKGROUND:
  case NILWV_WINDOW_RESTORE_BACKGROUND:
  case NILWV_WINDOW_SKIP_TASKBAR:
  case NILWV_WINDOW_USE_TASKBAR:
  case NILWV_WINDOW_SHOW_INACTIVE: break;
  default: bad(out); return;
  }
  ok(out);
}

extern "C" NILWV_EXPORT void NILWV_CALL
nilwebview_provider_v1_window_bounds(nilwv_context_v1 *context, std::int64_t handle,
                                    std::int64_t x, std::int64_t y, std::int64_t width,
                                    std::int64_t height, nilwv_result_v1 *out) {
  if (!context || !context->open || handle != 17) { bad(out); return; }
  ok(out, 0);
  if (!x && !y && width == -1 && height == -1) {
    static const char work_area[] = R"({"x":0,"y":24,"width":1280,"height":1000})";
    out->text = {work_area, sizeof(work_area) - 1};
  }
}

extern "C" NILWV_EXPORT void NILWV_CALL
nilwebview_provider_v1_set_minimum_window_size(nilwv_context_v1 *context, std::int64_t handle,
                                               std::int64_t width, std::int64_t height, nilwv_result_v1 *out) {
  if (!context || !context->open || handle != 17 || (width != 280 && width != 0) || height != 180) {
    bad(out); return;
  }
  ok(out);
}
#endif

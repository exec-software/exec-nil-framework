/* Synthetic ABI peer, never a browser provider. SPDX-License-Identifier: MIT */
#define NILWEBVIEW_PROVIDER_BUILD
#include "../common/webview_provider_v1.h"
#include "../common/webview_browser_v1.h"
#if defined(__linux__) && defined(NILWV_FIXTURE_BROWSER)
#include <dlfcn.h>
#include <map>
#include <string_view>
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
  bool enabled = false;
  std::vector<std::string> history;
  std::size_t position = 0;
  std::deque<std::pair<std::int64_t, std::string>> pending;
  std::string reported_uri;
  bool links_enabled = false;
  std::deque<std::string> links;
  bool downloads_enabled = false, download_pending = false;
  std::string reported_download;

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
// Observe the provider boundary through the synthetic peer only. No GTK
// session or production runtime instrumentation is needed for this probe.
thread_local void (*on_destroy)(void *) = nullptr;
thread_local void *destroy_data = nullptr;
void ok(nilwv_result_v1 *r, std::int64_t value = 1) { *r = {sizeof(*r), 0, value, {nullptr, 0}}; }
void bad(nilwv_result_v1 *r) { static const char text[] = "synthetic invalid handle"; *r = {sizeof(*r), NILWV_E_HANDLE, 0, {text, sizeof(text)-1}}; }
void probe(nilwv_result_v1 *r) { ok(r); }
void create(nilwv_context_v1 **c, nilwv_result_v1 *r) { *c = new nilwv_context_v1; ++contexts; ok(r); }
void destroy(nilwv_context_v1 *c) {
  delete c;
  --contexts;
  if (on_destroy) on_destroy(destroy_data);
}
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
#ifdef NILWV_FIXTURE_BROWSER
  // Simulate two user requests independently of document loads and history.
  if (value == "offer-links" && c->links_enabled) {
    c->links.emplace_back("https://links.test/one?x=1#part");
    c->links.emplace_back("HtTp://links.test:8080/two");
  }
#endif
  c->payload = value == "bad-json" ? "{invalid" : "{\"answer\":42}";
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
extern "C" NILWV_EXPORT void nilwebview_fixture_watch_destroy(void (*observer)(void *), void *data) {
  on_destroy = observer;
  destroy_data = data;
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
#ifndef NILWV_FIXTURE_LEGACY_MOUNT
extern "C" NILWV_EXPORT void NILWV_CALL nilwebview_provider_v1_mount_profile_gtk4(
    nilwv_context_v1 *c, void *box, nilwv_text_v1 directory, nilwv_result_v1 *r) {
  // No filesystem access. Require the precise UTF-8 bytes and byte count so
  // a missing, truncated or altered argument cannot pass as an ordinary mount.
  constexpr std::string_view expected = "/tmp/nil profile-\xcf\x80";
  if (!directory.data || directory.size != expected.size() ||
      std::string_view(directory.data, directory.size) != expected) {
    static constexpr char message[] = "synthetic profile refused";
    *r = {sizeof(*r), NILWV_E_ARGUMENT, 0, {message, sizeof(message) - 1}};
    return;
  }
  nilwebview_provider_v1_mount_gtk4(c, box, r);
}

// No transfer or filesystem access. Window 17 provides one borrowed event
// and checks the exact destination bytes supplied by the host.
extern "C" NILWV_EXPORT void NILWV_CALL nilwebview_provider_v1_download(
    nilwv_context_v1 *c, std::int64_t w, std::int64_t command, std::int64_t transfer,
    nilwv_text_v1 path, nilwv_result_v1 *r) {
  ok(r, 0);
  // Any forwarded invalid request would succeed, failing the caller's test.
  if (c->control == "download-accept-any") return;
  if (!c->open || w != 17) { bad(r); return; }
  if (c->control == "unexpected-number") { ok(r, 7); return; }
  if (c->control == "unexpected-text") { r->text = {"unexpected", 10}; return; }
  if (c->control == "bad-utf8") { r->text = {"\xc0\xaf", 2}; return; }
  if (c->control == "nul-event") { r->text = {"a\0b", 3}; return; }

  c->reported_download.assign("overwritten");
  if (command == 1 && transfer == 0 && path.size == 0) {
    c->downloads_enabled = c->download_pending = true;
    return;
  }
  if (c->downloads_enabled) {
    if (command == 2 && transfer == 0 && path.size == 0) {
      if (c->download_pending) {
        c->download_pending = false;
        c->reported_download = R"({"id":41})";
        r->text = {c->reported_download.data(), c->reported_download.size()};
      }
      return;
    }
    constexpr std::string_view expected = "/tmp/nil download-\xcf\x80";
    if (command == 3 && transfer == 41 && path.data && path.size == expected.size() &&
        std::string_view(path.data, path.size) == expected) return;
    if (command == 4 && transfer == 42 && path.size == 0) return;
  }
  static constexpr char message[] = "synthetic download refused";
  *r = {sizeof(*r), NILWV_E_ARGUMENT, 0, {message, sizeof(message) - 1}};
}
#endif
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
  if (c->control == "zero-action") { ok(r, 0); return; }
  if (c->control == "numbered-link") { text(1, "https://links.test/"); return; }
  if (c->control == "file-link") { text(0, "file:///tmp/document"); return; }
  if (c->control == "script-link") { text(0, "javascript:void(0)"); return; }
  if (c->control == "relative-link") { text(0, "//links.test/"); return; }
  if (c->control == "empty-authority") { text(0, "https://"); return; }
  if (c->control == "path-only") { text(0, "http:///path"); return; }
  if (c->control == "port-only") { text(0, "https://:443/"); return; }
  if (c->control == "empty-host") { text(0, "https://user@/"); return; }
  if (c->control == "empty-ip") { text(0, "https://[]/"); return; }
  if (c->control == "unclosed-ip") { text(0, "http://[::1/"); return; }
  if (c->control == "ipv6") { text(0, "http://[::1]:8080/"); return; }
  if (c->control == "query-only") { text(0, "https://?query"); return; }
  if (c->control == "fragment-only") { text(0, "http://#part"); return; }
  if (c->control == "space-link") { text(0, "https://links.test/x y"); return; }
  if (c->control == "tab-link") { text(0, "http://links.test/\t"); return; }
  if (c->control == "control-link") { text(0, "https://links.test/\x7f"); return; }
  if (c->control == "backslash-link") { text(0, "http://links.test\\path"); return; }
  if (c->control == "utf8-link") { text(0, "https://links.test/\xc0\xaf"); return; }
  if (c->control == "nul-link") { text(0, std::string("https://links.test/") + '\0' + "x"); return; }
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
#ifdef NILWV_FIXTURE_LEGACY_MOUNT
  case NILWV_BROWSER_ENABLE_LINKS:
  case NILWV_BROWSER_POLL_LINK: {
    static constexpr char message[] = "synthetic browser does not support links";
    *r = {sizeof(*r), NILWV_E_ARGUMENT, 0, {message, sizeof(message) - 1}};
    break;
  }
#else
  case NILWV_BROWSER_ENABLE_LINKS:
    c->links_enabled = true; break;
  case NILWV_BROWSER_POLL_LINK:
    if (!c->links_enabled) { bad(r); return; }
    if (c->links.empty()) { text(0, ""); break; }
    text(0, c->links.front());
    c->links.pop_front();
    break;
#endif
  default:
    // An invalid command must be rejected before entering the provider.
    ok(r);
  }
}
#endif

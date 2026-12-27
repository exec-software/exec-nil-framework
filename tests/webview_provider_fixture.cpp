/* Synthetic ABI peer, never a browser provider. SPDX-License-Identifier: MIT */
#define NILWEBVIEW_PROVIDER_BUILD
#include "../common/webview_provider_v1.h"
#include "../common/webview_browser_v1.h"
#include <atomic>
#include <cstdint>
#include <deque>
#include <string>
#include <utility>
#include <vector>

struct nilwv_context_v1 {
  bool open = false, event = false;
  std::int64_t kind = NILWV_EVENT_READY, operation = 0;
  std::string payload, detail, control;
#ifdef NILWV_FIXTURE_BROWSER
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
namespace {
std::atomic<std::int64_t> contexts{0}, releases{0};
void ok(nilwv_result_v1 *r, std::int64_t value = 1) { *r = {sizeof(*r), 0, value, {nullptr, 0}}; }
void bad(nilwv_result_v1 *r) { static const char text[] = "synthetic invalid handle"; *r = {sizeof(*r), NILWV_E_HANDLE, 0, {text, sizeof(text)-1}}; }
void probe(nilwv_result_v1 *r) { ok(r); }
void create(nilwv_context_v1 **c, nilwv_result_v1 *r) { *c = new nilwv_context_v1; ++contexts; ok(r); }
void destroy(nilwv_context_v1 *c) { delete c; --contexts; }
void window(nilwv_context_v1 *c, nilwv_text_v1, std::int64_t, std::int64_t, nilwv_result_v1 *r) {
  if (c->open) { bad(r); return; }
  *c = nilwv_context_v1{};
  c->open = c->event = true; c->kind = NILWV_EVENT_READY; ok(r, 17);
}
void show(nilwv_context_v1 *c, std::int64_t w, nilwv_result_v1 *r) { if (c->open && w == 17) ok(r); else bad(r); }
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
  if (!c->open || w != 17) { bad(r); return; } c->open = c->event = false; ok(r);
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
#endif

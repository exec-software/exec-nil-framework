/* Checked provider ownership/ABI controls, no desktop. SPDX-License-Identifier: MIT */
#include "webview_runtime.hpp"
#include "ui_runtime.hpp"
#include "../common/webview_provider_v1.h"
#include "../common/webview_browser_v1.h"
#include <cstdlib>
#include <iostream>
#include <string>
#include <thread>
extern "C" std::int64_t nilwebview_fixture_live_contexts();
extern "C" std::int64_t nilwebview_fixture_releases();
namespace {
int checks = 0;
void require(bool condition, const char *label) {
  ++checks;
  if (!condition) { std::cerr << "FAIL: " << label << '\n'; std::exit(1); }
}
void check_downloads(const char *provider) {
  ny::webview::Context context;
  require(!context.download(1, 1, 0, ""), "downloads require a configured provider");
  require(bool(context.configure(provider)), "configure download provider");
  const auto window = context.window("downloads", 640, 480);
  require(bool(window), "create synthetic download view");
  const auto run = [&](std::int64_t command, std::int64_t transfer, const std::string &path) {
    return context.download(window.number, command, transfer, path);
  };
#ifdef __linux__
  constexpr std::int64_t enable = 1, poll = 2, accept = 3, cancel = 4;
  const std::string path = "/tmp/nil download-\xcf\x80";
  require(bool(context.evaluate_function(window.number, "download-accept-any")),
          "prepare provider that accepts any forwarded request");
  bool refused = false;
  std::thread other([&] { refused = !run(enable, 0, ""); });
  other.join();
  require(refused, "downloads refuse foreign-thread access");
  require(!context.download(0, enable, 0, "") && !context.download(INT64_MAX, enable, 0, ""),
          "downloads reject unknown windows before dispatch");
  require(!run(0, 0, "") && !run(5, 0, "") && !run(INT64_MAX, 0, ""),
          "unknown download command rejected before dispatch");
  for (auto command : {enable, poll})
    require(!run(command, 1, "") && !run(command, 0, path), "enable and poll take no arguments");
  for (auto transfer : {0, -1})
    require(!run(accept, transfer, path) && !run(cancel, transfer, ""), "positive transfer required");
  require(!run(cancel, 42, path), "cancellation takes no path");
  require(!run(accept, 41, "") && !run(accept, 41, "relative") &&
          !run(accept, 41, std::string("/a\0b", 4)) && !run(accept, 41, "/\xc0\xaf") &&
          !run(accept, 41, "/" + std::string(NILWV_MAX_TEXT_BYTES, 'a')),
          "download destination must be bounded absolute UTF-8 without NUL");

  require(bool(context.evaluate_function(window.number, "normal")), "restore ordinary provider checks");
  const auto denied = run(poll, 0, "");
  require(!denied && denied.error == "webview: synthetic download refused",
          "provider refusal preserved without enabling downloads");
  const auto enabled = run(enable, 0, "");
  require(enabled && !enabled.number && enabled.text.empty(), "enable returns empty success");
  const auto event = run(poll, 0, "");
  const auto drained = run(poll, 0, "");
  require(event && !event.number && event.text == R"({"id":41})" && drained && drained.text.empty(),
          "poll copies borrowed event before the next provider call");
  require(!run(accept, 41, "/other") && !run(cancel, 41, ""), "provider checks destination and transfer");
  const auto accepted = run(accept, 41, path);
  const auto cancelled = run(cancel, 42, "");
  require(accepted && accepted.text.empty() && cancelled && cancelled.text.empty(),
          "accepted and cancelled downloads return empty success");
  require(context.close(window.number) && !run(poll, 0, ""), "closed download view refused");

  for (const auto *control : {"unexpected-number", "unexpected-text", "bad-utf8", "nul-event"}) {
    context.clear();
    require(bool(context.configure(provider)), "reconfigure download provider");
    const auto w = context.window("invalid download response", 640, 480);
    require(w && context.download(w.number, enable, 0, "") && context.evaluate_function(w.number, control),
            "prepare invalid download reply");
    const auto command = std::string(control) == "unexpected-text" ? enable : poll;
    require(!context.download(w.number, command, 0, ""), control);
    require(!context.show(w.number), "malformed download response latches fault");
  }
#else
  require(!run(1, 0, "") && context.show(window.number), "unsupported downloads leave base provider usable");
#endif
}
}
int main(int argc, char **argv) {
  if (argc != 4) return 2;
  using ny::webview::Context;
  {
    Context a, b;
    ny::ui::Context ui;
    require(!a.mount(ui, 1), "unconfigured mount rejected");
    require(!a.mount_profile(ui, 1, "/tmp/profile"), "unconfigured profile mount rejected");
    require(!a.window("unset", 640, 480), "unconfigured context");
    require(!a.configure("relative-provider"), "relative provider refused");
    require(!a.configure(argv[2]), "incompatible ABI refused");
    auto configured = a.configure(argv[1]);
    require(configured && configured.number == 0, "zero capabilities is successful configuration");
    require(!a.mount(ui, 1), "base v1 provider without a mount entry still usable");
    const auto unsupported = a.mount_profile(ui, 1, "/tmp/profile");
    require(!unsupported && !unsupported.number, "missing profile extension returns no handle");
#ifdef __linux__
    require(unsupported.error.find("does not support GTK4 website profiles") != std::string::npos,
            "missing profile symbol rejected before acquiring a GTK slot");
#endif
    require(bool(a.configure(argv[1])), "same provider configuration is idempotent");
    require(!a.configure(argv[2]), "cannot switch an active provider");
    require(bool(b.configure(argv[1])), "independent context");
    require(nilwebview_fixture_live_contexts() == 2, "exact live contexts");
    require(!a.window("bad",0,480), "zero dimension rejected");
    require(!a.window(std::string("x\0y",3),640,480), "NUL title rejected");
    require(!a.window(std::string("\xc0\xaf",2),640,480), "invalid UTF-8 title rejected");
    auto wa = a.window("first",640,480), wb = b.window("second",640,480);
    require(!a.browser(wa.number, NILWV_BROWSER_ENABLE), "base provider lacks browser entry");
    require(!a.browser(wa.number, NILWV_BROWSER_ENABLE_LINKS) &&
            !a.browser(wa.number, NILWV_BROWSER_POLL_LINK) && a.show(wa.number),
            "missing browser entry rejects link commands without disrupting the window");
    require(!a.download(wa.number, 1, 0, "") && a.show(wa.number),
            "missing download extension leaves the base provider usable");
    require(wa && wb && wa.number != wb.number, "context handles distinct despite repeated native handles");
    require(!a.show(wb.number) && !b.show(wa.number), "cross-context window handles refused");
    bool wrong_thread = false;
    std::thread other([&] { wrong_thread = !a.show(wa.number); }); other.join();
    require(wrong_thread, "foreign thread rejected");
    require(bool(a.show(wa.number)), "same-thread operation");
    auto ready = a.poll(wa.number);
    require(ready && ready.number > 0, "ready copied");
    require(a.event_number(ready.number,"window").number == wa.number, "native window translated");
    require(a.event_number(ready.number,"kind").number == 1, "event kind preserved");
    require(!a.event_number(ready.number,"unknown"), "unknown number field refused");
    require(!a.event_text(ready.number,"unknown"), "unknown text field refused");
    require(!b.event_number(ready.number,"kind"), "cross-context event handle refused");
    require(nilwebview_fixture_releases() == 1, "provider event released after copy");
    require(a.poll(wa.number).number == 0, "empty event queue");
    require(bool(a.release_event(ready.number)), "copied event released");
    require(!a.release_event(ready.number), "event cannot be released twice");
    require(!a.navigate(wa.number,std::string("x\0y",3)), "NUL operation input rejected");
    auto script = a.evaluate_function(wa.number,"return 42;");
    require(script && script.number == 32, "accepted operation identity");
    auto completed = a.poll(wa.number);
    require(completed && completed.number > 0, "script event copied");
    require(a.event_number(completed.number,"operation").number == script.number, "completion identity preserved");
    require(a.event_text(completed.number,"payload_json").text == "{\"answer\":42}", "snapshot survives provider storage mutation");
    require(bool(a.close(wa.number)), "window closed");
    require(!a.event_text(completed.number,"payload_json"), "close invalidates retained snapshots");
    require(!a.close(wa.number) && !a.show(wa.number), "stale window refused");
    require(bool(b.show(wb.number)), "unrelated context remains live");
    a.clear(); b.clear();
    require(nilwebview_fixture_live_contexts() == 0, "explicit context teardown");
    require(bool(a.configure(argv[1])), "context can be reused after terminal cleanup");
    auto w = a.window("invalid-result",640,480);
    auto first = a.poll(w.number); a.release_event(first.number);
    require(bool(a.evaluate_function(w.number,"bad-json")), "synthetic malformed result accepted asynchronously");
    const auto before = nilwebview_fixture_releases();
    require(!a.poll(w.number), "invalid provider JSON refused");
    require(nilwebview_fixture_releases() == before+1, "malformed event released on error");
    require(!a.show(w.number), "provider protocol fault remains latched");
    a.clear();
    require(bool(a.configure(argv[1])), "teardown resets protocol fault");
    w = a.window("bad-text",640,480); first = a.poll(w.number); a.release_event(first.number);
    a.evaluate_function(w.number,"bad-text");
    require(!a.poll(w.number), "invalid provider UTF-8 refused");
    for (const auto *invalid : {"bad-origin", "bad-url", "bad-frame", "bad-message", "deep65"}) {
      a.clear(); a.configure(argv[1]); w = a.window("invalid-event",640,480);
      first = a.poll(w.number); a.release_event(first.number);
      a.evaluate_function(w.number,invalid);
      const auto released_before = nilwebview_fixture_releases();
      require(!a.poll(w.number), "inconsistent provenance, event kind or depth refused");
      require(nilwebview_fixture_releases() == released_before+1, "invalid snapshot always released");
    }
    for (const auto *valid : {"surrogate", "deep33", "deep64"}) {
      a.clear(); a.configure(argv[1]); w = a.window("JSON-stringify-result",640,480);
      first = a.poll(w.number); a.release_event(first.number);
      a.evaluate_function(w.number,valid);
      auto found = a.poll(w.number);
      require(found && found.number > 0, "bounded JSON.stringify text preserved");
      if (std::string(valid) == "surrogate")
        require(a.event_text(found.number,"payload_json").text == "\"\\ud800\"", "escaped lone surrogate remains serialized text");
    }
  }
  require(nilwebview_fixture_live_contexts() == 0, "destructor cleanup");
  check_downloads(argv[3]);
  {
    Context browser;
    require(!browser.browser(1, NILWV_BROWSER_ENABLE), "browser needs a configured context");
    require(bool(browser.configure(argv[3])), "configure extended provider");
    const auto view = browser.window("history",640,480);
    require(bool(view), "create synthetic browser view");
    const auto run = [&](std::int64_t command) { return browser.browser(view.number, command); };
#ifdef __linux__
    ny::ui::Context ui;
    const auto invalid_profile = [&](const std::string &directory) {
      const auto result = browser.mount_profile(ui, 1, directory);
      require(!result && !result.number && result.error.find("profile directory") != std::string::npos,
              "bad profile directory rejected before acquiring a GTK slot");
    };
    invalid_profile("");
    invalid_profile("relative/profile");
    invalid_profile(std::string("/a\0b", 4));
    invalid_profile("/\xc0\xaf");
    invalid_profile("/" + std::string(NILWV_MAX_TEXT_BYTES, 'a'));
    bool refused = false;
    std::thread other([&] { refused = !run(NILWV_BROWSER_ENABLE); }); other.join();
    require(refused, "browser refuses wrong-thread access");
    require(!browser.browser(0, NILWV_BROWSER_ENABLE), "invalid browser handle refused");
    require(!run(NILWV_BROWSER_ENABLE_LINKS), "provider requires browser mode before link opt-in");
    require(run(NILWV_BROWSER_ENABLE).text == "1", "enable browser");
    require(!run(0) && !run(12) && !run(INT64_MAX), "reject unsupported browser commands");
    require(!run(NILWV_BROWSER_POLL_LINK) && browser.evaluate_function(view.number, "offer-links"),
            "opt-in is separate from enabling ordinary navigation");
    require(run(NILWV_BROWSER_ENABLE_LINKS).text == "1", "enable link requests");
    const auto no_links = run(NILWV_BROWSER_POLL_LINK);
    require(no_links && no_links.text.empty(), "requests before opt-in are not replayed");
    auto empty = run(NILWV_BROWSER_URI);
    require(empty && empty.text.empty(), "empty initial URI accepted");
    require(!run(NILWV_BROWSER_BACK), "provider can reject unavailable back");
    require(run(NILWV_BROWSER_CAN_BACK).text == "0", "missing history is not a provider fault");
    const std::string first = "https://one.example/first";
    const std::string second = "https://two.example/second";
    require(bool(browser.navigate(view.number, first)), "navigate first document");
    const auto initial = run(NILWV_BROWSER_URI);
    require(bool(browser.navigate(view.number, second)), "navigate second document");
    require(run(NILWV_BROWSER_URI).text == second && initial.text == first, "URI is copied before next provider call");
    require(run(NILWV_BROWSER_CAN_BACK).text == "1" && run(NILWV_BROWSER_CAN_FORWARD).text == "0",
            "end of history");
    require(bool(browser.evaluate_function(view.number, "offer-links")), "queue synthetic link requests");
    const auto link = run(NILWV_BROWSER_POLL_LINK);
    const auto script_event = browser.poll(view.number);
    require(script_event && browser.event_number(script_event.number, "kind").number == NILWV_EVENT_SCRIPT_COMPLETED &&
            browser.release_event(script_event.number), "link polling leaves base events pending");
    for (const auto &url : {first, second})
      for (auto event : {"1", "3", "4"})
        require(run(NILWV_BROWSER_POLL).text == event + url, "event prefix and snapshot URI");
    auto drained = run(NILWV_BROWSER_POLL);
    require(drained && drained.text.empty(), "empty queue is a successful empty string");
    const auto next_link = run(NILWV_BROWSER_POLL_LINK);
    const auto links_drained = run(NILWV_BROWSER_POLL_LINK);
    require(link && !link.number && link.text == "https://links.test/one?x=1#part" &&
            next_link && !next_link.number && next_link.text == "HtTp://links.test:8080/two" &&
            links_drained && !links_drained.number && links_drained.text.empty(),
            "copied links retain FIFO order and drain independently of browser events");
    require(run(NILWV_BROWSER_URI).text == second, "link requests do not navigate the current view");
    require(run(NILWV_BROWSER_BACK).text == "1" && run(NILWV_BROWSER_URI).text == first &&
            run(NILWV_BROWSER_CAN_FORWARD).text == "1", "back updates history");
    require(run(NILWV_BROWSER_FORWARD).text == "1" && run(NILWV_BROWSER_URI).text == second,
            "forward updates history");
    require(run(NILWV_BROWSER_RELOAD).text == "1" && run(NILWV_BROWSER_STOP).text == "1",
            "reload and stop actions");
    require(browser.evaluate_function(view.number, "offer-links") && browser.close(view.number) &&
            !run(NILWV_BROWSER_URI) && !run(NILWV_BROWSER_POLL_LINK), "closed browser handle refused");
    const auto reopened = browser.window("new browser",640,480);
    require(reopened && browser.browser(reopened.number, NILWV_BROWSER_ENABLE) &&
            !browser.browser(reopened.number, NILWV_BROWSER_POLL_LINK) &&
            browser.browser(reopened.number, NILWV_BROWSER_ENABLE_LINKS), "link opt-in is per view");
    const auto fresh = browser.browser(reopened.number, NILWV_BROWSER_POLL_LINK);
    require(fresh && fresh.text.empty(), "reusing a native handle does not expose stale links");
    require(browser.evaluate_function(reopened.number, "ipv6") &&
            browser.browser(reopened.number, NILWV_BROWSER_POLL_LINK).text == "http://[::1]:8080/",
            "preserve a bracketed IPv6 destination and port");

    struct Invalid { const char *control; std::int64_t command; };
    const Invalid malformed[] = {
      {"unexpected-text", NILWV_BROWSER_STOP}, {"unexpected-number", NILWV_BROWSER_STOP},
      {"unexpected-text", NILWV_BROWSER_CAN_FORWARD}, {"unexpected-number", NILWV_BROWSER_CAN_BACK},
      {"unexpected-number", NILWV_BROWSER_URI}, {"empty-event", NILWV_BROWSER_POLL},
      {"unknown-event", NILWV_BROWSER_POLL}, {"stray-uri", NILWV_BROWSER_POLL},
      {"bad-utf8", NILWV_BROWSER_URI}, {"nul-uri", NILWV_BROWSER_URI},
      {"oversize", NILWV_BROWSER_URI}, {"null-data", NILWV_BROWSER_URI},
      {"unexpected-text", NILWV_BROWSER_ENABLE_LINKS}, {"zero-action", NILWV_BROWSER_ENABLE_LINKS},
      {"unexpected-number", NILWV_BROWSER_ENABLE_LINKS}, {"unexpected-number", NILWV_BROWSER_POLL_LINK},
      {"numbered-link", NILWV_BROWSER_POLL_LINK}, {"file-link", NILWV_BROWSER_POLL_LINK},
      {"script-link", NILWV_BROWSER_POLL_LINK}, {"relative-link", NILWV_BROWSER_POLL_LINK},
      {"empty-authority", NILWV_BROWSER_POLL_LINK}, {"path-only", NILWV_BROWSER_POLL_LINK},
      {"query-only", NILWV_BROWSER_POLL_LINK}, {"fragment-only", NILWV_BROWSER_POLL_LINK},
      {"port-only", NILWV_BROWSER_POLL_LINK}, {"empty-host", NILWV_BROWSER_POLL_LINK},
      {"empty-ip", NILWV_BROWSER_POLL_LINK}, {"unclosed-ip", NILWV_BROWSER_POLL_LINK},
      {"space-link", NILWV_BROWSER_POLL_LINK}, {"tab-link", NILWV_BROWSER_POLL_LINK},
      {"control-link", NILWV_BROWSER_POLL_LINK}, {"backslash-link", NILWV_BROWSER_POLL_LINK},
      {"utf8-link", NILWV_BROWSER_POLL_LINK}, {"nul-link", NILWV_BROWSER_POLL_LINK},
      {"oversize", NILWV_BROWSER_POLL_LINK}, {"null-data", NILWV_BROWSER_POLL_LINK}
    };
    for (const auto &test : malformed) {
      browser.clear();
      require(bool(browser.configure(argv[3])), "reconfigure browser");
      auto w = browser.window("invalid-reply",640,480);
      require(w && browser.browser(w.number, NILWV_BROWSER_ENABLE) &&
              (test.command != NILWV_BROWSER_POLL_LINK || browser.browser(w.number, NILWV_BROWSER_ENABLE_LINKS)) &&
              browser.evaluate_function(w.number, test.control), "prepare invalid provider reply");
      require(!browser.browser(w.number, test.command), test.control);
      require(!browser.show(w.number), "malformed browser response latches fault");
    }
#else
    require(!run(NILWV_BROWSER_ENABLE) && !run(NILWV_BROWSER_ENABLE_LINKS) &&
            !run(NILWV_BROWSER_POLL_LINK) && browser.show(view.number),
            "browser extension unavailable on this host without disrupting base provider");
#endif
  }
  std::cout << checks << " WebView runtime checks passed\n";
}

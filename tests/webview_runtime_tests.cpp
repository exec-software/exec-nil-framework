/* Checked provider ownership/ABI controls, no desktop. SPDX-License-Identifier: MIT */
#include "webview_runtime.hpp"
#include "ui_runtime.hpp"
#include "../common/webview_provider_v1.h"
#include "../common/webview_browser_v1.h"
#include "../common/webview_folder_v1.h"
#include "../common/webview_clipboard_v1.h"
#include "../common/webview_microphone_v1.h"
#include "../common/webview_preview_v1.h"
#include "../common/webview_screenshot_v1.h"
#include "../common/webview_tray_v1.h"
#include "../common/webview_window_control_v1.h"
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
}
int main(int argc, char **argv) {
  if (argc != 4) return 2;
  using ny::webview::Context;
  {
    Context a, b;
    ny::ui::Context ui;
    require(!a.mount(ui, 1), "unconfigured mount rejected");
    require(!a.window("unset", 640, 480), "unconfigured context");
    require(!a.disable_graphics_acceleration(), "graphics policy requires a configured provider");
    require(!a.configure("relative-provider"), "relative provider refused");
    require(!a.configure(argv[2]), "incompatible ABI refused");
    auto configured = a.configure(argv[1]);
    require(configured && configured.number == 0, "zero capabilities is successful configuration");
    require(!a.mount(ui, 1), "base v1 provider without a mount entry still usable");
    require(bool(a.configure(argv[1])), "same provider configuration is idempotent");
    const auto graphics = a.disable_graphics_acceleration();
    require(!graphics && graphics.error.find("does not support disabling graphics acceleration") != std::string::npos,
            "base ABI works without the optional graphics policy export");
    require(!a.configure(argv[2]), "cannot switch an active provider");
    require(bool(b.configure(argv[1])), "independent context");
    require(nilwebview_fixture_live_contexts() == 2, "exact live contexts");
    require(!a.window("bad",0,480), "zero dimension rejected");
    require(!a.window(std::string("x\0y",3),640,480), "NUL title rejected");
    require(!a.window(std::string("\xc0\xaf",2),640,480), "invalid UTF-8 title rejected");
    auto wa = a.window("first",640,480), wb = b.window("second",640,480);
    require(!a.browser(wa.number, NILWV_BROWSER_ENABLE), "base provider lacks browser entry");
    require(wa && wb && wa.number != wb.number, "context handles distinct despite repeated native handles");
    require(!a.show(wb.number) && !b.show(wa.number), "cross-context window handles refused");
    require(!a.configure_modal(wa.number, wa.number) && !a.configure_modal(wa.number, wb.number),
            "modal parent must be a distinct live window owned by the same context");
    const auto chrome = a.configure_chrome(wa.number, "http://127.0.0.1/");
    require(!chrome && chrome.error.find("does not support client chrome") != std::string::npos,
            "base ABI works without optional client chrome");
    require(!a.configure_chrome(wb.number, "http://127.0.0.1/"),
            "client chrome rejects foreign handles");
    const auto inspector = a.configure_inspector(wa.number, NILWV_WINDOW_INSPECTOR_TOGGLE, "http://127.0.0.1/");
    require(!inspector && inspector.error.find("does not support local window inspector shortcuts") != std::string::npos,
            "base ABI works without the optional inspector export");
    require(!a.configure_inspector(wb.number, NILWV_WINDOW_INSPECTOR_TOGGLE, "http://127.0.0.1/") &&
            !a.configure_inspector(wa.number, -1, "http://127.0.0.1/") &&
            !a.configure_inspector(wa.number, NILWV_WINDOW_INSPECTOR_TOGGLE, {}),
            "inspector configuration rejects foreign handles, unsupported modes and empty documents");
    const auto bounds = a.window_bounds(wa.number, 0, 0, 0, 0);
    require(!bounds && bounds.error.find("does not support window bounds") != std::string::npos,
            "base ABI works without optional window bounds");
    require(!a.window_bounds(wa.number, 0, 0, -1, 256), "window bounds rejects a negative width");
    const auto minimum = a.set_minimum_window_size(wa.number, 280, 180);
    require(!minimum && minimum.error.find("does not support minimum window size") != std::string::npos,
            "old providers remain usable without the optional minimum size export");
    const auto preview = a.preview(wa.number, 7, {});
    require(!preview && preview.error.find("does not support isolated loopback previews") != std::string::npos,
            "base ABI works without the optional preview extension");
    require(!a.preview(wa.number, 0, {}) && !a.preview(wa.number, 2, "["),
            "isolated preview rejects unsupported commands and invalid rectangle JSON");
    const auto snapshot = a.preview(wa.number, NILWV_PREVIEW_SNAPSHOT_BEGIN, {});
    require(!snapshot && snapshot.error.find("does not support isolated loopback previews") != std::string::npos,
            "providers without optional Preview cannot capture a snapshot");
    const auto portal = a.screenshot(wa.number, NILWV_SCREENSHOT_PROBE, {});
    require(portal && portal.text == "unavailable" && !a.screenshot(wa.number, NILWV_SCREENSHOT_BEGIN, {}),
            "old providers report screenshot availability without capture");
    const auto tray = a.tray(wa.number, NILWV_TRAY_AVAILABLE, {});
    require(!tray && tray.error.find("does not support a desktop tray") != std::string::npos,
            "base ABI works without the optional tray export");
    require(!a.tray(wb.number, NILWV_TRAY_AVAILABLE, {}) &&
            !a.tray(wa.number, NILWV_TRAY_AVAILABLE, "unexpected") &&
            !a.tray(wa.number, NILWV_TRAY_CREATE, std::string(NILWV_TRAY_MAX_CONFIG_BYTES + 1, 'x')),
            "tray rejects foreign handles, invalid arguments and oversized configurations");
    bool wrong_thread = false;
    std::thread other([&] { wrong_thread = !a.show(wa.number); }); other.join();
    require(wrong_thread, "foreign thread rejected");
    require(bool(a.show(wa.number)), "same-thread operation");
    require(bool(b.show(wb.number)), "show window in second context for clipboard scope");
    const auto clip = a.clipboard(wa.number, NILWV_CLIPBOARD_SUPPORTED, {});
    require(clip && clip.number == 0, "base ABI reports optional clipboard write unavailable");
    const auto write = a.clipboard(wa.number, NILWV_CLIPBOARD_SET_TEXT, "private synthetic fixture");
    require(!write && write.error.find("does not support native clipboard writes") != std::string::npos,
            "base ABI refuses clipboard write without optional symbol");
    const auto clear = a.clipboard(wa.number, NILWV_CLIPBOARD_CLEAR_IF_OWNED, "private synthetic fixture");
    require(clear && clear.number == 0, "base ABI reports guarded clipboard clear unavailable");
    const auto foreign = a.clipboard(wb.number, NILWV_CLIPBOARD_SET_TEXT, "private synthetic fixture");
    require(!foreign && foreign.error.find("invalid or closed window handle") != std::string::npos,
            "clipboard rejects a mapped window from another context");
    require(!a.clipboard(wb.number, NILWV_CLIPBOARD_CLEAR_IF_OWNED, "private synthetic fixture"),
            "clipboard clear rejects a mapped window from another context");
    for (const auto &invalid : {std::string("before\0after", 12), std::string("\xc0\xaf", 2),
                                std::string(NILWV_CLIPBOARD_MAX_TEXT_BYTES + 1, 'x')}) {
      const auto rejected = a.clipboard(wa.number, NILWV_CLIPBOARD_SET_TEXT, invalid);
      require(!rejected && rejected.error.find("clipboard text must be UTF-8") != std::string::npos,
              "clipboard rejects invalid or oversized text before provider calls");
      require(!a.clipboard(wa.number, NILWV_CLIPBOARD_CLEAR_IF_OWNED, invalid),
              "clipboard clear rejects invalid or oversized expected text before provider calls");
    }
    require(!a.clipboard(wa.number, NILWV_CLIPBOARD_SUPPORTED, "unexpected") &&
            !a.clipboard(wa.number, 4, {}), "clipboard rejects a query payload and unknown operations");
    const auto picker = a.select_folder(wa.number, "Choose folder");
    require(!picker && picker.error.find("does not support folder selection") != std::string::npos,
            "base ABI works without the optional picker export");
    const auto file_picker = a.select_file(wa.number, "Choose file", "[]");
    require(!file_picker && file_picker.error.find("does not support file selection") != std::string::npos,
            "base ABI works without the optional file picker export");
    require(!a.select_file(wa.number, "Choose file", "[") && !a.select_file(wa.number, std::string(257, 'x'), "[]"),
            "malformed filter JSON and oversized title rejected");
    const auto save = a.save_file(wa.number, "Save As", "export.json", "[]");
    require(!save && save.error.find("does not support Save As") != std::string::npos,
            "base ABI works without the optional Save As export");
    for (const auto &invalid : {std::string{}, std::string("."), std::string("../export.json"),
                               std::string("bad\nname"), std::string(256, 'x')}) {
      const auto rejected = a.save_file(wa.number, "Save As", invalid, "[]");
      require(!rejected && rejected.error.find("suggested basename") != std::string::npos,
              "Save As invalid suggested basename rejected before entering provider");
    }
    const auto microphone = a.microphone(wa.number, NILWV_MICROPHONE_QUERY, "");
    require(!microphone && microphone.error.find("does not support a microphone lease") != std::string::npos,
            "base ABI works without the optional microphone export");
    require(!a.microphone(wa.number, NILWV_MICROPHONE_ARM, "") &&
            !a.microphone(wa.number, NILWV_MICROPHONE_ARM_SESSION, "") &&
            !a.microphone(wa.number, NILWV_MICROPHONE_ARM_SESSION, std::string(NILWV_MICROPHONE_URI_MAX_BYTES + 1, 'x')) &&
            !a.microphone(wa.number, NILWV_MICROPHONE_QUERY, "unexpected") &&
            !a.microphone(wa.number, NILWV_MICROPHONE_ARM_RENEWABLE_SESSION, "") &&
            !a.microphone(wa.number, NILWV_MICROPHONE_RENEW_SESSION, "unexpected") &&
            !a.microphone(wa.number, NILWV_MICROPHONE_RENEWAL_SUPPORTED, "unexpected") &&
            !a.microphone(wa.number, -1, "") &&
            !a.microphone(wa.number, NILWV_MICROPHONE_RENEWAL_SUPPORTED + 1, ""),
            "microphone arguments are checked before entering the provider");
    const auto control = a.window_control(wa.number, NILWV_WINDOW_QUERY_STATE);
    require(!control && control.error.find("does not support window controls") != std::string::npos,
            "base ABI works without the optional control export");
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
  {
    Context browser;
    require(!browser.browser(1, NILWV_BROWSER_ENABLE), "browser needs a configured context");
    require(bool(browser.configure(argv[3])), "configure extended provider");
    const auto view = browser.window("history",640,480);
    require(bool(view), "create synthetic browser view");
    const auto run = [&](std::int64_t command) { return browser.browser(view.number, command); };
#ifdef __linux__
    bool refused = false;
    std::thread other([&] { refused = !run(NILWV_BROWSER_ENABLE); }); other.join();
    require(refused, "browser refuses wrong-thread access");
    require(!browser.browser(0, NILWV_BROWSER_ENABLE), "invalid browser handle refused");
    require(!run(0) && !run(10) && !run(INT64_MAX), "reject unsupported browser commands");
    require(run(NILWV_BROWSER_ENABLE).text == "1", "enable browser");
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
    for (const auto &url : {first, second})
      for (auto event : {"1", "3", "4"})
        require(run(NILWV_BROWSER_POLL).text == event + url, "event prefix and snapshot URI");
    auto drained = run(NILWV_BROWSER_POLL);
    require(drained && drained.text.empty(), "empty queue is a successful empty string");
    require(run(NILWV_BROWSER_BACK).text == "1" && run(NILWV_BROWSER_URI).text == first &&
            run(NILWV_BROWSER_CAN_FORWARD).text == "1", "back updates history");
    require(run(NILWV_BROWSER_FORWARD).text == "1" && run(NILWV_BROWSER_URI).text == second,
            "forward updates history");
    require(run(NILWV_BROWSER_RELOAD).text == "1" && run(NILWV_BROWSER_STOP).text == "1",
            "reload and stop actions");
    require(bool(browser.close(view.number)) && !run(NILWV_BROWSER_URI), "closed browser handle refused");

    struct Invalid { const char *control; std::int64_t command; };
    const Invalid malformed[] = {
      {"unexpected-text", NILWV_BROWSER_STOP}, {"unexpected-number", NILWV_BROWSER_STOP},
      {"unexpected-text", NILWV_BROWSER_CAN_FORWARD}, {"unexpected-number", NILWV_BROWSER_CAN_BACK},
      {"unexpected-number", NILWV_BROWSER_URI}, {"empty-event", NILWV_BROWSER_POLL},
      {"unknown-event", NILWV_BROWSER_POLL}, {"stray-uri", NILWV_BROWSER_POLL},
      {"bad-utf8", NILWV_BROWSER_URI}, {"nul-uri", NILWV_BROWSER_URI},
      {"oversize", NILWV_BROWSER_URI}, {"null-data", NILWV_BROWSER_URI}
    };
    for (const auto &test : malformed) {
      browser.clear();
      require(bool(browser.configure(argv[3])), "reconfigure browser");
      auto w = browser.window("invalid-reply",640,480);
      require(w && browser.browser(w.number, NILWV_BROWSER_ENABLE) &&
              browser.evaluate_function(w.number, test.control), "prepare invalid provider reply");
      require(!browser.browser(w.number, test.command), test.control);
      require(!browser.show(w.number), "malformed browser response latches fault");
    }
#else
    require(!run(NILWV_BROWSER_ENABLE) && browser.show(view.number),
            "browser extension unavailable on this host without disrupting base provider");
#endif
  }
  {
    Context picker;
    require(bool(picker.configure(argv[3])), "picker fixture configured");
    const auto window = picker.window("selection", 640, 480);
    require(window && picker.show(window.number), "picker window is live");
    auto ready = picker.poll(window.number);
    require(ready && picker.release_event(ready.number), "ready snapshot released");
    for (const auto *title : {"choose", "cancel"}) {
      const auto request = picker.select_file(window.number, title, "[]");
      const auto reply = picker.poll(window.number);
      const std::string expected = std::string(title) == "cancel" ? "null" : R"("/fixture/file.txt")";
      require(request && reply && reply.number > 0 &&
              picker.event_number(reply.number, "window").number == window.number &&
              picker.event_number(reply.number, "kind").number == NILWV_EVENT_FILE_SELECTION_COMPLETED &&
              picker.event_number(reply.number, "operation").number == request.number &&
              picker.event_text(reply.number, "payload_json").text == expected &&
              picker.release_event(reply.number), "checked picker returns a path or dismissal for the requesting window");
    }
    require(picker.select_file(window.number, "malformed", "[]") && !picker.poll(window.number) &&
            !picker.show(window.number), "picker protocol violation is latched");
  }
  {
    Context snapshots;
    require(bool(snapshots.configure(argv[3])), "snapshot ABI fixture configured");
    auto window = snapshots.window("preview snapshot", 640, 480);
    require(bool(window), "snapshot ABI fixture window created");
    const auto begin = snapshots.preview(window.number, NILWV_PREVIEW_SNAPSHOT_BEGIN, {});
    require(begin && begin.text == "44", "snapshot BEGIN returns a checked opaque ticket");
    for (const auto *invalid : {"", "0", "044", "-44", "44:0", "9223372036854775808"})
      require(!snapshots.preview(window.number, NILWV_PREVIEW_SNAPSHOT_POLL, invalid), "malformed snapshot ticket refused");
    for (const auto *invalid : {"44", "44:-1", "44:01", "44:20971520", "44:0:0"})
      require(!snapshots.preview(window.number, NILWV_PREVIEW_SNAPSHOT_READ, invalid), "malformed snapshot offset refused");
    require(!snapshots.preview(window.number + 1, NILWV_PREVIEW_SNAPSHOT_POLL, "44"), "foreign snapshot owner refused");
    const auto poll = snapshots.preview(window.number, NILWV_PREVIEW_SNAPSHOT_POLL, "44");
    const auto read = snapshots.preview(window.number, NILWV_PREVIEW_SNAPSHOT_READ, "44:0");
    require(poll && poll.text == R"({"status":"ready","width":3,"height":1,"bytes":8})", "bounded snapshot geometry accepted");
    require(read && read.text == "iVBORw0KGgo=", "bounded Base64 snapshot chunk accepted");
    require(bool(snapshots.preview(window.number, NILWV_PREVIEW_SNAPSHOT_CANCEL, "44")), "snapshot cancel returns no payload");
    require(!snapshots.preview(window.number, NILWV_PREVIEW_SNAPSHOT_POLL, "99") && !snapshots.show(window.number),
            "oversized provider snapshot geometry latches protocol failure");
    snapshots.clear();
    require(bool(snapshots.configure(argv[3])), "snapshot ABI fixture reconfigured");
    window = snapshots.window("malformed snapshot", 640, 480);
    require(window && !snapshots.preview(window.number, NILWV_PREVIEW_SNAPSHOT_READ, "99:0") && !snapshots.show(window.number),
            "malformed provider Base64 latches protocol failure");
  }
  {
    Context inspection;
    require(bool(inspection.configure(argv[3])), "inspection fixture configured");
    auto window = inspection.window("preview inspection", 640, 480);
    require(bool(window), "inspection fixture window created");
    require(!inspection.preview(window.number, NILWV_PREVIEW_INSPECT_BEGIN, "57"), "inspection refuses caller input when starting");
    const auto ticket = inspection.preview(window.number, NILWV_PREVIEW_INSPECT_BEGIN, {});
    require(ticket && ticket.text == "57", "inspection returns an exact positive ticket");
    for (const auto *invalid : {"", "0", "057", "57:0", "-57"})
      require(!inspection.preview(window.number, NILWV_PREVIEW_INSPECT_POLL, invalid), "inspection refuses malformed ticket");
    require(!inspection.preview(window.number + 1, NILWV_PREVIEW_INSPECT_POLL, "57"), "inspection refuses a foreign owner");
    const auto pending = inspection.preview(window.number, NILWV_PREVIEW_INSPECT_POLL, "56");
    const auto ready = inspection.preview(window.number, NILWV_PREVIEW_INSPECT_POLL, "57");
    require(pending && pending.text == R"({"status":"pending"})", "inspection preserves pending status");
    require(ready && ready.text.find(R"("text":"Fixture")") != std::string::npos, "inspection accepts bounded JSON");
    require(bool(inspection.preview(window.number, NILWV_PREVIEW_INSPECT_CANCEL, "57")), "inspection releases an owned ticket");
    for (const auto *invalid : {"98", "99"}) {
      require(!inspection.preview(window.number, NILWV_PREVIEW_INSPECT_POLL, invalid) && !inspection.show(window.number),
              "malformed or oversized inspection reply latches protocol failure");
      inspection.clear();
      require(bool(inspection.configure(argv[3])), "inspection fixture reconfigured");
      window = inspection.window("new inspection owner", 640, 480);
      require(bool(window), "inspection fixture reopened");
    }
  }
  {
    Context portal;
    require(bool(portal.configure(argv[3])), "screenshot fixture configured");
    auto window = portal.window("interactive screenshot", 640, 480);
    require(bool(window), "screenshot fixture window created");
    require(!portal.screenshot(window.number, NILWV_SCREENSHOT_PROBE, "unrequested") &&
            !portal.screenshot(window.number, NILWV_SCREENSHOT_BEGIN, "unrequested"),
            "interactive screenshot accepts no targeting arguments");
    const auto support = portal.screenshot(window.number, NILWV_SCREENSHOT_PROBE, {});
    const auto ticket = portal.screenshot(window.number, NILWV_SCREENSHOT_BEGIN, {});
    require(support && support.text == "available" && ticket && ticket.text == "74",
            "interactive screenshot reports capability and starts an owned ticket");
    require(!portal.screenshot(window.number + 1, NILWV_SCREENSHOT_POLL, "74") &&
            !portal.screenshot(window.number, NILWV_SCREENSHOT_READ, "74:36175872") &&
            !portal.screenshot(window.number, NILWV_SCREENSHOT_POLL, "074"),
            "foreign handles and malformed offsets or tickets are refused");
    const auto checked = portal.screenshot(window.number, NILWV_SCREENSHOT_POLL, "74");
    const auto chunk = portal.screenshot(window.number, NILWV_SCREENSHOT_READ, "74:0");
    require(checked && checked.text == R"({"status":"ready","width":16,"height":8,"bytes":100})" &&
            chunk && chunk.text == "iVBORw0KGgo=" && bool(portal.screenshot(window.number, NILWV_SCREENSHOT_CANCEL, "74")),
            "valid screenshot metadata and chunk cross the ABI");
    require(!portal.screenshot(window.number, NILWV_SCREENSHOT_POLL, "99") && !portal.show(window.number),
            "provider screenshot geometry outside the bounds latches protocol failure");
    portal.clear();
    require(bool(portal.configure(argv[3])), "screenshot fixture reconfigured");
    window = portal.window("malformed screenshot", 640, 480);
    require(window && !portal.screenshot(window.number, NILWV_SCREENSHOT_READ, "99:0") && !portal.show(window.number),
            "malformed provider Base64 latches protocol failure");
  }
  {
    Context control;
    require(bool(control.configure(argv[3])), "control provider configured");
    const auto window = control.window("window controls", 640, 480);
    require(bool(window), "control provider window created");
    const auto idle = control.microphone(window.number, NILWV_MICROPHONE_QUERY, "");
    require(idle && idle.number == NILWV_MICROPHONE_IDLE, "optional microphone returns idle without failing the context");
    const auto armed = control.microphone(window.number, NILWV_MICROPHONE_ARM, "http://127.0.0.1:8989/record");
    require(armed && armed.number == NILWV_MICROPHONE_ARMED, "optional microphone arm receives the checked native window");
    const auto ended = control.microphone(window.number, NILWV_MICROPHONE_REVOKE, "");
    require(ended && ended.number == NILWV_MICROPHONE_ENDED, "optional microphone preserves the ended status");
    require(!control.microphone(window.number, NILWV_MICROPHONE_ARM_SESSION, "http://127.0.0.1:8989/record"),
            "a session arm cannot rearm a surface after revoke");
    require(control.window_control(window.number, NILWV_WINDOW_QUERY_STATE).number ==
        NILWV_WINDOW_STATE_CAN_KEEP_ABOVE, "capability observed without changing state");
    require(!control.window_control(window.number, -1) &&
        !control.window_control(window.number + 1, NILWV_WINDOW_QUERY_STATE), "invalid control inputs refused");
    require(bool(control.window_control(window.number, NILWV_WINDOW_MAXIMIZE)), "maximize accepted");
    require(bool(control.window_control(window.number, NILWV_WINDOW_KEEP_ABOVE)), "keep-above accepted");
    require(bool(control.window_control(window.number, NILWV_WINDOW_DECORATE)), "decoration accepted");
    require(control.window_control(window.number, NILWV_WINDOW_QUERY_STATE).number ==
        (NILWV_WINDOW_STATE_CAN_KEEP_ABOVE | NILWV_WINDOW_STATE_MAXIMIZED |
         NILWV_WINDOW_STATE_ABOVE | NILWV_WINDOW_STATE_DECORATED),
        "window identity and state transferred through optional ABI");
    require(bool(control.window_control(window.number, NILWV_WINDOW_UNMAXIMIZE)), "unmaximize accepted");
    require(bool(control.window_control(window.number, NILWV_WINDOW_CLEAR_ABOVE)), "clear-above accepted");
    require(bool(control.window_control(window.number, NILWV_WINDOW_UNDECORATE)), "remove decoration accepted");
    require(control.window_control(window.number, NILWV_WINDOW_QUERY_STATE).number ==
        NILWV_WINDOW_STATE_CAN_KEEP_ABOVE, "cleared state observed");
    for (const auto command : {NILWV_WINDOW_FIX_SIZE, NILWV_WINDOW_ALLOW_RESIZE,
         NILWV_WINDOW_CLEAR_BACKGROUND, NILWV_WINDOW_RESTORE_BACKGROUND, NILWV_WINDOW_SKIP_TASKBAR,
         NILWV_WINDOW_USE_TASKBAR, NILWV_WINDOW_SHOW_INACTIVE})
      require(bool(control.window_control(window.number, command)), "optional window presentation command crosses the ABI");
    const auto area = control.window_bounds(window.number, 0, 0, -1, -1);
    require(area && area.text == R"({"x":0,"y":24,"width":1280,"height":1000})",
        "work area accepts the reserved rectangle query and returns JSON");
    require(!control.window_bounds(window.number, 0, 1, -1, -1) &&
        !control.window_bounds(window.number, 0, 0, 10, -1) &&
        !control.window_control(window.number, NILWV_WINDOW_QUERY_CLIENT_CHROME + 1),
        "adjacent invalid rectangle and command values stay rejected");
    require(control.set_minimum_window_size(window.number, 280, 180).number == 1 &&
        control.set_minimum_window_size(window.number, 0, 180).number == 1,
        "minimum client dimensions and an independently unset axis cross the optional ABI");
    require(!control.set_minimum_window_size(window.number + 1, 280, 180) &&
        !control.set_minimum_window_size(window.number, -1, 180) &&
        !control.set_minimum_window_size(window.number, 280, 16385),
        "minimum size rejects unknown handles and dimensions outside of the ABI range");
    const auto presented = control.window_control(window.number, NILWV_WINDOW_QUERY_PRESENTATION);
    require(presented && presented.number == 27, "mapped presentation generation crosses the optional ABI");
    require(bool(control.evaluate_function(window.number, "unmapped-window")), "fixture unmaps its presentation");
    const auto unmapped = control.window_control(window.number, NILWV_WINDOW_QUERY_PRESENTATION);
    require(unmapped && unmapped.number == 0, "successful unmapped query preserves zero without closing the context");
    const auto chrome = control.window_control(window.number, NILWV_WINDOW_QUERY_CLIENT_CHROME);
    require(chrome && chrome.number == 1, "client chrome support is observed without configuring the window");
    require(bool(control.evaluate_function(window.number, "unsupported-chrome")), "fixture disables client chrome");
    const auto unsupported = control.window_control(window.number, NILWV_WINDOW_QUERY_CLIENT_CHROME);
    require(unsupported && unsupported.number == 0, "unsupported display returns false without affecting controls");
    require(bool(control.evaluate_function(window.number, "legacy-window-control")), "fixture has only the original controls");
    require(!control.window_control(window.number, NILWV_WINDOW_QUERY_CLIENT_CHROME) &&
        bool(control.window_control(window.number, NILWV_WINDOW_QUERY_STATE)), "older providers keep their original controls");
    require(bool(control.evaluate_function(window.number, "bad-window-state")), "fixture arms bad state");
    require(!control.window_control(window.number, NILWV_WINDOW_QUERY_STATE) &&
        !control.show(window.number), "unknown state bits latch provider protocol failure");
  }
  {
    Context presentation;
    require(bool(presentation.configure(argv[3])), "presentation provider configured");
    const auto window = presentation.window("malformed presentation", 640, 480);
    require(window && presentation.evaluate_function(window.number, "bad-presentation") &&
        !presentation.window_control(window.number, NILWV_WINDOW_QUERY_PRESENTATION) && !presentation.show(window.number),
        "negative presentation generation is a provider protocol failure");
  }
  {
    Context session_control;
    require(bool(session_control.configure(argv[3])), "session microphone provider configured");
    const auto window = session_control.window("session microphone", 640, 480);
    require(bool(window), "session microphone window created");
    const auto session = session_control.microphone(window.number, NILWV_MICROPHONE_ARM_SESSION, "http://127.0.0.1:8989/record");
    require(session && session.number == NILWV_MICROPHONE_ARMED, "session arm uses the checked provider command");
    require(!session_control.microphone(window.number, NILWV_MICROPHONE_ARM, "http://127.0.0.1:8989/record"),
            "ordinary arm cannot replace the armed session");
    require(bool(session_control.evaluate_function(window.number, "test-microphone-grant")) &&
            !session_control.microphone(window.number, NILWV_MICROPHONE_RENEW_SESSION, ""),
            "legacy session arm cannot be renewed after grant");
    require(session_control.microphone(window.number, NILWV_MICROPHONE_REVOKE, "").number == NILWV_MICROPHONE_ENDED,
            "revoke ends a session microphone lease");
  }
  {
    Context renewal;
    require(bool(renewal.configure(argv[3])), "renewable microphone provider configured");
    const auto window = renewal.window("renewable microphone", 640, 480);
    require(window && renewal.evaluate_function(window.number, "legacy-microphone") &&
            !renewal.microphone(window.number, NILWV_MICROPHONE_RENEWAL_SUPPORTED, "") &&
            !renewal.microphone(window.number, NILWV_MICROPHONE_ARM_RENEWABLE_SESSION, "http://127.0.0.1:8989/record"),
            "legacy optional provider can refuse renewal support without latching a protocol error");
    require(bool(renewal.evaluate_function(window.number, "clear-legacy-microphone")) &&
            renewal.microphone(window.number, NILWV_MICROPHONE_RENEWAL_SUPPORTED, "").number == 1,
            "checked renewal support is available per optional provider");
    require(renewal.microphone(window.number, NILWV_MICROPHONE_ARM_RENEWABLE_SESSION, "http://127.0.0.1:8989/record").number ==
            NILWV_MICROPHONE_ARMED && !renewal.microphone(window.number, NILWV_MICROPHONE_RENEW_SESSION, ""),
            "an armed microphone has not received a renewable grant");
    require(bool(renewal.evaluate_function(window.number, "test-microphone-grant")),
            "fixture grants the microphone");
    const auto pending = renewal.microphone(window.number, NILWV_MICROPHONE_RENEW_SESSION, "");
    require(pending && pending.number == NILWV_MICROPHONE_RENEW_PENDING &&
            !renewal.microphone(window.number + 1, NILWV_MICROPHONE_RENEW_SESSION, "") &&
            renewal.microphone(window.number, NILWV_MICROPHONE_RENEW_SESSION, "").number == NILWV_MICROPHONE_GRANTED,
            "only the original checked window can collect renewal for a granted capture");
    require(bool(renewal.evaluate_function(window.number, "bad-microphone-renewal")) &&
            !renewal.microphone(window.number, NILWV_MICROPHONE_RENEW_SESSION, "") && !renewal.show(window.number),
            "renewal must report a granted capture; malformed provider success latches the protocol error");
  }
  std::cout << checks << " WebView runtime checks passed\n";
}

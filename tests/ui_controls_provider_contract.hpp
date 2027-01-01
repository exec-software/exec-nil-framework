#pragma once
#include "ui_runtime.hpp"
#include <chrono>
#include <functional>
#include <string>
#include <thread>

// Choices, ranges, menus, dialogs and the clipboard. The same assertions run
// on every provider which implements them.
template <class Check>
void ui_controls_provider_contract(Check check) {
  using Result = ny::ui::Result;
  ny::ui::Context context;
  const auto ok = [&](const Result &result) { check(static_cast<bool>(result), result.error.c_str()); return result.number; };
  const auto refused = [&](const Result &result, const char *fragment) {
    check(result.error.find(fragment) != std::string::npos,
          (std::string("expected '") + fragment + "', got '" + result.error + "'").c_str());
  };
  const auto read = [&](std::int64_t widget, const char *property) { return ok(context.read_number(widget, property)); };
  const auto equal = [&](std::int64_t actual, std::int64_t expected, const char *message) {
    check(actual == expected, (std::string(message) + ": expected " + std::to_string(expected) + ", got " + std::to_string(actual)).c_str());
  };
  struct Event { std::int64_t kind = 0, target = 0, checked = 0, value = 0; std::string text; };
  const auto poll = [&](std::int64_t window, int milliseconds) {
    Event event;
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(milliseconds);
    do {
      if (const auto snapshot = ok(context.poll(window))) {
        event.kind = ok(context.event_number(snapshot, "kind")); event.target = ok(context.event_number(snapshot, "target"));
        event.checked = ok(context.event_number(snapshot, "checked")); event.value = ok(context.event_number(snapshot, "value"));
        const auto text = context.event_text(snapshot); ok(text); event.text = text.text;
        ok(context.release_event(snapshot));
        return event;
      }
      std::this_thread::sleep_for(std::chrono::milliseconds(5));
    } while (std::chrono::steady_clock::now() < deadline);
    return event;
  };
  const auto expect = [&](std::int64_t window, std::int64_t kind, std::int64_t target, const char *message) {
    const auto event = poll(window, 5000);
    equal(event.kind, kind, message); equal(event.target, target, message);
    return event;
  };
  const auto quiet = [&](std::int64_t window, const char *message) { equal(poll(window, 40).kind, 0, message); };

  const auto window = ok(context.window("Controls", 480, 420));
  const auto add = [&](const char *kind, std::int64_t parent, const char *text) { return ok(context.widget(kind, parent, text)); };

  // Password fields are entries.
  const auto password = add("password", window, "secret");
  check(context.read_text(password).text == "secret", "a password field returns its text");
  ok(context.set_string(password, "placeholder", "Passphrase"));
  ok(context.set_string(password, "tooltip", "At least eight characters"));
  ok(context.set_string(password, "tooltip", ""));
  refused(context.set_string(password, "shortcut", "Ctrl+P"), "shortcut requires a menu item");
  refused(context.set_string(password, "colour", "red"), "text property must be");
  refused(context.set_string(password, "tooltip", std::string(1025, 'x')), "at most 1024");
  refused(context.set_string(window, "tooltip", "no"), "tooltip requires a widget");

  // Drop-downs always have a selection while they have items; lists need not.
  const auto select = add("select", window, "Red\r\nGreen\nBlue");
  check(context.read_text(select).text == "Red\nGreen\nBlue", "items are separated by single newlines");
  equal(read(select, "selected"), 0, "a drop-down starts at its first item");
  ok(context.set_number(select, "selected", 2));
  equal(read(select, "selected"), 2, "programmatic selection");
  refused(context.set_number(select, "selected", 3), "outside the items");
  refused(context.set_number(select, "selected", -1), "outside the items");
  ok(context.set_text(select, "One\nTwo"));
  equal(read(select, "selected"), 0, "new items start the selection over");
  ok(context.set_text(select, ""));
  equal(read(select, "selected"), -1, "a drop-down without items has no selection");
  refused(context.set_number(select, "selected", 0), "outside the items");
  ok(context.set_text(select, "One\n\nThree & more"));
  ok(context.set_number(select, "selected", 1));
  equal(read(select, "selected"), 1, "an empty line is an item");

  std::string lines = "Line 0";
  for (int index = 1; index < 20000; ++index) lines += "\nLine " + std::to_string(index);
  const auto list = add("list", window, lines.c_str());
  equal(read(list, "selected"), -1, "a list starts without a selection");
  ok(context.set_number(list, "selected", 19999));
  equal(read(list, "selected"), 19999, "select the last of many lines");
  ok(context.set_number(list, "selected", -1));
  equal(read(list, "selected"), -1, "clear a list's selection");
  ok(context.set_number(list, "request_height", 90));
  refused(context.widget("list", window, std::string(65536, '\n')), "at most 65536 items");
  refused(context.set_number(password, "selected", 0), "selected requires");

  // Radio buttons exclude others with the same parent only.
  const auto first_group = add("column", window, ""), second_group = add("row", window, "");
  const auto small = add("radio", first_group, "Small"), large = add("radio", first_group, "Large & wide");
  const auto other = add("radio", second_group, "Other");
  equal(read(small, "checked"), 0, "no radio button starts chosen");
  ok(context.set_number(small, "checked", 1)); ok(context.set_number(other, "checked", 1));
  ok(context.set_number(large, "checked", 1));
  equal(read(small, "checked"), 0, "choosing clears the sibling"); equal(read(large, "checked"), 1, "chosen");
  equal(read(other, "checked"), 1, "another parent is another group");
  refused(context.set_number(large, "checked", 0), "choose another radio button");
  check(context.read_text(large).text == "Large & wide", "labels are plain text");

  // Ranges.
  const auto slider = add("slider", second_group, "Volume"), progress = add("progress", window, "Upload");
  for (const auto control : {slider, progress}) {
    equal(read(control, "minimum"), 0, "default minimum"); equal(read(control, "maximum"), 100, "default maximum");
    ok(context.set_number(control, "minimum", -50)); ok(context.set_number(control, "maximum", 50));
    ok(context.set_number(control, "value", -20)); equal(read(control, "value"), -20, "value");
    refused(context.set_number(control, "value", 51), "outside the control's range");
    ok(context.set_number(control, "minimum", 10)); equal(read(control, "value"), 10, "the value stays inside");
    ok(context.set_number(control, "maximum", 0)); equal(read(control, "minimum"), 0, "a bound pushes the other");
    ok(context.set_number(control, "maximum", 1000000000)); ok(context.set_number(control, "value", 999999999));
    equal(read(control, "value"), 999999999, "large values are exact");
    refused(context.set_number(control, "maximum", 1000000001), "must be between");
  }
  refused(context.set_number(list, "value", 1), "require a slider");
  refused(context.set_number(progress, "focus", 1), "cannot receive keyboard focus");
  const auto line = add("separator", window, ""), upright = add("separator", second_group, "");
  refused(context.set_number(line, "focus", 1), "cannot receive keyboard focus");

  // Menus.
  const auto file = add("menu", window, "File"), view = add("menu", window, "View_mode & more");
  const auto save = add("menu_item", file, "Save");
  add("separator", file, "");
  const auto quit = add("menu_item", file, "Quit"), wrap = add("menu_check", view, "Wrap lines");
  refused(context.widget("menu", first_group, "No"), "menu's parent must be a window");
  refused(context.widget("menu_item", window, "No"), "parent must be a menu");
  refused(context.widget("button", file, "No"), "parent must be");
  refused(context.widget("menu_item", file, ""), "nonempty line");
  ok(context.set_string(save, "shortcut", "Ctrl+Shift+S"));
  refused(context.set_string(quit, "shortcut", "Ctrl+Shift+S"), "another menu item");
  for (const char *bad : {"S", "Shift+S", "ctrl+S", "Ctrl+s", "Shift+Ctrl+S", "F13", "F0", "Ctrl+", "Ctrl+SS",
                          "Left", "Shift+Right", "Ctrl+left", "Ctrl+RightArrow", "Esc"})
    refused(context.set_string(quit, "shortcut", bad), "a shortcut is");
  for (const char *good : {"F12", "Shift+F1", "Delete", "Alt+1", "Ctrl+Q", "Alt+Left", "Ctrl+Shift+Right"})
    ok(context.set_string(quit, "shortcut", good));
  ok(context.set_string(add("menu_item", view, "Previous"), "shortcut", "Ctrl+Left"));
  ok(context.set_string(add("menu_item", view, "Next"), "shortcut", "Ctrl+Right"));
  ok(context.set_string(add("menu_item", view, "Leave mode"), "shortcut", "Escape"));
  refused(context.set_string(wrap, "shortcut", "Ctrl+Right"), "another menu item");
  refused(context.set_number(save, "margin", 1), "menus support only"); refused(context.set_number(save, "checked", 1), "checked requires");
  refused(context.read_number(save, "width"), "menus support only");
  equal(read(wrap, "checked"), 0, "a check item starts clear");
  ok(context.set_number(wrap, "checked", 1)); equal(read(wrap, "checked"), 1, "programmatic check");
  equal(read(save, "kind"), 19, "menu item kind"); equal(read(save, "parent"), file, "menu item parent");

  refused(context.dialog(window, "message", "Early", ""), "visible window");
  ok(context.set_number(window, "visible", 1));
  quiet(window, "setters send no events");
  check(read(slider, "width") >= 100, "a slider has a usable width");
  check(read(list, "width") >= 190 && read(list, "height") >= 80, "a list has a usable size");
  check(read(select, "height") >= 15 && read(select, "height") <= 80, "a closed drop-down has a normal height");
  check(read(line, "width") > read(line, "height"), "a separator lies across a column");
  check(read(upright, "height") > read(upright, "width"), "a separator stands in a row");

  // Activation uses the same path as the user's choice.
  ok(context.activate(save)); expect(window, 1, save, "choose a menu item");
  ok(context.activate(wrap)); equal(expect(window, 3, wrap, "toggle a menu check").checked, 0, "new state");
  equal(read(wrap, "checked"), 0, "toggled off");
  ok(context.activate(small)); equal(expect(window, 3, small, "choose a radio button").checked, 1, "chosen");
  quiet(window, "the cleared radio button is silent");
  equal(read(large, "checked"), 0, "activation clears the sibling");
  ok(context.set_number(file, "sensitive", 0));
  equal(read(save, "sensitive"), 1, "own state is kept"); equal(read(save, "effective_sensitive"), 0, "a menu disables its items");
  refused(context.activate(save), "insensitive");
  ok(context.set_number(file, "sensitive", 1)); ok(context.activate(save));
  ok(context.destroy_widget(save)); quiet(window, "removing an item removes its event");
  refused(context.activate(save), "unknown, closed");
  ok(context.set_string(wrap, "shortcut", "Ctrl+Shift+S")); // Free again.
  ok(context.set_text(quit, "Leave")); ok(context.activate(quit)); expect(window, 1, quit, "a renamed item still works");

  // Dialogs. Every answer is an event, and each window has at most one open.
  refused(context.dialog(window, "question", "", ""), "dialog kind must be");
  refused(context.dialog(window, "open", "", "png,*"), "file types are");
  refused(context.dialog(window, "save", "", "../x"), "suggested file name");
#if defined(_WIN32)
  refused(context.dialog(window, "folder", "", ""), "folder selection is unsupported by this provider");
#elif defined(__linux__)
  refused(context.dialog(window, "folder", "", "png"), "folder selection requires empty detail");
#endif
  refused(context.dialog(password, "message", "", ""), "visible window");
  const char *const dialogs[][2] = {
    {"message", "Text\nwith % and & signs"}, {"confirm", ""}, {"open", "png,jpg"}, {"open", ""}, {"save", "notes.txt"},
#if defined(__linux__)
    {"folder", ""},
#endif
  };
  for (const auto &item : dialogs) {
    const auto dialog = ok(context.dialog(window, item[0], "Title", item[1]));
    refused(context.dialog(window, "message", "Second", ""), "another open dialog");
    for (int turn = 0; turn < 30; ++turn) { equal(ok(context.poll(window)), 0, "an open dialog waits"); std::this_thread::sleep_for(std::chrono::milliseconds(5)); }
    ok(context.dismiss_dialog(dialog));
    const auto event = expect(window, 7, dialog, "a dismissed dialog reports");
    equal(event.checked, 0, "declined"); check(event.text.empty(), "no path");
    refused(context.dismiss_dialog(dialog), "unknown or finished dialog");
  }

  // The clipboard.
  const std::string copied = "two\nlines \xc2\xb2 \xf0\x9f\x93\x9d";
  ok(context.set_clipboard(window, copied)); ok(context.request_clipboard(window));
  const auto pasted = expect(window, 8, window, "clipboard text");
  check(pasted.text == copied, ("clipboard round trip: " + pasted.text).c_str());
  refused(context.set_clipboard(list, "x"), "requires a window"); refused(context.request_clipboard(list), "requires a window");
  for (const char *bad : {"file:///etc/passwd", "calc.exe", "https://a b", "javascript:x", ""})
    refused(context.open_link(window, bad), "a link must be");

  // Closing a window discards its dialog, and leaves other windows alone.
  const auto second = ok(context.window("Second", 200, 100));
  ok(context.set_number(second, "visible", 1));
  const auto abandoned = ok(context.dialog(second, "confirm", "Abandoned", ""));
  for (int turn = 0; turn < 20; ++turn) { ok(context.poll(second)); std::this_thread::sleep_for(std::chrono::milliseconds(5)); }
  ok(context.close(second));
  refused(context.dismiss_dialog(abandoned), "unknown or finished dialog");
  quiet(window, "another window's dialog is not reported here");
  ok(context.destroy_widget(view)); refused(context.read_number(wrap, "checked"), "unknown, closed");
  ok(context.dialog(window, "open", "Left open", ""));
  ok(context.destroy_widget(large)); ok(context.activate(small));
  context.clear();
}

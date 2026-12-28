/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#pragma once
// Rules for choices, ranges, menus, dialogs, shortcuts and links, shared by
// every provider so that they accept the same input and report the same errors.
#include "ui_runtime_shared.hpp"

#include <optional>
#include <string>
#include <utility>
#include <vector>

namespace ny::ui {
namespace {

constexpr std::size_t max_items = 65536, max_hint_characters = 1024, max_dialog_characters = 16384;
constexpr std::int64_t range_limit = 1000000000;
constexpr std::int64_t default_list_width = 200, default_list_height = 120, default_range_width = 160;

[[maybe_unused]] const char *menu_property_error = "menus support only the sensitive and checked properties";
[[maybe_unused]] const char *selection_error = "selected requires a drop-down or list";
[[maybe_unused]] const char *range_error = "minimum, maximum and value require a slider or progress bar";
[[maybe_unused]] const char *checked_error = "checked requires a checkbox, radio button, or checkable menu item";
[[maybe_unused]] const char *activate_error = "activate requires a button, checkbox, radio button, or menu item";
[[maybe_unused]] const char *dialog_handle_error = "unknown or finished dialog";
[[maybe_unused]] const char *dialog_window_error = "a dialog requires a visible window without another open dialog";

// Items are the lines of a drop-down's or list's text. Empty text has none.
[[maybe_unused]] std::vector<std::string> split_items(const std::string &text) {
  std::vector<std::string> items;
  if (text.empty()) return items;
  for (std::size_t start = 0;;) {
    const auto end = text.find('\n', start);
    items.push_back(text.substr(start, end == std::string::npos ? end : end - start));
    if (end == std::string::npos) return items;
    start = end + 1;
  }
}
[[maybe_unused]] std::int64_t count_items(const std::string &text) {
  return text.empty() ? 0 : 1 + static_cast<std::int64_t>(std::count(text.begin(), text.end(), '\n'));
}

// Text rules which depend on the kind. Text must already be valid UTF-8.
[[maybe_unused]] Result check_content(Kind kind, const std::string &text) {
  if (text_entry(kind) && !entry_text_fits(text)) return failure(entry_error);
  if (kind == Kind::text_area && !area_text_fits(text)) return failure(area_error);
  if (has_items(kind) && static_cast<std::size_t>(count_items(text)) > max_items)
    return failure("a drop-down or list holds at most 65536 items");
  if (menu_entry(kind) && (text.empty() || text.find_first_of("\n\t") != std::string::npos))
    return failure("a menu label must be one nonempty line without tabs");
  return success();
}
[[maybe_unused]] Result check_parent(Kind kind, Kind parent) {
  if (kind == Kind::menu) return parent == Kind::window ? success() : failure("a menu's parent must be a window");
  if (kind == Kind::menu_item || kind == Kind::menu_check)
    return parent == Kind::menu ? success() : failure("a menu item's parent must be a menu");
  if (kind == Kind::separator && parent == Kind::menu) return success();
  return container(parent) ? success() : failure(parent_error);
}

// Moves the other bound along when needed, and keeps the value between them.
struct Range { std::int64_t minimum = 0, maximum = 100, value = 0; };
[[maybe_unused]] Result change_range(Range &range, const std::string &property, std::int64_t number) {
  if (number < -range_limit || number > range_limit) return failure("range values must be between -1000000000 and 1000000000");
  if (property == "minimum") { range.minimum = number; range.maximum = std::max(range.maximum, number); }
  else if (property == "maximum") { range.maximum = number; range.minimum = std::min(range.minimum, number); }
  else if (number < range.minimum || number > range.maximum) return failure("value is outside the control's range");
  else range.value = number;
  range.value = std::min(std::max(range.value, range.minimum), range.maximum);
  return success();
}
[[maybe_unused]] bool range_property(const std::string &name) { return name == "minimum" || name == "maximum" || name == "value"; }

// "Ctrl+Shift+S", "Alt+1", "F5", "Delete", "Ctrl+Left" or "Escape".
struct Shortcut {
  bool control = false, shift = false, alt = false;
  int key = 0; // An uppercase letter or digit, or one of the codes below.
  static constexpr int function = 0x100; // function + 1 is F1.
  static constexpr int erase = 0x200, escape = 0x201, left = 0x202, right = 0x203;
  int function_number() const { return key > function && key <= function + 12 ? key - function : 0; }
  bool operator==(const Shortcut &other) const {
    return control == other.control && shift == other.shift && alt == other.alt && key == other.key;
  }
};
[[maybe_unused]] std::optional<Shortcut> parse_shortcut(std::string text) {
  Shortcut result;
  const auto take = [&](const char *prefix, bool &flag) {
    const std::string name(prefix);
    if (text.compare(0, name.size(), name) == 0) { flag = true; text.erase(0, name.size()); }
  };
  take("Ctrl+", result.control); take("Shift+", result.shift); take("Alt+", result.alt);
  if (text.size() == 1 && ((text[0] >= 'A' && text[0] <= 'Z') || (text[0] >= '0' && text[0] <= '9'))) {
    result.key = text[0];
    return result.control || result.alt ? std::optional<Shortcut>(result) : std::nullopt; // Plain letters are typing.
  }
  if (text == "Delete") { result.key = Shortcut::erase; return result; }
  if (text == "Escape") { result.key = Shortcut::escape; return result; }
  if (text == "Left" || text == "Right") {
    if (!result.control && !result.alt) return std::nullopt; // Preserve cursor movement and selection.
    result.key = text == "Left" ? Shortcut::left : Shortcut::right;
    return result;
  }
  for (int number = 1; number <= 12; ++number)
    if (text == "F" + std::to_string(number)) { result.key = Shortcut::function + number; return result; }
  return std::nullopt;
}
[[maybe_unused]] const char *shortcut_error =
    "a shortcut is Ctrl+, Shift+ and Alt+ in that order, then A-Z, 0-9, Left or Right (with Ctrl or Alt), F1-F12, Delete or Escape";
[[maybe_unused]] const char *shortcut_used_error = "another menu item of this window uses that shortcut";

// property: shortcut, tooltip or placeholder.
[[maybe_unused]] Result check_string(Kind kind, const std::string &property, const std::string &text) {
  if (property == "shortcut") {
    if (kind != Kind::menu_item && kind != Kind::menu_check) return failure("shortcut requires a menu item");
    return text.empty() || parse_shortcut(text) ? success() : failure(shortcut_error);
  }
  if (property == "placeholder") {
    if (!text_entry(kind)) return failure("placeholder requires an entry or password field");
  } else if (property == "tooltip") {
    if (kind == Kind::window || menu_entry(kind)) return failure("tooltip requires a widget inside a window");
  } else return failure("text property must be shortcut, tooltip, or placeholder");
  return character_count(text) <= max_hint_characters ? success() : failure("tooltips and placeholders hold at most 1024 characters");
}

enum class DialogKind { message, confirm, open, save };
struct DialogRequest {
  DialogKind kind = DialogKind::message;
  std::string title, detail;
  std::vector<std::string> extensions; // For open; empty accepts every file.
};
[[maybe_unused]] Result check_dialog(const std::string &kind, const std::string &title, const std::string &detail, DialogRequest &request) {
  if (!valid_text(title) || !valid_text(detail)) return failure(text_error);
  if (character_count(title) + character_count(detail) > max_dialog_characters)
    return failure("dialog text exceeds 16384 Unicode characters");
  request.title = title; request.detail = detail;
  if (kind == "message") request.kind = DialogKind::message;
  else if (kind == "confirm") request.kind = DialogKind::confirm;
  else if (kind == "open") {
    request.kind = DialogKind::open;
    std::string extension;
    for (const char letter : detail + ",") {
      if (letter != ',') { extension.push_back(letter); continue; }
      if (extension.empty() && detail.empty()) break;
      const bool plain = !extension.empty() && extension.size() <= 16 &&
          std::all_of(extension.begin(), extension.end(), [](char c) {
            return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'); });
      if (!plain || request.extensions.size() == 32)
        return failure("file types are at most 32 comma-separated extensions, such as png,jpg");
      request.extensions.push_back(std::move(extension));
      extension.clear();
    }
  } else if (kind == "save") {
    request.kind = DialogKind::save;
    const bool forbidden = std::any_of(detail.begin(), detail.end(), [](char c) {
      return static_cast<unsigned char>(c) < 32 || std::string("/\\:*?\"<>|").find(c) != std::string::npos; });
    if (forbidden || detail == "." || detail == ".." || detail.size() > 255)
      return failure("a suggested file name cannot contain a path or characters which some systems forbid");
  } else return failure("dialog kind must be message, confirm, open, or save");
  return success();
}

// Only addresses that a browser or mail program handles. Anything else could
// start an arbitrary program on some platforms.
[[maybe_unused]] Result check_link(const std::string &address) {
  const auto starts = [&](const char *scheme) { return address.rfind(scheme, 0) == 0; };
  const bool plain = std::all_of(address.begin(), address.end(), [](char c) { return c > 32 && c < 127 && c != '"'; });
  if (!plain || address.size() > 2048 || !(starts("https://") || starts("http://") || starts("mailto:")))
    return failure("a link must be an https, http or mailto address in ASCII, at most 2048 characters");
  return success();
}

// Consecutive unread changes of one control are delivered as the last one.
[[maybe_unused]] bool replaces_last(std::int64_t kind, Kind control) {
  return (kind == 2 && control == Kind::text_area) || kind == 5 || kind == 6;
}

} // namespace
} // namespace ny::ui

/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#pragma once
// Toolkit-independent parts of the ui.v1 contract: handle allocation, text
// validation, kind codes, event/placement records and the stored limits.
// Exactly one provider translation unit is compiled per platform (GTK on
// Linux, Win32 on Windows), so the internal linkage below is one definition
// per process and handles stay process-unique. Keeping these here is what
// makes a second provider reproduce the first provider's semantics -- limits,
// error text and validation -- instead of restating them and drifting.
#include "ui_runtime.hpp"

#include <algorithm>
#include <atomic>
#include <cstdint>
#include <limits>
#include <string>

namespace ny::ui {
namespace {

constexpr std::size_t max_widgets = 4096, max_windows = 64;
constexpr std::size_t max_events = 4096, max_snapshots = 4096;
constexpr std::size_t max_text_bytes = 1024 * 1024;
constexpr std::size_t max_event_text_bytes = 16 * 1024 * 1024;
constexpr std::size_t max_entry_characters = 16384, max_area_characters = 262144;
// Layout requests used when an application sets no size of its own.
constexpr std::int64_t default_area_width = 200, default_area_height = 80, default_scroll_height = 96;
std::atomic<std::int64_t> next_handle{1};
std::int64_t fresh_handle() {
  auto value = next_handle.load(std::memory_order_relaxed);
  for (;;) {
    if (value <= 0 || value == std::numeric_limits<std::int64_t>::max()) return 0;
    if (next_handle.compare_exchange_weak(value, value + 1, std::memory_order_relaxed)) return value;
  }
}
Result failure(const std::string &message) { return {0, {}, "ui: " + message}; }
Result success(std::int64_t value = 1) { return {value, {}, {}}; }

bool valid_text(const std::string &text) {
  if (text.size() > max_text_bytes) return false;
  // Validate scalar-value UTF-8, reject embedded NUL and overlong encodings.
  for (std::size_t index = 0; index < text.size();) {
    const auto first = static_cast<unsigned char>(text[index++]);
    if (!first) return false;
    if (first < 0x80) continue;
    unsigned count, scalar, minimum;
    if (first >= 0xc2 && first <= 0xdf) { count = 1; scalar = first & 31; minimum = 0x80; }
    else if (first >= 0xe0 && first <= 0xef) { count = 2; scalar = first & 15; minimum = 0x800; }
    else if (first >= 0xf0 && first <= 0xf4) { count = 3; scalar = first & 7; minimum = 0x10000; }
    else return false;
    if (count > text.size() - index) return false;
    while (count--) {
      auto byte = static_cast<unsigned char>(text[index++]);
      if ((byte & 0xc0) != 0x80) return false;
      scalar = (scalar << 6) | (byte & 63);
    }
    if (scalar < minimum || scalar > 0x10ffff || (scalar >= 0xd800 && scalar <= 0xdfff)) return false;
  }
  return true;
}
const char *text_error = "text must be valid UTF-8 without NUL, at most 1048576 bytes";
std::size_t character_count(const std::string &text) {
  return static_cast<std::size_t>(std::count_if(text.begin(), text.end(),
      [](unsigned char byte) { return (byte & 0xc0) != 0x80; }));
}
bool entry_text_fits(const std::string &text) { return character_count(text) <= max_entry_characters; }
bool area_text_fits(const std::string &text) { return character_count(text) <= max_area_characters; }
// Multi-line text uses "\n" at this boundary whatever the toolkit stores or a
// user pastes, so models compare equal on every platform.
std::string normalize_lines(const std::string &text) {
  if (text.find('\r') == std::string::npos) return text;
  std::string result;
  result.reserve(text.size());
  for (std::size_t index = 0; index < text.size(); ++index) {
    if (text[index] != '\r') { result.push_back(text[index]); continue; }
    result.push_back('\n');
    if (index + 1 < text.size() && text[index + 1] == '\n') ++index;
  }
  return result;
}
enum class Kind { window = 0, column = 1, row = 2, grid = 3, label = 4, button = 5, entry = 6, checkbox = 7,
                  text_area = 8, scroll = 9, image = 10, password = 11, select = 12, radio = 13, slider = 14,
                  progress = 15, separator = 16, list = 17, menu = 18, menu_item = 19, menu_check = 20, free_area = 21 };
[[maybe_unused]] bool kind_named(const std::string &name, Kind &kind) {
  static const char *const names[] = {"", "column", "row", "grid", "label", "button", "entry", "checkbox", "text_area",
      "scroll", "image", "password", "select", "radio", "slider", "progress", "separator", "list", "menu", "menu_item", "menu_check", "free_area"};
  for (std::size_t index = 1; index < sizeof names / sizeof *names; ++index)
    if (name == names[index]) { kind = static_cast<Kind>(index); return true; }
  return false;
}
[[maybe_unused]] bool text_entry(Kind kind) { return kind == Kind::entry || kind == Kind::password; }
[[maybe_unused]] bool has_items(Kind kind) { return kind == Kind::select || kind == Kind::list; }
[[maybe_unused]] bool has_range(Kind kind) { return kind == Kind::slider || kind == Kind::progress; }
[[maybe_unused]] bool menu_entry(Kind kind) { return kind == Kind::menu || kind == Kind::menu_item || kind == Kind::menu_check; }
[[maybe_unused]] bool has_checked(Kind kind) { return kind == Kind::checkbox || kind == Kind::radio || kind == Kind::menu_check; }
[[maybe_unused]] bool activatable(Kind kind) { return kind == Kind::button || kind == Kind::menu_item || has_checked(kind); }
bool container(Kind kind) {
  return kind == Kind::window || kind == Kind::column || kind == Kind::row || kind == Kind::grid || kind == Kind::scroll || kind == Kind::free_area;
}
// Kinds whose content does not determine a useful size accept a request.
bool accepts_size_request(Kind kind) { return kind == Kind::text_area || kind == Kind::scroll || kind == Kind::image || has_items(kind) || has_range(kind); }
const char *kind_error = "unknown widget kind";
const char *parent_error = "parent must be a window, row, column, grid, or scroll area";
const char *spacing_error = "spacing requires a window, row, column, grid, or scroll area";
const char *entry_error = "entry text exceeds 16384 Unicode characters";
const char *area_error = "text area content exceeds 262144 Unicode characters";
const char *request_error = "requested size requires a text area, scroll area, image, drop-down, list, slider, or progress bar";
const char *scroll_error = "scroll position requires a scroll area";
struct Event { std::int64_t kind, target, window, checked; std::string text; std::int64_t value = 0; };
struct Placement { std::int64_t column = 0, row = 0, columns = 1, rows = 1; };
bool overlaps(const Placement &a, const Placement &b) {
  return a.column < b.column + b.columns && b.column < a.column + a.columns &&
         a.row < b.row + b.rows && b.row < a.row + a.rows;
}

} // namespace
} // namespace ny::ui

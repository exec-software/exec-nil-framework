#pragma once
// Bounded, local debugger messages. Decode complete request bodies before any
// state change, and never use a native ABI or a JSON number for incoming bits.
#include "vm.hpp"
#include "source_debug.hpp"
#include "../../common/strict_json.hpp"
#include <cmath>
#include <cstring>
#include <iomanip>
#include <sstream>
#include <string_view>

namespace ny_live::control {
using Json = nil::detail::json;
using VM = ny::VM;
inline Json number(std::int64_t value) {
  Json n;
  n.type = Json::kind::number;
  n.text = std::to_string(value);
  return n;
}

class Reader {
  std::string_view data;
public:
  explicit Reader(const std::string &body) : data(body) {}
  std::string_view take(size_t n) {
    if (n > data.size()) throw std::runtime_error("incomplete live request");
    auto part = data.substr(0, n);
    data.remove_prefix(n);
    return part;
  }
  std::uint64_t word(size_t n) {
    std::uint64_t value = 0;
    for (unsigned char byte : take(n)) value = (value << 8) | byte;
    return value;
  }
  template<class T> T scalar() {
    const auto bits = word(8);
    static_assert(sizeof(T) == sizeof(bits));
    T value;
    std::memcpy(&value, &bits, sizeof(value));
    return value;
  }
  std::string rest() { return std::string(take(data.size())); }
  void finish() const {
    if (!data.empty()) throw std::runtime_error("trailing bytes in live request");
  }
};

struct State {
  std::vector<std::string> names;
  std::vector<VM::LiveUpdate> updates;

  State(const std::string &body, bool write) {
    Reader r(body);
    const auto count = r.word(4);
    if (!count || count > 64) throw std::runtime_error("expected 1 to 64 slots");
    for (size_t i = 0; i < count; ++i) {
      const auto length = r.word(2);
      if (!length || length > 256) throw std::runtime_error("invalid slot name length");
      std::string name(r.take(length));
      if (name.find('\0') != name.npos || !ny::valid_debug_utf8(name))
        throw std::runtime_error("invalid slot name");
      names.push_back(name);
      if (!write) continue;
      VM::LiveUpdate update{std::move(name), std::int64_t(0)};
      switch (r.word(1)) {
      case 1: update.value = r.scalar<std::int64_t>(); break;
      case 2: {
        const auto value = r.scalar<double>();
        if (!std::isfinite(value)) throw std::runtime_error("expected a finite f64");
        update.value = value;
        break;
      }
      case 3: {
        const auto flag = r.word(1);
        if (flag > 1) throw std::runtime_error("invalid flag");
        update.value = bool(flag);
        break;
      }
      case 4: update.value = std::string(r.take(r.word(4))); break;
      default: throw std::runtime_error("unknown live value tag");
      }
      updates.push_back(std::move(update));
    }
    r.finish();
  }

  Json snapshot(const VM &vm) const {
    const auto fields = vm.liveFields(names);
    auto out = Json::map(), slots = Json::map();
    size_t remaining = 65536;
    for (size_t i = 0; i < names.size(); ++i) {
      const auto &[type, writable, value] = fields[i];
      auto item = Json::map();
      item.object["type"] = Json::str(type);
      item.object["mutable"] = Json::flag(writable);
      if (const auto *s = std::get_if<std::string>(value)) {
        if (s->size() > remaining)
          throw VM::LiveStateError("global_text_limit", names[i], "snapshot exceeds 64 KiB at");
        remaining -= s->size();
        constexpr char hex[] = "0123456789abcdef";
        std::string encoded;
        encoded.reserve(s->size() * 2);
        for (unsigned char c : *s) {
          encoded += hex[c >> 4];
          encoded += hex[c & 15];
        }
        item.object["hex"] = Json::str(encoded);
      } else if (const auto *real = std::get_if<double>(value)) {
        if (!std::isfinite(*real))
          throw VM::LiveStateError("global_nonfinite", names[i], "nonfinite value for");
        std::ostringstream buffer;
        buffer.imbue(std::locale::classic());
        buffer << std::showpoint << std::setprecision(17) << *real;
        auto &n = item.object["value"];
        n.type = Json::kind::number;
        n.text = buffer.str();
      } else {
        const auto word = std::get<std::int64_t>(*value);
        item.object["value"] = type == "bool" ? Json::flag(word != 0) : number(word);
      }
      slots.object[names[i]] = std::move(item);
    }
    out.object["slots"] = std::move(slots);
    return out;
  }
};

#ifdef __linux__
inline void check(const ny::ui::Result &result) {
  if (!result) throw std::runtime_error(result.error);
}

inline Json widget(ny::ui::Context &ui, std::int64_t id, size_t limit) {
  // Codes are the public read_number("kind") ABI, never native pointers.
  static const char *const kinds[] = {"window", "column", "row", "grid", "label", "button",
      "entry", "checkbox", "text_area", "scroll", "image", "password", "select", "radio",
      "slider", "progress", "separator", "list", "menu", "menu_item", "menu_check"};
  auto out = Json::map();
  const auto kind = ui.read_number(id, "kind");
  check(kind);
  if (kind.number < 0 || size_t(kind.number) >= std::size(kinds))
    throw std::runtime_error("unknown control kind");
  const std::string name = kinds[kind.number];
  out.object["id"] = number(id);
  out.object["kind"] = Json::str(name);
  auto property = [&](const char *key, const char *field, bool flag) {
    auto p = ui.read_number(id, key);
    if (p) out.object[field] = flag ? Json::flag(p.number != 0) : number(p.number);
  };
  property("parent", "parent", false);
  property("effective_visible", "visible", true);
  property("effective_sensitive", "enabled", true);
  property("focus", "focused", true);
  if (name == "checkbox" || name == "radio" || name == "menu_check")
    property("checked", "checked", true);
  if (name == "select" || name == "list") property("selected", "selected", false);
  if (name == "slider" || name == "progress")
    for (auto key : {"value", "minimum", "maximum"}) property(key, key, false);
  if (name == "password") {
    out.object["redacted"] = Json::flag(true);
  } else if (auto result = ui.read_text(id)) {
    auto &text = result.text;
    if (text.size() > limit) {
      while (limit && (static_cast<unsigned char>(text[limit]) & 0xc0) == 0x80) --limit;
      text.resize(limit);
      out.object["truncated"] = Json::flag(true);
    }
    out.object["text"] = Json::str(text);
  }
  return out;
}

inline Json interact(VM &vm, const std::string &body) {
  Reader r(body);
  const auto action = r.word(1);
  const auto id = r.scalar<std::int64_t>();
  if (id < 0 || (action && !id) || action > 7)
    throw std::runtime_error("invalid UI request");
  const auto text = action == 3 || action == 4 ? r.rest() : std::string{};
  const auto value = action == 6 || action == 7 ? r.scalar<std::int64_t>() : 0;
  r.finish();
  auto &ui = vm.liveUI();
  ui.live_pump();
  auto result = Json::map();
  if (!action) {
    std::vector<std::int64_t> ids;
    const auto page = ui.live_handles(id, ids);
    check(page);
    auto widgets = Json::list();
    for (auto handle : ids) widgets.array.push_back(widget(ui, handle, 1024));
    result.object["widgets"] = std::move(widgets);
    result.object["more"] = Json::flag(page.number != 0);
  } else {
    static const char *const actions[] = {"", "", "click", "fill", "type", "focus", "select", "slide"};
    if (action > 1) check(ui.live_input(id, actions[action], text, value));
    result.object["widget"] = widget(ui, id, 65536);
  }
  return result;
}
#endif
} // namespace ny_live::control

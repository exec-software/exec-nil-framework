/* Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT */
#pragma once
#include <array>
#include <cstdint>
#include <memory>
#include <string>
#include <string_view>

namespace ny::display {
// The Matrix signature, provider symbol name and narrowing rules are one
// contract. 'h' stays a 64-bit handle, 'i' is checked before conversion to
// int32_t, and the single optional 't' always travels separately as text.
struct Operation {
  std::string_view name, parameters;
  bool layer_extension = false;
};
inline constexpr Operation operations[] = {
    {"open_session", "t"}, {"close_session", "h"}, {"output_count", "h"},
    {"output_at", "hi"}, {"output_field", "ht"}, {"set_role", "hiiiii"},
    {"begin_frame", "h"}, {"submit_frame", "h"}, {"push_fill", "hiiiii"},
    {"push_line", "hiiiiii"}, {"push_corner_marks", "hiiiiii"},
    {"push_ring", "hiiiii"}, {"push_bar", "hiiiiiii"}, {"push_text", "hiitii"},
    {"push_content", "hiiiih"}, {"poll", "h"}, {"wait", "hi"},
    {"event_field", "ht"}, {"release_event", "h"},
    {"save_layer", "h", true}, {"begin_layer", "hh", true}};
inline const Operation *lookup(std::string_view name) {
  for (const auto &op : operations) if (op.name == name) return &op;
  return nullptr;
}

using Arguments = std::array<std::int64_t, 8>;
static_assert([] {
  for (const auto &op : operations) {
    if (op.parameters.size() > std::tuple_size<Arguments>::value) return false;
    bool has_text = false;
    for (char kind : op.parameters) {
      if (kind == 'h' || kind == 'i') continue;
      if (kind != 't' || has_text) return false;
      has_text = true;
    }
  }
  return true;
}(), "display signature exceeds the hosted runtime ABI");

struct Result { std::int64_t number = 0; std::string error; };

// One provider per execution. The shared library stays loaded across closes
// so its handle generation cannot restart on a second open.
class Context {
public:
  Context();
  ~Context();
  Context(const Context &) = delete;
  Context &operator=(const Context &) = delete;
  void clear() noexcept;
  Result invoke(std::string_view operation, const Arguments &args, const std::string &text);
private:
  struct Provider;
  std::unique_ptr<Provider> provider_;
};
} // namespace ny::display

/* Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT */
#pragma once
#include "display_runtime.hpp"
#include "ui_intrinsic.hpp"

namespace ny::display {
inline std::optional<ui::Intrinsic> intrinsic(const std::string &name) {
  if (name.rfind("display.v1.", 0) != 0) return std::nullopt;
  const auto *op = lookup(std::string_view(name).substr(11));
  if (!op) return std::nullopt;
  ui::Intrinsic value;
  value.operation = op->name;
  for (char type : op->parameters)
    value.parameters.push_back(type == 't' ? "text" : "i64");
  return value;
}
} // namespace ny::display

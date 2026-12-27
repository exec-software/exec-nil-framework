/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#pragma once

#include <optional>
#include <string>
#include <string_view>

namespace ny {
inline constexpr unsigned unsigned_scalar_width(std::string_view type) {
  return type == "u8" ? 8 : type == "u16" ? 16 :
         type == "u32" ? 32 : type == "u64" ? 64 : 0;
}

// Share one promotion order across operators, comparisons and branch joins.
inline std::optional<std::string> promoted_scalar_join(std::string_view left,
                                                        std::string_view right) {
  const auto numeric = [](std::string_view type) {
    return type == "i32" || type == "i64" || unsigned_scalar_width(type) ||
           type == "f32" || type == "f64";
  };
  if (!numeric(left) || !numeric(right)) return std::nullopt;
  for (const auto type : {"f64", "f32", "u64", "i64", "u32", "i32", "u16", "u8"})
    if (left == type || right == type) return std::string(type);
  return std::nullopt;
}
} // namespace ny

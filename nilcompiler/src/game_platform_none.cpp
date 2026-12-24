/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
// Platforms where nil.std.game is not available yet.
#include "game_platform.hpp"

namespace ny::game {
bool platform_available() { return false; }
std::unique_ptr<Platform> open_platform(const std::string &, int, int, std::string &error) {
  error = "games are not available on this platform yet";
  return nullptr;
}
} // namespace ny::game

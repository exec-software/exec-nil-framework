/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#pragma once

#include <cstdint>
#include <memory>
#include <string>

namespace ny::game {
struct Result {
  std::int64_t number = 0;
  double real = 0;
  std::string error;
  std::string text;
  explicit operator bool() const { return error.empty(); }
};

bool available();

// The game.v1 operations; see game_intrinsic.hpp for their parameters. One
// context owns at most one game window and everything loaded for it.
class Context {
public:
  Context();
  ~Context();
  Context(const Context &) = delete;
  Context &operator=(const Context &) = delete;

  Result open(const std::string &title, std::int64_t width, std::int64_t height, bool responsive = false);
  Result close(std::int64_t window);
  Result load(std::int64_t window, const std::string &kind, const std::string &path);
  Result region(std::int64_t image, std::int64_t x, std::int64_t y, std::int64_t width, std::int64_t height);
  Result release(std::int64_t handle);
  Result begin_frame(std::int64_t window, std::int64_t background, bool on_demand = false);
  Result end_frame(std::int64_t window);
  Result push_clip(std::int64_t window, double x, double y, double width, double height);
  Result pop_clip(std::int64_t window);
  Result camera(std::int64_t window, double x, double y, double zoom, double angle);
  Result sprite(std::int64_t window, std::int64_t image, double x, double y, double width, double height,
                double angle, std::int64_t color);
  Result shape(std::int64_t window, const std::string &kind, double x1, double y1, double x2, double y2,
               double thickness, std::int64_t color);
  Result text(std::int64_t window, std::int64_t font, const std::string &text, double x, double y, double height,
              std::int64_t alignment, std::int64_t color);
  Result text_width(std::int64_t window, std::int64_t font, const std::string &text, double height);
  Result read(std::int64_t handle, const std::string &property, std::int64_t index);
  Result key(std::int64_t window, const std::string &name, std::int64_t edge);
  Result event_text(std::int64_t window, std::int64_t index);
  Result set_text_input(std::int64_t window, std::int64_t enabled);
  Result write_clipboard(std::int64_t window, const std::string &text);
  Result read_clipboard(std::int64_t window);
  Result play(std::int64_t sound, double volume, std::int64_t loop);
  Result set_volume(std::int64_t voice, double volume);
  Result stop(std::int64_t voice);
  void reset();

private:
  struct State;
  std::unique_ptr<State> state_;
};
} // namespace ny::game

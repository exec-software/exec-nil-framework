/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#pragma once

// External platform adapters can signal a surface change without fabricating input.
#define NIL_GAME_HAS_REDRAW 1
#define NIL_GAME_HAS_DENSITY 1
#define NIL_GAME_HAS_TEXT_INPUT 1
#define NIL_GAME_HAS_CLIPBOARD 1

#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

// All that a platform supplies to nil.std.game. Drawing, pictures, text,
// mixing, limits and errors are shared code in game_runtime.cpp, so a game
// cannot look, sound or fail differently because of where it runs.
namespace ny::game {

struct Input {
  enum class Kind {
    key,       // name, down
    pointer,   // id, x, y in pixels of the drawing surface, down; id 0 is the mouse or first touch
    cancel,    // the system took every pointer and key away
    close,     // the user asked to close the window
    suspend, resume,
    redraw,    // surface change or repaint without user input
    text,      // name contains UTF-8 committed by the host input method
    scroll,    // x, y in surface pixels, lines positive toward the bottom
    preedit    // name replaces the pending composition; empty cancels the preview
  };
  Kind kind = Kind::key;
  std::string name = {};
  std::int64_t id = 0;
  double x = 0, y = 0;
  bool down = false;
  double lines = 0;
};

// Writes interleaved stereo frames. Called on the platform's sound thread.
using Mixer = void (*)(void *context, float *samples, std::size_t frames);

class Platform {
public:
  virtual ~Platform() = default;
  // Collects input since the last call. With wait set, may sleep until there is some.
  virtual void poll(std::vector<Input> &events, bool wait) = 0;
  // Makes the OpenGL context current and reports the drawing surface. False
  // while there is nothing to draw on, such as in the background.
  // `recreated` is set when every texture, buffer and program was lost.
  virtual bool surface(int &width, int &height, bool &recreated) = 0;
  // Surface pixels per logical unit for applications that follow the window.
  virtual double density() { return 1.0; }
  // The application has focused (or left) an editable control.
  virtual void text_input(bool enabled) { (void)enabled; }
  // Explicit plain-text transfers only. A failed read supplies no data.
  virtual bool write_clipboard(const std::string &) { return false; }
  virtual bool read_clipboard(std::string &) { return false; }
  // Shows the frame and waits for the display.
  virtual void present() = 0;
  // Looks up an OpenGL (ES) function.
  virtual void *function(const char *name) = 0;
  virtual bool embedded() const = 0; // OpenGL ES rather than desktop OpenGL
  // Starts 48 kHz stereo output. A computer without sound is not an error for
  // a game, so false only means silence.
  virtual bool start_sound(Mixer mixer, void *context) = 0;
  virtual void stop_sound() = 0;
};

bool platform_available();
std::unique_ptr<Platform> open_platform(const std::string &title, int width, int height, std::string &error);

} // namespace ny::game

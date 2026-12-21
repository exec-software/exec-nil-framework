/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#pragma once
// The one renderer of nil.std.game: textured quads in order, through OpenGL
// 3.3 or OpenGL ES 3.0. Colors and textures use premultiplied alpha.
#include "game_platform.hpp"

#include <array>
#include <cmath>
#include <cstdint>
#include <string>
#include <vector>

#if defined(_WIN32)
#define NIL_GL_CALL __stdcall
#else
#define NIL_GL_CALL
#endif

// The OpenGL functions used; a driver must have all of them.
#define NIL_GL_FUNCTIONS(X) \
  X(unsigned, CreateShader, (unsigned)) X(void, ShaderSource, (unsigned, int, const char *const *, const int *)) \
  X(void, CompileShader, (unsigned)) X(void, GetShaderiv, (unsigned, unsigned, int *)) \
  X(void, GetShaderInfoLog, (unsigned, int, int *, char *)) X(void, DeleteShader, (unsigned)) \
  X(unsigned, CreateProgram, ()) X(void, AttachShader, (unsigned, unsigned)) X(void, LinkProgram, (unsigned)) \
  X(void, GetProgramiv, (unsigned, unsigned, int *)) X(void, UseProgram, (unsigned)) \
  X(int, GetUniformLocation, (unsigned, const char *)) X(void, Uniform2f, (int, float, float)) \
  X(void, GenVertexArrays, (int, unsigned *)) X(void, BindVertexArray, (unsigned)) \
  X(void, GenBuffers, (int, unsigned *)) X(void, BindBuffer, (unsigned, unsigned)) \
  X(void, BufferData, (unsigned, std::ptrdiff_t, const void *, unsigned)) \
  X(void, BufferSubData, (unsigned, std::ptrdiff_t, std::ptrdiff_t, const void *)) \
  X(void, EnableVertexAttribArray, (unsigned)) \
  X(void, VertexAttribPointer, (unsigned, int, unsigned, unsigned char, int, const void *)) \
  X(void, GenTextures, (int, unsigned *)) X(void, BindTexture, (unsigned, unsigned)) X(void, DeleteTextures, (int, const unsigned *)) \
  X(void, TexImage2D, (unsigned, int, int, int, int, int, unsigned, unsigned, const void *)) \
  X(void, TexSubImage2D, (unsigned, int, int, int, int, int, unsigned, unsigned, const void *)) \
  X(void, TexParameteri, (unsigned, unsigned, int)) X(void, GenerateMipmap, (unsigned)) X(void, PixelStorei, (unsigned, int)) \
  X(void, Viewport, (int, int, int, int)) X(void, Scissor, (int, int, int, int)) \
  X(void, ClearColor, (float, float, float, float)) X(void, Clear, (unsigned)) \
  X(void, Enable, (unsigned)) X(void, Disable, (unsigned)) X(void, BlendFunc, (unsigned, unsigned)) \
  X(void, DrawElements, (unsigned, int, unsigned, const void *)) \
  X(void, ReadPixels, (int, int, int, int, unsigned, unsigned, void *))

namespace ny::game {
struct Vertex { float x, y, u, v; std::uint8_t color[4]; float round; };
struct Corner { double x, y; };

class Renderer {
public:
  bool start(Platform &platform, std::string &error) {
#define NIL_GL_LOAD(type, name, parameters) \
    name = reinterpret_cast<decltype(name)>(platform.function("gl" #name)); \
    if (!name) { error = "the graphics driver lacks gl" #name; return false; }
    NIL_GL_FUNCTIONS(NIL_GL_LOAD)
#undef NIL_GL_LOAD
    const std::string head = platform.embedded() ? "#version 300 es\nprecision highp float;\n" : "#version 330 core\n";
    const unsigned vertex = shader(0x8B31, head +
        "layout(location=0) in vec2 at; layout(location=1) in vec2 uv; layout(location=2) in vec4 color; layout(location=3) in float round;\n"
        "uniform vec2 size; out vec2 place; out vec4 tint; out float circle;\n"
        "void main() { place = uv; tint = color; circle = round; gl_Position = vec4(at.x / size.x * 2.0 - 1.0, 1.0 - at.y / size.y * 2.0, 0.0, 1.0); }\n", error);
    const unsigned fragment = vertex ? shader(0x8B30, head +
        "in vec2 place; in vec4 tint; in float circle; uniform sampler2D picture; out vec4 result;\n"
        "void main() {\n"
        "  vec4 texel = texture(picture, place);\n"
        "  float edge = length(place); float blur = max(fwidth(edge), 0.0001);\n"
        "  result = circle > 0.5 ? tint * clamp((1.0 - edge) / blur + 0.5, 0.0, 1.0) : tint * texel;\n"
        "}\n", error) : 0;
    if (!fragment) return false;
    program_ = CreateProgram();
    AttachShader(program_, vertex); AttachShader(program_, fragment); LinkProgram(program_);
    DeleteShader(vertex); DeleteShader(fragment);
    int linked = 0; GetProgramiv(program_, 0x8B82, &linked);
    if (!linked) { error = "the graphics driver cannot link the game shader"; return false; }
    size_ = GetUniformLocation(program_, "size");
    GenVertexArrays(1, &array_); BindVertexArray(array_);
    GenBuffers(1, &buffer_); BindBuffer(0x8892, buffer_);
    BufferData(0x8892, std::ptrdiff_t(limit * sizeof(Vertex)), nullptr, 0x88E0);
    std::vector<std::uint16_t> order;
    for (unsigned quad = 0; quad < limit / 4; ++quad)
      for (unsigned corner : {0u, 1u, 2u, 0u, 2u, 3u}) order.push_back(std::uint16_t(quad * 4 + corner));
    GenBuffers(1, &order_); BindBuffer(0x8893, order_);
    BufferData(0x8893, std::ptrdiff_t(order.size() * 2), order.data(), 0x88E4);
    const int stride = int(sizeof(Vertex));
    for (unsigned index = 0; index < 4; ++index) EnableVertexAttribArray(index);
    VertexAttribPointer(0, 2, 0x1406, 0, stride, reinterpret_cast<const void *>(offsetof(Vertex, x)));
    VertexAttribPointer(1, 2, 0x1406, 0, stride, reinterpret_cast<const void *>(offsetof(Vertex, u)));
    VertexAttribPointer(2, 4, 0x1401, 1, stride, reinterpret_cast<const void *>(offsetof(Vertex, color)));
    VertexAttribPointer(3, 1, 0x1406, 0, stride, reinterpret_cast<const void *>(offsetof(Vertex, round)));
    const std::uint8_t white[4] = {255, 255, 255, 255};
    white_ = texture(1, 1, white, false);
    vertices_.reserve(limit);
    return true;
  }
  // Forgets objects which went away with their context.
  void lost() { program_ = array_ = buffer_ = order_ = white_ = bound_ = 0; vertices_.clear(); }
  bool ready() const { return program_ != 0; }
  unsigned white() const { return white_; }

  unsigned texture(int width, int height, const std::uint8_t *pixels, bool smooth, bool mipmaps = false) {
    flush();
    unsigned name = 0;
    GenTextures(1, &name); BindTexture(0x0DE1, name);
    PixelStorei(0x0CF5, 1);
    TexImage2D(0x0DE1, 0, 0x8058, width, height, 0, 0x1908, 0x1401, pixels);
    TexParameteri(0x0DE1, 0x2802, 0x812F); TexParameteri(0x0DE1, 0x2803, 0x812F);
    TexParameteri(0x0DE1, 0x2801, mipmaps ? 0x2703 : smooth ? 0x2601 : 0x2600);
    TexParameteri(0x0DE1, 0x2800, smooth ? 0x2601 : 0x2600);
    if (mipmaps) GenerateMipmap(0x0DE1);
    bound_ = 0;
    return name;
  }
  void update(unsigned name, int x, int y, int width, int height, const std::uint8_t *pixels) {
    flush();
    BindTexture(0x0DE1, name);
    TexSubImage2D(0x0DE1, 0, x, y, width, height, 0x1908, 0x1401, pixels);
    bound_ = 0;
  }
  void remove(unsigned name) { flush(); DeleteTextures(1, &name); bound_ = 0; }

  // The runtime has intersected the clip with its parents and the canvas.
  // Round both edges in surface pixels so adjacent rectangles share a seam.
  void clip(const std::array<double, 4> &rect) {
    flush();
    const int left = int(std::lround(rect[0])), top = int(std::lround(rect[1]));
    const int right = int(std::lround(rect[0] + rect[2])), bottom = int(std::lround(rect[1] + rect[3]));
    Scissor(left, height_ - bottom, right - left, bottom - top);
  }

  // x, y, width and height are the canvas inside the surface.
  void begin(int surface_width, int surface_height, const std::array<double, 4> &canvas, const std::array<float, 4> &color) {
    width_ = surface_width; height_ = surface_height;
    Viewport(0, 0, width_, height_);
    Disable(0x0C11); ClearColor(0, 0, 0, 1); Clear(0x4000);
    Enable(0x0C11); clip(canvas);
    ClearColor(color[0], color[1], color[2], 1); Clear(0x4000);
    Enable(0x0BE2); BlendFunc(1, 0x0303); Disable(0x0B71); Disable(0x0B44);
    UseProgram(program_); Uniform2f(size_, float(width_), float(height_));
    BindVertexArray(array_); BindBuffer(0x8892, buffer_);
    bound_ = 0;
  }
  void quad(unsigned name, const std::array<Corner, 4> &corners, const std::array<double, 4> &uv, std::uint32_t color, bool round = false) {
    if (name != bound_ || vertices_.size() + 4 > limit) { flush(); bound_ = name; }
    const unsigned alpha = color & 255;
    const std::uint8_t tint[4] = {std::uint8_t((color >> 24) * alpha / 255), std::uint8_t(((color >> 16) & 255) * alpha / 255),
                                  std::uint8_t(((color >> 8) & 255) * alpha / 255), std::uint8_t(alpha)};
    for (int corner = 0; corner < 4; ++corner) {
      const bool right = corner == 1 || corner == 2, low = corner >= 2;
      vertices_.push_back({float(corners[corner].x), float(corners[corner].y), float(uv[right ? 2 : 0]), float(uv[low ? 3 : 1]),
                           {tint[0], tint[1], tint[2], tint[3]}, round ? 1.0f : 0.0f});
    }
  }
  void flush() {
    if (vertices_.empty()) return;
    BindTexture(0x0DE1, bound_);
    // A new store each time lets the driver keep the one still being drawn.
    BufferData(0x8892, std::ptrdiff_t(limit * sizeof(Vertex)), nullptr, 0x88E0);
    BufferSubData(0x8892, 0, std::ptrdiff_t(vertices_.size() * sizeof(Vertex)), vertices_.data());
    DrawElements(4, int(vertices_.size() / 4 * 6), 0x1403, nullptr);
    vertices_.clear();
  }
  // The finished frame as RGBA rows from the top, for tests and screenshots.
  void pixels(int x, int y, std::uint8_t *rgba) { flush(); ReadPixels(x, height_ - 1 - y, 1, 1, 0x1908, 0x1401, rgba); }

private:
  static constexpr std::size_t limit = 16384;
#define NIL_GL_DECLARE(type, name, parameters) type(NIL_GL_CALL *name) parameters = nullptr;
  NIL_GL_FUNCTIONS(NIL_GL_DECLARE)
#undef NIL_GL_DECLARE

  unsigned shader(unsigned kind, const std::string &source, std::string &error) {
    const unsigned name = CreateShader(kind);
    const char *text = source.c_str();
    ShaderSource(name, 1, &text, nullptr); CompileShader(name);
    int compiled = 0; GetShaderiv(name, 0x8B81, &compiled);
    if (compiled) return name;
    char detail[512] = {}; GetShaderInfoLog(name, sizeof detail - 1, nullptr, detail);
    error = std::string("the graphics driver cannot compile the game shader: ") + detail;
    DeleteShader(name);
    return 0;
  }
  unsigned program_ = 0, array_ = 0, buffer_ = 0, order_ = 0, white_ = 0, bound_ = 0;
  int size_ = -1, width_ = 0, height_ = 0;
  std::vector<Vertex> vertices_;
};
} // namespace ny::game

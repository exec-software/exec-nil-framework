/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#pragma once
// Toolkit-independent admission of image files for the ui.v1 contract. Every
// provider reads the same bounded bytes and checks the dimensions in the file
// header here, before its platform decoder allocates pixels. The header is
// only an admission check: the decoder still has to accept the file.
#include "ui_runtime_shared.hpp"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <string>
#include <system_error>

namespace ny::ui {
namespace {

constexpr std::size_t max_image_file_bytes = 32 * 1024 * 1024;
constexpr std::int64_t max_image_side = 8192;
constexpr std::int64_t max_image_pixels = 32 * 1024 * 1024;
// Decoded pixels retained by one context, at four bytes each.
constexpr std::int64_t max_context_image_pixels = 64 * 1024 * 1024;
const char *image_budget_error = "decoded image limit exceeded (67108864 pixels per context)";

struct ImageFile {
  std::string bytes;
  std::int64_t width = 0, height = 0;
};

bool image_dimensions(const std::string &bytes, std::int64_t &width, std::int64_t &height) {
  const auto byte = [&](std::size_t index) {
    return static_cast<std::int64_t>(static_cast<unsigned char>(bytes[index]));
  };
  static const std::string png("\x89PNG\r\n\x1a\n\0\0\0\rIHDR", 16);
  if (bytes.size() >= 24 && bytes.compare(0, png.size(), png) == 0) {
    width = byte(16) << 24 | byte(17) << 16 | byte(18) << 8 | byte(19);
    height = byte(20) << 24 | byte(21) << 16 | byte(22) << 8 | byte(23);
    return true;
  }
  if (bytes.size() < 4 || byte(0) != 0xff || byte(1) != 0xd8) return false;
  for (std::size_t index = 2; index + 4 <= bytes.size();) {
    if (byte(index) != 0xff) return false;
    const auto marker = byte(index + 1);
    if (marker == 0xff) { ++index; continue; } // Fill byte before a marker.
    if (marker == 0x01 || (marker >= 0xd0 && marker <= 0xd8)) { index += 2; continue; }
    if (marker == 0xd9 || marker == 0xda) return false; // Pixels before a frame header.
    const auto length = static_cast<std::size_t>(byte(index + 2) << 8 | byte(index + 3));
    if (length < 2 || length > bytes.size() - index - 2) return false;
    const bool frame = marker >= 0xc0 && marker <= 0xcf && marker != 0xc4 && marker != 0xc8 && marker != 0xcc;
    if (frame) {
      if (length < 7) return false;
      height = byte(index + 5) << 8 | byte(index + 6);
      width = byte(index + 7) << 8 | byte(index + 8);
      return true;
    }
    index += 2 + length;
  }
  return false;
}

// Relative paths resolve against the process working directory.
Result read_image(const std::string &path, ImageFile &image) {
  if (!valid_text(path) || path.empty()) return failure("image path must be nonempty valid UTF-8 text");
  std::error_code error;
  const auto file = std::filesystem::u8path(path);
  if (!std::filesystem::is_regular_file(file, error) || error)
    return failure("image file does not exist or is not a regular file");
  std::ifstream input(file, std::ios::binary);
  if (!input) return failure("image file could not be opened");
  // Read one byte past the bound instead of trusting a size that can change.
  std::string bytes;
  char block[65536];
  while (input.read(block, sizeof block) || input.gcount()) {
    bytes.append(block, static_cast<std::size_t>(input.gcount()));
    if (bytes.size() > max_image_file_bytes) return failure("image file exceeds 33554432 bytes");
  }
  if (input.bad()) return failure("image file could not be read");
  std::int64_t width = 0, height = 0;
  if (!image_dimensions(bytes, width, height)) return failure("image file must be a PNG or JPEG image");
  if (width < 1 || height < 1 || width > max_image_side || height > max_image_side ||
      width * height > max_image_pixels)
    return failure("image dimensions must be between 1 and 8192, with at most 33554432 pixels");
  image.bytes = std::move(bytes); image.width = width; image.height = height;
  return success();
}

// The layout size of an image: its own pixels, or the requested size. One
// requested side keeps the image's proportions for the other.
struct ImageExtent { std::int64_t width = 0, height = 0; };
ImageExtent image_extent(std::int64_t width, std::int64_t height,
                         std::int64_t requested_width, std::int64_t requested_height) {
  if (requested_width && requested_height) return {requested_width, requested_height};
  if (!width || !height) return {requested_width, requested_height};
  const auto scaled = [](std::int64_t side, std::int64_t numerator, std::int64_t denominator) {
    return std::clamp<std::int64_t>((side * numerator + denominator / 2) / denominator, 1, 16384);
  };
  if (requested_width) return {requested_width, scaled(height, requested_width, width)};
  if (requested_height) return {scaled(width, requested_height, height), requested_height};
  return {width, height};
}

// The largest centered rectangle with the image's proportions.
// Toolkits which fit pictures themselves do not need it.
struct ImageFrame { double x = 0, y = 0, width = 0, height = 0; };
[[maybe_unused]] ImageFrame image_frame(std::int64_t width, std::int64_t height, double area_width, double area_height) {
  if (width < 1 || height < 1 || area_width <= 0 || area_height <= 0) return {};
  const double scale = std::min(area_width / static_cast<double>(width), area_height / static_cast<double>(height));
  const double shown_width = static_cast<double>(width) * scale, shown_height = static_cast<double>(height) * scale;
  return {(area_width - shown_width) / 2, (area_height - shown_height) / 2, shown_width, shown_height};
}

} // namespace
} // namespace ny::ui

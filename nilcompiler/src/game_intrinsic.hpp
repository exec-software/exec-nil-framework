/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#pragma once

#include "ui_intrinsic.hpp"

// The game.v1 contract. Operations return a checked number, real or text
// except the capability query. Positions, sizes and angles
// are f64 in the game's own units; colors are 0xRRGGBBAA integers.
namespace ny::game {
enum class Output { capability, number, real, text };
struct Intrinsic {
  std::string operation;
  std::vector<std::string> parameters;
  Output output = Output::number;

  std::string payload() const { return output == Output::real ? "f64" : output == Output::text ? "text" : "i64"; }
  std::string return_type() const {
    if (output == Output::capability) return "bool";
    return "nil::std::core::Result<" + payload() + ",text>";
  }
};

inline std::optional<Intrinsic> intrinsic(const std::string &name) {
  if (name.rfind("game.v1.", 0) != 0) return std::nullopt;
  Intrinsic value;
  value.operation = name.substr(8);
  const auto &op = value.operation;
  if (op == "available") value.output = Output::capability;
  // title, width and height in game units
  else if (op == "open" || op == "open_canvas") value.parameters = {"text", "i64", "i64"};
  // kind ("image", "sound" or "font"), path
  else if (op == "load") value.parameters = {"i64", "text", "text"};
  // window, background color: waits for the next frame, 0 once closing
  else if (op == "begin_frame" || op == "wait_frame") value.parameters = {"i64", "i64"};
  else if (op == "end_frame" || op == "close" || op == "release" || op == "pop_clip") value.parameters = {"i64"};
  // window, x, y, then zoom and angle for the camera or width and height for the clip
  else if (op == "camera" || op == "push_clip") value.parameters = {"i64", "f64", "f64", "f64", "f64"};
  // window, image, center x, center y, width, height, angle, color
  else if (op == "sprite") value.parameters = {"i64", "i64", "f64", "f64", "f64", "f64", "f64", "i64"};
  // image, x, y, width, height in its own pixels: a part of a picture
  else if (op == "region") value.parameters = {"i64", "i64", "i64", "i64", "i64"};
  // window, kind ("rectangle", "circle" or "line"), x1, y1, x2, y2, thickness, color
  else if (op == "shape") value.parameters = {"i64", "text", "f64", "f64", "f64", "f64", "f64", "i64"};
  // window, font or 0, text, x, y, height, alignment, color
  else if (op == "text") value.parameters = {"i64", "i64", "text", "f64", "f64", "f64", "i64", "i64"};
  // window, font or 0, text, height
  else if (op == "text_width") { value.parameters = {"i64", "i64", "text", "f64"}; value.output = Output::real; }
  // window, property, index
  else if (op == "read") { value.parameters = {"i64", "text", "i64"}; value.output = Output::real; }
  else if (op == "event_text") { value.parameters = {"i64", "i64"}; value.output = Output::text; }
  else if (op == "set_text_input") value.parameters = {"i64", "i64"};
  else if (op == "write_clipboard") value.parameters = {"i64", "text"};
  else if (op == "read_clipboard") { value.parameters = {"i64"}; value.output = Output::text; }
  // window, key name, 0 held, 1 pressed this frame, 2 released this frame
  else if (op == "key") value.parameters = {"i64", "text", "i64"};
  // sound, volume, loop
  else if (op == "play") value.parameters = {"i64", "f64", "i64"};
  // voice, volume
  else if (op == "set_volume") value.parameters = {"i64", "f64"};
  else if (op == "stop") value.parameters = {"i64"};
  else return std::nullopt;
  return value;
}

inline bool signature_matches(const Intrinsic &intrinsic, const std::vector<std::string> &parameters,
                              const std::string &result) {
  if (parameters.size() != intrinsic.parameters.size() || ui::abi_type(result) != intrinsic.return_type()) return false;
  for (std::size_t index = 0; index < parameters.size(); ++index)
    if (ui::abi_type(parameters[index]) != intrinsic.parameters[index]) return false;
  return true;
}

template <typename EnumDefinition>
inline bool result_schema_matches(const Intrinsic &intrinsic, const EnumDefinition &definition) {
  if (ui::abi_type(definition.name) != intrinsic.return_type() || definition.variants.size() != 2) return false;
  bool ok = false, error = false;
  for (const auto &variant : definition.variants) {
    if (variant.name == "Ok") ok = ui::abi_type(variant.associated_type) == intrinsic.payload();
    else if (variant.name == "Error") error = ui::abi_type(variant.associated_type) == "text";
    else return false;
  }
  return ok && error;
}

inline std::string signature(const Intrinsic &intrinsic) {
  std::string value = "(";
  for (std::size_t index = 0; index < intrinsic.parameters.size(); ++index)
    value += (index ? ", " : "") + intrinsic.parameters[index];
  return value + ") -> " + intrinsic.return_type();
}
} // namespace ny::game

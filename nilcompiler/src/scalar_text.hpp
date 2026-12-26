#ifndef NIL_SCALAR_TEXT_HPP
#define NIL_SCALAR_TEXT_HPP

#include <charconv>
#include <cmath>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <string_view>

namespace ny {

inline std::string scalar_text_type(std::string_view type) {
  if (type == "int") return "i32";
  if (type == "String" || type == "string") return "text";
  return std::string(type);
}

inline bool supports_scalar_text(std::string_view type) {
  return type == "bool" || type == "i32" || type == "int" ||
         type == "i64" || type == "u8" || type == "u16" ||
         type == "u32" || type == "u64" || type == "f32" || type == "f64" ||
         type == "text" || type == "String" || type == "string";
}

// Both execution engines use the same locale-independent, shortest round-trip
// representation. In particular, formatting preserves the sign of zero.
inline std::string scalar_text(std::int64_t value) {
  char buffer[32];
  const auto result = std::to_chars(buffer, buffer + sizeof(buffer), value);
  if (result.ec != std::errc{}) throw std::runtime_error("integer formatting failed");
  return std::string(buffer, result.ptr);
}

// Unsigned formatting.  The value is carried in an int64_t word, so a u64 at
// or above 2^63 arrives as a negative signed number; masking to the width and
// reinterpreting as uint64 recovers the intended magnitude.  width is 8, 16,
// 32 or 64.
inline std::string scalar_text_unsigned(std::int64_t value, unsigned width) {
  std::uint64_t bits = static_cast<std::uint64_t>(value);
  if (width < 64)
    bits &= (std::uint64_t(1) << width) - 1;
  char buffer[32];
  const auto result = std::to_chars(buffer, buffer + sizeof(buffer), bits);
  if (result.ec != std::errc{}) throw std::runtime_error("integer formatting failed");
  return std::string(buffer, result.ptr);
}

inline std::string scalar_text(double value) {
  if (std::isnan(value)) return "nan";
  if (std::isinf(value)) return std::signbit(value) ? "-inf" : "inf";
  char buffer[128];
  const auto result = std::to_chars(buffer, buffer + sizeof(buffer), value,
                                   std::chars_format::general);
  if (result.ec != std::errc{}) throw std::runtime_error("floating-point formatting failed");
  return std::string(buffer, result.ptr);
}

} // namespace ny
#endif

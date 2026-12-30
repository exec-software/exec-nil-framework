#include "native_runtime.hpp"
#include "integer_conversion.hpp"
#include "array_intrinsic.hpp"
#include "binary32.hpp"

#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <initializer_list>
#include <iostream>
#include <limits>
#include <sstream>
#include <stdexcept>
#include <string>
#include <system_error>
#include <thread>

#ifndef _WIN32
#include <sys/stat.h>
#endif

namespace {

bool expect(bool condition, const char *message) {
  if (!condition)
    std::cerr << message << '\n';
  return condition;
}

bool expect_text(const char *actual, const std::string &expected,
                 const char *message) {
  return expect(actual != nullptr && actual == expected, message);
}

bool expect_bytes(const void *value,
                  std::initializer_list<std::uint64_t> expected,
                  const char *message) {
  if (nyrt_array_length(value, NYRT_ARRAY_U8) !=
      static_cast<std::int64_t>(expected.size())) {
    return expect(false, message);
  }
  std::int64_t index = 0;
  for (const std::uint64_t byte : expected) {
    if (nyrt_array_get(value, NYRT_ARRAY_U8, index) != byte)
      return expect(false, message);
    ++index;
  }
  return true;
}

void *make_bytes(std::initializer_list<std::uint64_t> values) {
  void *result = nyrt_array_new(NYRT_ARRAY_U8, 0);
  if (result == nullptr)
    return nullptr;
  for (const std::uint64_t value : values) {
    if (nyrt_array_push(result, NYRT_ARRAY_U8, value) == 0)
      return nullptr;
  }
  return result;
}

class temporary_directory {
public:
  temporary_directory() {
    std::error_code error;
    const auto parent = std::filesystem::temp_directory_path(error);
    if (error)
      throw std::runtime_error("could not resolve the temporary directory");

    const auto stamp =
        std::chrono::steady_clock::now().time_since_epoch().count();
    for (int attempt = 0; attempt < 128; ++attempt) {
      const auto candidate =
          parent / ("ny-native-runtime-" + std::to_string(stamp) + "-" +
                    std::to_string(attempt));
      error.clear();
      if (std::filesystem::create_directory(candidate, error)) {
        path_ = candidate;
        return;
      }
      if (error && error != std::errc::file_exists)
        break;
    }
    throw std::runtime_error("could not create a temporary directory");
  }

  ~temporary_directory() {
    std::error_code ignored;
    std::filesystem::remove_all(path_, ignored);
  }

  const std::filesystem::path &path() const { return path_; }

private:
  std::filesystem::path path_;
};

bool error_is_redacted(const char *error, const std::filesystem::path &path) {
  if (error == nullptr)
    return false;
  const std::string message(error);
  return message.find(path.string()) == std::string::npos &&
         message.find(path.filename().string()) == std::string::npos;
}

void check_substring_contract(bool &ok) {
  const auto maximum = std::numeric_limits<std::int64_t>::max();
  const auto minimum = std::numeric_limits<std::int64_t>::min();
  ok &= expect(nyrt_text_substr(nullptr, 0, 1) == nullptr,
               "null substring receiver did not fail closed");
  ok &= expect_text(nyrt_text_substr("abcdef", 2, 3), "cde",
                    "substring did not select exact bytes");
  ok &= expect_text(nyrt_text_substr("abcdef", minimum, 2), "ab",
                    "negative substring start was not clamped");
  ok &= expect_text(nyrt_text_substr("abcdef", 2, maximum), "cdef",
                    "maximum substring count overflowed instead of clipping");
  ok &= expect_text(nyrt_text_substr("abcdef", maximum, maximum), "",
                    "maximum substring start did not return empty");
  ok &= expect_text(nyrt_text_substr("abcdef", 2, minimum), "",
                    "negative substring count was not clamped");
  ok &= expect_text(nyrt_text_substr("", 0, maximum), "",
                    "empty text substring failed");
  ok &= expect_text(nyrt_text_substr("abcdef", 6, 1), "",
                    "substring at the end did not return empty");
  const std::string utf8 = "\xc3\xa9!";
  ok &= expect_text(nyrt_text_substr(utf8.c_str(), 1, 1), utf8.substr(1, 1),
                    "substring unexpectedly used scalar instead of byte offsets");
}

void check_console_input_contract(bool &ok) {
  nyrt_context_begin(0, nullptr);
  const std::string expected[] = {"", "snowman-\xE2\x98\x83", "retained\r",
                                 std::string(200000, 'x'), "last"};
  std::string bytes;
  for (std::size_t index = 0; index < 5; ++index) {
    bytes += expected[index];
    if (index != 4) bytes += '\n';
  }
  std::istringstream input(bytes);
  const auto original_state = std::cin.rdstate();
  auto *original_input = std::cin.rdbuf(input.rdbuf());
  std::uint64_t values[5] = {};
  const void *slots[] = {&values[0], &values[1], &values[2], &values[3], &values[4]};
  nyrt_roots_enter(slots, 5);
  std::uint64_t expected_bytes = 0;
  for (std::size_t index = 0; index < 5; ++index) {
    const auto *line = nyrt_read_line();
    values[index] = reinterpret_cast<std::uintptr_t>(line);
    expected_bytes += expected[index].size() + 1;
    nyrt_collect();
    for (std::size_t retained = 0; retained <= index; ++retained)
      ok &= expect_text(reinterpret_cast<const char *>(values[retained]),
                        expected[retained], "read_line changed input or lost a managed root");
    ok &= expect(nyrt_managed_bytes() == expected_bytes &&
                     nyrt_managed_objects() == index + 1,
                 "read_line did not account for its owned text storage");
  }
  // A final nonempty line succeeds without LF. Its text survives the EOF bit.
  std::cin.rdbuf(original_input);
  std::cin.clear(original_state);
  for (auto &value : values) value = 0;
  nyrt_collect();
  ok &= expect(nyrt_managed_bytes() == 0 && nyrt_managed_objects() == 0,
               "read_line text was not reclaimed after its roots expired");
  nyrt_roots_leave(slots);
  nyrt_context_end();
}

void check_scalar_formatting(bool &ok) {
  const auto *rocket = nyrt_convert_i32_to_char(0x1f680);
  ok &= expect_text(rocket, "\xf0\x9f\x9a\x80", "scalar encoding lost supplementary bytes");
  ok &= expect(nyrt_convert_char_to_i32(rocket) == 0x1f680 &&
                   nyrt_convert_char_to_i32("\xf4\x8f\xbf\xbf") == 0x10ffff,
               "decoding a four-byte scalar changed the code point");
  ok &= expect_text(nyrt_text_i64(std::numeric_limits<std::int64_t>::min()),
                    "-9223372036854775808", "formatting lost the signed minimum");
  ok &= expect_text(nyrt_text_u64(-1), "18446744073709551615", "unsigned maximum formatting failed");
  ok &= expect_text(nyrt_text_u64(std::numeric_limits<std::int64_t>::min()),
                    "9223372036854775808", "unsigned high bit formatting failed");
  ok &= expect_text(nyrt_text_bool(0), "false", "false formatting failed");
  ok &= expect_text(nyrt_text_bool(1), "true", "true formatting failed");
  ok &= expect(nyrt_cast_integer_text("-9223372036854775808") ==
                   std::numeric_limits<std::int64_t>::min() &&
                   nyrt_cast_integer_text("+9223372036854775807") ==
                   std::numeric_limits<std::int64_t>::max(),
               "decimal cast lost a signed endpoint");
  ok &= expect(nyrt_cast_float_text("16777217", 1) == 16777216.0 &&
                   nyrt_cast_float_text("16777217", 0) == 16777217.0,
               "text cast chose the wrong floating width");
  ok &= expect_text(nyrt_cast_text_f64(nyrt_cast_float_text("-0", 1)), "-0.000000",
                    "explicit cast lost negative zero");
  ok &= expect_text(nyrt_cast_text_f64(1.2345678901234567), "1.234568",
                    "explicit cast did not round to six decimal places");
  ok &= expect_text(nyrt_cast_text_f64(nyrt_cast_float_text("1e39", 1)), "inf",
                    "binary32 overflow lost its spelling");
  const std::string largest = nyrt_cast_text_f64(-std::numeric_limits<double>::max());
  ok &= expect(largest.size() == std::numeric_limits<double>::max_exponent10 + 9 &&
                   largest.front() == '-' && largest.substr(largest.size() - 7) == ".000000",
               "fixed decimal output truncated the largest negative double");
  ok &= expect_text(nyrt_text_f64(-0.0), "-0", "formatting lost negative zero");
  ok &= expect_text(nyrt_text_f64(1.2345678901234567), "1.2345678901234567",
                    "floating formatting lost round-trip precision");
  ok &= expect_text(nyrt_text_f64(std::numeric_limits<double>::infinity()),
                    "inf", "infinity formatting failed");
  ok &= expect_text(nyrt_text_f64(-std::numeric_limits<double>::infinity()),
                    "-inf", "negative infinity formatting failed");
  ok &= expect_text(nyrt_text_f64(std::numeric_limits<double>::quiet_NaN()),
                    "nan", "NaN formatting failed");
}

void check_binary32_runtime_contract(bool &ok) {
  ok &= expect(nyrt_f32_v1_from_f64(16777217.0) == 16777216.0 &&
                   nyrt_f32_v1_from_f64(16777219.0) == 16777220.0 &&
                   nyrt_f32_v1_from_i64(4611686293305294849LL) == 4611686568183201792.0,
               "f32 runtime conversion lost nearest-even or direct integer rounding");
  ok &= expect(nyrt_f32_v1_pack(1.25) == 0x3fa00000U &&
                   nyrt_f32_v1_unpack(0x3fa00000U) == 1.25 &&
                   nyrt_f32_v1_pack(-0.0) == 0x80000000U &&
                   ny::binary32_detail::carrier_bits(nyrt_f32_v1_unpack(0x80000000U)) ==
                       0x8000000000000000ULL,
               "f32 runtime confused array words with widened scalar carrier words");
  for (const auto word : {0U, 0x80000000U, 1U, 0x00800000U, 0x7f7fffffU,
                          0x7f800000U, 0xff800000U, 0x7fc00000U}) {
    const auto widened = nyrt_f32_v1_unpack(word);
    const auto payload = ny::binary32_detail::carrier_bits(widened);
    auto *boxed = nyrt_any_v1_box("f32", 3, payload);
    ok &= expect(boxed && nyrt_any_v1_is_type(boxed, "f32", 3) == 1 &&
                     nyrt_any_v1_is_type(boxed, "f64", 3) == 0 &&
                     nyrt_any_v1_unbox(boxed, "f32", 3) == payload &&
                     nyrt_f32_v1_pack(widened) == word,
                 "f32 dynamic boxing changed exact type, signed zero or canonical scalar bits");
  }
  ok &= expect(nyrt_f32_v1_pack(0x1p-150) == 0 &&
                   nyrt_f32_v1_pack(-0x1p-150) == 0x80000000U &&
                   nyrt_f32_v1_pack(0x1.ffffffp127) == 0x7f800000U &&
                   nyrt_f32_v1_pack(nyrt_f32_v1_unpack(0xff800001U)) == 0x7fc00000U,
               "f32 runtime special-value policy disagrees with scalar conversion");

  auto *array = nyrt_array_new_with_value(NYRT_ARRAY_F32, 2, nyrt_f32_v1_pack(1.25));
  if (!expect(array != nullptr, "could not allocate f32 array")) { ok = false; return; }
  const auto before = nyrt_managed_bytes();
  ok &= expect(nyrt_array_reserve(array, NYRT_ARRAY_F32, 128) == 1 &&
                   nyrt_managed_bytes() - before == (128 - 2) * 4 &&
                   nyrt_array_length(array, NYRT_ARRAY_F32) == 2,
               "f32 array reserve did not use four-byte payload storage");
  for (int index = 0; index < 160; ++index)
    ok &= expect(nyrt_array_push(array, NYRT_ARRAY_F32, nyrt_f32_v1_pack(index + 0.25)) == 1,
                 "f32 array growth failed");
  ok &= expect(nyrt_array_set(array, NYRT_ARRAY_F32, 0, 0x80000000U) == 1 &&
                   nyrt_array_get(array, NYRT_ARRAY_F32, 0) == 0x80000000U &&
                   nyrt_f32_v1_unpack(nyrt_array_get(array, NYRT_ARRAY_F32, 161)) == 159.25 &&
                   nyrt_array_length(array, NYRT_ARRAY_F64) == -1 &&
                   nyrt_array_set(array, NYRT_ARRAY_F64, 0, 0) == 0 &&
                   nyrt_array_set(array, NYRT_ARRAY_F32, -1, 0) == 0 &&
                   nyrt_array_set(array, NYRT_ARRAY_F32, 162, 0) == 0 &&
                   nyrt_array_get(array, NYRT_ARRAY_F32, -1) == 0 &&
                   nyrt_array_get(array, NYRT_ARRAY_F32, 162) == 0 &&
                   nyrt_array_length(array, NYRT_ARRAY_F32) == 162 &&
                   nyrt_buffer_new(NYRT_ARRAY_F32, 1) == nullptr,
               "f32 array confused width, signed zero, bounds or unsupported raw-pointer storage");
  auto *zeros = nyrt_array_new(NYRT_ARRAY_F32, 2);
  ok &= expect(zeros && nyrt_array_get(zeros, NYRT_ARRAY_F32, 0) == 0 &&
                   nyrt_array_get(zeros, NYRT_ARRAY_F32, 1) == 0,
               "f32 default array storage was not positive zero");
  const auto bits = [](const void *value) {
    return static_cast<std::uint64_t>(reinterpret_cast<std::uintptr_t>(value));
  };
  const std::string type = "array<f32>";
  auto *rows = nyrt_typed_array_v1_new(NYRT_ARRAY_NESTED, type.data(), type.size(), 2, bits(array));
  if (!expect(rows != nullptr, "could not allocate nested f32 rows")) { ok = false; return; }
  std::uint64_t root = bits(rows);
  const void *slots[] = {&root};
  nyrt_roots_enter(slots, 1); nyrt_collect();
  ok &= expect(nyrt_managed_objects() == 2 &&
                   nyrt_array_get(rows, NYRT_ARRAY_NESTED, 1) == bits(array) &&
                   nyrt_array_get(array, NYRT_ARRAY_F32, 0) == 0x80000000U,
               "nested f32 array tracing changed child identity or scalar bits");
  root = 0; nyrt_collect();
  ok &= expect(nyrt_managed_objects() == 0,
               "unrooted f32 array descriptors survived collection");
  nyrt_roots_leave(slots);
}

int binary32_failure_case(const std::string &mode) {
  nyrt_context_begin(0, nullptr);
  constexpr auto invalid = std::uint64_t{1} << 32;
  if (mode == "unpack-high-bits") nyrt_f32_v1_unpack(invalid);
  else if (mode == "array-new-high-bits") nyrt_array_new_with_value(NYRT_ARRAY_F32, 1, invalid);
  else if (mode == "array-set-high-bits") nyrt_array_set(nyrt_array_new(NYRT_ARRAY_F32, 0), NYRT_ARRAY_F32, -1, invalid);
  else if (mode == "array-push-high-bits") nyrt_array_push(nyrt_array_new(NYRT_ARRAY_F32, 0), NYRT_ARRAY_F32, invalid);
  else if (mode == "box-unrounded") nyrt_any_v1_box("f32", 3, ny::binary32_detail::carrier_bits(16777217.0));
  else if (mode == "box-array-word") nyrt_any_v1_box("f32", 3, 0x3f800000U);
  else if (mode == "box-noncanonical-nan") nyrt_any_v1_box("f32", 3, 0x7ff8000000000001ULL);
  else if (mode == "box-width-mismatch") {
    auto *box = nyrt_any_v1_box("f32", 3, ny::binary32_detail::carrier_bits(1.0));
    nyrt_any_v1_unbox(box, "f64", 3);
  } else if (mode == "nested-wrong-width") {
    auto *child = nyrt_array_new(NYRT_ARRAY_F64, 0);
    const std::string type = "array<f32>";
    nyrt_typed_array_v1_new(NYRT_ARRAY_NESTED, type.data(), type.size(), 1,
        static_cast<std::uint64_t>(reinterpret_cast<std::uintptr_t>(child)));
  } else if (mode == "parallel-input") {
    nyrt_parallel_map_v1(nyrt_array_new(NYRT_ARRAY_F32, 0), NYRT_ARRAY_F32,
        NYRT_ARRAY_I64, +[](std::uint64_t value) { return value; });
  } else if (mode == "parallel-output") {
    nyrt_parallel_map_v1(nyrt_array_new(NYRT_ARRAY_I64, 0), NYRT_ARRAY_I64,
        NYRT_ARRAY_F32, +[](std::uint64_t value) { return value; });
  } else return 2;
  std::cerr << "f32 failure case unexpectedly succeeded\n";
  return 0;
}

void check_unsigned_array_contract(bool &ok) {
  constexpr auto high = std::uint64_t{1} << 63;
  constexpr auto maximum = std::numeric_limits<std::uint64_t>::max();
  auto *words = nyrt_array_new_with_value(NYRT_ARRAY_U64, 2, maximum);
  if (!expect(words != nullptr, "could not allocate u64 array")) { ok = false; return; }
  const auto before = nyrt_managed_bytes();
  ok &= expect(nyrt_array_reserve(words, NYRT_ARRAY_U64, 64) == 1 &&
                   nyrt_managed_bytes() - before == (64 - 2) * sizeof(std::uint64_t) &&
                   nyrt_array_set(words, NYRT_ARRAY_U64, 0, high) == 1 &&
                   nyrt_array_push(words, NYRT_ARRAY_U64, maximum) == 1,
               "u64 array changed stride or failed to grow");
  ok &= expect(nyrt_array_length(words, NYRT_ARRAY_I64) == -1 &&
                   nyrt_array_set(words, NYRT_ARRAY_I64, 0, 0) == 0 &&
                   nyrt_array_push(words, NYRT_ARRAY_I64, 0) == 0 &&
                   nyrt_array_length(words, NYRT_ARRAY_U64) == 3 &&
                   nyrt_array_get(words, NYRT_ARRAY_U64, 0) == high &&
                   nyrt_array_get(words, NYRT_ARRAY_U64, 1) == maximum &&
                   nyrt_array_get(words, NYRT_ARRAY_U64, 2) == maximum,
               "u64 array lost word bits or accepted signed access");
  ok &= expect(nyrt_buffer_new(NYRT_ARRAY_U64, 1) == nullptr,
               "u64 arrays expanded raw pointer storage");
}

void check_array_contract(bool &ok) {
  ok &= expect(nyrt_array_new(999, 0) == nullptr,
               "unknown array kind was accepted");
  ok &= expect(nyrt_array_new(NYRT_ARRAY_U8, -1) == nullptr,
               "negative array length was accepted");
  ok &= expect(nyrt_array_new(NYRT_ARRAY_I64,
                              std::numeric_limits<std::int64_t>::max()) ==
                   nullptr,
               "overflowing array allocation was accepted");

  void *forged = reinterpret_cast<void *>(std::uintptr_t{1});
  ok &= expect(nyrt_array_length(forged, NYRT_ARRAY_U8) == -1 &&
                   nyrt_array_get(forged, NYRT_ARRAY_U8, 0) == 0 &&
                   nyrt_array_set(forged, NYRT_ARRAY_U8, 0, 1) == 0 &&
                   nyrt_array_push(forged, NYRT_ARRAY_U8, 1) == 0,
               "forged array descriptor did not fail closed");

  void *bytes = make_bytes({0, 127, 128, 255});
  ok &= expect(bytes != nullptr, "could not allocate byte array");
  ok &= expect(nyrt_array_capacity(forged, NYRT_ARRAY_U8) == -1 &&
                   nyrt_array_reserve(forged, NYRT_ARRAY_U8, 64) == 0 &&
                   nyrt_array_reserve(bytes, NYRT_ARRAY_I32, 64) == 0,
               "array capacity accepted a forged descriptor or wrong kind");
  ok &= expect(nyrt_array_reserve(bytes, NYRT_ARRAY_U8, 64) == 1 &&
                   nyrt_array_capacity(bytes, NYRT_ARRAY_U8) >= 64 &&
                   nyrt_array_length(bytes, NYRT_ARRAY_U8) == 4,
               "reservation did not provide capacity while preserving length");
  const auto reserved = nyrt_array_capacity(bytes, NYRT_ARRAY_U8);
  ok &= expect(nyrt_array_reserve(bytes, NYRT_ARRAY_U8, 0) == 1 &&
                   nyrt_array_reserve(bytes, NYRT_ARRAY_U8, -1) == 0 &&
                   nyrt_array_reserve(bytes, NYRT_ARRAY_U8,
                       static_cast<std::int64_t>(std::numeric_limits<std::int32_t>::max()) + 1) == 0 &&
                   nyrt_array_capacity(bytes, NYRT_ARRAY_U8) == reserved,
               "invalid/no-op reservation changed capacity");
  ok &= expect_bytes(bytes, {0, 127, 128, 255},
                     "u8 edge values did not round trip");
  ok &= expect(nyrt_array_length(bytes, NYRT_ARRAY_I32) == -1 &&
                   nyrt_array_push(bytes, NYRT_ARRAY_I32, 1) == 0,
               "wrong array kind was accepted");
  ok &= expect(nyrt_array_set(bytes, NYRT_ARRAY_U8, -1, 1) == 0 &&
                   nyrt_array_set(bytes, NYRT_ARRAY_U8, 4, 1) == 0,
               "out-of-bounds byte mutation reported success");
  ok &= expect(nyrt_array_set(bytes, NYRT_ARRAY_U8, 0, 256) == 1 &&
                   nyrt_array_get(bytes, NYRT_ARRAY_U8, 0) == 0,
               "u8 storage did not truncate to eight bits");
  ok &= expect(nyrt_array_set(bytes, NYRT_ARRAY_U8, 0, 0) == 1,
               "in-bounds byte mutation failed");

  void *filled = nyrt_array_new_with_value(NYRT_ARRAY_U8, 3, 511);
  ok &= expect_bytes(filled, {255, 255, 255},
                     "filled byte array did not use u8 semantics");
  void *booleans = nyrt_array_new_with_value(NYRT_ARRAY_BOOL, 2, 1);
  ok &= expect(nyrt_array_get(booleans, NYRT_ARRAY_BOOL, 0) == 1 &&
                   nyrt_array_set(booleans, NYRT_ARRAY_BOOL, 1, 0) == 1 &&
                   nyrt_array_get(booleans, NYRT_ARRAY_BOOL, 1) == 0,
               "bool array values were not canonicalized");

  void *words = nyrt_array_new(NYRT_ARRAY_I32, 0);
  void *alias = words;
  for (std::int32_t value = 0; value < 1024; ++value) {
    ok &= expect(nyrt_array_push(words, NYRT_ARRAY_I32,
                                 static_cast<std::uint64_t>(value)) == 1,
                 "word push failed");
  }
  ok &=
      expect(alias == words && nyrt_array_length(alias, NYRT_ARRAY_I32) == 1024,
             "array growth invalidated its stable handle");
  ok &= expect(nyrt_array_get(alias, NYRT_ARRAY_I32, 1000) == 1000,
               "array alias did not observe grown contents");
  ok &=
      expect(nyrt_array_push(words, NYRT_ARRAY_I32,
                             std::numeric_limits<std::uint64_t>::max()) == 1 &&
                 nyrt_array_get(words, NYRT_ARRAY_I32, 1024) ==
                     std::numeric_limits<std::uint64_t>::max(),
             "i32 storage did not preserve signed low-bit semantics");

  void *wide = nyrt_array_new(NYRT_ARRAY_I64, 0);
  const std::uint64_t minimum_i64_bits = std::uint64_t{1} << 63U;
  ok &= expect(nyrt_array_push(wide, NYRT_ARRAY_I64, minimum_i64_bits) == 1 &&
                   nyrt_array_get(wide, NYRT_ARRAY_I64, 0) == minimum_i64_bits,
               "i64 storage did not preserve its exact bit pattern");

  void *fractional = nyrt_array_new_with_value(
      NYRT_ARRAY_F64, 2, 0x3ff4000000000000ULL); // 1.25, not integer 1.
  ok &= expect(nyrt_array_get(fractional, NYRT_ARRAY_F64, 1) ==
                   0x3ff4000000000000ULL &&
                   nyrt_array_set(fractional, NYRT_ARRAY_F64, 0,
                                  0x8000000000000000ULL) == 1 &&
                   nyrt_array_get(fractional, NYRT_ARRAY_F64, 0) ==
                       0x8000000000000000ULL,
               "f64 arrays did not preserve fractional/negative-zero bits");
  ok &= expect(nyrt_array_length(fractional, NYRT_ARRAY_I64) == -1 &&
                   nyrt_array_set(fractional, NYRT_ARRAY_I64, 0, 1) == 0 &&
                   nyrt_array_set(fractional, NYRT_ARRAY_F64, 2, 1) == 0 &&
                   nyrt_array_get(fractional, NYRT_ARRAY_F64, 2) == 0,
               "f64 array kind/bounds validation failed");
  const char *text = nyrt_i32_to_text(321);
  const auto text_bits = static_cast<std::uint64_t>(
      reinterpret_cast<std::uintptr_t>(text));
  void *texts = nyrt_array_new_with_value(NYRT_ARRAY_TEXT, 2, text_bits);
  void *text_alias = texts;
  for (int index = 0; index < 80; ++index)
    ok &= expect(nyrt_array_push(texts, NYRT_ARRAY_TEXT, text_bits) == 1,
                 "text array growth failed");
  ok &= expect(text_alias == texts &&
                   nyrt_array_length(text_alias, NYRT_ARRAY_TEXT) == 82 &&
                   nyrt_array_get(text_alias, NYRT_ARRAY_TEXT, 81) == text_bits,
               "text array growth lost stable handle or exact text address");
  ok &= expect_text(reinterpret_cast<const char *>(static_cast<std::uintptr_t>(
                       nyrt_array_get(text_alias, NYRT_ARRAY_TEXT, 0))),
                     "321", "text lifetime was shorter than its array");
  ok &= expect(nyrt_array_set(texts, NYRT_ARRAY_F64, 0, 1) == 0 &&
                   nyrt_array_set(texts, NYRT_ARRAY_TEXT, -1, 1) == 0 &&
                   nyrt_array_get(texts, NYRT_ARRAY_TEXT, 82) == 0,
               "text array kind/bounds validation failed");
  ok &= expect(nyrt_buffer_new(NYRT_ARRAY_F64, 1) == nullptr &&
                   nyrt_buffer_new(NYRT_ARRAY_TEXT, 1) == nullptr &&
                   nyrt_buffer_new(NYRT_ARRAY_TUPLE, 1) == nullptr,
               "new array kinds expanded the raw-pointer ABI unexpectedly");
}

void check_tuple_array_contract(bool &ok) {
  const auto bits = [](const void *value) {
    return static_cast<std::uint64_t>(reinterpret_cast<std::uintptr_t>(value));
  };
  const auto text = nyrt_i64_to_text(987654321);
  auto *nested_array = nyrt_array_new_with_value(NYRT_ARRAY_I64, 1, 73);
  auto *nested = static_cast<std::uint64_t *>(nyrt_alloc(16));
  auto *tuple = static_cast<std::uint64_t *>(nyrt_alloc(16));
  void *array = nyrt_array_new_with_value(NYRT_ARRAY_TUPLE, 2, bits(tuple));
  if (!expect(text && nested_array && nested && tuple && array,
              "could not allocate tuple array test graph")) {
    ok = false;
    return;
  }
  nested[0] = bits(text);
  nested[1] = bits(nested_array);
  tuple[0] = bits(nested);
  tuple[1] = 42;
  for (int index = 0; index < 80; ++index)
    ok &= expect(nyrt_array_push(array, NYRT_ARRAY_TUPLE, bits(tuple)) == 1,
                 "tuple array growth failed");
  ok &= expect(nyrt_array_length(array, NYRT_ARRAY_TUPLE) == 82 &&
                   nyrt_array_get(array, NYRT_ARRAY_TUPLE, 81) == bits(tuple),
               "tuple array did not preserve shared object identity across growth");
  ok &= expect(nyrt_array_set(array, NYRT_ARRAY_TUPLE, -1, 0) == 0 &&
                   nyrt_array_set(array, NYRT_ARRAY_TEXT, 0, 0) == 0 &&
                   nyrt_array_length(array, NYRT_ARRAY_TEXT) == -1,
               "tuple array bounds or runtime kind mismatch was accepted");

  // The sole published root is the outer array, so retaining the transitive
  // tuple/text/array graph proves payload slots participate in native tracing.
  std::uint64_t root = bits(array);
  const void *slots[] = {&root};
  nyrt_roots_enter(slots, 1);
  nyrt_collect();
  ok &= expect(nyrt_managed_objects() == 5,
               "tuple array tracing did not retain exactly its reachable graph");
  ok &= expect(nyrt_array_get(array, NYRT_ARRAY_TUPLE, 0) == bits(tuple) &&
                   tuple[0] == bits(nested) && nested[1] == bits(nested_array) &&
                   nyrt_array_get(nested_array, NYRT_ARRAY_I64, 0) == 73,
               "tuple array lost a transitive aggregate or array during collection");
  ok &= expect_text(reinterpret_cast<const char *>(static_cast<std::uintptr_t>(nested[0])),
                    "987654321", "tuple array lost transitive text during collection");
  auto *replacement = static_cast<std::uint64_t *>(nyrt_alloc(8));
  if (replacement) {
    replacement[0] = 17;
    for (int index = 0; index < 82; ++index)
      ok &= expect(nyrt_array_set(array, NYRT_ARRAY_TUPLE, index, bits(replacement)) == 1,
                   "tuple array replacement failed");
    nyrt_collect();
    ok &= expect(nyrt_managed_objects() == 2 &&
                     nyrt_array_length(nested_array, NYRT_ARRAY_I64) == -1,
                 "replaced tuple array elements retained an unreachable graph");
  } else {
    ok = false;
  }
  root = 0;
  nyrt_collect();
  ok &= expect(nyrt_managed_objects() == 0,
               "unrooted tuple array graph survived collection");
  nyrt_roots_leave(slots);

  ok &= expect(ny::canonical_array_type("tuple<Mesh-Node, tuple<String, Box<Item>>>") ==
                   "tuple<Mesh-Node,tuple<text,Box<Item>>>",
               "tuple array canonicalization erased nominal identity");
  ok &= expect(!ny::is_array_tuple_type("tuple<>") &&
                   !ny::is_array_tuple_type("tuple<i64,>") &&
                   !ny::is_array_tuple_type("tuple<i64>>"),
               "malformed tuple array metadata was accepted");
  const auto contract = ny::parse_array_intrinsic({"intrinsic", "array.get", "2",
      "tuple<Widget,text>", "tuple<Widget,String>"});
  ok &= expect(contract.element == "tuple<Widget,text>",
               "tuple array intrinsic did not canonicalize scalar aliases");
  bool wrong_case_rejected = false;
  try {
    (void)ny::parse_array_intrinsic({"intrinsic", "array.get", "2",
        "tuple<widget,text>", "tuple<Widget,text>"});
  } catch (const std::runtime_error &) { wrong_case_rejected = true; }
  ok &= expect(wrong_case_rejected,
               "tuple array intrinsic ignored case-sensitive nominal identity");
}

void check_record_array_contract(bool &ok) {
  const auto bits = [](const void *value) {
    return static_cast<std::uint64_t>(reinterpret_cast<std::uintptr_t>(value));
  };
  constexpr char type[] = "catalog::Entry<i64>";
  constexpr auto type_length = sizeof(type) - 1;
  ok &= expect(nyrt_array_new(NYRT_ARRAY_RECORD, 0) == nullptr &&
                   nyrt_array_new_with_value(NYRT_ARRAY_RECORD, 1, 1) == nullptr &&
                   nyrt_buffer_new(NYRT_ARRAY_RECORD, 1) == nullptr,
               "record arrays accepted an untyped constructor or raw pointer layout");
  ok &= expect(nyrt_record_array_v1_new(nullptr, type_length, 0, 0) == nullptr &&
                   nyrt_record_array_v1_new(type, 0, 0, 0) == nullptr &&
                   nyrt_record_array_v1_new(type, sizeof(type), 0, 0) == nullptr &&
                   nyrt_record_array_v1_new(type, type_length, -1, 0) == nullptr,
               "record array accepted invalid descriptor or length metadata");
  const auto objects_before_failure = nyrt_managed_objects();
  const auto bytes_before_failure = nyrt_managed_bytes();
  ok &= expect(nyrt_record_array_v1_new(type, type_length,
                   std::numeric_limits<std::int64_t>::max(), 1) == nullptr &&
                   nyrt_managed_objects() == objects_before_failure &&
                   nyrt_managed_bytes() == bytes_before_failure,
               "failed record array allocation retained a descriptor or managed bytes");
  auto *text = nyrt_i64_to_text(987654321);
  auto *nested_array = nyrt_array_new_with_value(NYRT_ARRAY_I64, 1, 73);
  auto *nested = static_cast<std::uint64_t *>(nyrt_alloc(16));
  auto *record = static_cast<std::uint64_t *>(nyrt_alloc(16));
  if (!expect(text && nested_array && nested && record,
              "could not allocate record array graph")) { ok = false; return; }
  nested[0] = bits(text);
  nested[1] = bits(nested_array);
  record[0] = bits(nested);
  record[1] = 42;
  std::string descriptor(type);
  void *array = nyrt_record_array_v1_new(descriptor.data(), descriptor.size(), 2, bits(record));
  if (!expect(array != nullptr, "could not allocate typed record array")) { ok = false; return; }
  descriptor.assign(descriptor.size(), 'x');
  ok &= expect(nyrt_record_array_v1_require(array, type, type_length) == array,
               "record array borrowed its descriptor instead of copying it");
  ok &= expect(nyrt_array_reserve(array, NYRT_ARRAY_RECORD, 128) == 1 &&
                   nyrt_array_length(array, NYRT_ARRAY_RECORD) == 2,
               "record array reserve changed its initialized length");
  for (int index = 0; index < 160; ++index)
    ok &= expect(nyrt_array_push(array, NYRT_ARRAY_RECORD, bits(record)) == 1,
                 "record array growth failed");
  record[1] = 43;
  ok &= expect(nyrt_record_array_v1_require(array, type, type_length) == array &&
                   nyrt_array_get(array, NYRT_ARRAY_RECORD, 161) == bits(record) &&
                   nyrt_array_length(array, NYRT_ARRAY_TUPLE) == -1 &&
                   nyrt_array_set(array, NYRT_ARRAY_RECORD, -1, bits(record)) == 0 &&
                   nyrt_array_set(array, NYRT_ARRAY_RECORD, 162, bits(record)) == 0 &&
                   nyrt_array_length(array, NYRT_ARRAY_RECORD) == 162,
               "record array growth changed shared identity or admitted a wrong kind/index");
  std::uint64_t root = bits(array);
  const void *slots[] = {&root};
  nyrt_roots_enter(slots, 1);
  nyrt_collect();
  ok &= expect(nyrt_managed_objects() == 5 && record[1] == 43 &&
                   nyrt_array_get(nested_array, NYRT_ARRAY_I64, 0) == 73,
               "record array tracing lost shared identity or its transitive graph");
  ok &= expect_text(reinterpret_cast<const char *>(static_cast<std::uintptr_t>(nested[0])),
                    "987654321", "record array lost transitive managed text");
  auto *replacement = static_cast<std::uint64_t *>(nyrt_alloc(16));
  if (replacement) {
    replacement[1] = 99;
    for (int index = 0; index < 162; ++index)
      ok &= expect(nyrt_array_set(array, NYRT_ARRAY_RECORD, index, bits(replacement)) == 1,
                   "record array replacement failed");
    nyrt_collect();
    ok &= expect(nyrt_managed_objects() == 2 &&
                     nyrt_array_get(array, NYRT_ARRAY_RECORD, 0) == bits(replacement),
                 "replaced record elements retained an unreachable graph");
  } else ok = false;
  root = 0;
  nyrt_collect();
  ok &= expect(nyrt_managed_objects() == 0,
               "unrooted record array graph survived collection");
  nyrt_roots_leave(slots);
  auto *empty = nyrt_record_array_v1_new(type, type_length, 0, 0);
  ok &= expect(empty && nyrt_record_array_v1_require(empty, type, type_length) == empty &&
                   nyrt_array_length(empty, NYRT_ARRAY_RECORD) == 0,
               "empty record array required a fabricated default object");
}

// Each mode is a separate process: runtime contract failures deliberately exit
// instead of permitting a malformed record handle to reach generated code.
int record_array_failure_case(const std::string &mode) {
  nyrt_context_begin(0, nullptr);
  constexpr char type[] = "catalog::Entry<i64>";
  constexpr auto length = sizeof(type) - 1;
  void *array = nyrt_record_array_v1_new(type, length, 0, 0);
  if (mode == "identity-case")
    nyrt_record_array_v1_require(array, "catalog::entry<i64>", length);
  else if (mode == "identity-generic")
    nyrt_record_array_v1_require(array, "catalog::Entry<u64>", length);
  else if (mode == "identity-namespace")
    nyrt_record_array_v1_require(array, "catalog__Entry<i64>", length);
  else if (mode == "wrong-kind")
    nyrt_record_array_v1_require(nyrt_array_new(NYRT_ARRAY_TUPLE, 0), type, length);
  else if (mode == "foreign")
    nyrt_record_array_v1_require(reinterpret_cast<const void *>(std::uintptr_t{1}), type, length);
  else if (mode == "stale") {
    std::uint64_t root = 0;
    const void *slots[] = {&root};
    nyrt_roots_enter(slots, 1);
    nyrt_collect();
    nyrt_record_array_v1_require(array, type, length);
  } else if (mode == "default")
    nyrt_record_array_v1_new(type, length, 1, 0);
  else if (mode == "empty-read")
    nyrt_array_get(array, NYRT_ARRAY_RECORD, 0);
  else if (mode == "negative-read")
    nyrt_array_get(array, NYRT_ARRAY_RECORD, -1);
  else if (mode == "null-push")
    nyrt_array_push(array, NYRT_ARRAY_RECORD, 0);
  else return 2;
  std::cerr << "record array failure case unexpectedly succeeded\n";
  return 0;
}

void check_enum_nested_array_contract(bool &ok) {
  const auto bits = [](const void *value) {
    return static_cast<std::uint64_t>(reinterpret_cast<std::uintptr_t>(value));
  };
  const auto create = [](std::uint32_t kind, const std::string &type,
                         std::int64_t length, std::uint64_t initial) {
    return nyrt_typed_array_v1_new(kind, type.data(), type.size(), length, initial);
  };
  const auto require = [](const void *array, std::uint32_t kind, const std::string &type) {
    return nyrt_typed_array_v1_require(array, kind, type.data(), type.size());
  };
  for (auto kind : {NYRT_ARRAY_ENUM, NYRT_ARRAY_NESTED})
    ok &= expect(nyrt_array_new(kind, 0) == nullptr &&
                     nyrt_array_new_with_value(kind, 1, 1) == nullptr &&
                     nyrt_buffer_new(kind, 1) == nullptr,
                 "typed array accepted an untyped constructor or raw buffer layout");
  ok &= expect(create(NYRT_ARRAY_I32, "i32", 0, 0) == nullptr &&
                   create(NYRT_ARRAY_NESTED, "array<>", 0, 0) == nullptr &&
                   create(NYRT_ARRAY_NESTED, "array<i32,i64>", 0, 0) == nullptr &&
                   create(NYRT_ARRAY_NESTED, "array<i32>trailing", 0, 0) == nullptr &&
                   create(NYRT_ARRAY_ENUM, "", 0, 0) == nullptr,
               "typed array accepted malformed kind or descriptor metadata");

  std::uint64_t root = 0, retained = 0;
  const void *slots[] = {&root, &retained};
  nyrt_roots_enter(slots, 2);
  nyrt_collect(); // Start with a closed graph independent of earlier ABI tests.
  auto *text = nyrt_i64_to_text(314159);
  auto *numbers = nyrt_array_new_with_value(NYRT_ARRAY_I32, 1, 17);
  auto *record = static_cast<std::uint64_t *>(nyrt_alloc(16));
  auto *variant = static_cast<std::uint64_t *>(nyrt_alloc(24));
  if (!expect(text && numbers && record && variant,
              "could not allocate enum payload graph")) {
    ok = false; nyrt_roots_leave(slots); return;
  }
  record[0] = bits(text); record[1] = bits(numbers);
  variant[0] = bits("catalog::Choice::Data"); variant[1] = 1; variant[2] = bits(record);
  const std::string enum_type = "catalog::Choice<i32>";
  const std::string nested_type = "array<" + enum_type + ">";
  const std::string outer_type = "array<" + nested_type + ">";
  std::string descriptor = enum_type;
  void *variants = create(NYRT_ARRAY_ENUM, descriptor, 2, bits(variant));
  descriptor.assign(descriptor.size(), 'x');
  void *nested = create(NYRT_ARRAY_NESTED, nested_type, 2, bits(variants));
  void *outer = create(NYRT_ARRAY_NESTED, outer_type, 1, bits(nested));
  if (!expect(variants && nested && outer, "could not allocate nested enum array graph")) {
    ok = false; nyrt_roots_leave(slots); return;
  }
  ok &= expect(require(variants, NYRT_ARRAY_ENUM, enum_type) == variants &&
                   require(nested, NYRT_ARRAY_NESTED, nested_type) == nested &&
                   require(outer, NYRT_ARRAY_NESTED, outer_type) == outer,
               "typed array descriptor identity was borrowed or changed");
  for (int index = 0; index < 80; ++index)
    ok &= expect(nyrt_array_push(variants, NYRT_ARRAY_ENUM, bits(variant)) == 1,
                 "enum array growth failed");
  ok &= expect(nyrt_array_reserve(nested, NYRT_ARRAY_NESTED, 128) == 1 &&
                   nyrt_array_length(nested, NYRT_ARRAY_NESTED) == 2 &&
                   nyrt_array_get(nested, NYRT_ARRAY_NESTED, 1) == bits(variants) &&
                   nyrt_array_get(variants, NYRT_ARRAY_ENUM, 81) == bits(variant),
               "typed array growth changed alias identity or length");
  root = bits(outer);
  nyrt_collect();
  ok &= expect(nyrt_managed_objects() == 7 &&
                   nyrt_array_get(numbers, NYRT_ARRAY_I32, 0) == 17,
               "nested enum array tracing lost its transitive payload graph");
  ok &= expect_text(reinterpret_cast<const char *>(static_cast<std::uintptr_t>(record[0])),
                    "314159", "nested enum array lost managed text");
  retained = bits(variant);
  void *replacement = create(NYRT_ARRAY_ENUM, enum_type, 0, 0);
  ok &= expect(replacement &&
                   nyrt_array_set(nested, NYRT_ARRAY_NESTED, 0, bits(replacement)) == 1 &&
                   nyrt_array_set(nested, NYRT_ARRAY_NESTED, 1, bits(replacement)) == 1 &&
                   nyrt_array_set(nested, NYRT_ARRAY_NESTED, -1, bits(variants)) == 0 &&
                   nyrt_array_set(nested, NYRT_ARRAY_NESTED, 2, bits(variants)) == 0,
               "nested replacement or no-op bounds changed existing slots");
  nyrt_collect();
  ok &= expect(nyrt_managed_objects() == 7 && variant[2] == bits(record) &&
                   nyrt_array_get(nested, NYRT_ARRAY_NESTED, 0) == bits(replacement),
               "replacement lost an extracted enum or retained the removed child descriptor");
  retained = 0; nyrt_collect();
  ok &= expect(nyrt_managed_objects() == 3,
               "unreachable enum payload graph survived nested replacement");
  root = 0; nyrt_collect();
  ok &= expect(nyrt_managed_objects() == 0,
               "unrooted nested array graph survived collection");
  nyrt_roots_leave(slots);

  auto *child = nyrt_array_new_with_value(NYRT_ARRAY_I32, 1, 5);
  auto *rows = create(NYRT_ARRAY_NESTED, "array<i32>", 2, bits(child));
  auto *empty = create(NYRT_ARRAY_NESTED, "array<i32>", 0, 0);
  ok &= expect(child && rows && empty &&
                   nyrt_array_reserve(empty, NYRT_ARRAY_NESTED, 32) == 1 &&
                   nyrt_array_push(empty, NYRT_ARRAY_NESTED, bits(child)) == 1 &&
                   nyrt_array_set(child, NYRT_ARRAY_I32, 0, 29) == 1 &&
                   nyrt_array_get(rows, NYRT_ARRAY_NESTED, 0) == bits(child) &&
                   nyrt_array_get(rows, NYRT_ARRAY_NESTED, 1) == bits(child) &&
                   nyrt_array_get(child, NYRT_ARRAY_I32, 0) == 29,
               "nested scalar arrays did not preserve shared mutable child identity");
  auto *tuple_child = nyrt_array_new(NYRT_ARRAY_TUPLE, 0);
  auto *tuple_rows = create(NYRT_ARRAY_NESTED, "array<tuple<i32,text>>", 1, bits(tuple_child));
  ok &= expect(tuple_rows && nyrt_array_get(tuple_rows, NYRT_ARRAY_NESTED, 0) == bits(tuple_child),
               "nested tuple arrays rejected their compiler-proven tuple layout");
}

void check_class_reference_array_contract(bool &ok) {
  const auto bits = [](const void *value) {
    return static_cast<std::uint64_t>(reinterpret_cast<std::uintptr_t>(value));
  };
  const auto create = [](std::uint32_t kind, const std::string &type,
                         std::int64_t length, std::uint64_t initial) {
    return nyrt_typed_array_v1_new(kind, type.data(), type.size(), length, initial);
  };
  for (const auto kind : {NYRT_ARRAY_CLASS, NYRT_ARRAY_REFERENCE}) {
    const std::string type = kind == NYRT_ARRAY_CLASS
        ? "catalog::Base<i32>" : "ref<catalog::Record<i32>>";
    const std::string rows_type = "array<" + type + ">";
    ok &= expect(nyrt_array_new(kind, 0) == nullptr &&
                     nyrt_array_new_with_value(kind, 1, 1) == nullptr &&
                     nyrt_buffer_new(kind, 1) == nullptr &&
                     create(kind, "", 0, 0) == nullptr &&
                     create(kind, type, -1, 0) == nullptr,
                 "class/reference array admitted an untyped/raw buffer constructor or invalid metadata");
    for (const auto invalid : {"i32", "array<i32>", "ptr<i32>", "tuple<i32>",
                               "ref<i32>", "ref<array<i32>>", "ref<ref<catalog::Base>>",
                               "ref<catalog::Base,Other>", "ref<>", "ref<catalog::Base>trailing"})
      ok &= expect(create(kind, invalid, 0, 0) == nullptr,
                   "class/reference array accepted a scalar/container descriptor");
    if (kind == NYRT_ARRAY_CLASS) {
      for (const auto malformed : {"catalog::Base<>", "catalog::Base<i32,>", "catalog::Base<i32>tail"})
        ok &= expect(create(kind, malformed, 0, 0) == nullptr,
                     "class array accepted malformed generic metadata");
    } else {
      ok &= expect(create(kind, "catalog::Record<i32>", 0, 0) == nullptr,
                   "reference array erased its invariant wrapper descriptor");
    }

    std::uint64_t root = 0, retained = 0;
    const void *slots[] = {&root, &retained};
    nyrt_roots_enter(slots, 2);
    nyrt_collect();
    auto *text = nyrt_i64_to_text(271828);
    auto *numbers = nyrt_array_new_with_value(NYRT_ARRAY_I32, 1, 23);
    auto *object = static_cast<std::uint64_t *>(nyrt_alloc(24));
    if (!expect(text && numbers && object, "could not allocate class/reference object graph")) {
      ok = false; nyrt_roots_leave(slots); return;
    }
    object[0] = bits(text); object[1] = bits(numbers); object[2] = 31;
    std::string descriptor = type;
    auto *array = create(kind, descriptor, 2, bits(object));
    descriptor.assign(descriptor.size(), 'x');
    auto *rows = array ? create(NYRT_ARRAY_NESTED, rows_type, 1, bits(array)) : nullptr;
    if (!expect(array && rows, "could not allocate class/reference arrays")) {
      ok = false; nyrt_roots_leave(slots); return;
    }
    root = bits(rows);
    ok &= expect(nyrt_typed_array_v1_require(array, kind, type.data(), type.size()) == array &&
                     nyrt_array_reserve(array, kind, 64) == 1 &&
                     nyrt_array_length(array, kind) == 2,
                 "class/reference descriptor was borrowed or reserve changed length");
    for (int index = 0; index < 80; ++index)
      ok &= expect(nyrt_array_push(array, kind, bits(object)) == 1,
                   "class/reference array growth failed");
    object[2] = 37;
    nyrt_collect();
    ok &= expect(nyrt_managed_objects() == 5 &&
                     nyrt_array_get(rows, NYRT_ARRAY_NESTED, 0) == bits(array) &&
                     nyrt_array_get(array, kind, 81) == bits(object) && object[2] == 37 &&
                     nyrt_array_get(numbers, NYRT_ARRAY_I32, 0) == 23 &&
                     nyrt_array_set(array, kind, -1, bits(object)) == 0 &&
                     nyrt_array_set(array, kind, 82, bits(object)) == 0 &&
                     nyrt_array_length(array, kind) == 82,
                 "class/reference growth, tracing or bounds changed object identity");
    ok &= expect_text(reinterpret_cast<const char *>(static_cast<std::uintptr_t>(object[0])),
                       "271828", "class/reference tracing lost managed text");
    retained = bits(object);
    auto *replacement = static_cast<std::uint64_t *>(nyrt_alloc(24));
    if (!expect(replacement != nullptr, "could not allocate replacement referent")) {
      ok = false; nyrt_roots_leave(slots); return;
    }
    replacement[2] = 41;
    for (int index = 0; index < 82; ++index)
      ok &= expect(nyrt_array_set(array, kind, index, bits(replacement)) == 1,
                   "class/reference replacement failed");
    nyrt_collect();
    ok &= expect(nyrt_managed_objects() == 6 && object[2] == 37 &&
                     nyrt_array_get(array, kind, 0) == bits(replacement),
                 "class/reference replacement lost an independently retained alias");
    retained = 0; nyrt_collect();
    ok &= expect(nyrt_managed_objects() == 3,
                 "replaced class/reference referent graph survived without roots");
    root = 0; nyrt_collect();
    ok &= expect(nyrt_managed_objects() == 0,
                 "unrooted class/reference array graph survived collection");
    nyrt_roots_leave(slots);
    auto *empty = create(kind, type, 0, 0);
    ok &= expect(empty && nyrt_array_length(empty, kind) == 0 &&
                     nyrt_array_reserve(empty, kind, 16) == 1 &&
                     nyrt_array_length(empty, kind) == 0,
                 "empty class/reference array required a fabricated default object");
  }
}

int typed_array_failure_case(const std::string &mode) {
  nyrt_context_begin(0, nullptr);
  const auto bits = [](const void *value) {
    return static_cast<std::uint64_t>(reinterpret_cast<std::uintptr_t>(value));
  };
  const auto create = [](std::uint32_t kind, const std::string &type,
                         std::int64_t length, std::uint64_t initial) {
    return nyrt_typed_array_v1_new(kind, type.data(), type.size(), length, initial);
  };
  const auto require = [](const void *array, std::uint32_t kind, const std::string &type) {
    return nyrt_typed_array_v1_require(array, kind, type.data(), type.size());
  };
  void *enums = create(NYRT_ARRAY_ENUM, "catalog::Choice<i32>", 0, 0);
  void *nested = create(NYRT_ARRAY_NESTED, "array<i32>", 0, 0);
  for (const auto kind : {NYRT_ARRAY_CLASS, NYRT_ARRAY_REFERENCE}) {
    const std::string prefix = kind == NYRT_ARRAY_CLASS ? "class" : "reference";
    if (mode.rfind(prefix + "-", 0) != 0) continue;
    const std::string type = kind == NYRT_ARRAY_CLASS ? "catalog::Base" : "ref<catalog::Record<i32>>";
    auto *array = create(kind, type, 0, 0);
    if (mode == prefix + "-null") create(kind, type, 1, 0);
    else if (mode == prefix + "-oob") nyrt_array_get(array, kind, -1);
    else if (mode == prefix + "-identity") require(array, kind, type + "Other");
    else if (mode == prefix + "-null-push") nyrt_array_push(array, kind, 0);
    else if (mode == prefix + "-null-set") nyrt_array_set(array, kind, 0, 0);
    else if (mode == prefix + "-wrong-kind") require(array, NYRT_ARRAY_RECORD, type);
    else if (mode == prefix + "-foreign") require(reinterpret_cast<void *>(std::uintptr_t{1}), kind, type);
    else if (mode == prefix + "-context") {
      nyrt_context_end(); nyrt_context_begin(0, nullptr);
      require(array, kind, type);
    } else return 2;
    std::cerr << "class/reference array failure case unexpectedly succeeded\n";
    return 0;
  }
  if (mode == "enum-identity-case") require(enums, NYRT_ARRAY_ENUM, "catalog::choice<i32>");
  else if (mode == "enum-identity-generic") require(enums, NYRT_ARRAY_ENUM, "catalog::Choice<i64>");
  else if (mode == "enum-wrong-kind") require(enums, NYRT_ARRAY_RECORD, "catalog::Choice<i32>");
  else if (mode == "enum-default") create(NYRT_ARRAY_ENUM, "catalog::Choice<i32>", 1, 0);
  else if (mode == "enum-empty-read") nyrt_array_get(enums, NYRT_ARRAY_ENUM, 0);
  else if (mode == "enum-null-push") nyrt_array_push(enums, NYRT_ARRAY_ENUM, 0);
  else if (mode == "nested-default") create(NYRT_ARRAY_NESTED, "array<i32>", 1, 0);
  else if (mode == "nested-empty-read") nyrt_array_get(nested, NYRT_ARRAY_NESTED, 0);
  else if (mode == "nested-null-push") nyrt_array_push(nested, NYRT_ARRAY_NESTED, 0);
  else if (mode == "nested-forged-child") nyrt_array_push(nested, NYRT_ARRAY_NESTED, 1);
  else if (mode == "nested-pointer-child") nyrt_array_push(nested, NYRT_ARRAY_NESTED, bits(nyrt_buffer_new(NYRT_ARRAY_I32, 1)));
  else if (mode == "nested-wrong-width") nyrt_array_push(nested, NYRT_ARRAY_NESTED, bits(nyrt_array_new(NYRT_ARRAY_I64, 0)));
  else if (mode == "nested-wrong-record") {
    auto *rows = create(NYRT_ARRAY_NESTED, "array<catalog::Record>", 0, 0);
    nyrt_array_push(rows, NYRT_ARRAY_NESTED, bits(create(NYRT_ARRAY_RECORD, "catalog__Record", 0, 0)));
  } else if (mode == "nested-wrong-enum") {
    auto *rows = create(NYRT_ARRAY_NESTED, "array<catalog::Choice<i32>>", 0, 0);
    nyrt_array_push(rows, NYRT_ARRAY_NESTED, bits(create(NYRT_ARRAY_ENUM, "catalog::Choice<i64>", 0, 0)));
  } else if (mode == "nested-wrong-class") {
    auto *rows = create(NYRT_ARRAY_NESTED, "array<catalog::Base>", 0, 0);
    nyrt_array_push(rows, NYRT_ARRAY_NESTED, bits(create(NYRT_ARRAY_CLASS, "catalog::Derived", 0, 0)));
  } else if (mode == "nested-wrong-reference") {
    auto *rows = create(NYRT_ARRAY_NESTED, "array<ref<catalog::Record<i32>>>", 0, 0);
    nyrt_array_push(rows, NYRT_ARRAY_NESTED, bits(create(NYRT_ARRAY_REFERENCE, "ref<catalog::Record<i64>>", 0, 0)));
  } else if (mode == "nested-reference-erasure") {
    auto *rows = create(NYRT_ARRAY_NESTED, "array<ref<catalog::Record<i32>>>", 0, 0);
    nyrt_array_push(rows, NYRT_ARRAY_NESTED, bits(create(NYRT_ARRAY_RECORD, "catalog::Record<i32>", 0, 0)));
  } else if (mode == "nested-wrong-depth") {
    auto *rows = create(NYRT_ARRAY_NESTED, "array<array<i32>>", 0, 0);
    nyrt_array_push(rows, NYRT_ARRAY_NESTED, bits(nyrt_array_new(NYRT_ARRAY_I32, 0)));
  } else if (mode == "nested-stale-child") {
    auto *child = nyrt_array_new(NYRT_ARRAY_I32, 0);
    std::uint64_t root = bits(nested);
    const void *slots[] = {&root}; nyrt_roots_enter(slots, 1); nyrt_collect();
    nyrt_array_push(nested, NYRT_ARRAY_NESTED, bits(child));
  } else if (mode == "nested-foreign-parent") require(reinterpret_cast<void *>(std::uintptr_t{1}), NYRT_ARRAY_NESTED, "array<i32>");
  else return 2;
  std::cerr << "typed array failure case unexpectedly succeeded\n";
  return 0;
}

void check_buffer_contract(bool &ok) {
  ok &= expect(nyrt_buffer_new(999, 1) == nullptr,
               "unknown buffer kind was accepted");
  ok &= expect(nyrt_buffer_new(NYRT_ARRAY_U8, -1) == nullptr,
               "negative buffer length was accepted");
  ok &= expect(nyrt_buffer_new(NYRT_ARRAY_I64,
                               std::numeric_limits<std::int64_t>::max()) ==
                   nullptr,
               "overflowing buffer allocation was accepted");
  const auto guard_overflow_length =
      static_cast<std::uint64_t>(std::numeric_limits<std::size_t>::max()) /
      sizeof(std::int64_t);
  if (guard_overflow_length <=
      static_cast<std::uint64_t>(std::numeric_limits<std::int64_t>::max())) {
    ok &= expect(
        nyrt_buffer_new(NYRT_ARRAY_I64, static_cast<std::int64_t>(
                                            guard_overflow_length)) == nullptr,
        "buffer allocation without room for its guard element was accepted");
  }

  void *forged = reinterpret_cast<void *>(std::uintptr_t{1});
  ok &= expect(nyrt_buffer_get(forged, NYRT_ARRAY_U8, 0) == 0 &&
                   nyrt_buffer_set(forged, NYRT_ARRAY_U8, 0, 1) == 0 &&
                   nyrt_buffer_free(forged) == 0,
               "forged raw buffer did not fail closed");

  auto *bytes = static_cast<std::uint8_t *>(nyrt_buffer_new(NYRT_ARRAY_U8, 4));
  ok &= expect(bytes != nullptr, "could not allocate packed byte buffer");
  if (bytes != nullptr) {
    const std::uint64_t values[] = {0, 127, 128, 255};
    for (std::int64_t index = 0; index < 4; ++index) {
      ok &= expect(
          nyrt_buffer_set(bytes, NYRT_ARRAY_U8, index, values[index]) == 1,
          "could not write packed byte buffer");
    }
    ok &= expect(bytes[0] == 0 && bytes[1] == 127 && bytes[2] == 128 &&
                     bytes[3] == 255,
                 "ptr<u8> did not expose four contiguous ABI bytes");
    ok &= expect(nyrt_buffer_get(bytes, NYRT_ARRAY_U8, 2) == 128,
                 "packed byte buffer read changed its value");
    ok &= expect(nyrt_buffer_set(bytes, NYRT_ARRAY_U8, 0, 256) == 1 &&
                     nyrt_buffer_get(bytes, NYRT_ARRAY_U8, 0) == 0 &&
                     nyrt_buffer_set(bytes, NYRT_ARRAY_U8, 0, 511) == 1 &&
                     nyrt_buffer_get(bytes, NYRT_ARRAY_U8, 0) == 255,
                 "packed byte buffer did not use low-eight-bit u8 semantics");
    ok &= expect(nyrt_buffer_get(bytes, NYRT_ARRAY_I32, 0) == 0 &&
                     nyrt_buffer_set(bytes, NYRT_ARRAY_I32, 0, 1) == 0,
                 "packed byte buffer accepted the wrong element kind");
    ok &= expect(nyrt_buffer_get(bytes, NYRT_ARRAY_U8, -1) == 0 &&
                     nyrt_buffer_get(bytes, NYRT_ARRAY_U8, 4) == 0 &&
                     nyrt_buffer_set(bytes, NYRT_ARRAY_U8, 4, 1) == 0,
                 "packed byte buffer bounds did not fail closed");
  }

  auto *booleans =
      static_cast<std::uint8_t *>(nyrt_buffer_new(NYRT_ARRAY_BOOL, 2));
  ok &= expect(booleans != nullptr &&
                   nyrt_buffer_set(booleans, NYRT_ARRAY_BOOL, 0, 1) == 1 &&
                   booleans[0] == 1 &&
                   nyrt_buffer_get(booleans, NYRT_ARRAY_BOOL, 0) == 1,
               "ptr<bool> did not use one-byte canonical storage");

  auto *words = static_cast<std::int32_t *>(nyrt_buffer_new(NYRT_ARRAY_I32, 2));
  const std::uint64_t minimum_i32_bits =
      static_cast<std::uint64_t>(static_cast<std::int64_t>(INT32_MIN));
  ok &= expect(
      words != nullptr &&
          nyrt_buffer_set(words, NYRT_ARRAY_I32, 0, minimum_i32_bits) == 1 &&
          nyrt_buffer_set(words, NYRT_ARRAY_I32, 1, INT32_MAX) == 1 &&
          words[0] == INT32_MIN && words[1] == INT32_MAX &&
          nyrt_buffer_get(words, NYRT_ARRAY_I32, 0) == minimum_i32_bits,
      "ptr<i32> did not use packed signed 32-bit storage");

  auto *second_word = static_cast<std::int32_t *>(
      nyrt_buffer_offset(words, NYRT_ARRAY_I32, 1, 0));
  ok &= expect(second_word == words + 1 &&
                   nyrt_buffer_get(second_word, NYRT_ARRAY_I32, 0) ==
                       static_cast<std::uint64_t>(INT32_MAX) &&
                   nyrt_buffer_get(second_word, NYRT_ARRAY_I32, -1) ==
                       minimum_i32_bits &&
                   nyrt_buffer_set(second_word, NYRT_ARRAY_I32, -1, 42) == 1 &&
                   words[0] == 42,
               "aligned interior ptr<i32> operations lost their base offset");
  ok &= expect(
      nyrt_buffer_offset(second_word, NYRT_ARRAY_I32, 1, 1) == words &&
          nyrt_buffer_offset(words, NYRT_ARRAY_I32, 2, 0) == words + 2 &&
          nyrt_buffer_get(words + 2, NYRT_ARRAY_I32, 0) == 0 &&
          nyrt_buffer_offset(words, NYRT_ARRAY_I32, 3, 0) == nullptr &&
          nyrt_buffer_offset(words, NYRT_ARRAY_I32, INT64_MIN, 0) == nullptr &&
          nyrt_buffer_offset(words, NYRT_ARRAY_I32, INT64_MIN, 1) == nullptr &&
          nyrt_buffer_free(words + 1) == 0,
      "raw pointer offset bounds or base-only release failed");

  auto *word_end = static_cast<std::int32_t *>(
      nyrt_buffer_offset(words, NYRT_ARRAY_I32, 2, 0));
  auto *neighbor =
      static_cast<std::int32_t *>(nyrt_buffer_new(NYRT_ARRAY_I32, 2));
  ok &= expect(
      word_end != nullptr && neighbor != nullptr && word_end != neighbor &&
          nyrt_buffer_offset(word_end, NYRT_ARRAY_I32, 1, 1) == words + 1 &&
          nyrt_buffer_get(word_end, NYRT_ARRAY_I32, -1) ==
              static_cast<std::uint64_t>(INT32_MAX),
      "a live buffer base aliased another buffer's logical one-past pointer");

  auto *wide = static_cast<std::uint64_t *>(nyrt_buffer_new(NYRT_ARRAY_I64, 1));
  const std::uint64_t wide_bits = std::uint64_t{1} << 63U;
  ok &= expect(wide != nullptr &&
                   nyrt_buffer_set(wide, NYRT_ARRAY_I64, 0, wide_bits) == 1 &&
                   wide[0] == wide_bits &&
                   nyrt_buffer_get(wide, NYRT_ARRAY_I64, 0) == wide_bits,
               "ptr<i64> did not preserve its exact 64-bit layout");

  ok &= expect(nyrt_buffer_free(bytes) == 1 && nyrt_buffer_free(bytes) == 0 &&
                   nyrt_buffer_get(bytes, NYRT_ARRAY_U8, 0) == 0 &&
                   nyrt_buffer_offset(bytes, NYRT_ARRAY_U8, 0, 0) == nullptr,
               "raw buffer release did not reject a stale pointer");
  void *replacement = nyrt_buffer_new(NYRT_ARRAY_U8, 4);
  ok &= expect(replacement != nullptr && replacement != bytes &&
                   nyrt_buffer_get(bytes, NYRT_ARRAY_U8, 0) == 0,
               "raw buffer tombstone allowed ABA pointer resurrection");
}

void check_conversion_contract(bool &ok) {
  struct success_case {
    const char *text;
    std::int32_t expected;
  };
  const success_case successes[] = {{"0", 0},
                                    {"+0", 0},
                                    {"-0", 0},
                                    {"2147483647", INT32_MAX},
                                    {"-2147483648", INT32_MIN}};
  for (const auto &test : successes) {
    std::int32_t parsed = 1;
    const char *error = reinterpret_cast<const char *>(std::uintptr_t{1});
    ok &= expect(nyrt_try_i32(test.text, &parsed, &error) == 1 &&
                     parsed == test.expected && error == nullptr,
                 "valid i32 conversion did not match interpreter semantics");
  }

  struct failure_case {
    const char *text;
    const char *expected_error;
  };
  const failure_case failures[] = {
      {"", "convert.try_to_i32: value is empty"},
      {"+", "convert.try_to_i32: value has no digits"},
      {" 1",
       "convert.try_to_i32: value contains a digit outside the requested base"},
      {"2147483648", "convert.try_to_i32: value is outside the i32 range"},
      {"-2147483649", "convert.try_to_i32: value is outside the i32 range"},
      {"9223372036854775808",
       "convert.try_to_i32: value is outside the i64 range"},
      {"-9223372036854775809",
       "convert.try_to_i32: value is outside the i64 range"},
  };
  for (const auto &test : failures) {
    std::int32_t parsed = 7;
    const char *error = nullptr;
    ok &= expect(nyrt_try_i32(test.text, &parsed, &error) == 0 && parsed == 0 &&
                     error != nullptr &&
                     error == std::string(test.expected_error),
                 "invalid i32 conversion did not match interpreter semantics");
  }

  const char *error = nullptr;
  ok &= expect(nyrt_try_i32(nullptr, nullptr, &error) == 0 && error != nullptr,
               "null conversion outputs did not fail closed");
  ok &= expect_text(nyrt_i32_to_text(INT32_MIN), "-2147483648",
                    "minimum i32 formatting failed");
  ok &= expect_text(nyrt_i32_to_text(INT32_MAX), "2147483647",
                    "maximum i32 formatting failed");
  ok &= expect_text(nyrt_i64_to_text(INT64_MIN), "-9223372036854775808",
                    "minimum i64 formatting failed");
  ok &= expect_text(nyrt_i64_to_text(INT64_MAX), "9223372036854775807",
                    "maximum i64 formatting failed");

  struct i64_success_case {
    const char *text;
    std::int64_t expected;
  };
  const i64_success_case wide_successes[] = {
      {"0", 0}, {"+0", 0}, {"-0", 0}, {"+0007", 7},
      {"00000000000000000000000000000000000000000000000001", 1},
      {"2147483648", 2147483648LL}, {"-2147483649", -2147483649LL},
      {"9223372036854775807", INT64_MAX},
      {"+9223372036854775807", INT64_MAX},
      {"-9223372036854775808", INT64_MIN},
  };
  for (const auto &test : wide_successes) {
    std::int64_t parsed = -7;
    const char *wide_error = reinterpret_cast<const char *>(std::uintptr_t{1});
    ok &= expect(nyrt_try_i64(test.text, &parsed, &wide_error) == 1 &&
                     parsed == test.expected && wide_error == nullptr,
                 "valid i64 conversion did not preserve all signed bits");
  }
  const failure_case wide_failures[] = {
      {"", "value is empty"}, {"+", "value has no digits"},
      {"-", "value has no digits"},
      {" 1", "value contains a digit outside the requested base"},
      {"1 ", "value contains a digit outside the requested base"},
      {"1\t", "value contains a digit outside the requested base"},
      {"1\n", "value contains a digit outside the requested base"},
      {"1.0", "value contains a digit outside the requested base"},
      {"1e3", "value contains a digit outside the requested base"},
      {"0x10", "value contains a digit outside the requested base"},
      {"1_000", "value contains a digit outside the requested base"},
      {"++1", "value contains a digit outside the requested base"},
      {"+-1", "value contains a digit outside the requested base"},
      {"--1", "value contains a digit outside the requested base"},
      {"+ 1", "value contains a digit outside the requested base"},
      {"１２", "value contains a digit outside the requested base"},
      {"١", "value contains a digit outside the requested base"},
      {"12x", "value contains a digit outside the requested base"},
      {"9223372036854775808", "value is outside the i64 range"},
      {"-9223372036854775809", "value is outside the i64 range"},
      {"18446744073709551615", "value is outside the i64 range"},
  };
  for (const auto &test : wide_failures) {
    std::int64_t parsed = 42;
    const char *wide_error = nullptr;
    ok &= expect(nyrt_try_i64(test.text, &parsed, &wide_error) == 0 && parsed == 0 &&
                     wide_error != nullptr &&
                     wide_error == std::string("convert.try_to_i64: ") + test.expected_error,
                 "invalid i64 conversion did not preserve exact interpreter errors");
  }
  std::int64_t wide_value = 42;
  const char *wide_error = nullptr;
  const std::string huge_integer(400, '9');
  ok &= expect(nyrt_try_i64(huge_integer.c_str(), &wide_value, &wide_error) == 0 &&
                   wide_value == 0 && wide_error != nullptr &&
                   wide_error == std::string("convert.try_to_i64: value is outside the i64 range"),
               "long i64 magnitude did not fail before host overflow");
  ok &= expect(nyrt_try_i64(nullptr, &wide_value, &wide_error) == 0 && wide_value == 0 &&
                   wide_error != nullptr &&
                   wide_error == std::string("convert.try_to_i64: invalid arguments"),
               "null i64 input did not clear output and report invalid arguments");
  ok &= expect(nyrt_try_i64("1", nullptr, &wide_error) == 0 && wide_error != nullptr,
               "null i64 value output was accepted");
  ok &= expect(nyrt_try_i64("-9223372036854775808", &wide_value, nullptr) == 1 &&
                   wide_value == INT64_MIN &&
                   nyrt_try_i64("bad", &wide_value, nullptr) == 0 && wide_value == 0,
               "optional i64 error output changed status or value behavior");
  const char *retained_error = nullptr;
  nyrt_try_i64("bad", &wide_value, &retained_error);
  nyrt_try_i64("", &wide_value, &wide_error);
  ok &= expect(nyrt_try_i64("7", &wide_value, &wide_error) == 1 && wide_value == 7 &&
                   wide_error == nullptr && retained_error != nullptr &&
                   retained_error == std::string("convert.try_to_i64: value contains a digit outside the requested base"),
               "later conversion invalidated an earlier owned error or retained a stale error");

  // An unregistered C string retains the C ABI. A registered literal or
  // managed value is parsed over the entire payload, including its suffix.
  static const char embedded[] = "12\0x";
  ok &= expect(nyrt_str_length(embedded) == 2, "foreign C-string length changed");
  auto *literal = nyrt_text_literal(embedded, sizeof(embedded) - 1);
  auto *zero = nyrt_convert_i32_to_char(0);
  ok &= expect(nyrt_str_length(zero) == 1 && nyrt_convert_char_to_i32(zero) == 0 &&
                   nyrt_str_compare(zero, "") > 0, "U+0000 became empty text");
  auto *joined = nyrt_text_concat(nyrt_text_concat("12", zero), "x");
  ok &= expect(literal == embedded && nyrt_str_length(literal) == 4 &&
                   nyrt_str_compare(joined, literal) == 0 && nyrt_str_compare(joined, "12") > 0 &&
                   nyrt_str_length(nyrt_text_substr(joined, 1, 3)) == 3 &&
                   nyrt_str_compare(nyrt_text_substr(joined, 3, 1), "x") == 0,
               "counted text lost its suffix");
  for (const auto *input : {literal, joined, zero}) {
    std::int32_t narrow = 7;
    ok &= expect(nyrt_try_i64(input, &wide_value, &wide_error) == 0 &&
                     wide_value == 0 && wide_error && nyrt_try_i32(input, &narrow, &wide_error) == 0 &&
                     narrow == 0 && wide_error,
                 "length-aware integer conversion accepted an embedded NUL");
  }
}

void check_file_contract(bool &ok) {
  try {
    temporary_directory temporary;
    const auto destination = temporary.path() / "secret-customer-alpha.bin";
    const std::string destination_text = destination.string();

    void *original = make_bytes({0, 127, 128, 255});
    const char *error = nullptr;
    ok &= expect(original != nullptr &&
                     nyrt_write_bytes_atomic(destination_text.c_str(), original,
                                             0, &error) == 1 &&
                     error == nullptr,
                 "initial atomic byte write failed");

#ifndef _WIN32
    struct stat status {};
    ok &= expect(::stat(destination_text.c_str(), &status) == 0 &&
                     (status.st_mode & 0777) == 0600,
                 "atomic byte write did not publish a private file");
#endif

    void *read = nullptr;
    ok &= expect(nyrt_read_regular_bytes(destination_text.c_str(), 4, &read,
                                         &error) == 1 &&
                     error == nullptr,
                 "bounded regular-file read failed");
    ok &= expect_bytes(read, {0, 127, 128, 255},
                       "secure byte round trip changed content");

    read = reinterpret_cast<void *>(std::uintptr_t{1});
    ok &= expect(nyrt_read_regular_bytes(destination_text.c_str(), 3, &read,
                                         &error) == 0 &&
                     read == nullptr && error_is_redacted(error, destination),
                 "bounded read did not reject and redact an oversized input");

    void *replacement = make_bytes({9, 0, 255});
    ok &= expect(nyrt_write_bytes_atomic(destination_text.c_str(), replacement,
                                         0, &error) == 0 &&
                     error_is_redacted(error, destination),
                 "atomic no-clobber did not reject an existing destination");
    read = nullptr;
    ok &= expect(nyrt_read_regular_bytes(destination_text.c_str(), 4, &read,
                                         &error) == 1,
                 "could not read destination after no-clobber rejection");
    ok &= expect_bytes(read, {0, 127, 128, 255},
                       "no-clobber failure changed existing content");

    ok &= expect(nyrt_write_bytes_atomic(destination_text.c_str(), replacement,
                                         1, &error) == 1 &&
                     error == nullptr,
                 "atomic replacement failed");
    read = nullptr;
    ok &= expect(nyrt_read_regular_bytes(destination_text.c_str(), 3, &read,
                                         &error) == 1,
                 "could not read atomically replaced destination");
    ok &= expect_bytes(read, {9, 0, 255},
                       "atomic replacement changed byte content");

    const auto empty_path = temporary.path() / "empty.bin";
    const std::string empty_path_text = empty_path.string();
    void *empty = nyrt_array_new(NYRT_ARRAY_U8, 0);
    ok &= expect(nyrt_write_bytes_atomic(empty_path_text.c_str(), empty, 0,
                                         &error) == 1 &&
                     std::filesystem::file_size(empty_path) == 0,
                 "atomic empty-file write failed");

    void *wrong_kind = nyrt_array_new(NYRT_ARRAY_I32, 1);
    ok &= expect(nyrt_write_bytes_atomic(destination_text.c_str(), wrong_kind,
                                         1, &error) == 0 &&
                     error_is_redacted(error, destination),
                 "atomic write accepted a non-byte descriptor");
    ok &= expect(nyrt_read_regular_bytes(destination_text.c_str(), 4, nullptr,
                                         &error) == 0,
                 "bounded read accepted a null output pointer");
    read = nullptr;
    ok &= expect(nyrt_read_regular_bytes(destination_text.c_str(),
                                         512LL * 1024LL * 1024LL + 1, &read,
                                         &error) == 0 &&
                     read == nullptr && error_is_redacted(error, destination),
                 "bounded read accepted a limit beyond the runtime cap");

    const auto missing = temporary.path() / "secret-missing-input.bin";
    const std::string missing_text = missing.string();
    ok &= expect(
        nyrt_read_regular_bytes(missing_text.c_str(), 4, &read, &error) == 0 &&
            read == nullptr && error_is_redacted(error, missing),
        "missing-file failure exposed its path");
    const std::string directory_text = temporary.path().string();
    ok &= expect(nyrt_read_regular_bytes(directory_text.c_str(), 4, &read,
                                         &error) == 0 &&
                     error_is_redacted(error, temporary.path()),
                 "directory read did not fail closed with a redacted error");

    const auto symlink = temporary.path() / "secret-link.bin";
    std::error_code symlink_error;
    std::filesystem::create_symlink(destination, symlink, symlink_error);
    if (!symlink_error) {
      const std::string symlink_text = symlink.string();
      ok &= expect(nyrt_read_regular_bytes(symlink_text.c_str(), 4, &read,
                                           &error) == 0 &&
                       error_is_redacted(error, symlink),
                   "secure read followed a symbolic link");
    }

    std::error_code iteration_error;
    for (std::filesystem::directory_iterator
             entry(temporary.path(), iteration_error),
         end;
         !iteration_error && entry != end; entry.increment(iteration_error)) {
      ok &=
          expect(entry->path().filename().string().rfind(".ny-write-", 0) != 0,
                 "atomic write left a staging file behind");
    }
    ok &= expect(!iteration_error,
                 "could not inspect atomic-write staging cleanup");
  } catch (const std::exception &exception) {
    std::cerr << "native runtime file test setup failed: " << exception.what()
              << '\n';
    ok = false;
  }
}

void check_ordinary_io_contract(bool &ok) {
  nyrt_context_begin(0, nullptr);
  try {
    temporary_directory temporary;
    const auto path = (temporary.path() / std::filesystem::u8path(u8"café-日本語-🦊.bin")).u8string();
    const auto word = [](const void *pointer) { return static_cast<std::uint64_t>(reinterpret_cast<std::uintptr_t>(pointer)); };
    std::uint64_t value = 0;
    const char *error = nullptr;
    const auto call = [&](const char *name, std::uint64_t a = 0, std::uint64_t b = 0, std::uint64_t c = 0) {
      return nyrt_io_v1(name, a, b, c, &value, &error);
    };
    ok &= expect(call("text.byte_at", word("A\xc3\xa9"), 1) == 1 && value == 195 &&
                     call("text.byte_at", word("A"), 1) == 1 && static_cast<std::int64_t>(value) == -1 &&
                     call("text.byte_at", word("A"), static_cast<std::uint64_t>(-1)) == 1 && static_cast<std::int64_t>(value) == -1,
                 "native byte lookup changed byte or bounds semantics");
    ok &= expect(call("text.from_byte", 195) == 1 &&
                     static_cast<unsigned char>(*reinterpret_cast<const char *>(value)) == 195 &&
                     call("text.from_byte", 256) == 1 && *reinterpret_cast<const char *>(value) == '\0',
                 "native byte construction changed byte or range semantics");
    ok &= expect(call("text.from_byte", 0) == 1 && !error &&
                     nyrt_str_length(reinterpret_cast<const char *>(value)) == 1 &&
                     nyrt_convert_char_to_i32(reinterpret_cast<const char *>(value)) == 0,
                 "native zero byte is missing or not exactly one scalar");
    {
      void *source = make_bytes({65, 128, 255});
      ok &= expect(call("text.from_bytes", word(source)) == 1 && !error,
                   "native text copy rejected non-UTF-8 bytes");
      const auto *copy = reinterpret_cast<const char *>(value);
      ok &= expect(nyrt_array_set(source, NYRT_ARRAY_U8, 1, 0) == 1 &&
                       expect_text(copy, "A\x80\xff", "native text aliased the byte array"),
                   "native text changed after source mutation");
      ok &= expect(call("text.from_bytes", word(source)) == 1 && !error &&
                       nyrt_str_length(reinterpret_cast<const char *>(value)) == 3 &&
                       call("text.to_bytes", value) == 1 &&
                       expect_bytes(reinterpret_cast<void *>(value), {65, 0, 255}, "zero byte lost"),
                   "native text silently truncated embedded NUL");
      ok &= expect(call("text.to_bytes", word(copy)) == 1 && !error &&
                       expect_bytes(reinterpret_cast<void *>(value), {65, 128, 255},
                                    "native text byte copy changed octets"),
                   "native text byte copy failed");
      auto *first_copy = reinterpret_cast<void *>(value);
      ok &= expect(nyrt_array_set(first_copy, NYRT_ARRAY_U8, 0, 42) == 1 &&
                       call("text.to_bytes", word(copy)) == 1 && value != word(first_copy) &&
                       expect_bytes(reinterpret_cast<void *>(value), {65, 128, 255},
                                    "text.to_bytes shared storage"),
                   "text.to_bytes did not create an independent array");
      ok &= expect(call("text.to_bytes", word("")) == 1 &&
                       expect_bytes(reinterpret_cast<void *>(value), {}, "expected an empty array") &&
                       call("text.from_bytes", value) == 1 &&
                       expect_text(reinterpret_cast<const char *>(value), "", "expected empty text"),
                   "empty text round trip failed");
      ok &= expect(call("text.from_bytes", 0) == 0 && !value && error &&
                       call("text.from_bytes", word(nyrt_array_new(NYRT_ARRAY_I32, 0))) == 0 &&
                       !value && error && call("text.to_bytes", 0) == 0 && !value && error,
                   "native byte conversion accepted missing or wrong-kind input");
    }
    for (const auto &item : std::initializer_list<std::pair<const char *, const char *>>{
             {"path.basename", "file.ny"}, {"path.dirname", "alpha/beta"},
             {"path.stem", "file"}, {"path.extension", ".ny"}, {"path.extension_no_dot", "ny"},
             {"path.normalize", "alpha/beta/file.ny"}}) {
      ok &= expect(call(item.first, word("alpha\\beta\\file.ny")) == 1 && error == nullptr &&
                       std::string(reinterpret_cast<const char *>(value)) == item.second,
                   "ordinary path operation changed portable separators");
    }
    ok &= expect(call("path.ends_with", word("a\\file.ny"), word("/file.ny")) == 1 && value == 0,
                 "path.ends_with folded separators instead of comparing bytes");
    ok &= expect(call("path.relative", word("alpha\\one"), word("alpha\\two\\file.ny")) == 1 &&
                     std::string(reinterpret_cast<const char *>(value)) == "../two/file.ny",
                 "ordinary relative path differs from the interpreter");
    ok &= expect(call("file.write_text", word(path.c_str()), word(u8"café\r\n")) == 1 && value == 1 && !error,
                 "ordinary UTF-8 text write failed");
    ok &= expect(call("file.append_text", word(path.c_str()), word("tail\n")) == 1 && value == 1,
                 "ordinary text append failed");
    ok &= expect(call("file.read_text", word(path.c_str())) == 1 &&
                     std::string(reinterpret_cast<const char *>(value)) == u8"café\r\ntail\n",
                 "ordinary text read translated or damaged bytes");
    void *bytes = make_bytes({0, 10, 13, 128, 255});
    ok &= expect(call("file.write_bytes", word(path.c_str()), word(bytes)) == 1,
                 "ordinary byte write failed");
    ok &= expect(call("file.read_bytes", word(path.c_str())) == 1 &&
                     expect_bytes(reinterpret_cast<void *>(value), {0, 10, 13, 128, 255}, "ordinary bytes changed"),
                 "ordinary byte read failed");
    ok &= expect(call("file.read_text", word(path.c_str())) == 1 && !error &&
                     nyrt_str_length(reinterpret_cast<const char *>(value)) == 5,
                 "ordinary text read silently truncated embedded NUL");
    const auto payload = value;
    const auto *bad_path = nyrt_text_concat(path.c_str(), nyrt_convert_i32_to_char(0));
    ok &= expect(call("file.write_text", word(bad_path), word("prefix")) == 0 && error &&
                     call("file.exists", word(bad_path)) == 1 && !value &&
                     call("file.read_bytes", word(path.c_str())) == 1 &&
                     expect_bytes(reinterpret_cast<void *>(value), {0, 10, 13, 128, 255}, "changed prefix file"),
                 "a path containing NUL resolved to the prefix file");
    ok &= expect(call("file.write_text", word(path.c_str()), payload) == 1 &&
                     call("file.read_bytes", word(path.c_str())) == 1 &&
                     expect_bytes(reinterpret_cast<void *>(value), {0, 10, 13, 128, 255}, "write lost bytes"),
                 "ordinary text write silently truncated embedded NUL");
    const auto before_size = std::filesystem::file_size(std::filesystem::u8path(path));
    auto *wrong = nyrt_array_new(NYRT_ARRAY_I32, 1);
    ok &= expect(call("file.write_bytes", word(path.c_str()), word(wrong)) == 0 &&
                     std::filesystem::file_size(std::filesystem::u8path(path)) == before_size,
                 "invalid byte array opened/truncated the destination");
    ok &= expect(call("file.write_text", word("bad\xff"), word("bad")) == 0,
                 "ordinary file write accepted malformed UTF-8 path");
    ok &= expect(call("file.handle_open", word(path.c_str()), 0) == 1 && static_cast<std::int64_t>(value) > 0,
                 "ordinary stream open failed");
    const auto handle = value;
    auto *buffer = nyrt_buffer_new(NYRT_ARRAY_U8, 5);
    ok &= expect(call("file.handle_read", handle, word(buffer), 6) == 1 && static_cast<std::int64_t>(value) == -1,
                 "stream accepted oversized buffer span");
    ok &= expect(call("file.handle_read", handle, 1, 1) == 1 && static_cast<std::int64_t>(value) == -1,
                 "stream dereferenced forged byte buffer");
    ok &= expect(call("file.handle_write", handle, word(buffer), 1) == 1 && static_cast<std::int64_t>(value) == -1,
                 "read-only stream permitted writing");
    ok &= expect(call("file.handle_read", handle, word(buffer), 5) == 1 && value == 5 &&
                     nyrt_buffer_get(buffer, NYRT_ARRAY_U8, 4) == 255,
                 "ordinary stream read failed");
    ok &= expect(call("file.handle_read", handle, word(buffer), 1) == 1 && value == 0,
                 "ordinary stream EOF is not zero length");
    ok &= expect(call("file.handle_seek", handle, static_cast<std::uint64_t>(-1), 2) == 1 && value == 4,
                 "ordinary stream seek after EOF failed");
    ok &= expect(call("file.handle_seek", handle, static_cast<std::uint64_t>(INT64_MIN), 1) == 1 &&
                     static_cast<std::int64_t>(value) == -1,
                 "ordinary stream seek overflow accepted");
    ok &= expect(call("file.handle_close", handle) == 1 && value == 0 &&
                     call("file.handle_close", handle) == 1 && static_cast<std::int64_t>(value) == -1,
                 "ordinary stream close did not invalidate token");
    ok &= expect(call("file.handle_open", word(path.c_str()), 3) == 1 && value != handle,
                 "ordinary stream reused a stale token");
    const auto teardown_handle = value;
    nyrt_context_end();
    nyrt_context_begin(0, nullptr);
    ok &= expect(call("file.handle_close", teardown_handle) == 1 && static_cast<std::int64_t>(value) == -1,
                 "ordinary stream survived context teardown");
    // A per-test name avoids touching an ambient user variable.
    const auto variable = "NIL_ORDINARY_IO_" + temporary.path().filename().string();
    ok &= expect(call("environment.get", word(variable.c_str())) == 1 && value == 0,
                 "absent environment variable was not Option.None");
    ok &= expect(call("environment.set", word(variable.c_str()), word(u8"café日🦊")) == 1 && value == 1,
                 "Unicode environment set failed");
    ok &= expect(call("environment.get", word(variable.c_str())) == 2 &&
                     std::string(reinterpret_cast<const char *>(value)) == u8"café日🦊",
                 "Unicode environment value changed");
    ok &= expect(call("environment.set", word(variable.c_str()), word("")) == 1 &&
                     call("environment.get", word(variable.c_str())) == 2 &&
                     std::string(reinterpret_cast<const char *>(value)).empty(),
                 "empty environment value was conflated with absence");
    ok &= expect(call("environment.unset", word(variable.c_str())) == 1 &&
                     call("environment.get", word(variable.c_str())) == 1 && value == 0,
                 "environment unset failed");
    ok &= expect(call("environment.set", word("bad=name"), word("x")) == 0 && error,
                 "environment invalid name succeeded");
    ok &= expect(call("environment.list") == 0 && error,
                 "unimplemented aggregate environment list reported success");
  } catch (const std::exception &exception) {
    std::cerr << "ordinary I/O test setup failed: " << exception.what() << '\n';
    ok = false;
  }
  nyrt_context_end();
}

void check_durable_io_contract(bool &ok) {
  try {
    temporary_directory temporary;
    // Release every context-owned handle before the directory is removed,
    // including when a fixture operation throws. Windows locks deny deletion.
    struct context_scope {
      context_scope() { nyrt_context_begin(0, nullptr); }
      ~context_scope() { nyrt_context_end(); }
    } context;
    const auto directory = temporary.path().u8string();
    const auto destination = (temporary.path() / "checkpoint.bin").u8string();
    const auto lock_path = (temporary.path() / "writer.lock").u8string();
    const auto word = [](const void *pointer) {
      return static_cast<std::uint64_t>(reinterpret_cast<std::uintptr_t>(pointer));
    };
    std::uint64_t value = 0;
    const char *error = nullptr;
    const auto call = [&](const char *name, std::uint64_t a = 0, std::uint64_t b = 0, std::uint64_t c = 0) {
      return nyrt_io_v1(name, a, b, c, &value, &error);
    };
    ok &= expect(call("file.file_lock_is_held", 1) == 1 && value == 0 && !error,
                 "new native context reported an unknown token as held");
    ok &= expect(call("file.sync_directory", word(directory.c_str())) == 1 && value == 1 && !error,
                 "native directory synchronization failed");
    auto *bytes = make_bytes({0, 10, 255});
    ok &= expect(call("file.write_bytes_durable", word(destination.c_str()), word(bytes), 0) == 1 && value == 1,
                 "native durable publication failed");
    ok &= expect(call("file.write_bytes_durable", word(destination.c_str()), word(bytes), 0) == 0 && error,
                 "native durable no-clobber replaced an existing file");
    const auto before_size = std::filesystem::file_size(std::filesystem::u8path(destination));
    auto *wrong = nyrt_array_new(NYRT_ARRAY_I32, 1);
    ok &= expect(call("file.write_bytes_durable", word(destination.c_str()), word(wrong), 1) == 0 &&
                     std::filesystem::file_size(std::filesystem::u8path(destination)) == before_size,
                 "native durable write accepted an invalid byte array");
    ok &= expect(call("file.write_bytes_durable", word(destination.c_str()), word(bytes), 2) == 0,
                 "native durable write accepted a non-boolean replace");
    ok &= expect(call("file.acquire_file_lock", word(lock_path.c_str()), 2) == 0 &&
                     !std::filesystem::exists(std::filesystem::u8path(lock_path)),
                 "invalid lock create mutated the namespace");
    ok &= expect(call("file.acquire_file_lock", word(lock_path.c_str()), 1) == 1 && value > 0 && !error,
                 "native lock acquisition failed");
    const auto token = value;
    ok &= expect(call("file.file_lock_is_held", token) == 1 && value == 1 && !error,
                 "native owner did not report its live lock");
    ok &= expect(call("file.file_lock_is_held", 0) == 1 && value == 0 && !error &&
                     call("file.file_lock_is_held", UINT64_MAX) == 1 && value == 0 && !error,
                 "nonpositive native tokens did not have a false ownership verdict");
    bool isolated = false;
    std::thread foreign([&]() {
      nyrt_context_begin(0, nullptr);
      std::uint64_t foreign_value = 0;
      const char *foreign_error = nullptr;
      const bool rejects_release = nyrt_io_v1("file.release_file_lock", token, 0, 0, &foreign_value, &foreign_error) == 0;
      const bool rejects_lock = nyrt_io_v1("file.acquire_file_lock", word(lock_path.c_str()), 0, 0, &foreign_value, &foreign_error) == 0;
      const bool absent = nyrt_io_v1("file.file_lock_is_held", token, 0, 0,
                                    &foreign_value, &foreign_error) == 1 &&
                          foreign_value == 0 && !foreign_error;
      isolated = rejects_release && rejects_lock && absent;
      nyrt_context_end();
    });
    foreign.join();
    ok &= expect(isolated, "native lock escaped its execution context");
    ok &= expect(call("file.release_file_lock", token) == 1 && value == 1 &&
                     call("file.release_file_lock", token) == 0 && value == 0 && error,
                 "native lock token survived release");
    ok &= expect(call("file.file_lock_is_held", token) == 1 && value == 0 && !error,
                 "released native token was still reported as held");
    ok &= expect(call("file.acquire_file_lock", word(lock_path.c_str()), 0) == 1 && value > token,
                 "native lock token was reused");
    const auto abandoned = value;
    nyrt_context_end();
    nyrt_context_begin(0, nullptr);
    ok &= expect(call("file.file_lock_is_held", abandoned) == 1 && value == 0 && !error,
                 "native ownership verdict survived context teardown");
    ok &= expect(call("file.release_file_lock", abandoned) == 0 && error,
                 "native lock survived context teardown");
    ok &= expect(call("file.acquire_file_lock", word(lock_path.c_str()), 0) == 1 && value > abandoned,
                 "native teardown failed to close the backing descriptor");
    ok &= expect(call("file.release_file_lock", value) == 1 && value == 1 && !error,
                 "native final lock release failed");
  } catch (const std::exception &exception) {
    std::cerr << "durable I/O native test setup failed: " << exception.what() << '\n';
    ok = false;
  }
}

} // namespace

int main(int argc, char **argv) {
  if (argc == 3 && std::string(argv[1]) == "--f32-failure")
    return binary32_failure_case(argv[2]);
  if (argc == 3 && std::string(argv[1]) == "--record-array-failure")
    return record_array_failure_case(argv[2]);
  if (argc == 3 && std::string(argv[1]) == "--typed-array-failure")
    return typed_array_failure_case(argv[2]);
  bool ok = true;
  ok &= expect(nyrt_abi_version() == 1, "native runtime ABI version changed");
  const auto sleep_started = std::chrono::steady_clock::now();
  nyrt_sleep_ms(std::numeric_limits<std::int64_t>::min());
  nyrt_sleep_ms(0);
  nyrt_sleep_ms(2);
  ok &= expect(std::chrono::steady_clock::now() - sleep_started >=
                   std::chrono::milliseconds(2),
               "positive sleep duration was skipped");
  ok &= expect(nyrt_time_now_ms() > 0, "epoch milliseconds were not returned");

  const char *arguments[] = {"", "--looks-like-option", "two words",
                             "snowman-\xE2\x98\x83", nullptr};
  nyrt_context_begin(5, arguments);
  auto *data_reply = nyrt_nildata_v1_request("load",
      "nildata 1\narray\nitem is null\nitem is \"true\"\nitem is 9007199254740993\nend array\n", "", 0);
  ok &= expect(nyrt_array_length(data_reply, NYRT_ARRAY_TEXT) == 2,
               "NILData reply must contain error and payload");
  ok &= expect_text(reinterpret_cast<const char *>(nyrt_array_get(data_reply, NYRT_ARRAY_TEXT, 0)),
                    "", "NILData load failed");
  ok &= expect_text(reinterpret_cast<const char *>(nyrt_array_get(data_reply, NYRT_ARRAY_TEXT, 1)),
                    "[null,\"true\",9007199254740993]", "NILData scalar types or precision changed");
  auto *bad_data_reply = nyrt_nildata_v1_request("load", "nildata 1\narray\n", "", 0);
  const auto *data_error = reinterpret_cast<const char *>(nyrt_array_get(bad_data_reply, NYRT_ARRAY_TEXT, 0));
  ok &= expect(data_error && *data_error, "NILData accepted an unterminated array");
  auto *nul_data_reply = nyrt_nildata_v1_request("text", "\"\\u0000\"", "", 0);
  const auto *nul_error = reinterpret_cast<const char *>(nyrt_array_get(nul_data_reply, NYRT_ARRAY_TEXT, 0));
  ok &= expect(nul_error && *nul_error, "NILData silently truncated embedded NUL text");
  ok &= expect(nyrt_arg_count() == 5, "argument count was not preserved");
  ok &= expect_text(nyrt_arg(0), "", "empty argument was not preserved");
  ok &= expect_text(nyrt_arg(1), "--looks-like-option",
                    "option-looking argument was not preserved");
  ok &= expect_text(nyrt_arg(2), "two words",
                    "spaced argument was not preserved");
  ok &= expect_text(nyrt_arg(3), "snowman-\xE2\x98\x83",
                    "UTF-8 argument was not preserved");
  ok &= expect_text(nyrt_arg(4), "", "null argv entry was not normalized");
  ok &= expect(nyrt_arg(-1) == nullptr && nyrt_arg(5) == nullptr,
               "out-of-range argument lookup did not fail closed");

  check_substring_contract(ok);
  check_scalar_formatting(ok);
  check_unsigned_array_contract(ok);
  check_array_contract(ok);
  check_buffer_contract(ok);
  check_conversion_contract(ok);
  check_file_contract(ok);
  check_tuple_array_contract(ok);
  check_record_array_contract(ok);
  check_enum_nested_array_contract(ok);
  check_class_reference_array_contract(ok);
  check_binary32_runtime_contract(ok);

  auto *owned = static_cast<unsigned char *>(nyrt_alloc(8));
  ok &= expect(owned != nullptr, "could not allocate context-owned storage");
  if (owned != nullptr) {
    bool zero_initialized = true;
    for (std::size_t index = 0; index < 8; ++index)
      zero_initialized = zero_initialized && owned[index] == 0;
    ok &= expect(zero_initialized,
                 "context-owned storage was not zero initialized");
  }
  ok &= expect(nyrt_free(owned) == 1 && nyrt_free(owned) == 0,
               "owned allocation release did not reject a stale pointer");
  ok &= expect(nyrt_free(nullptr) == 1,
               "releasing a null owned pointer was not a no-op");
  ok &= expect(nyrt_alloc(std::numeric_limits<std::uint64_t>::max()) == nullptr,
               "impossible context-owned allocation was accepted");

  void *stale = nyrt_array_new(NYRT_ARRAY_U8, 1);
  ok &= expect(stale != nullptr, "could not allocate cleanup sentinel");
  void *stale_owned = nyrt_alloc(1);
  ok &= expect(stale_owned != nullptr,
               "could not allocate owned cleanup sentinel");
  void *stale_buffer = nyrt_buffer_new(NYRT_ARRAY_U8, 1);
  ok &= expect(stale_buffer != nullptr,
               "could not allocate raw-buffer cleanup sentinel");
  nyrt_context_end();
  ok &= expect(nyrt_arg_count() == 0 && nyrt_arg(0) == nullptr,
               "context cleanup retained arguments");
  ok &= expect(nyrt_array_length(stale, NYRT_ARRAY_U8) == -1 &&
                   nyrt_array_get(stale, NYRT_ARRAY_U8, 0) == 0 &&
                   nyrt_array_set(stale, NYRT_ARRAY_U8, 0, 1) == 0 &&
                   nyrt_array_push(stale, NYRT_ARRAY_U8, 1) == 0,
               "context cleanup left a stale descriptor usable");
  ok &= expect(nyrt_free(stale_owned) == 0,
               "context cleanup retained an owned allocation");
  ok &= expect(nyrt_buffer_get(stale_buffer, NYRT_ARRAY_U8, 0) == 0 &&
                   nyrt_buffer_set(stale_buffer, NYRT_ARRAY_U8, 0, 1) == 0 &&
                   nyrt_buffer_free(stale_buffer) == 0,
               "context cleanup left a stale raw buffer usable");
  nyrt_context_end();

  check_console_input_contract(ok);
  check_ordinary_io_contract(ok);
  check_durable_io_contract(ok);
  return ok ? EXIT_SUCCESS : EXIT_FAILURE;
}

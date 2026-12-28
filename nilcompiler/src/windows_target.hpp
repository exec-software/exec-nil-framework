/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#pragma once
#include "source_target.hpp"
#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <string_view>

namespace ny {
// Visual Studio names the executable's host and its output architecture
// separately. A different host may supply the same target's linker.
struct windows_target {
  std::string_view directory;
  std::uint16_t machine;
  std::array<std::string_view, 3> hosts;
};

inline constexpr windows_target windows_target_for(std::string_view arch) {
  if (arch == "x86_64") return {"x64", 0x8664, {"Hostx64", "Hostx86", ""}};
  if (arch == "arm64") return {"arm64", 0xaa64, {"HostARM64", "Hostx64", "Hostx86"}};
  if (arch == "x86") return {"x86", 0x014c, {"Hostx86", "Hostx64", ""}};
  if (arch == "arm") return {"arm", 0x01c4, {"HostARM64", "Hostx64", "Hostx86"}};
  return {};
}

// A conditional source override cannot retarget a native host tool.
inline constexpr auto windows_compiler_target = windows_target_for(compiler_target.arch);

enum class coff_status { valid, short_header, invalid, wrong_machine };

inline coff_status check_coff_header(const unsigned char *header, std::size_t size,
                                     windows_target target) {
  if (size < 20) return coff_status::short_header;
  const auto word = [header](std::size_t offset) {
    return static_cast<std::uint16_t>(header[offset] | (header[offset + 1] << 8U));
  };
  auto machine = word(0);
  if (machine == 0 && word(2) == 0xffff) {
    // Import records share this prefix. A real ANON_OBJECT_HEADER_BIGOBJ
    // has its own class ID, machine at byte 6 and 32-bit section count.
    constexpr unsigned char bigobj_id[] = {
        0xc7, 0xa1, 0xba, 0xd1, 0xee, 0xba, 0xa9, 0x4b,
        0xaf, 0x20, 0xfa, 0xf6, 0x6a, 0xa4, 0xdc, 0xb8};
    if (size < 56) return coff_status::short_header;
    if (word(4) < 2 || !std::equal(bigobj_id, bigobj_id + sizeof(bigobj_id), header + 12) ||
        (word(44) == 0 && word(46) == 0))
      return coff_status::invalid;
    machine = word(6);
  } else if (!machine || !word(2) || word(16)) {
    return coff_status::invalid;
  }
  if (!target.machine || (machine != target.machine &&
      !(target.machine == 0x01c4 && machine == 0x01c0)))
    return coff_status::wrong_machine;
  return coff_status::valid;
}
} // namespace ny

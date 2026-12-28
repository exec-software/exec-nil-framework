/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#include "../nilcompiler/src/windows_target.hpp"
#include <iostream>
#include <stdexcept>

namespace {
using ny::coff_status;
using ny::windows_target_for;

constexpr auto x64 = windows_target_for("x86_64");
constexpr auto arm64 = windows_target_for("arm64");
constexpr auto x86 = windows_target_for("x86");
constexpr auto arm = windows_target_for("arm");
static_assert(x64.directory == "x64" && x64.hosts.front() == "Hostx64" && x64.machine == 0x8664);
static_assert(arm64.directory == "arm64" && arm64.hosts.front() == "HostARM64" && arm64.machine == 0xaa64);
static_assert(x86.directory == "x86" && x86.hosts.front() == "Hostx86" && x86.machine == 0x014c);
static_assert(arm.directory == "arm" && arm.machine == 0x01c4);
static_assert(windows_target_for("unknown").directory.empty());

void check(bool condition, const char *message) {
  if (!condition) throw std::runtime_error(message);
}
} // namespace

int main() {
  try {
    std::array<unsigned char, 20> ordinary{};
    ordinary[2] = 1;
    std::array<unsigned char, 56> big = {
        0, 0, 0xff, 0xff, 2, 0, 0, 0, 0, 0, 0, 0,
        0xc7, 0xa1, 0xba, 0xd1, 0xee, 0xba, 0xa9, 0x4b,
        0xaf, 0x20, 0xfa, 0xf6, 0x6a, 0xa4, 0xdc, 0xb8};
    big[46] = 1; // 65536 sections, requiring bigobj's full 32-bit field.
    for (auto object : {x64, arm64, x86, arm}) {
      ordinary[0] = big[6] = static_cast<unsigned char>(object.machine);
      ordinary[1] = big[7] = static_cast<unsigned char>(object.machine >> 8U);
      for (auto host : {x64, arm64, x86, arm, windows_target_for("unknown")}) {
        const auto expected = host.machine == object.machine ? coff_status::valid : coff_status::wrong_machine;
        check(ny::check_coff_header(ordinary.data(), ordinary.size(), host) == expected, "ordinary COFF target");
        check(ny::check_coff_header(big.data(), big.size(), host) == expected, "bigobj COFF target");
      }
    }
    check(ny::check_coff_header(ordinary.data(), 19, arm) == coff_status::short_header, "short COFF header");
    ordinary[16] = 4;
    check(ny::check_coff_header(ordinary.data(), 20, arm) == coff_status::invalid, "optional header");
    check(ny::check_coff_header(big.data(), 55, arm) == coff_status::short_header, "short bigobj header");
    big[46] = 0;
    check(ny::check_coff_header(big.data(), 56, arm) == coff_status::invalid, "empty bigobj");
    big[44] = 1;
    big[12] = 0;
    check(ny::check_coff_header(big.data(), 56, arm) == coff_status::invalid, "foreign bigobj class");
    std::cout << "Windows target mapping and COFF headers passed\n";
  } catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}

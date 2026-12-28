/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#pragma once

#include <optional>
#include <string_view>
#if defined(__APPLE__)
#include <TargetConditionals.h>
#endif

namespace ny {
// Use the executable's slice, including when it runs under translation.
// These names describe conditional source selection, not linker availability.
struct source_target {
  std::string_view platform;
  std::string_view arch;
};

inline constexpr std::string_view compiler_platform() {
#if defined(__ANDROID__)
  return "android";
#elif defined(__EMSCRIPTEN__)
  return "emscripten";
#elif defined(__wasi__)
  return "wasi";
#elif defined(_WIN32)
  return "windows";
#elif defined(__APPLE__)
#if defined(TARGET_OS_VISION) && TARGET_OS_VISION
  return "visionos";
#elif TARGET_OS_WATCH
  return "watchos";
#elif TARGET_OS_TV
  return "tvos";
#elif TARGET_OS_IPHONE
  return "ios";
#else
  return "macos";
#endif
#elif defined(__linux__)
  return "linux";
#elif defined(__FreeBSD__)
  return "freebsd";
#elif defined(__NetBSD__)
  return "netbsd";
#elif defined(__OpenBSD__)
  return "openbsd";
#else
  return "unknown";
#endif
}

inline constexpr std::string_view compiler_arch() {
#if defined(__aarch64__) || defined(__arm64__) || defined(_M_ARM64) || defined(_M_ARM64EC)
  return "arm64";
#elif defined(__x86_64__) || defined(_M_X64)
  return "x86_64";
#elif defined(__i386__) || defined(_M_IX86)
  return "x86";
#elif defined(__arm__) || defined(_M_ARM)
  return "arm";
#elif defined(__riscv) && __riscv_xlen == 64
  return "riscv64";
#elif defined(__riscv) && __riscv_xlen == 32
  return "riscv32";
#elif defined(__wasm64__)
  return "wasm64";
#elif defined(__wasm32__)
  return "wasm32";
#elif defined(__powerpc64__) && defined(__LITTLE_ENDIAN__)
  return "ppc64le";
#elif defined(__powerpc64__)
  return "ppc64";
#elif defined(__s390x__)
  return "s390x";
#elif defined(__loongarch64)
  return "loongarch64";
#else
  return "unknown";
#endif
}

inline constexpr source_target compiler_target{compiler_platform(), compiler_arch()};

inline constexpr std::string_view platform_name(std::string_view name) {
  if (name == "darwin") return "macos";
  if (name == "win32") return "windows";
  for (auto known : {"linux", "windows", "macos", "ios", "tvos", "watchos", "visionos",
                     "android", "freebsd", "openbsd", "netbsd", "emscripten", "wasi",
                     "freestanding"})
    if (name == known) return known;
  return {};
}

inline constexpr std::string_view arch_name(std::string_view name) {
  if (name == "x64" || name == "amd64") return "x86_64";
  if (name == "aarch64") return "arm64";
  if (name == "i386" || name == "i686") return "x86";
  for (auto known : {"x86_64", "x86", "arm64", "arm", "riscv64", "riscv32",
                     "wasm64", "wasm32", "ppc64", "ppc64le", "s390x", "loongarch64"})
    if (name == known) return known;
  return {};
}

inline std::optional<source_target> parse_source_target(std::string_view spec) {
  const auto split = spec.find('/');
  if (split == spec.npos) return std::nullopt;
  const auto platform = platform_name(spec.substr(0, split));
  const auto arch = arch_name(spec.substr(split + 1));
  if (platform.empty() || arch.empty()) return std::nullopt;
  return source_target{platform, arch};
}
} // namespace ny

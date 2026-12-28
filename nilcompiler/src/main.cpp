/*
 * Copyright (C) 2008 - 2026 Execute Software.  All rights reserved.
 * SPDX-License-Identifier: MIT
 * See the LICENSE file in the project root for license terms.
 */
#include "../../common/standard_streams.hpp"
#include "../../common/native_executable_path.hpp"
#include "../../common/windows_utf8_manifest.hpp"
#include "../../common/windows_private_storage.hpp"
#include "../../common/atomic_file_replace.hpp"
#include "compiler_features.hpp"
#include "source_target.hpp"
#include "compiler_module_fingerprint.hpp"
#ifdef _WIN32
#include "windows_target.hpp"
#include "../../nillinker/process_runner.hpp"
#endif
#include "codegen.hpp"
#include "analysis.hpp"
#include "default_analyzer.hpp"
#include "standard_namespace.hpp"
#include "nil_version.hpp"
#include "diagnostics.hpp"
#include "nil_loader.hpp"
#include "nildata.hpp"
#if !defined(_WIN32)
#include <unistd.h>
#endif

#include "matrix_diagnostics.hpp"
#include "matrix_parser.hpp"
#include "hive_binary.hpp"
#include "hive_inline.hpp"
#include "parser.hpp"
#include "type_checker.hpp"
#include "test_harness.hpp"
#include "executable_context.hpp"
#include "secure_file_io.hpp"
#if defined(NY_HAS_LLVM)
#include "llvm_backend.hpp"
#endif
#include <algorithm>
#include <cerrno>
#include <cctype>
#include <cstdint>
#include <cstdlib> // for std::system
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <limits>
#include <optional>
#include <queue>
#include <random>
#include <sstream>
#include <string>
#include <system_error>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

#if defined(__APPLE__)
#include <mach-o/dyld.h>
#endif
#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <sys/stat.h>
#endif

// @ai_context(
//   intent="Control compiler diagnostic verbosity",
//   assumptions=["Global state is acceptable for command-line tool"],
//   constraints=["0=quiet, 1=normal, 2=verbose, 3=debug"]
// )
// Global verbosity level is now defined in diagnostics.cpp
// int g_verbosity_level = 1;

#if !defined(NIL_NATIVE_LINKER_DRIVER)
#define NIL_NATIVE_LINKER_DRIVER "clang"
#endif
#if !defined(NY_NATIVE_INSTALL_LIBDIR)
#define NY_NATIVE_INSTALL_LIBDIR "lib"
#endif

static std::optional<std::filesystem::path>
existing_executable_path(const std::filesystem::path &path) {
  std::error_code error;
  const auto status = std::filesystem::status(path, error);
  if (error || !std::filesystem::is_regular_file(status))
    return std::nullopt;
#ifndef _WIN32
  constexpr auto executable_bits = std::filesystem::perms::owner_exec |
                                   std::filesystem::perms::group_exec |
                                   std::filesystem::perms::others_exec;
  if ((status.permissions() & executable_bits) == std::filesystem::perms::none)
    return std::nullopt;
#endif

  auto canonical = std::filesystem::weakly_canonical(path, error);
  if (!error)
    return canonical;

  error.clear();
  auto absolute = std::filesystem::absolute(path, error);
  if (!error)
    return absolute;
  return path;
}

static std::optional<std::filesystem::path>
find_executable_on_path(const std::filesystem::path &name) {
  const char *search_path = std::getenv("PATH");
  if (!search_path || name.empty() || name.has_parent_path())
    return std::nullopt;

#ifdef _WIN32
  constexpr char separator = ';';
#else
  constexpr char separator = ':';
#endif
  std::istringstream entries(search_path);
  std::string entry;
  while (std::getline(entries, entry, separator)) {
    const auto directory = entry.empty() ? std::filesystem::path(".")
                                         : std::filesystem::path(entry);
    auto candidate = directory / name;
    if (auto resolved = existing_executable_path(candidate))
      return resolved;
#ifdef _WIN32
    if (!candidate.has_extension()) {
      candidate += ".exe";
      if (auto resolved = existing_executable_path(candidate))
        return resolved;
    }
#endif
  }
  return std::nullopt;
}

static std::optional<std::filesystem::path>
resolve_executable_path(const char *invocation) {
#if defined(__linux__)
  std::error_code proc_error;
  auto proc_path = std::filesystem::read_symlink("/proc/self/exe", proc_error);
  if (!proc_error && !proc_path.empty())
    return existing_executable_path(proc_path);
#elif defined(__APPLE__)
  uint32_t path_size = 0;
  if (_NSGetExecutablePath(nullptr, &path_size) == -1 && path_size > 0) {
    std::vector<char> path_buffer(path_size);
    if (_NSGetExecutablePath(path_buffer.data(), &path_size) == 0) {
      if (auto resolved = existing_executable_path(path_buffer.data()))
        return resolved;
    }
  }
#endif

  std::filesystem::path invoked(invocation ? invocation : "");
  if (invoked.has_parent_path()) {
    if (auto resolved = existing_executable_path(invoked))
      return resolved;
    return std::nullopt;
  }
  return find_executable_on_path(invoked);
}

static std::vector<std::filesystem::path>
native_runtime_archive_candidates(const char *compiler_invocation) {
#ifdef _WIN32
  const std::vector<const char *> archive_names = {"nil.lib",
                                                   "libnil.a"};
#else
  const std::vector<const char *> archive_names = {"libnil.a",
                                                   "nil.lib"};
#endif
  std::vector<std::filesystem::path> candidates;
  const auto compiler_path = resolve_executable_path(compiler_invocation);
  if (!compiler_path)
    return candidates;

  const auto compiler_directory = compiler_path->parent_path();
  // Packaged SDK tools live at the SDK root. For a bin-based install/build,
  // also accept the prefix's sealed nillib path and CMake's sibling lib output,
  // including the configuration subdirectory used by multi-config builds.
  for (const char *archive_name : archive_names) {
    candidates.push_back(compiler_directory / archive_name);
    candidates.push_back(compiler_directory / "nillib" / "native" /
                         archive_name);
    if (compiler_directory.filename() == "bin") {
      const std::filesystem::path configured_libdir = NY_NATIVE_INSTALL_LIBDIR;
      candidates.push_back(compiler_directory.parent_path() / "nillib" /
                           "native" / archive_name);
      candidates.push_back(configured_libdir.is_absolute()
                               ? configured_libdir / archive_name
                               : compiler_directory.parent_path() /
                                     configured_libdir / archive_name);
      candidates.push_back(compiler_directory.parent_path() / "lib" /
                           archive_name);
    } else if (compiler_directory.parent_path().filename() == "bin") {
      const auto build_root = compiler_directory.parent_path().parent_path();
      candidates.push_back(build_root / "nillib" / "native" / archive_name);
      candidates.push_back(build_root / "lib" / compiler_directory.filename() /
                           archive_name);
    }
  }
  return candidates;
}

static std::optional<std::filesystem::path>
find_native_runtime_archive(const char *compiler_invocation) {
  for (const auto &candidate :
       native_runtime_archive_candidates(compiler_invocation)) {
    std::error_code error;
    if (std::filesystem::is_regular_file(candidate, error) && !error) {
      const auto canonical =
          std::filesystem::weakly_canonical(candidate, error);
      return error ? candidate : canonical;
    }
  }
  return std::nullopt;
}

class remove_directory_on_exit {
public:
  explicit remove_directory_on_exit(std::filesystem::path path)
      : path_(std::move(path)) {}
  remove_directory_on_exit(const remove_directory_on_exit &) = delete;
  remove_directory_on_exit &
  operator=(const remove_directory_on_exit &) = delete;
  ~remove_directory_on_exit() {
    if (!path_.empty()) {
      std::error_code ignored;
      std::filesystem::remove_all(path_, ignored);
    }
  }

private:
  std::filesystem::path path_;
};

static std::optional<std::filesystem::path>
create_private_staging_directory(const std::filesystem::path &output,
                                 const std::string &purpose,
                                 std::error_code &error) {
  auto parent = output.parent_path();
  if (parent.empty())
    parent = ".";

  try {
    std::random_device random_source;
    for (unsigned attempt = 0; attempt < 128; ++attempt) {
      std::ostringstream suffix;
      suffix << '.' << purpose << '-';
      for (unsigned word = 0; word < 4; ++word) {
        suffix << std::hex << std::setfill('0') << std::setw(8)
               << static_cast<uint32_t>(random_source());
      }
      const auto candidate = parent / suffix.str();

#ifdef _WIN32
      if (nil::detail::create_owner_only_directory(candidate, error)) {
        error.clear();
        return candidate;
      }
      const auto native_error = static_cast<DWORD>(error.value());
      if (native_error == ERROR_ALREADY_EXISTS ||
          native_error == ERROR_FILE_EXISTS)
        continue;
      error = std::error_code(static_cast<int>(native_error),
                              std::system_category());
      return std::nullopt;
#else
      // mkdir is the reservation boundary: it cannot follow or replace a
      // pre-planted symlink. The requested mode can only be narrowed by umask,
      // so no broader-access window exists; replace the permissions immediately
      // afterward to keep the workspace usable and exactly 0700 even under a
      // restrictive caller umask.
      if (::mkdir(candidate.c_str(), S_IRWXU) == 0) {
        std::error_code permission_error;
        std::filesystem::permissions(
            candidate, std::filesystem::perms::owner_all,
            std::filesystem::perm_options::replace, permission_error);
        std::error_code status_error;
        const auto status =
            std::filesystem::symlink_status(candidate, status_error);
        constexpr auto permission_mask = std::filesystem::perms::all;
        if (permission_error || status_error ||
            !std::filesystem::is_directory(status) ||
            (status.permissions() & permission_mask) !=
                std::filesystem::perms::owner_all) {
          error =
              permission_error
                  ? permission_error
                  : (status_error
                         ? status_error
                         : std::make_error_code(std::errc::permission_denied));
          std::error_code cleanup_error;
          std::filesystem::remove(candidate, cleanup_error);
          return std::nullopt;
        }
        error.clear();
        return candidate;
      }
      if (errno == EEXIST)
        continue;
      error = std::error_code(errno, std::generic_category());
      return std::nullopt;
#endif
    }
  } catch (const std::exception &) {
    error = std::make_error_code(std::errc::io_error);
    return std::nullopt;
  }

  error = std::make_error_code(std::errc::file_exists);
  return std::nullopt;
}

static bool ensure_staged_regular_file_permissions(
    const std::filesystem::path &path,
    std::filesystem::perms required_owner_permissions, std::error_code &error) {
  const auto before = std::filesystem::symlink_status(path, error);
  if (error || !std::filesystem::is_regular_file(before)) {
    if (!error)
      error = std::make_error_code(std::errc::invalid_argument);
    return false;
  }
#ifndef _WIN32
  // File creation is subject to the caller's umask. Add back only the owner
  // permissions required by the next private-staging operation; never broaden
  // group or other access beyond what the creator selected.
  std::filesystem::permissions(path, required_owner_permissions,
                               std::filesystem::perm_options::add, error);
  if (error)
    return false;
  const auto after = std::filesystem::symlink_status(path, error);
  if (error || !std::filesystem::is_regular_file(after) ||
      (after.permissions() & required_owner_permissions) !=
          required_owner_permissions) {
    if (!error)
      error = std::make_error_code(std::errc::permission_denied);
    return false;
  }
#else
  (void)required_owner_permissions;
  if (!nil::detail::secure_owner_only_file(path, error)) return false;
#endif
  error.clear();
  return true;
}

static void write_u64_little_endian(std::ostream &out, uint64_t value) {
  char bytes[8];
  for (unsigned index = 0; index < 8; ++index)
    bytes[index] = static_cast<char>((value >> (index * 8)) & 0xffu);
  out.write(bytes, sizeof(bytes));
}

#ifndef _WIN32
static std::string quote_posix_shell_argument(const std::string &argument) {
  std::string quoted("'");
  for (const char character : argument) {
    if (character == '\'')
      quoted += "'\\''";
    else
      quoted += character;
  }
  quoted += '\'';
  return quoted;
}
#endif

static void print_usage(std::ostream &out = std::cerr) {
  out << "Usage:\n"
      << "  nilcompiler [options] -o <output> <source> [<source> ...]\n"
      << "  nilcompiler [options] <source> [<source> ...] out.nil\n"
      << "  Sources: Ny (.ny), Matrix (.matrix, .mat), Hivemind (.hvb binary)\n"
      << "  nilcompiler --analyze [--source-stdin | --workspace-stdin] [-I <root>] <source>\n"
      << "              Hivemind accepts raw --source-stdin and reports zero-based byte offsets.\n"
      << "              Workspace overlays and editor queries require text sources.\n"
      << "              [--semantic-index]  Include checked source bindings for editor navigation\n"
      << "              [--proof-record]    Include replayable obligations for checked disk sources (requires proofs)\n"
      << "              [--completion-at <byte-offset>]  Query visible values at an identifier\n"
      << "              [--signature-at <byte-offset>]   Query a resolved call signature\n"
      << "              [--reflection-primary]  Reflect only the input source unit, checking all imports\n"
      << "              [--emit-reflection <analysis_snapshot.ny>]\n"
      << "              [--disable-rule <code>] [--warnings-as-errors]\n"
      << "  nilcompiler --list-analysis-rules  List built-in analyzer rules as JSON\n"
      << "  nilcompiler --test-list [options] <source> [...]\n"
      << "              Discover checked tests as JSON without executing user code\n"
      << "  nilcompiler --to-nildata <input.json>\n"
      << "  nilcompiler --to-json <input.nildata>\n"
      << "  nilcompiler --import-nydata <legacy.nydata>\n"
      << "  nilcompiler --import-nydata-compiler <legacy.nydata>\n"
      << "\nOptions:\n"
      << "  -o, --out, --output <path>     Set the output path\n"
      << "  --test                         Build an isolated-test entry point; run with one test ID\n"
      << "  --test-list                    List checked tests; no output artifact or execution\n"
      << "  --bundle[=true]                Bundle NIL with nilinterpreter "
         "(default)\n"
      << "  --no-bundle, --bundle=false    Emit a standalone NIL file\n"
      << "  --interpreter PATH            Select the interpreter embedded in a bundle\n"
      << "  --bundle-strict-bounds        Embed strict array bounds in a bundled app\n"
      << "  --emit-binary-nil              Emit binary rather than textual "
         "NIL\n"
      << "  --emit-library                 Emit a self-contained NIL library "
         "(v2, or v4 with classes)\n"
      << "  --native                       Compile through the optional LLVM "
         "backend\n"
      << "  --embed-context                Embed annotated context in native ELF/PE/Mach-O output\n"
      << "  --no-context-registration      Retain annotations without generated AI runtime registration\n"
      << "  --debug-info                   Retain source paths and lexical locals in NIL\n"
      << "  --inspect-context <artifact>   Print context JSON from NIL or ELF/PE/Mach-O; no execution\n"
      << "  --jit                          Execute through LLVM JIT (requires "
         "--native)\n"
      << "  -- [args...]                   Pass remaining arguments to a "
         "native JIT program\n"
      << "  --unmanaged                    Use manual memory mode for native "
         "codegen\n"
      << "  -l, --link <path>              Link/load a native library "
         "(repeatable)\n"
      << "  --no-stdlib                    Compile without standard-library "
         "lookup\n"
      << "  -I, --sdk, --sdk-path <path>   Add an SDK/standard-library search "
         "root\n"
      << "  --print-target                 Show the compiler platform/architecture and exit\n"
      << "  --cfg-target=OS/ARCH           Select source branches for analysis or loose NIL\n"
      << "  --cfg-feature=NAME             Enable a named source feature (repeatable)\n"
      << "  --no-typecheck                 Continue after type errors unless proof or feature checks are required\n"
      << "  --to-nildata <path>            Convert strict JSON to NILData 1 on stdout\n"
      << "  --to-json <path>               Convert NILData 1 to strict JSON on stdout\n"
      << "  --import-nydata <path>         Import the legacy library format as NILData 1\n"
      << "  --import-nydata-compiler <path> Import legacy compiler member blocks as NILData 1\n"
      << "  -v, -vv, -vvv                  Increase diagnostic verbosity\n"
      << "  -q, --quiet                    Show errors only\n"
      << "  --version                      Show the compiler version\n"
      << "  -h, --help                     Show this help\n"
      << "\nLanguage features for compilation and --analyze (enabled by default, last setting wins):\n"
      << "  --branch-ownership, --no-branch-ownership  Track ownership across branch exits\n"
      << "  --associated-types, --no-associated-types  Allow trait type declarations and bindings\n"
      << "  --trait-defaults, --no-trait-defaults      Allow default trait method bodies\n"
      << "  --effects, --no-effects                    Allow checked scalar effect limits\n"
      << "  --proofs, --no-proofs                      Allow checked proof obligations\n"
      << "  --pattern-loops, --no-pattern-loops        Allow pattern matching in loops\n"
      << "\nBy default, a non-native build creates a bundled executable; an "
         "output\n"
      << "ending in .nil loses that extension. Use --no-bundle to retain "
         "NIL.\n";
}

#ifdef _WIN32
// Find Visual Studio link.exe and library paths.
static std::pair<std::string, std::string> find_vs_linker(const std::string &target) {
  namespace fs = std::filesystem;
  const auto toolset = [&](const fs::path &version, const fs::path &preferred_host = {})
      -> std::pair<std::string, std::string> {
    const auto libraries = version / "lib" / target;
    std::error_code error;
    if (!fs::is_directory(libraries, error)) return {};
    const auto linker_at = [&](const fs::path &host) {
      return existing_executable_path(version / "bin" / host / target / "link.exe");
    };
    auto linker = preferred_host.empty() ? std::nullopt : linker_at(preferred_host);
    for (const auto host : ny::windows_compiler_target.hosts) {
      if (linker) break;
      if (!host.empty()) linker = linker_at(std::string(host));
    }
    if (!linker) return {};
    return {linker->u8string(), libraries.u8string()};
  };

  // Prefer the toolchain used to build this compiler, including BuildTools
  // and custom installation roots. Keep its host preference, but always
  // select bin/Host*/<target> and lib/<target> from the same MSVC version.
  const auto configured = std::filesystem::u8path(NIL_NATIVE_LINKER_DRIVER);
  const auto compiler = configured.has_parent_path()
                            ? existing_executable_path(configured)
                            : find_executable_on_path(configured);
  if (compiler) {
    auto filename = compiler->filename().u8string();
    std::transform(filename.begin(), filename.end(), filename.begin(),
                   [](unsigned char ch) { return static_cast<char>(std::tolower(ch)); });
    if (filename == "cl.exe") {
      const auto host = compiler->parent_path().parent_path();
      auto paths = toolset(host.parent_path().parent_path(), host.filename());
      if (!paths.first.empty()) return paths;
    }
  }
  // Common Visual Studio installation paths
  std::vector<std::string> search_paths = {
      "C:/Program Files/Microsoft Visual Studio/18/BuildTools/VC/Tools/MSVC",
      "C:/Program Files/Microsoft Visual Studio/18/Community/VC/Tools/MSVC",
      "C:/Program Files/Microsoft Visual Studio/2022/BuildTools/VC/Tools/MSVC",
      "C:/Program Files (x86)/Microsoft Visual Studio/2022/BuildTools/VC/Tools/MSVC",
      "C:/Program Files/Microsoft Visual Studio/2022/Community/VC/Tools/MSVC",
      "C:/Program Files/Microsoft Visual "
      "Studio/2022/Professional/VC/Tools/MSVC",
      "C:/Program Files/Microsoft Visual Studio/2022/Enterprise/VC/Tools/MSVC",
      "C:/Program Files (x86)/Microsoft Visual "
      "Studio/2019/Community/VC/Tools/MSVC",
      "C:/Program Files (x86)/Microsoft Visual "
      "Studio/2019/Professional/VC/Tools/MSVC",
      "C:/Program Files (x86)/Microsoft Visual "
      "Studio/2019/Enterprise/VC/Tools/MSVC",
      "C:/Program Files (x86)/Microsoft Visual Studio/2019/BuildTools/VC/Tools/MSVC",
  };

  for (const auto &base_path : search_paths) {
    try {
      if (std::filesystem::exists(base_path)) {
        // Find the highest version number subdirectory
        std::string best_version;
        std::pair<std::string, std::string> best;
        for (const auto &entry :
             std::filesystem::directory_iterator(base_path)) {
          if (entry.is_directory()) {
            const auto version = entry.path().filename().u8string();
            if (version <= best_version) continue;
            auto paths = toolset(entry.path());
            if (!paths.first.empty()) {
              best_version = version;
              best = std::move(paths);
            }
          }
        }
        if (!best.first.empty()) return best;
      }
    } catch (...) {
      continue;
    }
  }
  return {"", ""};
}

// Find Windows SDK library paths (um and ucrt)
static std::pair<std::string, std::string> find_windows_sdk_lib(const std::string &target) {
  std::vector<std::string> sdk_paths = {
      "C:/Program Files (x86)/Windows Kits/10/Lib",
  };

  for (const auto &sdk_base : sdk_paths) {
    try {
      if (std::filesystem::exists(sdk_base)) {
        // Find the highest version
        std::string best_version;
        std::string best_um_path;
        std::string best_ucrt_path;
        for (const auto &entry :
             std::filesystem::directory_iterator(sdk_base)) {
          if (entry.is_directory()) {
            const auto version = entry.path().filename().u8string();
            const auto um_path = entry.path() / "um" / target;
            const auto ucrt_path = entry.path() / "ucrt" / target;
            if (std::filesystem::is_directory(um_path) &&
                std::filesystem::is_directory(ucrt_path)) {
              if (best_version.empty() || version > best_version) {
                best_version = version;
                best_um_path = um_path.u8string();
                best_ucrt_path = ucrt_path.u8string();
              }
            }
          }
        }
        if (!best_um_path.empty()) {
          return {best_um_path, best_ucrt_path};
        }
      }
    } catch (...) {
      continue;
    }
  }
  return {"", ""};
}

struct windows_native_toolchain {
  std::string linker;
  std::vector<std::string> library_paths;
};

static std::optional<windows_native_toolchain> select_windows_native_toolchain() {
  const std::string target(ny::windows_compiler_target.directory);
  if (target.empty()) return std::nullopt;
  auto [linker, msvc_libraries] = find_vs_linker(target);
  auto [sdk_libraries, ucrt_libraries] = find_windows_sdk_lib(target);
  if (linker.empty() || msvc_libraries.empty() || sdk_libraries.empty() ||
      ucrt_libraries.empty())
    return std::nullopt;
  return windows_native_toolchain{
      std::move(linker), {std::move(msvc_libraries), std::move(sdk_libraries),
                          std::move(ucrt_libraries)}};
}

#endif

static std::string find_module_name(const std::shared_ptr<ny::ast_program> &p,
                                    const std::string &fallback_path) {
  // Search AST for a module declaration
  for (const auto &d : p->declarations) {
    if (!d)
      continue;
    if (d->kind == ny::ast_node_kind::module_decl_node) {
      auto mod = std::dynamic_pointer_cast<ny::ast_module_decl>(d);
      if (mod && !mod->name.empty()) {
        return mod->name;
      }
    }
  }
  // Derive a fallback module name from the filename
  try {
    std::filesystem::path fp(fallback_path);
    return fp.stem().string();
  } catch (...) {
    // As a last resort, return the whole fallback path
    return fallback_path;
  }
}

static std::optional<std::string> declaration_import_path(const ny::ast_decl &declaration) {
  if (declaration.kind == ny::ast_node_kind::import_decl_node)
    return static_cast<const ny::ast_import_decl &>(declaration).module_path;
  if (declaration.kind == ny::ast_node_kind::namespace_alias_decl_node) {
    const auto &alias = static_cast<const ny::ast_namespace_alias_decl &>(declaration);
    if (alias.imports_target) return alias.target_module;
  }
  return std::nullopt;
}

static std::vector<std::string>
collect_import_paths(const std::shared_ptr<ny::ast_program> &p) {
  std::vector<std::string> out;
  for (const auto &d : p->declarations) {
    if (!d)
      continue;
    if (const auto path = declaration_import_path(*d); path && !path->empty())
      out.push_back(*path);
  }
  return out;
}

// Given a candidate import string like 'std::io::println', attempt to find the
// best matching module name in `modules`. Checks the full candidate and
// progressively strips trailing '::name' pieces until none remain.
// Short import aliases for common modules used by Gehenna
static const std::unordered_map<std::string, std::string> import_aliases = {
    {"console", "io::console"},
    {"mimic", "mimic"},
    {"engine_vulkan", "engine_vulkan"},
    {"engine_window", "engine_window"},
    {"engine_native", "engine_native"},
    {"math", "math"},
    {"voxel", "voxel"},
    {"agent", "agent"},
};

static std::optional<std::string>
resolve_import_to_known_module(const std::string &importpath,
                               const std::unordered_set<std::string> &modules) {

  // Check if this is a short alias first
  std::string resolved_path = importpath;
  auto alias_it = import_aliases.find(importpath);
  if (alias_it != import_aliases.end()) {
    resolved_path = alias_it->second;
  }

  // First: exact match
  if (modules.count(resolved_path))
    return resolved_path;

  // NOTE: Do NOT fall back to parent module names!
  // "aether::db" is NOT the same as "aether"
  // This was causing false dependency cycles
  return std::nullopt;
}

// Colour is only emitted when stderr is a terminal, so redirected output and
// test fixtures stay plain.
static bool ny_stderr_is_terminal() {
#if defined(_WIN32)
  return false;
#else
  return isatty(fileno(stderr)) != 0;
#endif
}

static bool is_matrix_source(const std::string &path) {
  const auto extension = ny::source_extension(path);
  return extension == ".matrix" || extension == ".mat";
}

static bool is_hive_source(const std::string &path) {
  return ny::source_extension(path) == ".hvb";
}

static int convert_nildata(const std::string &operation, const std::string &path) {
  try {
    const auto input = ny::detail::read_regular_file_bounded(path, nil::data::max_bytes);
    if (!input.ok) throw std::runtime_error(input.error);
    const std::string source(input.bytes.begin(), input.bytes.end());
    // Complete conversion before writing anything, including the final newline.
    std::string result;
    if (operation == "--to-nildata") result = nil::data::from_json(source);
    else if (operation == "--to-json") result = nil::data::to_json(source) + "\n";
    else result = nil::data::import_legacy(source, operation == "--import-nydata-compiler");
    std::cout << result;
    return 0;
  } catch (const std::exception &error) {
    std::cerr << "NILData: " << error.what() << "\n";
    return 1;
  }
}

// Check the actual launch target after specialization, test filtering and
// harness generation. Analysis and loose NIL may describe a library page.
static bool validate_bundle_entry(const ny::nil_module &module) {
  const ny::nil_function *entry = nullptr;
  for (const auto &function : module.functions) {
    if (function.name != "main") continue;
    if (entry) {
      std::cerr << "Error: bundled program has more than one 'main' entry point\n";
      return false;
    }
    entry = &function;
  }
  if (!entry) {
    std::cerr << "Error: bundled program has no 'main' entry point. "
                 "Use --no-bundle to emit a standalone NIL file.\n";
    return false;
  }
  if (!entry->params.empty()) {
    std::cerr << "Error: bundled entry function 'main' must declare 0 parameters, found "
              << entry->params.size() << "\n";
    return false;
  }
  return true;
}

static int compile_main(int argc, char *argv[], ny::analysis_session *analysis) {
  // Inspection is a separate, read-only command. Do not partially process a
  // compilation or accept extra output/execute options around its input.
  for (int i = 1; i < argc; ++i) {
    if (std::string(argv[i]) == "--") break;
    if (std::string(argv[i]) != "--inspect-context") continue;
    if (argc != 3 || i != 1) {
      std::cerr << "Error: use nilcompiler --inspect-context <artifact> alone\n";
      return 1;
    }
    try {
      const auto input = ny::detail::read_regular_file_bounded(
          argv[2], 512ULL * 1024ULL * 1024ULL);
      if (!input.ok) {
        std::cerr << "Error: cannot inspect context: " << input.error << '\n';
        return 1;
      }
      const auto context = ny::inspect_context_artifact(input.bytes);
      std::cout << context;
      return 0;
    } catch (const std::exception &error) {
      std::cerr << "Error: cannot inspect context: " << error.what() << '\n';
      return 1;
    }
  }
  // CLI arg parsing
  std::vector<std::string> input_paths;
  std::string output_path;
  std::vector<std::string> sdk_include_paths; // User-specified SDK paths
  bool emit_binary_nil = false;
  bool emit_library = false;
  bool compile_tests = false;
  bool list_tests = false;
  bool use_native = false;
  bool use_jit = false;
  bool no_stdlib = false;
  bool skip_typecheck = false;
  ny::compiler_features features;
  std::optional<ny::source_target> cfg_target;
  bool unmanaged = false;
  bool embed_context = false;
  bool no_context_registration = false;
  bool source_debug = false;
  bool bundle_output = true;
  bool explicit_bundle_option = false;
  std::optional<std::string> bundle_interpreter;
  bool bundle_strict_bounds = false;
  bool has_program_argument_boundary = false;
  std::vector<std::string> program_args;
  std::vector<std::string> link_libraries;
  g_verbosity_level = 1; // Default: normal (errors + warnings + success)

  for (int i = 1; i < argc; ++i) {
    std::string a(argv[i]);
    if (a == "--") {
      has_program_argument_boundary = true;
      while (++i < argc)
        program_args.emplace_back(argv[i]);
      break;
    } else if (a == "-h" || a == "--help") {
      print_usage(std::cout);
      return 0;
    } else if (a == "--version") {
      std::cout << "nilcompiler " << NIL_VERSION << "\n";
      return 0;
    } else if (a == "--to-nydata") {
      std::cerr << "--to-nydata is retired: use --to-nildata for NILData 1; "
                   "use --import-nydata or --import-nydata-compiler to migrate legacy files.\n";
      return 1;
    } else if (a == "--to-nildata" || a == "--to-json" ||
               a == "--import-nydata" || a == "--import-nydata-compiler") {
      if (i != 1 || argc != 3) {
        std::cerr << a << " requires exactly one input path and no compilation options\n";
        return 1;
      }
      return convert_nildata(a, argv[++i]);
    } else if (a == "-o" || a == "--out" || a == "--output") {
      if (i + 1 >= argc) {
        std::cerr << "Missing output path after " << a << "\n";
        print_usage();
        return 1;
      }
      output_path = argv[++i];
    } else if (a == "-I" || a == "--sdk" || a == "--sdk-path") {
      if (i + 1 >= argc) {
        std::cerr << "Missing SDK path after " << a << "\n";
        print_usage();
        return 1;
      }
      sdk_include_paths.push_back(argv[++i]);
    } else if (a == "--emit-binary-nil" || a == "--emit-binary-mil") {
      // --emit-binary-mil is retained as a compatibility spelling.
      emit_binary_nil = true;
    } else if (a == "--emit-library") {
      emit_library = true;
    } else if (a == "--test" || a == "--test-list") {
      if (compile_tests || list_tests) {
        std::cerr << "Error: provide exactly one of --test or --test-list, once\n";
        return 1;
      }
      compile_tests = a == "--test";
      list_tests = a == "--test-list";
    } else if (a == "--native") {
      use_native = true;
    } else if (a == "--debug-info") {
      source_debug = true;
    } else if (a == "--embed-context") {
      if (embed_context) {
        std::cerr << "Error: --embed-context was provided more than once\n";
        return 1;
      }
      embed_context = true;
    } else if (a == "--no-context-registration") {
      if (no_context_registration) {
        std::cerr << "Error: --no-context-registration was provided more than once\n";
        return 1;
      }
      no_context_registration = true;
    } else if (a == "--jit") {
      use_jit = true;
    } else if (a == "--no-bundle" || a == "--bundle=false") {
      explicit_bundle_option = true;
      bundle_output = false; // Produce a separate .nil file
    } else if (a == "--bundle" || a == "--bundle=true") {
      explicit_bundle_option = true;
      bundle_output = true; // Explicit enable (already default)
    } else if (a == "--interpreter") {
      if (bundle_interpreter || i + 1 >= argc || std::string(argv[i + 1]).empty()) {
        std::cerr << "Error: --interpreter requires exactly one nonempty path or command\n";
        return 1;
      }
      bundle_interpreter = argv[++i];
    } else if (a == "--bundle-strict-bounds") {
      if (bundle_strict_bounds) {
        std::cerr << "Error: --bundle-strict-bounds was provided more than once\n";
        return 1;
      }
      bundle_strict_bounds = true;
    } else if (a == "-l" || a == "--link") {
      if (i + 1 >= argc) {
        std::cerr << "Missing library path after " << a << "\n";
        print_usage();
        return 1;
      }
      link_libraries.push_back(argv[++i]);
    } else if (a == "--no-stdlib") {
      no_stdlib = true;
    } else if (a == "--no-typecheck") {
      skip_typecheck = true;
    } else if (a == "--print-target") {
      if (argc != 2) {
        std::cerr << "Error: --print-target must be used alone\n";
        return 1;
      }
      std::cout << ny::compiler_target.platform << '/' << ny::compiler_target.arch << '\n';
      return 0;
    } else if (a.rfind("--cfg-target=", 0) == 0) {
      if (cfg_target || !(cfg_target = ny::parse_source_target(a.substr(13)))) {
        std::cerr << "Error: supply one --cfg-target=OS/ARCH, for example macos/arm64\n";
        return 1;
      }
    } else if (ny::parse_compiler_feature(a, features)) {
      continue;
    } else if (a == "--unmanaged") {
      unmanaged = true;
    } else if (a == "-v") {
      g_verbosity_level = 2; // Verbose
    } else if (a == "-vv") {
      g_verbosity_level = 3; // Debug
    } else if (a == "-vvv") {
      g_verbosity_level = 3; // Max debug (same as -vv)
    } else if (a == "-q" || a == "--quiet") {
      g_verbosity_level = 0; // Silent (errors only)
    } else if (!a.empty() && a.front() == '-') {
      std::cerr << "Error: unknown option: " << a << "\n";
      return 1;
    } else {
      input_paths.emplace_back(a);
    }
  }

  if (cfg_target && (bundle_output || use_native || use_jit || emit_library || compile_tests || list_tests)) {
    std::cerr << "Error: --cfg-target requires --analyze or executable NIL with --no-bundle\n";
    return 1;
  }

  if (output_path.empty() && !list_tests) {
    if (!input_paths.empty()) {
      const std::string &last = input_paths.back();
      if (last.size() >= 4 && last.substr(last.size() - 4) == ".nil") {
        output_path = last;
        input_paths.pop_back();
      }
    }
  }

  if ((compile_tests || list_tests) && (skip_typecheck || emit_library || analysis)) {
    std::cerr << "Error: --test and --test-list require full type checking and cannot be combined with --no-typecheck, --emit-library, or --analyze\n";
    return 1;
  }
  if (list_tests && (!output_path.empty() || use_native || use_jit || emit_binary_nil ||
                     unmanaged || embed_context || source_debug ||
                     no_context_registration || explicit_bundle_option ||
                     bundle_interpreter || bundle_strict_bounds ||
                     !link_libraries.empty() || has_program_argument_boundary)) {
    std::cerr << "Error: --test-list is discovery only; output, backend, execution, linking, and artifact options are not accepted\n";
    return 1;
  }
  if (list_tests) g_verbosity_level = 0; // stdout is exclusively the manifest.

  if ((bundle_interpreter || bundle_strict_bounds) &&
      (!bundle_output || use_native || use_jit || emit_library || analysis || list_tests)) {
    std::cerr << "Error: --interpreter and --bundle-strict-bounds require bundled executable output\n";
    return 1;
  }

  if (input_paths.empty() || (output_path.empty() && !list_tests)) {
    std::cerr
        << "Error: Must provide at least one input file and an output file\n";
    print_usage();
    return 1;
  }

  if (use_jit && !use_native) {
    std::cerr << "Error: --jit requires --native\n";
    return 1;
  }
  if (embed_context && (!use_native || use_jit)) {
    std::cerr << "Error: --embed-context requires native file output, not NIL, bundles or JIT\n";
    return 1;
  }
  if (no_context_registration && emit_library) {
    std::cerr << "Error: --no-context-registration applies to executable compilation, not source-bearing NIL libraries\n";
    return 1;
  }
  if (source_debug && (use_native || emit_library)) {
    std::cerr << "Error: --debug-info currently requires executable NIL output; native DWARF and library debug capsules are unavailable\n";
    return 1;
  }
  if (has_program_argument_boundary && (!use_native || !use_jit)) {
    std::cerr << "Error: program arguments after -- require --native --jit\n";
    return 1;
  }
  if (emit_library && (!emit_binary_nil || bundle_output || use_native)) {
    std::cerr << "Error: --emit-library requires --emit-binary-nil and "
                 "--no-bundle, and cannot be combined with --native\n";
    return 1;
  }

  // ... (existing parsing logic)

  // Discover the canonical standard-library root for explicit imports. The
  // current library does not yet have a stable implicit prelude, so no source
  // files are injected into every compilation.
  std::filesystem::path sdk_stdlib;
  std::filesystem::path sdk_nillib;
  if (!no_stdlib) {
    std::vector<std::filesystem::path> candidates;

    const char *configured_stdlib = std::getenv("NIL_STDLIB_PATH");
    if (!configured_stdlib || *configured_stdlib == '\0')
      configured_stdlib = std::getenv("NY_STDLIB_PATH"); // Legacy environment.
    if (configured_stdlib && *configured_stdlib != '\0')
      candidates.emplace_back(configured_stdlib);

    // A user may pass the library source root directly or an SDK/repository
    // root containing it.
    for (const auto &p : sdk_include_paths) {
      candidates.push_back(p);
      candidates.push_back(std::filesystem::path(p) / "nilstd");
      candidates.push_back(std::filesystem::path(p) / "share/nil/stdlib");
      candidates.push_back(std::filesystem::path(p) / "share/ny/stdlib");
      candidates.push_back(std::filesystem::path(p) / "nilstd/src");
    }

    const auto compiler_path = resolve_executable_path(argv[0]);
    if (compiler_path) {
      const auto exe_path = compiler_path->parent_path();
      // Canonical SDK layout: <sdk>/nilcompiler beside <sdk>/nilstd.
      candidates.push_back(exe_path / "nilstd");
      // Compatibility with conventional CMake installs that keep tools in
      // <prefix>/bin and with SDKs created before the root-tool layout.
      candidates.push_back(exe_path.parent_path() / "nilstd");
      candidates.push_back(exe_path.parent_path() / "share/nil/stdlib");
      candidates.push_back(exe_path.parent_path() / "share/ny/stdlib");
      // Development layout when invoked from a component build directory.
      candidates.push_back(exe_path.parent_path() / "nilstd/src");
    }
    candidates.push_back(std::filesystem::current_path() / "nilstd/src");

    for (const auto &cand : candidates) {
      std::error_code candidate_ec;
      if (std::filesystem::is_directory(cand, candidate_ec) &&
          // The framework repository itself has a Ny frontend directory.
          // Only the historical ny/lang namespace tree identifies a legacy
          // source SDK; a bare ny/ must not hide a later nilstd/src candidate.
          (std::filesystem::is_directory(cand / "ny/lang", candidate_ec) ||
           std::filesystem::is_regular_file(cand / "prelude.ny", candidate_ec))) {
        sdk_stdlib = std::filesystem::weakly_canonical(cand, candidate_ec);
        if (candidate_ec)
          sdk_stdlib = cand;
        break;
      }
    }

    std::vector<std::filesystem::path> library_candidates;
    const char *configured_library = std::getenv("NIL_LIBRARY_PATH");
    if (!configured_library || *configured_library == '\0')
      configured_library = std::getenv("NY_LIBRARY_PATH"); // Legacy environment.
    if (configured_library && *configured_library != '\0')
      library_candidates.emplace_back(configured_library);
    for (const auto &p : sdk_include_paths) {
      library_candidates.emplace_back(p);
      library_candidates.push_back(std::filesystem::path(p) / "nillib");
    }
    if (const auto compiler_path = resolve_executable_path(argv[0])) {
      const auto executable_directory = compiler_path->parent_path();
      library_candidates.push_back(executable_directory / "nillib");
      library_candidates.push_back(executable_directory.parent_path() /
                                   "nillib");
    }
    for (const auto &candidate : library_candidates) {
      std::error_code candidate_error;
      if (std::filesystem::is_directory(candidate, candidate_error) &&
          (candidate.filename() == "nillib" ||
           std::filesystem::is_directory(candidate / "ny/lang", candidate_error) ||
           std::filesystem::is_regular_file(candidate / "prelude.nil",
                                            candidate_error))) {
        sdk_nillib =
            std::filesystem::weakly_canonical(candidate, candidate_error);
        if (candidate_error)
          sdk_nillib = candidate;
        break;
      }
    }
  }

  // Parse all files: store their AST and metadata
  struct unit {
    std::string path;
    std::string source;
    std::shared_ptr<ny::ast_program> program;
    std::string module_name;
    std::vector<std::string> imports;
    std::vector<ny::nil_embedded_source> fragments;
    bool primary = false;
    bool original_spans_available = true;
  };

  std::vector<unit> units;
  std::unordered_set<std::string> parsed_paths;
  std::vector<std::string> worklist = input_paths;
  std::unordered_set<std::string> primary_paths;
  for (const auto &input : input_paths) {
    std::error_code primary_error;
    auto canonical = std::filesystem::canonical(input, primary_error);
    primary_paths.insert(primary_error ? input : canonical.string());
  }
  std::unordered_map<std::string, std::string> embedded_sources;
  std::unordered_map<std::string, std::string> embedded_roots;
  std::unordered_set<std::string> inline_paths;
  hive::inline_origins inline_origins;
  std::unordered_set<std::string> loaded_libraries;
  std::unordered_set<std::string> resolved_import_paths;
  // A compilation keeps the first source selected for each exact import.
  // Failures and binary-library resolution retain their existing probe/load
  // behavior; source identities are still checked when read and reported.
  std::unordered_map<std::string, std::string> resolved_source_imports;
  bool import_resolution_failed = false;

  const auto append_unique_root = [](std::vector<std::filesystem::path> &roots,
                                     const std::filesystem::path &candidate) {
    // Compare the supplied spelling only: canonicalizing or folding '..'
    // here could change symlink traversal and search precedence.
    const auto found = std::find_if(roots.begin(), roots.end(), [&](const auto &root) {
      return root.native() == candidate.native();
    });
    if (found == roots.end()) roots.push_back(candidate);
  };

  auto resolve_to_path =
      [&](const std::string &import_path) -> std::optional<std::string> {
    if (const auto cached = resolved_source_imports.find(import_path);
        cached != resolved_source_imports.end())
      return cached->second;
    // Standard modules have neutral family directories; legacy namespace is an alias.
    std::string rel_slash = ny::standard_module_relative_path(import_path);
    for (size_t i = 0; i < rel_slash.length();) {
      if (rel_slash[i] == ':' && i + 1 < rel_slash.length() &&
          rel_slash[i + 1] == ':') {
        rel_slash[i] = '/';
        rel_slash.erase(i + 1, 1);
      } else if (rel_slash[i] == '.') {
        rel_slash[i] = '/';
        ++i;
      } else {
        ++i;
      }
    }

    // Dot-joined form is retained for older dot-directory source layouts.
    std::string rel_dot = import_path;
    for (size_t i = 0; i < rel_dot.length();) {
      if (rel_dot[i] == ':' && i + 1 < rel_dot.length() &&
          rel_dot[i + 1] == ':') {
        rel_dot[i] = '.';
        rel_dot.erase(i + 1, 1);
      } else {
        ++i;
      }
    }

    // A Matrix book IS a NIL module, so a book resolves from the include path
    // exactly as an Ny module does. Without the Matrix extensions here, an Ny
    // "import geo.point" resolved from -I while the identical Matrix "read
    // everything from geo.point" did not, and every page had to be named on
    // the command line. '.ny' stays first so an existing layout resolves
    // exactly as it did before.
    static const char *const source_extensions[] = {".ny", ".matrix", ".mat", ".hvb"};
    // Matrix joins words in a name with '-', and a book path carries that
    // spelling: 'oculus.window.geometry.rectangle-ext' is a NIL module named
    // '...::rectangle_ext', because NIL identifiers admit no hyphen. The file
    // on disk keeps the spelling the author wrote, so a lookup built from the
    // module name must try the hyphenated form too or it searches for a file
    // nobody would name.
    const auto hyphenated = [](std::string text) {
      std::replace(text.begin(), text.end(), '_', '-');
      return text;
    };
    std::vector<std::string> candidates;
    const auto add_forms = [&](const std::string &stem) {
      for (const char *extension : source_extensions) {
        candidates.push_back(stem + extension);
        candidates.push_back(stem + "/package" + extension);
        candidates.push_back(stem + "/main" + extension);
      }
    };
    // Slash-form candidates (classic layout: nyhttp/server.ny)
    add_forms(rel_slash);
    const auto canonical_import = ny::canonical_std_namespace(import_path);
    if (canonical_import.rfind("nil::std::", 0) == 0 || canonical_import.rfind("nil.std.", 0) == 0) {
      add_forms("ny/lang/" + rel_slash);
      add_forms("nil/std/" + rel_slash);
    }
    if (hyphenated(rel_slash) != rel_slash)
      add_forms(hyphenated(rel_slash));
    // Dot-form candidates (new layout: ny.lang.core/package.ny)
    if (rel_dot != rel_slash) {
      add_forms(rel_dot);
      if (hyphenated(rel_dot) != rel_dot)
        add_forms(hyphenated(rel_dot));
    }
    std::vector<std::filesystem::path> search_dirs = {
        std::filesystem::current_path()};
    for (const auto &p : sdk_include_paths) {
      append_unique_root(search_dirs, p);
    }
    if (!sdk_stdlib.empty()) {
      append_unique_root(search_dirs, sdk_stdlib);
    }

    for (const auto &dir : search_dirs) {
      for (const auto &cand : candidates) {
        std::filesystem::path p = dir / cand;
        if (analysis && analysis->workspace_stdin && analysis->workspace_source_exists(p.string())) {
          const auto resolved = ny::analysis_source_identity(p.string());
          resolved_import_paths.insert(import_path);
          resolved_source_imports.emplace(import_path, resolved);
          return resolved;
        }
        std::error_code status_error;
        if (std::filesystem::is_regular_file(p, status_error)) {
          std::error_code ec;
          auto canonical = std::filesystem::canonical(p, ec);
          const auto resolved = ec ? p.string() : canonical.string();
          resolved_import_paths.insert(import_path);
          resolved_source_imports.emplace(import_path, resolved);
          return resolved;
        }
      }
    }

    std::vector<std::string> binary_candidates;
    binary_candidates.push_back(rel_slash + ".nil");
    if (canonical_import.rfind("nil::std::", 0) == 0 || canonical_import.rfind("nil.std.", 0) == 0) {
      binary_candidates.push_back("ny/lang/" + rel_slash + ".nil");
      binary_candidates.push_back("ny/lang/" + rel_slash + "/package.nil");
    }
    binary_candidates.push_back(rel_slash + "/package.nil");
    binary_candidates.push_back(rel_slash + "/main.nil");
    if (rel_dot != rel_slash) {
      binary_candidates.push_back(rel_dot + ".nil");
      binary_candidates.push_back(rel_dot + "/package.nil");
      binary_candidates.push_back(rel_dot + "/main.nil");
    }

    std::vector<std::filesystem::path> binary_search_dirs;
    for (const auto &path : sdk_include_paths) {
      append_unique_root(binary_search_dirs, path);
      append_unique_root(binary_search_dirs, std::filesystem::path(path) / "nillib");
    }
    if (!sdk_nillib.empty())
      append_unique_root(binary_search_dirs, sdk_nillib);

    for (const auto &directory : binary_search_dirs) {
      for (const auto &candidate : binary_candidates) {
        const std::filesystem::path path = directory / candidate;
        std::error_code status_error;
        if (!std::filesystem::is_regular_file(path, status_error))
          continue;

        std::error_code canonical_error;
        const auto canonical =
            std::filesystem::canonical(path, canonical_error);
        const std::string library_key =
            canonical_error ? path.string() : canonical.string();
        resolved_import_paths.insert(import_path);
        if (!loaded_libraries.insert(library_key).second)
          return std::nullopt;
        if (analysis) analysis->semantic_binary_dependencies = true;

        std::ifstream library(path, std::ios::binary);
        if (!library) {
          std::cerr << "Error: cannot open NIL library: " << path << "\n";
          import_resolution_failed = true;
          return std::nullopt;
        }
        try {
          std::string library_digest;
          const auto metadata = ny::parseBinaryLibraryMetadata(library, analysis ? &library_digest : nullptr);
          if (analysis) analysis->record_dependency_digest(library_key, library_digest);
          const auto start = worklist.size();
          const auto root = "nillib://" + ny::canonical_std_namespace(metadata.module_name) + "/";
          for (const auto &source : metadata.sources) {
            const auto source_key = root + source.path;
            embedded_roots.emplace(source_key, root);
            auto inserted =
                embedded_sources.emplace(source_key, source.contents);
            if (!inserted.second && inserted.first->second != source.contents) {
              std::cerr << "Error: conflicting embedded source '" << source.path
                        << "' in NIL library " << path << "\n";
              import_resolution_failed = true;
              return std::nullopt;
            }
            if (inserted.second && !parsed_paths.count(source_key))
              worklist.push_back(source_key);
          }
          // Pop text pages before binary entries. Fragments consumed by a
          // directive must not also be compiled as standalone library pages.
          std::stable_partition(worklist.begin() + start, worklist.end(), is_hive_source);
        } catch (const std::exception &error) {
          std::cerr << "Error: invalid NIL library " << path << ": "
                    << error.what() << "\n";
          import_resolution_failed = true;
        }
        return std::nullopt;
      }
    }
    return std::nullopt;
  };

  while (!worklist.empty()) {
    std::string raw_p = worklist.back();
    worklist.pop_back();

    const auto embedded = embedded_sources.find(raw_p);
    std::error_code ec;
    std::string p = raw_p;
    if (embedded == embedded_sources.end()) {
      const auto canonical = std::filesystem::canonical(raw_p, ec);
      if (!ec)
        p = canonical.string();
    }

    if (inline_paths.count(p)) {
      if (embedded != embedded_sources.end()) continue;
      hive::include_error(analysis, p, 0, "inline hive source also used as a standalone page");
      return 1;
    }
    if (parsed_paths.count(p)) {
      continue;
    }
    parsed_paths.insert(p);

    std::string src;
    if (analysis && analysis->workspace_stdin && embedded == embedded_sources.end()) {
      p = ny::analysis_source_identity(p);
      const auto source = analysis->read_workspace_source(p);
      if (!source) {
        std::cerr << "Error: cannot open input file: " << p << "\n";
        return 1;
      }
      src = *source;
    } else if (analysis && analysis->source_stdin && p == analysis->primary_path) {
      src = analysis->stdin_source;
    } else if (embedded != embedded_sources.end()) {
      src = embedded->second;
    } else {
      std::error_code input_error;
      const auto input_status = std::filesystem::status(p, input_error);
      if (input_error || !std::filesystem::exists(input_status)) {
        std::cerr << "Error: cannot open input file: " << p << "\n";
        return 1;
      }
      if (!std::filesystem::is_regular_file(input_status)) {
        std::cerr << "Error: input is not a regular file: " << p << "\n";
        return 1;
      }
      if (analysis && std::filesystem::file_size(p) > 2 * 1024 * 1024)
        throw std::runtime_error("analysis source exceeds 2 MiB: " + p);
      std::ifstream ifs(p, std::ios::binary);
      if (!ifs) {
        std::cerr << "Error: cannot open input file: " << p << "\n";
        return 1;
      }
      try {
        src.assign(std::istreambuf_iterator<char>(ifs),
                   std::istreambuf_iterator<char>());
      } catch (const std::ios_base::failure &) {
        std::cerr << "Error: cannot read input file: " << p << "\n";
        return 1;
      }
      if (ifs.bad()) {
        std::cerr << "Error: cannot read input file: " << p << "\n";
        return 1;
      }
    }

    const bool hive_page = analysis ? analysis->is_hive_source(p) : is_hive_source(p);
    if (analysis) {
      if (embedded == embedded_sources.end()) analysis->record_dependency(p, src);
      if (hive_page) analysis->semantic_binary_dependencies = true;
      else ny::validate_analysis_utf8(src);
      if (units.size() >= 256) throw std::runtime_error("analysis exceeds 256 source units");
      if (analysis->workspace_stdin || analysis->semantic_requested || analysis->completion_cursor || analysis->signature_cursor)
        analysis->record_workspace_source(p, src);
      analysis->sources[p] = src;
    }

    // Embedded library identities are diagnostic keys, not native source
    // paths. Source-aware debugging may use a separately available nilstd file,
    // but cannot advertise a synthetic URI as an editor-openable Source.path.
    const std::string diagnostic_path =
        embedded == embedded_sources.end() ? p : std::string();

    // Ny, Matrix and Hivemind feed the same checker and code generator.
    // Only the two text front ends use the preprocessor.
    const auto configure_preprocessing = [&](ny::preprocessor_options &preprocessing) {
      preprocessing.target = cfg_target.value_or(ny::compiler_target);
      preprocessing.cfg_features = features.cfg_features;
      if (analysis) preprocessing.source_read = [analysis](const std::filesystem::path &path,
                                                          const std::string &source) {
        analysis->record_dependency(path.string(), source);
      };
      if (analysis && (analysis->workspace_stdin || analysis->semantic_requested || analysis->completion_cursor || analysis->signature_cursor)) {
        preprocessing.resolve_source = [analysis](const std::filesystem::path &path)
            -> std::optional<std::filesystem::path> {
          if (!analysis->workspace_source_exists(path.string())) return std::nullopt;
          return ny::analysis_source_identity(path.string());
        };
        preprocessing.read_source = [analysis](const std::filesystem::path &path) {
          return analysis->read_workspace_source(path.string());
        };
        preprocessing.max_output_bytes = 8 * 1024 * 1024;
        preprocessing.max_include_depth = 32;
        preprocessing.max_include_visits = 1024;
      }
    };
    std::shared_ptr<ny::ast_program> prog;
    bool parse_failed = false;
    bool original_spans_available = true;
    std::vector<ny::nil_embedded_source> fragments;
    bool inline_failed = false;
    const ny::inline_hive_loader load_inline_hive =
        [&](const std::string &relative, int line) -> std::shared_ptr<ny::ast_program> {
      namespace fs = std::filesystem;
      const auto fail = [&](const std::string &message) -> std::shared_ptr<ny::ast_program> {
        hive::include_error(analysis, p, line, message);
        inline_failed = true;
        return nullptr;
      };
      if (relative.empty() || std::any_of(relative.begin(), relative.end(),
                                         [](unsigned char c) { return c < 32; }) ||
          fs::path(relative).has_root_path() || !is_hive_source(relative))
        return fail("inline hive requires a relative .hvb path");
      std::string path, bytes;
      const bool packaged = embedded != embedded_sources.end();
      if (packaged) {
        const auto &root = embedded_roots.at(p);
        const auto entry = hive::fragment_entry(p.substr(root.size()), relative);
        path = root + entry;
        const auto found = embedded_sources.find(path);
        if (entry.empty() || found == embedded_sources.end())
          return fail("missing inline hive library entry '" + relative + "'");
        bytes = found->second;
        if (analysis) analysis->record_workspace_source(path, bytes);
      } else {
        std::error_code ec;
        const auto requested = fs::path(p).parent_path() / relative;
        path = fs::weakly_canonical(requested, ec).string();
        if (ec || !is_hive_source(path))
          return fail("cannot resolve inline hive source '" + relative + "'");
        if (analysis) {
          const auto source = analysis->read_workspace_source(path);
          if (!source) return fail("cannot read inline hive source '" + relative + "'");
          bytes = *source;
          analysis->record_dependency(path, bytes);
        } else {
          const auto source = ny::detail::read_regular_file_bounded(
              path, std::numeric_limits<int>::max());
          if (!source.ok)
            return fail("cannot read inline hive source '" + relative + "': " + source.error);
          bytes.assign(source.bytes.begin(), source.bytes.end());
        }
      }
      if (parsed_paths.count(path) || primary_paths.count(path))
        return fail("inline hive source also used as a standalone page: " + path);
      auto fragment = hive::decode_source(bytes, path, packaged, analysis);
      if (!fragment) {
        inline_failed = true;
        return nullptr;
      }
      for (const auto &decl : fragment->declarations) {
        const auto fn = std::dynamic_pointer_cast<ny::ast_function_decl>(decl);
        if (!fn || !fn->body) {
          hive::include_error(analysis, path, decl->line,
                              "inline hive accepts only function definitions without a module header");
          inline_failed = true;
          return nullptr;
        }
        inline_origins.emplace(fn.get(), path);
      }
      inline_paths.insert(path);
      if (emit_library && !packaged) fragments.push_back({relative, std::move(bytes)});
      return fragment;
    };
    if (hive_page) {
      original_spans_available = false;
      prog = hive::decode_source(src, p, embedded != embedded_sources.end(), analysis);
      parse_failed = !prog;
    } else if (analysis && p == analysis->primary_path ? analysis->language == "matrix" : is_matrix_source(p)) {
      matrix::parser_options matrix_options;
      matrix_options.filename = diagnostic_path;
      matrix_options.load_inline_hive = load_inline_hive;
      configure_preprocessing(matrix_options.preproc_options);
      if (analysis && p == analysis->primary_path) matrix_options.signature_cursor = analysis->signature_cursor;
      matrix::parser matrix_parser(src, matrix_options);
      prog = matrix_parser.parse_program();
      original_spans_available = matrix_parser.has_original_spans();
      if (analysis && matrix_parser.recovered_signature_call()) {
        analysis->signature_recovered = true;
        analysis->add("MX0001", "error", "Expected arguments after 'with'", p);
      }
      if (!matrix_parser.rich_diagnostics().empty()) {
        // Render through matrix_diagnostics: a span with a caret, the source
        // line, the surface's own type vocabulary, and a hint. See
        // matrix/docs/diagnostics-and-analyzers.md for why this record is
        // also the analyzer surface.
        const bool colour = ny_stderr_is_terminal();
        for (const auto &d : matrix_parser.rich_diagnostics()) {
          const bool original_diagnostic = d.code == "MX0002" || matrix_parser.has_original_spans();
          if (analysis) analysis->add(d.code.empty() ? "MX0001" : d.code,
              d.level == matrix::severity::error ? "error" :
              d.level == matrix::severity::warning ? "warning" : "note",
              matrix::to_surface_vocabulary(d.message), p,
              original_diagnostic ? d.primary.line : 0,
              original_diagnostic ? d.primary.column : 0,
              original_diagnostic ? d.primary.length : 0, d.hint);
          if (d.level != matrix::severity::error && g_verbosity_level == 0) continue;
          auto rendered = d;
          if (!original_diagnostic) {
            rendered.primary = {};
            rendered.secondary.clear();
            rendered.fix.reset();
          }
          std::cerr << matrix::render_diagnostic(rendered,
              d.code == "MX0002" ? src : matrix_parser.diagnostic_source(), p, colour);
        }
        parse_failed = matrix_parser.has_errors();
      }
    } else {
      ny::parser_options parse_options;
      parse_options.filename = diagnostic_path;
      parse_options.load_inline_hive = load_inline_hive;
      configure_preprocessing(parse_options.preproc_options);
      ny::parser parser(src, parse_options);
      prog = parser.parse_program();
      original_spans_available = parser.has_original_spans();
      parse_failed = parser.has_errors();
      if (parse_failed) std::cerr << "Parse errors in " << p << ":\n";
      for (const auto &d : parser.diagnostics()) {
        const bool error = d.kind == ny::preproc_diag_kind::error;
        const char *level = error ? "error" : d.kind == ny::preproc_diag_kind::warning ? "warning" : "note";
        if (analysis) analysis->add("NIL0001", level, d.message, p, d.line, 0, 0, d.hint.value_or(""));
        if (error || g_verbosity_level > 0) {
          std::cerr << "  " << p << ":" << d.line << ": ";
          if (!error) std::cerr << level << ": ";
          std::cerr << d.message << "\n";
        }
      }
    }
    if (parse_failed || inline_failed)
      return 1;
    if (is_matrix_source(p) && !hive::check_inline_names(*prog, inline_origins, true, analysis))
      return 1;

    for (auto &declaration : prog->declarations)
      if (declaration && declaration->source_file.empty()) declaration->source_file = diagnostic_path;

    unit u;
    u.path = p;
    u.source = src;
    u.program = prog;
    u.fragments = std::move(fragments);
    u.module_name = find_module_name(prog, p);
    u.imports = collect_import_paths(prog);
    u.primary = primary_paths.count(p) != 0;
    u.original_spans_available = original_spans_available;

    // Dynamically resolve missing imports
    for (const auto &imp : u.imports) {
      std::string target = imp;
      auto alias_it = import_aliases.find(imp);
      if (alias_it != import_aliases.end()) {
        target = alias_it->second;
      }

      if (auto resolved = resolve_to_path(target)) {
        if (!parsed_paths.count(*resolved)) {
          worklist.push_back(*resolved);
        }
      }
    }

    units.push_back(std::move(u));
  }

  if (import_resolution_failed)
    return 1;

  // ... (existing module resolution and topological sort)
  // Build module name set and map
  std::unordered_map<std::string, size_t> module_to_index;
  for (size_t i = 0; i < units.size(); ++i) {
    const std::string &mname = units[i].module_name;
    // Allow multiple files with the same module name (split-module pattern).
    // The last file's index wins in module_to_index (used only for dep edges);
    // all units are still compiled and type-checked individually.
    module_to_index[mname] = i;
  }

  // An import that resolves to no file and to no module any unit declares is
  // an error, and it is an error in an ORDINARY COMPILE and not only under
  // --analyze -- EXCEPT under --no-stdlib, where it is expected. This block used to be gated on `analysis`, so the analyzer and
  // the IDE reported NIL0003 while the compiler said nothing at all: a typo in
  // a module name was dropped in silence, and the author was handed
  // "Undefined identifier 'x'" for every name the missing module was supposed
  // to provide. The cause was never in the error, and the error was never
  // about the cause.
  //
  // The check cannot run inside the resolver, where an import is tried
  // against the search paths. A unit named directly on the command line is
  // unresolved there and perfectly fine, so the question is only answerable
  // once every unit has been parsed and its module name is known -- which is
  // here.
  //
  // --no-stdlib IS EXCLUDED, and that exclusion is the whole reason this
  // cannot simply be ungated. Under --no-stdlib the standard library is
  // deliberately absent, so `read ny.lang.core` is deliberately unresolved
  // and the front end is meant to carry on: most of the Matrix conformance
  // corpus compiles that way on purpose, to test the front end rather than
  // the evolving library. Refusing an unresolved import there turns an
  // intended mode into a hard error. Four suites (matrix.execution,
  // matrix.samples, ny.sdk-matrix-sources and
  // ny.routes.reject-unbacked-concurrency) failed exactly this way before
  // the flag was consulted here, which is how the exclusion was found.
  //
  // The exclusion applies to ORDINARY COMPILES ONLY. Under --analyze the
  // check runs whatever --no-stdlib says, exactly as it did when this block
  // was gated on `analysis` alone: an editor wants the unresolved import
  // reported so it can underline it, and suppressing it there broke
  // nil.analysis and nil.completion, which assert that it is reported. The
  // analyzer describes what it sees; the compiler decides what to refuse, and
  // only the second of those is what --no-stdlib is about.
  if (analysis || !no_stdlib) {
    std::unordered_set<std::string> declared_modules;
    for (const auto &u : units) for (const auto &d : u.program->declarations)
      if (d && d->kind == ny::ast_node_kind::module_decl_node)
        declared_modules.insert(static_cast<const ny::ast_module_decl &>(*d).name);
    bool unresolved = false;
    for (const auto &u : units) for (const auto &d : u.program->declarations) {
      if (!d) continue;
      const auto path = declaration_import_path(*d);
      if (!path) continue;
      auto target = *path;
      const auto alias = import_aliases.find(target);
      if (alias != import_aliases.end()) target = alias->second;
      if (!resolved_import_paths.count(target) && !declared_modules.count(target)) {
        if (analysis) {
          analysis->add("NIL0003", "error", "Cannot resolve import '" + target + "'", u.path, d->line);
        } else {
          std::cerr << u.path << ":" << d->line
                    << ": error NIL0003: Cannot resolve import '" << target << "'\n"
                    << "  no file for it on any search path, and no unit in this"
                       " build declares that module\n";
        }
        unresolved = true;
      }
    }
    if (unresolved) return 1;
  }

  // Build dependency graph
  size_t n = units.size();
  std::vector<std::vector<size_t>> adj(n);
  for (size_t i = 0; i < units.size(); ++i) {
    for (const auto &imp : units[i].imports) {
      auto resolved = resolve_import_to_known_module(imp, [&]() {
        std::unordered_set<std::string> s;
        s.reserve(module_to_index.size());
        for (auto &kv : module_to_index)
          s.insert(kv.first);
        return s;
      }());
      if (resolved.has_value()) {
        auto it = module_to_index.find(*resolved);
        if (it != module_to_index.end()) {
          adj[it->second].push_back(i);
        }
      }
    }
  }

  // Topological sort
  std::vector<int> indeg(n, 0);
  for (size_t u = 0; u < n; ++u) {
    for (size_t v : adj[u]) {
      indeg[v]++;
    }
  }

  std::queue<size_t> q;
  for (size_t i = 0; i < n; ++i) {
    if (indeg[i] == 0)
      q.push(i);
  }

  std::vector<size_t> topo;
  topo.reserve(n);
  while (!q.empty()) {
    size_t u = q.front();
    q.pop();
    topo.push_back(u);
    for (size_t v : adj[u]) {
      indeg[v]--;
      if (indeg[v] == 0)
        q.push(v);
    }
  }

  if (topo.size() != n) {
    if (g_verbosity_level >= 3) {
      std::cerr << "Dependency analysis: " << n << " modules, " << topo.size()
                << " ordered\n";
      std::cerr << "Ordered modules:\n";
      for (size_t i = 0; i < topo.size(); ++i) {
        std::cerr << "  " << i << ": " << units[topo[i]].module_name << " ("
                  << units[topo[i]].path << ")\n";
      }
      std::cerr << "Modules participating in a possible cycle:\n";
      std::unordered_set<size_t> topo_set(topo.begin(), topo.end());
      for (size_t i = 0; i < n; ++i) {
        if (topo_set.find(i) == topo_set.end()) {
          std::cerr << "  " << i << ": " << units[i].module_name << " ("
                    << units[i].path << ")\n";
          std::cerr << "    Incoming edges from: ";
          for (size_t j = 0; j < n; ++j) {
            for (size_t v : adj[j]) {
              if (v == i)
                std::cerr << units[j].module_name << " ";
            }
          }
          std::cerr << "\n";
        }
      }
    }
    std::cerr << "Module dependency cycle detected among input files.\n";
    return 1;
  }

  // Merge ASTs
  auto combined = std::make_shared<ny::ast_program>();

  // Debug: Print modules in topological order
  if (g_verbosity_level >= 3) {
    std::cerr << "Modules in topological order:\n";
    for (size_t idx : topo) {
      std::cerr << "  - " << units[idx].path
                << " (module: " << units[idx].module_name << ")\n";
    }
  }

  for (size_t idx : topo) {
    const auto &unit_prog = units[idx].program;
    // A source without a module declaration belongs to the root context,
    // never to the last dependency merged before it. Keep an explicit unit
    // boundary in the shared AST so checking and code generation agree.
    combined->declarations.push_back(std::make_shared<ny::ast_module_decl>(""));
    for (const auto &d : unit_prog->declarations) {
      combined->declarations.push_back(d);
    }
  }

  if (!hive::check_inline_names(*combined, inline_origins, false, analysis)) return 1;

  // Analysis retains test declarations for editor checking. Production removes
  // them before semantic checking so no test-only symbols or bodies can leak
  // into an ordinary artifact; explicit discovery/build checks the full suite.
  if (!analysis) {
    try {
      ny::prepare_test_program(*combined, compile_tests || list_tests);
    } catch (const std::exception &error) {
      std::cerr << "Test declaration error: " << error.what() << '\n';
      return 1;
    }
  }

  // Debug: Print declaration statistics
  if (g_verbosity_level >= 3) {
    int n_modules = 0, n_functions = 0, n_structs = 0, n_imports = 0,
        n_other = 0;
    for (const auto &d : combined->declarations) {
      if (!d)
        continue;
      switch (d->kind) {
      case ny::ast_node_kind::module_decl_node:
        n_modules++;
        break;
      case ny::ast_node_kind::function_decl_node:
        n_functions++;
        break;
      case ny::ast_node_kind::struct_decl_node:
        n_structs++;
        break;
      case ny::ast_node_kind::import_decl_node:
        n_imports++;
        break;
      default:
        n_other++;
        break;
      }
    }
    std::cerr << "Combined AST: " << n_modules << " modules, " << n_functions
              << " functions, " << n_structs << " structs, " << n_imports
              << " imports, " << n_other << " other\n";
  }

  // Type check
  ny::type_checker checker(analysis && (analysis->semantic_requested || analysis->completion_cursor || analysis->signature_cursor),
      analysis && analysis->completion_cursor
          ? std::optional<ny::completion_request>{{analysis->primary_path, *analysis->completion_cursor}}
          : std::nullopt,
      analysis && analysis->signature_cursor
          ? std::optional<ny::signature_request>{{analysis->primary_path, *analysis->signature_cursor}}
          : std::nullopt);

  // A Matrix page must not be told about 'i64' and 'String': those are Ny's
  // internal spellings and do not exist in the language the author is
  // writing. The shared checker reports them, so its messages are rendered
  // through matrix_diagnostics, which maps them back to 'number' and 'text'.
  //
  // ny::diagnostic carries a line but no file and no column. With one input
  // page the source line can be shown; with several the line number cannot be
  // attributed to a page, so only the message is rendered. Giving
  // ny::diagnostic a span is step 3 in
  // matrix/docs/diagnostics-and-analyzers.md, and it is what closes this gap
  // for both languages.
  bool any_matrix_input = false;
  for (const auto &u : units)
    // A dependency's frontend must not change the caller's diagnostic
    // vocabulary. Until diagnostics carry their own source spans, choose the
    // renderer from explicit inputs, not transitively imported pages.
    any_matrix_input = any_matrix_input ||
                       (u.primary && is_matrix_source(u.path));
  const unit *only_page = units.size() == 1 ? &units.front() : nullptr;

  const auto report_checker_diagnostics = [&](const char *heading) {
    // The rendered form carries its own 'error:' prefix per diagnostic, so
    // the group heading would only repeat it.
    if (!any_matrix_input) std::cerr << heading << "\n";
    if (!any_matrix_input) {
      for (const auto &diag : checker.get_diagnostics()) {
        const auto path = diag.source_file.empty() && only_page ? only_page->path : diag.source_file;
        if (is_hive_source(path) && diag.line > 0)
          std::cerr << "  " << path << ": byte " << diag.line - 1 << ": " << diag.message << "\n";
        else std::cerr << "  " << (diag.source_file.empty() ? "line " : diag.source_file + ":")
                  << diag.line << ": " << diag.message << "\n";
        if (!diag.hint.empty())
          std::cerr << "      help: " << diag.hint << "\n";
      }
      return;
    }
    const bool colour = ny_stderr_is_terminal();
    for (const auto &diag : checker.get_diagnostics()) {
      matrix::diagnostic rich;
      rich.level = matrix::severity::error;
      rich.message = diag.message;
      rich.primary.line = diag.line;
      rich.primary.column = 0; // no column available from the shared checker
      // A checker hint reaches the reader through the same '= help:' line the
      // Matrix front end already renders, in surface vocabulary.
      rich.hint = diag.hint;
      const unit *owner = only_page;
      if (!diag.source_file.empty()) {
        owner = nullptr;
        for (const auto &u : units) if (u.path == diag.source_file) { owner = &u; break; }
      }
      const auto &path = owner ? owner->path : diag.source_file;
      if (is_hive_source(path) && diag.line > 0) {
        std::cerr << "  " << path << ": byte " << diag.line - 1
                  << ": " << diag.message << "\n";
        if (!diag.hint.empty()) std::cerr << "      help: " << diag.hint << "\n";
        continue;
      }
      if (owner && !owner->original_spans_available) rich.primary.line = 0;
      std::cerr << matrix::render_diagnostic(
          rich, owner ? owner->source : std::string(),
          owner ? owner->path : diag.source_file, colour);
    }
  };

  ny::proof_record proofs;
  const bool checked = checker.check(*combined,
      analysis && analysis->proof_requested ? &proofs : nullptr, features);
  if (analysis) {
#if defined(__linux__)
    // Loaded code is part of the toolchain identity, including libLLVM when
    // the compiler is dynamically linked. A system library upgrade must not
    // leave an executable-only build fingerprint looking current.
    std::ifstream mappings("/proc/self/maps");
    analysis->compiler_files_complete = nil::detail::compiler_modules::collect_mapped_files(
        mappings, analysis->compiler_files, [](const std::string &path) {
          std::error_code error;
          if (!std::filesystem::is_regular_file(path, error) || error) return false;
          return static_cast<bool>(std::ifstream(path, std::ios::binary));
        });
#elif defined(_WIN32)
    // Compiler DLLs (including LLVM and the CRT) are executable inputs just
    // as loaded .so files are on Linux. Incomplete discovery must disable
    // incremental reuse rather than silently fingerprint only nilcompiler.
    // Include the known optional system apphelp component even when it was
    // not loaded in this process. Keep its bytes fingerprinted while avoiding
    // a false graph change between separate analysis processes.
    analysis->compiler_files_complete =
        nil::detail::compiler_modules::collect_windows(analysis->compiler_files);
#elif defined(__APPLE__)
    analysis->compiler_files_complete =
        nil::detail::compiler_modules::collect_darwin(analysis->compiler_files);
#else
    // Unknown hosts cannot establish a complete loaded-module inventory.
    // Successful source analysis still reports and protects all consumed files.
    analysis->compiler_files_complete = false;
#endif
#if defined(NY_HAS_LLVM)
    if (const auto runtime = find_native_runtime_archive(argv[0]))
      analysis->native_runtime = runtime->string();
#if defined(_WIN32)
    // Only report the deterministic, complete primary toolchain. An
    // undiscoverable or fallback driver is intentionally not cacheable.
    if (const auto toolchain = select_windows_native_toolchain()) {
      analysis->native_linker = toolchain->linker;
      analysis->native_library_paths = toolchain->library_paths;
    }
#else
    const std::filesystem::path driver = NIL_NATIVE_LINKER_DRIVER;
    const auto linker = driver.has_parent_path() ? existing_executable_path(driver)
                                                 : find_executable_on_path(driver);
    if (linker) analysis->native_linker = linker->string();
#endif
#endif
    analysis->semantic_checked = checked && !analysis->signature_recovered;
    if (analysis->signature_cursor) analysis->signature = checker.get_signature();
    if (analysis->completion_cursor) analysis->completion = checker.get_completion();
    if (checked && !analysis->signature_recovered && analysis->semantic_requested)
      analysis->semantics = checker.get_semantic_index();
    for (const auto &u : units) analysis->reflect(*u.program, u.path);
    if (analysis->proof_requested && analysis->semantic_checked) {
      std::vector<ny::proof_source_unit> sources;
      for (const auto &u : units)
        sources.push_back({*u.program, u.path, u.original_spans_available});
      analysis->capture_proofs(proofs, sources);
    }
    for (const auto &d : checker.get_diagnostics()) {
      std::string path = d.source_file;
      // Some older contracts do not yet carry file provenance.
      // Never attach their line to an arbitrary editor document.
      if (path.empty() && only_page) path = only_page->path;
      const bool matrix_diagnostic = path.empty() || path == analysis->primary_path
          ? analysis->language == "matrix" : is_matrix_source(path);
      const auto message = matrix_diagnostic
          ? matrix::to_surface_vocabulary(d.message) : d.message;
      int line = d.line;
      if (!analysis->is_hive_source(path))
        for (const auto &u : units)
          if (u.path == path && !u.original_spans_available) line = 0;
      analysis->add("NIL0002", "error", message, path, line, 0, 0,
                    matrix_diagnostic ? matrix::to_surface_vocabulary(d.hint)
                                      : d.hint);
    }
    // Ny still reports default rules from expanded includes. The analysis
    // session omits their offsets and fixes. Matrix needs original spans
    // before running the shared analyzer on its lowered tree.
    if (checked) for (const auto &u : units)
      if (u.path == analysis->primary_path &&
          (analysis->language == "ny" || u.original_spans_available))
        ny::run_default_analyzer(*u.program, *analysis);
    return checked && !analysis->signature_recovered ? 0 : 1;
  }
  if (!checked) {
    if (!skip_typecheck || checker.requires_proof_check() || checker.requires_feature_check()) {
      report_checker_diagnostics("Type checking failed:");
      return 1;
    } else if (g_verbosity_level >= 1) {
      report_checker_diagnostics(
          "Type checking warnings (--no-typecheck, continuing):");
    }
  }

  std::string library_module_name;
  std::vector<ny::nil_embedded_source> library_sources;
  std::vector<std::string> library_dependencies;
  if (emit_library) {
    std::unordered_set<std::string> module_names;
    std::unordered_set<std::string> source_names;
    std::unordered_set<std::string> dependencies;
    std::vector<std::filesystem::path> source_roots;
    for (const auto &root : sdk_include_paths) {
      std::error_code root_error;
      const auto canonical =
          std::filesystem::weakly_canonical(root, root_error);
      source_roots.push_back(root_error ? std::filesystem::path(root)
                                        : canonical);
    }
    if (!sdk_stdlib.empty())
      source_roots.push_back(sdk_stdlib);

    for (const auto &source_unit : units) {
      if (!source_unit.primary)
        continue;
      module_names.insert(source_unit.module_name);

      std::filesystem::path logical_path;
      const std::filesystem::path absolute_source(source_unit.path);
      for (const auto &root : source_roots) {
        const auto relative = absolute_source.lexically_relative(root);
        if (relative.empty() || relative.is_absolute())
          continue;
        const auto first = relative.begin();
        if (first != relative.end() && *first != "..") {
          logical_path = relative;
          break;
        }
      }
      if (logical_path.empty())
        logical_path = absolute_source.filename();
      const std::string logical_name = logical_path.generic_string();
      if (logical_name.empty() ||
          logical_name.find("..") != std::string::npos ||
          !source_names.insert(logical_name).second) {
        std::cerr << "Error: library sources do not have unique safe logical "
                     "paths\n";
        return 1;
      }
      if (source_unit.source.size() > 16U * 1024U * 1024U) {
        std::cerr << "Error: a NIL library source exceeds the 16 MiB limit: "
                  << logical_name << "\n";
        return 1;
      }
      library_sources.push_back({logical_name, source_unit.source});
      for (const auto &fragment : source_unit.fragments) {
        const auto entry = hive::fragment_entry(logical_name, fragment.path);
        if (entry.empty() || !source_names.insert(entry).second ||
            fragment.contents.size() > 16U * 1024U * 1024U) {
          std::cerr << "Error: invalid, duplicate or oversized inline hive library entry: "
                    << fragment.path << "\n";
          return 1;
        }
        library_sources.push_back({entry, fragment.contents});
      }
    }

    if (module_names.size() != 1U || library_sources.empty()) {
      std::cerr << "Error: --emit-library inputs must belong to exactly one "
                   "logical Ny module\n";
      return 1;
    }
    library_module_name = *module_names.begin();

    for (const auto &source_unit : units) {
      if (!source_unit.primary)
        continue;
      for (std::string dependency : source_unit.imports) {
        for (std::size_t i = 0; i < dependency.size();) {
          if (dependency[i] == '.') {
            dependency.replace(i, 1, "::");
            i += 2;
          } else {
            ++i;
          }
        }
        if (dependency == library_module_name ||
            dependency.rfind(library_module_name + "::", 0) == 0)
          continue;
        dependencies.insert(std::move(dependency));
      }
    }
    library_dependencies.assign(dependencies.begin(), dependencies.end());
    std::sort(library_dependencies.begin(), library_dependencies.end());
    std::sort(library_sources.begin(), library_sources.end(),
              [](const auto &left, const auto &right) {
                return left.path < right.path;
              });
  }

  ny::codegen_options opts;
  opts.include_source_debug = source_debug;
  opts.emit_context_registration = !no_context_registration;
  if (compile_tests || list_tests) opts.mode = ny::build_mode::test_mode;
  ny::codegen generator(opts);
  std::vector<ny::codegen_diagnostic> codegen_diags;
  std::unique_ptr<ny::nil_module> test_nil_module;
  if (compile_tests || list_tests) {
    try {
      test_nil_module = generator.generate_module(*combined, &codegen_diags);
      if (!test_nil_module) {
        for (const auto &diagnostic : codegen_diags) {
          std::cerr << "Test code generation error at line " << diagnostic.line << ": "
                    << diagnostic.message;
          if (!diagnostic.hint.empty()) std::cerr << " (" << diagnostic.hint << ')';
          std::cerr << '\n';
        }
        if (codegen_diags.empty()) std::cerr << "Test code generation failed\n";
        return 1;
      }
      if (list_tests) {
        std::cout << ny::test_manifest_json(*test_nil_module);
        return std::cout ? 0 : 1;
      }
      ny::add_test_harness(*test_nil_module);
    } catch (const std::exception &error) {
      std::cerr << "Test harness error: " << error.what() << '\n';
      return 1;
    }
  }

  // Native AOT and bundled executables are assembled in a freshly reserved
  // directory beside their final destination. Keeping every intermediate
  // behind that private directory removes the predictable sibling-file race
  // while retaining same-filesystem atomic publication.
  std::optional<std::filesystem::path> private_output_workspace;
  const char *workspace_purpose = nullptr;
  if (use_native && !use_jit)
    workspace_purpose = "ny-native";
  else if (bundle_output && !use_native)
    workspace_purpose = "ny-bundle";
  else if (compile_tests && !use_native)
    workspace_purpose = "nil-test";
  if (workspace_purpose) {
    std::error_code workspace_error;
    private_output_workspace = create_private_staging_directory(
        std::filesystem::path(output_path), workspace_purpose, workspace_error);
    if (!private_output_workspace) {
      std::cerr << "Error: could not create a private output staging "
                   "directory next to "
                << output_path << ": " << workspace_error.message() << "\n";
      return 1;
    }
  }
  remove_directory_on_exit private_output_cleanup(
      private_output_workspace.value_or(std::filesystem::path()));

  // JIT consumes the in-memory NIL module directly and therefore creates no
  // temporary NIL file. Bundling writes its payload only inside the private
  // workspace; an explicit standalone NIL output remains the sole direct
  // file-emission route.
  std::string nil_out_path = output_path;
  if ((bundle_output || compile_tests) && !use_native) {
    if (!private_output_workspace) {
      std::cerr << "Error: private bundle workspace was not created\n";
      return 1;
    }
    nil_out_path = (*private_output_workspace / "module.nil").string();
  }
  std::filesystem::path reported_output_path = nil_out_path;

  std::unique_ptr<ny::nil_module> native_nil_module;
  bool ok;
  if (use_native) {
    native_nil_module = compile_tests ? std::move(test_nil_module)
                                     : generator.generate_module(*combined, &codegen_diags);
    ok = static_cast<bool>(native_nil_module);
  } else if (compile_tests || bundle_output) {
    auto module = compile_tests ? std::move(test_nil_module)
                                : generator.generate_module(*combined, &codegen_diags);
    ok = false;
    if (module) {
      if (bundle_output && !validate_bundle_entry(*module)) return 1;
      try {
        std::ofstream output(nil_out_path, emit_binary_nil || compile_tests
                                               ? std::ios::binary : std::ios::out);
        if (output) {
          if (emit_binary_nil) {
            ny::nil_binary_writer writer(output, opts);
            writer.emit_binary_module(*module);
          } else {
            ny::nil_writer writer(output, opts);
            writer.emit_text_module(*module);
          }
          output.close();
          ok = static_cast<bool>(output);
        }
      } catch (const std::exception &error) {
        std::cerr << (compile_tests ? "Test" : "Bundle") << " artifact error: "
                  << error.what() << '\n';
      }
    }
  } else if (emit_library) {
    auto library_module = generator.generate_module(*combined, &codegen_diags);
    ok = static_cast<bool>(library_module);
    if (library_module) {
      library_module->module_name = library_module_name;
      library_module->is_library = true;
      library_module->embedded_sources = library_sources;
      library_module->dependencies = library_dependencies;
      std::ofstream output(nil_out_path, std::ios::binary);
      if (!output) {
        ok = false;
      } else {
        ny::nil_binary_writer writer(output, opts);
        writer.emit_binary_module(*library_module);
        output.flush();
        ok = static_cast<bool>(output);
      }
    }
  } else if (emit_binary_nil) {
    ok = generator.emit_nil_binary_to_file(*combined, nil_out_path,
                                           &codegen_diags);
  } else {
    ok = generator.emit_nil_to_file(*combined, nil_out_path, &codegen_diags);
  }

  if (!codegen_diags.empty()) {
    // A codegen diagnostic used to render as a bare "line N: message (hint)".
    // In a project of several pages that line number names no file, and the
    // suggestion is buried in parentheses. A Matrix page now goes through the
    // same renderer the Matrix front end uses, so the page, the line, the
    // source excerpt and the '= help:' line all arrive the way the rest of
    // the Matrix diagnostics do. Ny keeps its established rendering: its
    // surface is covered byte for byte by the rejection routes, and a
    // codegen message is not the place to change a second language's
    // diagnostic vocabulary.
    const auto owning_unit = [&](const ny::codegen_diagnostic &diag) -> const unit * {
      if (!diag.source_file.empty()) {
        for (const auto &u : units)
          if (u.path == diag.source_file) return &u;
        return nullptr;
      }
      return only_page;
    };
    const auto renders_as_matrix = [&](const ny::codegen_diagnostic &diag) {
      const unit *owner = owning_unit(diag);
      return owner ? is_matrix_source(owner->path)
                   : (!diag.source_file.empty()
                          ? is_matrix_source(diag.source_file)
                          : any_matrix_input);
    };
    const bool any_legacy =
        std::any_of(codegen_diags.begin(), codegen_diags.end(),
                    [&](const auto &diag) { return !renders_as_matrix(diag); });
    if (any_legacy) {
      std::cerr << "Code generation warnings/errors:\n";
      for (const auto &diag : codegen_diags) {
        if (renders_as_matrix(diag)) continue;
        const auto *owner = owning_unit(diag);
        const auto &path = owner ? owner->path : diag.source_file;
        if (is_hive_source(path) && diag.line > 0)
          std::cerr << "  " << path << ": byte " << diag.line - 1 << ": " << diag.message;
        else
          std::cerr << "  line " << diag.line << ": " << diag.message;
        if (!diag.hint.empty())
          std::cerr << " (" << diag.hint << ")";
        std::cerr << "\n";
      }
    }
    const bool colour = ny_stderr_is_terminal();
    for (const auto &diag : codegen_diags) {
      if (!renders_as_matrix(diag)) continue;
      const unit *owner = owning_unit(diag);
      matrix::diagnostic rich;
      rich.level = matrix::severity::error;
      rich.message = diag.message;
      rich.primary.line = diag.line;
      rich.primary.column = 0; // codegen has no column
      rich.hint = diag.hint;
      if (owner && !owner->original_spans_available) rich.primary.line = 0;
      std::cerr << matrix::render_diagnostic(
          rich, owner ? owner->source : std::string(),
          owner ? owner->path : diag.source_file, colour);
    }
  }

  // Verify result
  if (!ok) {
    std::cerr << "Code generation failed\n";
    return 1;
  }

  if (compile_tests && !use_native && !bundle_output) {
    std::error_code output_error;
    if (!ensure_staged_regular_file_permissions(nil_out_path,
            std::filesystem::perms::owner_read | std::filesystem::perms::owner_write,
            output_error) ||
        !nil::detail::replace_output_file(nil_out_path, output_path, output_error)) {
      std::cerr << "Error: failed to install complete test artifact: "
                << output_error.message() << '\n';
      return 1;
    }
    reported_output_path = output_path;
  }

  // Bundle into standalone executable if requested (default: true)
  if (bundle_output && !use_native) {
    const auto compiler_path = resolve_executable_path(argv[0]);
    std::filesystem::path interpreter_path;
    if (bundle_interpreter) {
      const std::filesystem::path requested(*bundle_interpreter);
      const auto resolved = requested.has_parent_path()
          ? existing_executable_path(requested) : find_executable_on_path(requested);
      if (!resolved) {
        std::cerr << "Error: cannot execute specified nilinterpreter: "
                  << *bundle_interpreter << '\n';
        return 1;
      }
      interpreter_path = *resolved;
    } else if (compiler_path) {
      interpreter_path = compiler_path->parent_path() /
#ifdef _WIN32
                         "nilinterpreter.exe";
#else
                         "nilinterpreter";
#endif
    }
    if (!bundle_interpreter) {
      if (auto resolved = existing_executable_path(interpreter_path))
        interpreter_path = *resolved;
      else if (auto resolved = find_executable_on_path(
#ifdef _WIN32
                 "nilinterpreter.exe"
#else
                 "nilinterpreter"
#endif
                   ))
        interpreter_path = *resolved;
      else
        interpreter_path.clear();
    }

    if (!interpreter_path.empty()) {
      // Determine output executable path
      std::filesystem::path out_exe = output_path;
      // Replace .nil extension with appropriate extension
      // On Windows: .exe, on Linux: no extension
      if (out_exe.extension() == ".nil") {
#ifdef _WIN32
        out_exe.replace_extension(".exe");
#else
        out_exe.replace_extension("");
#endif
      } else if (!out_exe.has_extension()) {
#ifdef _WIN32
        out_exe += ".exe";
#endif
      }

      // Read and validate the NIL payload before touching the requested
      // executable path.
      std::error_code nil_permission_error;
      constexpr auto private_data_permissions =
          std::filesystem::perms::owner_read |
          std::filesystem::perms::owner_write;
      if (!ensure_staged_regular_file_permissions(
              nil_out_path, private_data_permissions, nil_permission_error)) {
        std::cerr << "Error: failed to secure generated NIL payload: "
                  << nil_permission_error.message() << "\n";
        return 1;
      }
      std::ifstream nil_in(nil_out_path, std::ios::binary);
      if (!nil_in) {
        std::cerr << "Error: failed to open generated NIL payload: "
                  << nil_out_path << "\n";
        return 1;
      }
      std::vector<char> nil_data((std::istreambuf_iterator<char>(nil_in)),
                                 std::istreambuf_iterator<char>());
      if (nil_in.bad() || nil_data.empty() ||
          nil_data.size() > static_cast<std::size_t>(
                                std::numeric_limits<std::streamsize>::max())) {
        std::cerr << "Error: failed to read a valid generated NIL payload: "
                  << nil_out_path << "\n";
        return 1;
      }

      if (!private_output_workspace) {
        std::cerr << "Error: private bundle workspace was not created\n";
        return 1;
      }
      const auto staging_path = *private_output_workspace /
#ifdef _WIN32
                                "program.exe";
#else
                                "program";
#endif

      // Build beside the requested path so the completed file can replace
      // an older output atomically without exposing a partial bundle.
      std::error_code output_error;
      std::filesystem::copy_file(interpreter_path, staging_path,
                                 std::filesystem::copy_options::none,
                                 output_error);
      if (output_error) {
        std::cerr << "Error: failed to stage bundled executable: "
                  << output_error.message() << "\n";
        return 1;
      }
      if (!ensure_staged_regular_file_permissions(
              staging_path, std::filesystem::perms::owner_all, output_error)) {
        std::cerr << "Error: failed to secure staged bundled executable: "
                  << output_error.message() << "\n";
        return 1;
      }

      // Append the bytecode followed by a canonical little-endian payload
      // size and the bundle marker.
      std::ofstream bundle(staging_path, std::ios::binary | std::ios::app);
      if (bundle) {
        bundle.write(nil_data.data(),
                     static_cast<std::streamsize>(nil_data.size()));
        // Version 2 carries execution semantics inside the executable. A
        // different marker prevents older interpreters from silently running
        // an edition-2026 application with legacy bounds behavior.
        if (bundle_strict_bounds) write_u64_little_endian(bundle, 1);
        write_u64_little_endian(bundle, static_cast<uint64_t>(nil_data.size()));
        bundle.write(bundle_strict_bounds ? "NYBNDL02" : "NYBUNDLE", 8);
        bundle.close();
      }
      if (!bundle) {
        std::cerr << "Error: failed to write staged bundled executable: "
                  << staging_path << "\n";
        return 1;
      }

      output_error.clear();
      if (!nil::detail::replace_output_file(staging_path, out_exe, output_error)) {
        std::cerr << "Error: failed to install bundled executable: "
                  << output_error.message() << "\n";
        return 1;
      }

      std::error_code absolute_error;
      const auto absolute_output =
          std::filesystem::absolute(out_exe, absolute_error);
      ny::diag_success(
          "Bundled executable: " +
          (absolute_error ? out_exe.string() : absolute_output.string()) +
          " (" + std::to_string(nil_data.size()) + " bytes bytecode embedded)");
      reported_output_path = out_exe;
    } else {
      std::cerr
          << "Error: cannot create bundled executable because "
             "nilinterpreter was not found next to nilcompiler or on PATH\n";
      std::cerr << "Use --no-bundle to produce a standalone NIL file.\n";
      return 1;
    }
  }

  // Native Codegen (LLVM)
  if (use_native) {
#if defined(NY_HAS_LLVM)
    ny::diag_success("[LLVM] Initializing native backend...");
    ny::NativeCodegen native;
    if (!native.initialize()) {
      std::cerr << "Failed to initialize native backend\n";
      return 1;
    }

    // Wire --unmanaged flag to native backend memory mode
    native.setMemoryMode(unmanaged ? ny::MemoryMode::UNSAFE_MANUAL
                                   : ny::MemoryMode::SAFE_GC);
    native.setEmbedContext(embed_context);

    if (!native_nil_module) {
      std::cerr << "Failed to generate NIL module for native compilation\n";
      return 1;
    }

    if (!native.generateModule(*native_nil_module)) {
      std::cerr << "Native code generation failed\n";
      return 1;
    }

    if (use_jit) {
      // Load libraries for JIT
      for (const auto &lib : link_libraries) {
        if (!native.loadLibrary(lib)) {
          std::cerr << "Warning: Failed to load JIT library: " << lib << "\n";
        }
      }
      int ret = native.executeJIT(program_args);
      ny::diag_success("[LLVM] JIT execution returned: " + std::to_string(ret));
      return ret;
    } else {
      // Emit object file and link
      const std::filesystem::path exe_path =
          nil::detail::native_executable_path(output_path);
#ifdef _WIN32
      constexpr const char *object_filename = "module.obj";
      constexpr const char *linked_filename = "program.exe";
#else
      constexpr const char *object_filename = "module.o";
      constexpr const char *linked_filename = "program";
#endif
      if (!private_output_workspace) {
        std::cerr << "[Native] Internal error: private staging workspace "
                     "was not created\n";
        return 1;
      }
      const auto obj_path = *private_output_workspace / object_filename;
      const auto link_output_path = *private_output_workspace / linked_filename;
      const std::string obj_path_text = obj_path.string();
      const std::string link_output_path_text = link_output_path.string();

      ny::diag_success("[LLVM] Compiling native object...");
      if (native.emitObjectFile(obj_path_text)) {
        std::error_code object_permission_error;
        constexpr auto private_object_permissions =
            std::filesystem::perms::owner_read |
            std::filesystem::perms::owner_write;
        if (!ensure_staged_regular_file_permissions(obj_path,
                                                    private_object_permissions,
                                                    object_permission_error)) {
          std::cerr << "[Native] Failed to secure staged object file: "
                    << object_permission_error.message() << "\n";
          return 1;
        }
        const auto native_runtime = find_native_runtime_archive(argv[0]);
        if (!native_runtime) {
          std::cerr << "[Native] Required NIL runtime archive was not found. "
                       "Checked:\n";
          for (const auto &candidate :
               native_runtime_archive_candidates(argv[0])) {
            std::cerr << "  " << candidate.string() << "\n";
          }
          std::cerr << "[Native] Rebuild NIL or use a complete NIL SDK.\n";
          return 1;
        }
        bool linked = false;
        int link_ret = 0;
        std::string cmd;

#ifdef _WIN32
        // Objects produced by the LLVM backend carry none of the
        // /DEFAULTLIB directives that cl.exe embeds, so an MSVC link line must
        // name the C runtime itself or nothing pulls the UCRT in at all.
        // msvcrt/ucrt/vcruntime match the dynamic CRT (/MD) that the NIL
        // runtime archive is built with, and legacy_stdio_definitions.lib
        // supplies the out-of-line printf family that the UCRT headers
        // otherwise only ever inline - without it a generated call to printf
        // is an unresolved external.
        const std::vector<std::string> windows_crt_libraries = {
            "kernel32.lib", "ws2_32.lib", "user32.lib", "gdi32.lib", "advapi32.lib", "msvcrt.lib",
            "ucrt.lib", "vcruntime.lib", "legacy_stdio_definitions.lib"};
        const auto manifest_path = *private_output_workspace / "utf8.manifest";
        const auto manifest_publish = ny::detail::write_file_atomic(
            manifest_path,
            std::vector<char>(nil::detail::windows_utf8_manifest.begin(),
                              nil::detail::windows_utf8_manifest.end()),
            false);
        if (!manifest_publish.ok) {
          std::cerr << "[Native] Failed to stage UTF-8 manifest: "
                    << manifest_publish.error << "\n";
          return 1;
        }
        const std::string manifest_argument =
            "/MANIFESTINPUT:" + manifest_path.u8string();
        auto run_windows_linker = [&](const std::vector<std::string> &arguments,
                                      bool selected_msvc = false) {
          // Reuse nillinker's bounded CreateProcessW runner. Do not send
          // user-controlled output/library paths through cmd.exe: quoting a
          // shell token does not prevent percent-variable expansion there.
          cmd = arguments.front(); // diagnostic only, never shell input
          const auto process = ny::linker_detail::run_process(
              arguments, std::chrono::minutes(5),
              selected_msvc
                  ? ny::linker_detail::windows_auxiliary_cleanup::msvc_telemetry
                  : ny::linker_detail::windows_auxiliary_cleanup::none);
          link_ret = process.exit_code;
          if (!process.launched || process.timed_out || !process.error.empty()) {
            std::cerr << "[Native] Linker process: " << process.error << "\n";
          }
          return process.launched && !process.timed_out && link_ret == 0;
        };
        auto msvc_arguments = [&](const std::string &driver) {
          std::vector<std::string> arguments = {
              driver, "/nologo", "/out:" + link_output_path.u8string(),
              obj_path.u8string(), native_runtime->u8string(),
              "/MANIFEST:EMBED", manifest_argument};
          arguments.insert(arguments.end(), windows_crt_libraries.begin(),
                           windows_crt_libraries.end());
          arguments.insert(arguments.end(), link_libraries.begin(),
                           link_libraries.end());
          return arguments;
        };

        // Prefer an explicitly discovered MSVC toolchain on Windows.
        // Strategy 1: Try to find Visual Studio link.exe
        if (const auto toolchain = select_windows_native_toolchain()) {
          auto arguments = msvc_arguments(toolchain->linker);
          for (const auto &path : toolchain->library_paths)
            arguments.push_back("/LIBPATH:" + path);

          ny::diag_success("[LLVM] Using Visual Studio linker...");
          if (run_windows_linker(arguments, true)) {
            linked = true;
            ny::diag_success("[LLVM] Visual Studio linker completed.");
          } else {
            // --analyze reports this exact toolchain for the incremental
            // build key. Falling back after it fails would build with inputs
            // different from the ones the caller fingerprinted.
            std::cerr << "[Native] Selected Visual Studio linker failed.\n";
            return 1;
          }
        }

        // Strategy 2: Try clang with LLVM. Probe before invoking so an
        // absent optional driver does not produce a spurious diagnostic.
        if (!linked) {
          if (const auto driver = find_executable_on_path("clang++")) {
            std::vector<std::string> arguments = {
                driver->u8string(), "-o", link_output_path.u8string(),
                obj_path.u8string(), native_runtime->u8string(), "ws2_32.lib",
                "user32.lib", "gdi32.lib", "advapi32.lib",
                "-Xlinker", "/MANIFEST:EMBED", "-Xlinker", manifest_argument};
            arguments.insert(arguments.end(), link_libraries.begin(),
                             link_libraries.end());
            ny::diag_success("[LLVM] Trying clang linker...");
            if (run_windows_linker(arguments)) {
              linked = true;
              ny::diag_success("[LLVM] Clang linker completed.");
            }
          }
        }

        // Strategy 3: Try link.exe in PATH
        if (!linked) {
          if (const auto driver = find_executable_on_path("link.exe")) {
            ny::diag_success("[LLVM] Trying MSVC linker in PATH...");
            if (run_windows_linker(msvc_arguments(driver->u8string()))) {
              linked = true;
              ny::diag_success("[LLVM] MSVC linker completed.");
            }
          }
        }

        // Strategy 4: Try LLVM's lld-link
        if (!linked) {
          if (const auto driver = find_executable_on_path("lld-link")) {
            ny::diag_success("[LLVM] Trying lld-link...");
            if (run_windows_linker(msvc_arguments(driver->u8string()))) {
              linked = true;
              ny::diag_success("[LLVM] lld-link completed.");
            }
          }
        }
#else
        // The Linux LLVM target currently emits non-PIC objects and requires
        // non-PIE linking. Darwin emits PIC and uses the linker's PIE default.
        const std::string linker_driver = NIL_NATIVE_LINKER_DRIVER;
        cmd = quote_posix_shell_argument(linker_driver) + " -pthread ";
#if defined(__linux__)
        cmd += "-no-pie ";
#endif
        cmd += "-o " + quote_posix_shell_argument(link_output_path_text) + " " +
               quote_posix_shell_argument(obj_path_text) + " " +
               quote_posix_shell_argument(native_runtime->string());
#if defined(__linux__)
        cmd += " -ldl";
#endif
#if defined(__APPLE__)
        // As above: nil.a carries the AppKit provider on Darwin.
        cmd += " -framework Cocoa -framework CoreGraphics";
#endif
        for (const auto &lib : link_libraries) {
          cmd += " " + quote_posix_shell_argument(lib);
        }

        ny::diag_success("[LLVM] Linking native executable with " +
                         linker_driver + "...");
        link_ret = std::system(cmd.c_str());
        if (link_ret == 0)
          linked = true;
#endif

        if (!linked) {
          std::cerr << "[Native] All linker strategies failed.\n";
          std::cerr << "[Native] The private staging workspace will be "
                       "cleaned.\n";
          std::cerr << "[Native] Link command failed: " << cmd << "\n";
          return 1;
        }

        std::error_code executable_permission_error;
        if (!ensure_staged_regular_file_permissions(
                link_output_path, std::filesystem::perms::owner_all,
                executable_permission_error)) {
          std::cerr << "[Native] Failed to secure linked executable: "
                    << executable_permission_error.message() << "\n";
          return 1;
        }

        std::error_code install_error;
        if (!nil::detail::replace_output_file(link_output_path, exe_path, install_error)) {
          std::cerr << "[Native] Failed to install linked executable: "
                    << install_error.message() << "\n";
          return 1;
        }
        ny::diag_success("[LLVM] Successfully created " + exe_path.string());
        return 0;
      } else {
        std::cerr << "[Native] Failed to emit object file\n";
        return 1;
      }
    }
#else
    std::cerr
        << "Error: Native backend (LLVM) is not compiled in this build.\n";
    return 1;
#endif
  }

  if (g_verbosity_level >= 1) {
    std::cout << "Compiled files to '" << reported_output_path.string()
              << "' in topological order:\n";
    for (size_t idx : topo) {
      std::cout << "  - " << units[idx].path
                << " (module: " << units[idx].module_name << ")\n";
    }
  }
  return 0;
}

int main(int argc, char **argv) {
  ny::use_untranslated_standard_streams();
  for (int i = 1; i < argc; ++i) {
    if (std::string(argv[i]) == "--") break;
    if (std::string(argv[i]) == "--list-analysis-rules") {
      if (argc != 2) {
        std::cerr << "Analysis error: --list-analysis-rules must be used alone\n";
        return 2;
      }
      std::cout << ny::default_analysis_rules_json();
      return 0;
    }
  }
  for (int i = 1; i < argc; ++i) {
    if (std::string(argv[i]) == "--") break;
    if (std::string(argv[i]) == "--analyze")
      return ny::run_analysis_cli(argc, argv, compile_main);
  }
  return compile_main(argc, argv, nullptr);
}

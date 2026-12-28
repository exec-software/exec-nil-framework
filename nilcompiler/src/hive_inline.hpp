#pragma once

#include "analysis.hpp"
#include "hive_binary.hpp"
#include "matrix_lexer.hpp"
#include "secure_file_io.hpp"

#include <filesystem>
#include <iostream>
#include <limits>
#include <unordered_map>
#include <unordered_set>

namespace hive {

// Standalone pages and inline fragments must use identical wire validation,
// line = byte + 1 attribution and machine-readable diagnostics.
inline std::shared_ptr<ny::ast_program>
decode_source(const std::string &bytes, const std::string &path,
              bool embedded, ny::analysis_session *analysis) {
  binary_reader reader(bytes, embedded ? std::string() : path);
  auto program = reader.decode();
  for (const auto &d : reader.diagnostics()) {
    if (analysis) {
      const auto prefix = "byte " + std::to_string(d.line - 1) + ": ";
      analysis->add("HV0001", "error",
                    d.line > 0 && d.message.rfind(prefix, 0) == 0
                        ? d.message.substr(prefix.size()) : d.message,
                    path, d.line, 0, 0, d.hint.value_or(""));
    }
    std::cerr << "  " << path << ": " << d.message << "\n";
    if (d.hint) std::cerr << "    hint: " << *d.hint << "\n";
  }
  return reader.has_errors() ? nullptr : program;
}

inline bool include_error(ny::analysis_session *analysis, const std::string &path,
                          int line, const std::string &message) {
  if (analysis) analysis->add("HV0002", "error", message, path, line);
  std::cerr << "  " << path << ":";
  if (ny::source_extension(path) == ".hvb" && line > 0)
    std::cerr << " byte " << line - 1 << ":";
  else if (line > 0)
    std::cerr << line << ":";
  std::cerr << " " << message << "\n";
  return false;
}

using inline_origins = std::unordered_map<const ny::ast_decl *, std::string>;

inline std::string declaration_name(const ny::ast_decl &d) {
  using namespace ny;
  switch (d.kind) {
  case ast_node_kind::function_decl_node: return static_cast<const ast_function_decl &>(d).name;
  case ast_node_kind::variable_decl_node: return static_cast<const ast_variable_decl &>(d).name;
  case ast_node_kind::type_alias_decl_node: return static_cast<const ast_type_alias_decl &>(d).name;
  case ast_node_kind::struct_decl_node: return static_cast<const ast_struct_decl &>(d).name;
  case ast_node_kind::enum_decl_node: return static_cast<const ast_enum_decl &>(d).name;
  case ast_node_kind::trait_decl_node: return static_cast<const ast_trait_decl &>(d).name;
  case ast_node_kind::class_decl_node: return static_cast<const ast_class_decl &>(d).name;
  case ast_node_kind::namespace_alias_decl_node: return static_cast<const ast_namespace_alias_decl &>(d).alias;
  default: return {};
  }
}

// Check both declaration orders. Keep existing overloads on ordinary pages
// unchanged, while requiring an inline function to introduce a fresh name.
inline bool check_inline_names(const ny::ast_program &program, const inline_origins &origins,
                               bool fold, ny::analysis_session *analysis) {
  if (origins.empty()) return true;
  std::unordered_map<std::string, const ny::ast_decl *> seen;
  std::string scope;
  for (const auto &decl : program.declarations) {
    if (!decl) continue;
    if (decl->kind == ny::ast_node_kind::module_decl_node) {
      scope = static_cast<const ny::ast_module_decl &>(*decl).name;
      continue;
    }
    const auto name = declaration_name(*decl);
    if (name.empty()) continue;
    const auto key = scope + "::" + (fold ? matrix::fold_key(name) : name);
    const auto [previous, fresh] = seen.emplace(key, decl.get());
    if (fresh) continue;
    auto included = origins.find(decl.get());
    if (included == origins.end()) included = origins.find(previous->second);
    if (included != origins.end())
      return include_error(analysis, included->second, included->first->line,
                           "inline hive declaration conflicts with '" + name + "'");
  }
  return true;
}

// An embedded page can only refer to bytes in its own library. Keep logical
// paths relative to the host entry so relocating the library is harmless.
inline std::string fragment_entry(const std::string &host, const std::string &relative) {
  namespace fs = std::filesystem;
  const auto entry = (fs::path(host).parent_path() / relative).lexically_normal();
  if (entry.empty() || entry.has_root_path() || *entry.begin() == ".." ||
      entry.generic_string().find('\\') != std::string::npos)
    return {};
  return entry.generic_string();
}

} // namespace hive

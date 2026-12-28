#pragma once
#include "ast.hpp"
#include "semantic_index.hpp"
#include <map>
#include <optional>
#include <set>
#include <string>
#include <vector>

namespace ny {
struct analysis_fix {
  std::size_t start, length;
  std::string replacement, description;
};
struct analysis_diagnostic {
  std::string code, severity, message, path, hint;
  std::optional<std::size_t> start, length;
  std::optional<analysis_fix> fix;
};
struct reflected_declaration {
  std::string kind, name, qualified_name, type_name, source_path;
  int line = 0, parent_id = -1;
  bool is_public = false, semantic_checked = false;
};
struct reflected_associated_type {
  int owner_id, line;
  std::string name;
  std::optional<std::string> type;
};
struct reflected_trait_default {
  int owner_id, line;
  std::string name;
  bool inherited;
};
struct reflected_effect {
  int owner_id, line;
  effect_limit limit;
  bool verified;
};
struct reflected_precondition {
  int owner_id, line;
  bool verified;
};
struct reflected_invariant {
  int owner_id, loop_line, line;
  bool verified;
};
struct reflected_property {
  int owner_id, line;
  bool conditional, verified;
};
struct reflected_annotation {
  int owner_id;
  std::string name, arguments;
  int line;
  std::optional<std::vector<annotation_argument>> typed_arguments;
};
struct proof_record;
struct proof_source_unit {
  const ast_program &program;
  const std::string &path;
  bool original_spans;
};
struct analysis_session {
  std::string primary_path, logical_path, language, stdin_source;
  bool source_stdin = false, workspace_stdin = false, semantic_checked = false, truncated = false;
  bool primary_reflection = false;
  bool semantic_requested = false;
  bool proof_requested = false;
  std::string proof_snapshot;
  void capture_proofs(const proof_record &record, const std::vector<proof_source_unit> &units);
  // Text editor responses snapshot the complete source graph as UTF-8.
  // Hivemind and library containers cannot participate in that contract.
  bool semantic_binary_dependencies = false;
  std::optional<semantic_index> semantics;
  std::optional<std::size_t> completion_cursor;
  std::optional<completion_result> completion;
  std::optional<std::size_t> signature_cursor;
  std::optional<signature_result> signature;
  bool signature_recovered = false;
  bool warnings_as_errors = false;
  std::set<std::string> disabled_rules;
  std::size_t reflection_bytes = 0;
  std::map<std::string, std::string> sources;
  // Digests describe the exact disk bytes consumed by analysis, including
  // textual preprocessor includes and binary library containers. They are
  // separate from the bounded diagnostic/editor source snapshots.
  std::map<std::string, std::string> dependencies;
  bool dependencies_consistent = true;
  std::optional<std::string> native_runtime, native_linker;
  // Ordered /LIBPATH roots for the deterministic Windows MSVC link route.
  // An empty list means native toolchain closure is not reported on Windows.
  std::vector<std::string> native_library_paths;
  std::set<std::string> compiler_files;
  // Loaded compiler-code identity is independent of the consumed source graph.
  // Unknown/partial host discovery must never authorize incremental reuse.
  bool compiler_files_complete = false;
  // Canonical native source paths only. Binary-library identities never use
  // this map, and unrelated buffers are not added to the compilation graph.
  std::map<std::string, std::string> workspace_sources;
  std::size_t workspace_read_bytes = 0;
  std::vector<analysis_diagnostic> diagnostics;
  std::size_t diagnostic_bytes = 0;
  std::vector<reflected_declaration> declarations;
  std::vector<reflected_annotation> annotations;
  std::vector<reflected_precondition> preconditions;
  std::vector<reflected_effect> effects;
  std::vector<reflected_associated_type> associated_types;
  std::vector<reflected_trait_default> trait_defaults;
  std::vector<reflected_invariant> invariants;
  std::vector<reflected_property> properties;
  void add(std::string code, std::string severity, std::string message,
           const std::string &path = {}, int line = 0, int column = 0,
           int length = 0, std::string hint = {});
  void reflect(const ast_program &program, const std::string &path);
  void lint();
  std::string json(bool success) const;
  std::string semantic_json() const;
  std::string completion_json() const;
  std::string signature_json() const;
  std::string companion_source() const;
  bool workspace_source_exists(const std::string &path) const;
  std::optional<std::string> read_workspace_source(const std::string &path);
  bool is_hive_source(const std::string &path) const;
  void record_workspace_source(const std::string &path, const std::string &source);
  void record_dependency(const std::string &path, const std::string &contents);
  void record_dependency_digest(const std::string &path, const std::string &digest);
};
// Compare ASCII suffixes without case-folding the source path.
std::string source_extension(const std::string &path);
std::string analysis_source_identity(const std::string &path);
void validate_analysis_utf8(const std::string &text);
using compilation_entry = int (*)(int, char **, analysis_session *);
int run_analysis_cli(int argc, char **argv, compilation_entry compile);
} // namespace ny

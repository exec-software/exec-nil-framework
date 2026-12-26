#pragma once
#include "ast.hpp"
#include <map>

namespace ny {
struct proof_diagnostic {
  int line;
  std::string message;
};

// Only exact free-function bindings selected in this semantic session enter
// this table. Keep the table out of the AST so repeated analysis starts fresh.
struct proof_call {
  const ast_function_decl *target;
  std::string source_file;
  bool discharged = false;
  const ast_function_decl *owner = nullptr;
};
using proof_calls = std::map<const ast_call_expr *, proof_call>;

// Optional, per-analysis evidence. Terms form a subject-local DAG in
// postorder. Indices identify earlier terms, never solver object addresses.
struct proof_node {
  std::string op, value;
  std::vector<unsigned> args;
};
struct proof_query {
  std::string kind, expected;
  int line;
  unsigned root;
};
struct proof_subject {
  const ast_function_decl *declaration = nullptr; // Session-local metadata only.
  const ast_function_decl *owner = nullptr;
  std::string name, source_file, kind;
  int line = 0;
  std::vector<std::string> parameters;
  std::string result;
  std::vector<proof_node> nodes;
  std::vector<proof_query> queries;
  // Only function subjects have a caller-visible relation. These roots
  // are for comparing contracts, separate from the actual solver queries.
  std::optional<unsigned> types, requires_id, ensures, coverage;
};
struct proof_record {
  std::vector<proof_subject> subjects;
  std::string solver_version;
  std::size_t node_count = 0, query_count = 0, edge_count = 0;
};

// These passes run only on fully type-checked source. Failure (including
// the absence of the solver) prevents emission even under --no-typecheck.
std::optional<proof_diagnostic> check_properties(const ast_function_decl &fn, proof_calls &calls,
                                                 proof_record *record = nullptr);
std::optional<proof_diagnostic> check_closed_call(const ast_call_expr &call, proof_calls &calls,
                                                 proof_record *record = nullptr);
} // namespace ny

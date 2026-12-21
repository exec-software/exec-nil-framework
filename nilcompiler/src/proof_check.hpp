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
};
using proof_calls = std::map<const ast_call_expr *, proof_call>;

// These passes run only on fully type-checked source. Failure (including
// the absence of the solver) prevents emission even under --no-typecheck.
std::optional<proof_diagnostic> check_properties(const ast_function_decl &fn, proof_calls &calls);
std::optional<proof_diagnostic> check_closed_call(const ast_call_expr &call, proof_calls &calls);
} // namespace ny

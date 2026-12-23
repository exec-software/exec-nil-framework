#pragma once
#include "ast.hpp"

namespace ny {
struct proof_diagnostic {
  int line;
  std::string message;
};

// This pass runs only on fully type-checked free functions. Failure (including
// the absence of the solver) prevents emission even under --no-typecheck.
std::optional<proof_diagnostic> check_properties(const ast_function_decl &fn);
} // namespace ny

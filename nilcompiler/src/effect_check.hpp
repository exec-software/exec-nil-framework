/*
 * Copyright (C) 2008 - 2026 Execute Software.  All rights reserved.
 * SPDX-License-Identifier: MIT
 * See the LICENSE file in the project root for license terms.
 */
#pragma once

#include "ast.hpp"
#include <map>

namespace ny {
struct effect_diagnostic {
  int line;
  std::string message, source_file;
};
struct effect_check_result {
  std::vector<ast_function_decl *> subjects;
  std::optional<effect_diagnostic> error;
};

// Run after type resolution. Only the caller can grant a checked marker,
// once all other source diagnostics and proof obligations have succeeded.
effect_check_result check_effects(
    ast_program &program, const std::map<const ast_function_decl *, std::string> &names,
    bool enabled);
} // namespace ny

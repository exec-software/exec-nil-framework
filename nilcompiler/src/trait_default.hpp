/*
 * Copyright (C) 2008 - 2026 Execute Software.  All rights reserved.
 * SPDX-License-Identifier: MIT
 * See the LICENSE file in the project root for license terms.
 */
#pragma once

#include "ast.hpp"
#include <map>

namespace ny {
// Instantiate the parsed method before checking it. Each implementation owns
// its body, including all expressions to which the checker attaches evidence.
std::shared_ptr<ast_function_decl> instantiate_trait_default(
    const ast_function_decl &method,
    const std::map<std::string, std::string> &substitutions);
} // namespace ny

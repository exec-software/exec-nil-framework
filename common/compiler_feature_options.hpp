/*
 * Copyright (C) 2008 - 2026 Execute Software.  All rights reserved.
 * SPDX-License-Identifier: MIT
 * See the LICENSE file in the project root for license terms.
 */
#ifndef NIL_COMPILER_FEATURE_OPTIONS_HPP
#define NIL_COMPILER_FEATURE_OPTIONS_HPP

#include "../nilcompiler/src/compiler_features.hpp"

#include <string>
#include <vector>

namespace nil::detail {
// Use the compiler's own allowlist. Forward only explicit settings, in order,
// so a default invocation remains compatible with older compiler overrides.
struct compiler_feature_options {
  ny::compiler_features effective;
  std::vector<std::string> arguments;

  bool parse(const std::string &option) {
    if (!ny::parse_compiler_feature(option, effective)) return false;
    arguments.push_back(option);
    return true;
  }

  void append_to(std::vector<std::string> &command) const {
    command.insert(command.end(), arguments.begin(), arguments.end());
  }
};

inline constexpr const char *compiler_feature_help =
    "  --associated-types, --no-associated-types\n"
    "  --trait-defaults, --no-trait-defaults\n"
    "  --branch-ownership, --no-branch-ownership\n"
    "  --pattern-loops, --no-pattern-loops\n"
    "  --effects, --no-effects\n"
    "  --refinements, --no-refinements\n"
    "  --proofs, --no-proofs\n"
    "  These checks default to on. The last setting for each check wins.\n"
    "  --cfg-feature=NAME    Enable a named source feature (repeatable).\n";
} // namespace nil::detail

#endif

/*
 * Copyright (C) 2008 - 2026 Execute Software.  All rights reserved.
 * SPDX-License-Identifier: MIT
 * See the LICENSE file in the project root for license terms.
 */
#ifndef NY_COMPILER_FEATURES_HPP
#define NY_COMPILER_FEATURES_HPP

#include <string_view>

namespace ny {
struct compiler_features {
  bool associated_types = true;
  bool trait_defaults = true;
  bool branch_ownership = true;
  bool proofs = true;
  bool effects = true;
  bool pattern_loops = true;
};

// Apply flags in command-line order, leaving unrelated options to each CLI.
inline bool parse_compiler_feature(std::string_view option, compiler_features &features) {
  if (option == "--associated-types" || option == "--no-associated-types")
    features.associated_types = option == "--associated-types";
  else if (option == "--trait-defaults" || option == "--no-trait-defaults")
    features.trait_defaults = option == "--trait-defaults";
  else if (option == "--branch-ownership" || option == "--no-branch-ownership")
    features.branch_ownership = option == "--branch-ownership";
  else if (option == "--effects" || option == "--no-effects")
    features.effects = option == "--effects";
  else if (option == "--proofs" || option == "--no-proofs")
    features.proofs = option == "--proofs";
  else if (option == "--pattern-loops" || option == "--no-pattern-loops")
    features.pattern_loops = option == "--pattern-loops";
  else
    return false;
  return true;
}
} // namespace ny

#endif

#ifndef NIL_PATTERN_LOOP_HPP
#define NIL_PATTERN_LOOP_HPP

#include "ast.hpp"

namespace ny {

// A bare name would bind unconditionally, including a misspelled variant.
// Use only the qualified forms the ordinary enum match can lower.
inline bool is_loop_pattern(const ast_pattern &pattern) {
  if (pattern.kind != ast_pattern_kind::constructor_pattern ||
      (pattern.name.find('.') == std::string::npos &&
       pattern.name.find("::") == std::string::npos))
    return false;
  if (pattern.subpatterns.empty()) return true;
  if (pattern.subpatterns.size() != 1) return false;
  const auto kind = pattern.subpatterns.front().kind;
  return kind == ast_pattern_kind::variable_pattern ||
         kind == ast_pattern_kind::wildcard_pattern;
}

// Both surfaces expand to an ordinary loop and a two-arm statement match.
// The match evaluates the subject once, owns the binding scope, and exits
// via the existing cleanup-aware loop break on the first mismatch.
inline ast_stmt_ptr make_pattern_loop(ast_pattern pattern, ast_expr_ptr subject,
                                      ast_stmt_ptr body, int line) {
  std::vector<ast_match_arm> arms;
  arms.emplace_back(std::move(pattern), std::move(body));
  arms.emplace_back(ast_pattern{}, make_break_stmt(line));
  auto loop = std::make_shared<ast_loop_stmt>(
      make_match_stmt(std::move(subject), std::move(arms), line), line);
  loop->pattern_loop = true;
  return loop;
}

} // namespace ny
#endif

// Included in namespace hive after binary_reader::node. The outer node is
// owned by decode_expr or decode_stmt, including its final close.
std::vector<ny::ast_switch_arm> binary_reader::decode_switch_arms() {
  std::vector<ny::ast_switch_arm> arms;
  while (at(opcode::arm)) {
    node arm(*this);
    auto label = at(opcode::block) ? nullptr : decode_expr();
    arms.push_back({std::move(label), decode_block(), arm.line, {}});
    arm.close();
  }
  return arms;
}

ny::ast_expr_ptr binary_reader::decode_pattern_expr(const node &n) {
  auto target = decode_expr();
  if (n.op == opcode::switch_expr)
    return std::make_shared<ny::ast_switch_expr>(std::move(target),
                                                 decode_switch_arms(), n.line);

  std::vector<ny::ast_match_case> cases;
  while (at(opcode::arm)) {
    node arm(*this);
    auto pattern = decode_expr();
    ny::ast_expr_ptr guard;
    if (at(opcode::guard)) {
      node g(*this);
      guard = decode_expr();
      g.close();
    }
    // The shared AST wraps an arm's result in a single expression statement.
    auto value = decode_expr();
    auto body = std::make_shared<ny::ast_expr_stmt>(value, value->line);
    cases.emplace_back(std::move(pattern), std::move(guard), std::move(body));
    arm.close();
  }
  return std::make_shared<ny::ast_match_expr>(std::move(target),
                                              std::move(cases), n.line);
}

ny::ast_stmt_ptr binary_reader::decode_pattern_stmt(const node &n) {
  if (n.op == opcode::break_target) {
    auto brk = std::make_shared<ny::ast_break_stmt>(n.line);
    const auto target = read_byte();
    if (target > 1)
      error(pos_ - 1, "invalid break target");
    brk->target = target ? ny::break_target_kind::switch_
                         : ny::break_target_kind::nearest;
    if (!at(opcode::close))
      brk->value = decode_expr();
    return brk;
  }

  auto target = decode_expr();
  if (n.op == opcode::switch_stmt)
    return std::make_shared<ny::ast_switch_stmt>(std::move(target),
                                                 decode_switch_arms(), n.line);

  using pk = ny::ast_pattern_kind;
  using kind = ny::ast_node_kind;
  auto read_pattern = [&](auto &self) -> ny::ast_pattern {
    node p(*this, opcode::pattern);
    ny::ast_pattern pat;
    if (at(opcode::close)) {
      pat.kind = pk::wildcard_pattern;
      pat.name = "_";
    } else if (at_string()) {
      pat.kind = pk::constructor_pattern;
      pat.name = type(true); // The empty constructor denotes a tuple.
      while (at(opcode::pattern))
        pat.subpatterns.push_back(self(self));
    } else {
      auto leaf = decode_expr();
      pat.kind = pk::literal_pattern;
      pat.literal_kind = leaf->kind;
      switch (leaf->kind) {
      case kind::identifier_expr_node:
        pat.kind = pk::variable_pattern;
        pat.name = static_cast<const ny::ast_identifier_expr &>(*leaf).name;
        if (pat.name == "_")
          error(p.start, "a wildcard must use an empty pattern");
        break;
      case kind::number_literal_node:
        pat.literal_value =
            static_cast<const ny::ast_number_literal &>(*leaf).value;
        break;
      case kind::string_literal_node:
        pat.literal_value =
            static_cast<const ny::ast_string_literal &>(*leaf).value;
        break;
      case kind::char_literal_node:
        pat.literal_value =
            static_cast<const ny::ast_char_literal &>(*leaf).value;
        break;
      case kind::boolean_literal_node:
        pat.literal_value =
            static_cast<const ny::ast_boolean_literal &>(*leaf).value ? "true"
                                                                      : "false";
        break;
      default:
        error(p.start, "expected a literal, binding or constructor pattern");
      }
    }
    p.close();
    return pat;
  };

  std::vector<ny::ast_match_arm> arms;
  while (at(opcode::arm)) {
    node arm(*this);
    auto pattern = read_pattern(read_pattern);
    ny::ast_expr_ptr guard;
    if (at(opcode::guard)) {
      node g(*this);
      guard = decode_expr();
      g.close();
    }
    arms.emplace_back(std::move(pattern), decode_stmt(), std::move(guard));
    arm.close();
  }
  return std::make_shared<ny::ast_match_stmt>(std::move(target),
                                              std::move(arms), n.line);
}

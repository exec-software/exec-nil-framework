// Included in namespace hive. The outer close belongs to encode_expr/stmt.
void binary_writer::encode_switch_arms(
    const std::vector<ny::ast_switch_arm> &arms) {
  for (const auto &arm : arms) {
    put(opcode::arm);
    if (arm.label)
      encode_expr(arm.label);
    encode_body(arm.body);
    put(opcode::close);
  }
}

void binary_writer::encode_pattern_expr(const ny::ast_expr &e) {
  if (e.kind == kind::switch_expr_node) {
    const auto &sw = static_cast<const ny::ast_switch_expr &>(e);
    put(opcode::switch_expr);
    encode_expr(sw.target);
    encode_switch_arms(sw.arms);
    return;
  }
  const auto &match = static_cast<const ny::ast_match_expr &>(e);
  put(opcode::match_expr);
  encode_expr(match.target);
  for (const auto &arm : match.cases) {
    put(opcode::arm);
    encode_expr(arm.pattern);
    if (arm.guard) {
      put(opcode::guard);
      encode_expr(arm.guard);
      put(opcode::close);
    }
    const auto &body = checked(arm.body, "missing match expression result");
    require(body.kind == kind::expr_stmt_node,
            "match expression arms require a single value expression");
    encode_expr(static_cast<const ny::ast_expr_stmt &>(body).expression);
    put(opcode::close);
  }
}

void binary_writer::encode_pattern_stmt(const ny::ast_stmt &s) {
  if (s.kind == kind::break_stmt_node) {
    const auto &brk = static_cast<const ny::ast_break_stmt &>(s);
    if (brk.target == ny::break_target_kind::loop) {
      require(!brk.value, "a loop break cannot carry a value");
      put(opcode::break_);
      return;
    }
    put(opcode::break_target);
    put(brk.target == ny::break_target_kind::switch_ ? 1 : 0);
    if (brk.value)
      encode_expr(brk.value);
    return;
  }
  if (s.kind == kind::switch_stmt_node) {
    const auto &sw = static_cast<const ny::ast_switch_stmt &>(s);
    put(opcode::switch_stmt);
    encode_expr(sw.target);
    encode_switch_arms(sw.arms);
    return;
  }

  using pk = ny::ast_pattern_kind;
  auto write_pattern = [&](auto &self, const ny::ast_pattern &p) -> void {
    put(opcode::pattern);
    require(p.kind == pk::constructor_pattern || p.subpatterns.empty(),
            "only constructor patterns can have subpatterns");
    switch (p.kind) {
    case pk::wildcard_pattern:
      require(p.name.empty() || p.name == "_", "invalid wildcard pattern");
      break;
    case pk::variable_pattern:
      require(!p.name.empty() && p.name != "_", "invalid pattern binding");
      put(opcode::identifier);
      put_string(p.name);
      break;
    case pk::constructor_pattern:
      put_string(p.name);
      for (const auto &child : p.subpatterns)
        self(self, child);
      break;
    case pk::literal_pattern:
      switch (p.literal_kind) {
      case kind::number_literal_node:
        put(opcode::number_lit);
        put_number(p.literal_value);
        break;
      case kind::string_literal_node:
        put(opcode::string_lit);
        put_string(p.literal_value);
        break;
      case kind::char_literal_node:
        require(p.literal_value.size() == 1,
                "a character must contain one byte");
        put(opcode::char_lit);
        put_string(p.literal_value);
        break;
      case kind::boolean_literal_node:
        require(p.literal_value == "true" || p.literal_value == "false",
                "invalid boolean pattern");
        put(opcode::boolean_lit);
        put(opcode::byte_);
        put(p.literal_value == "true" ? 1 : 0);
        break;
      default:
        require(false, "invalid pattern literal type");
      }
      break;
    }
    put(opcode::close);
  };

  const auto &match = static_cast<const ny::ast_match_stmt &>(s);
  put(opcode::match_stmt);
  encode_expr(match.target);
  for (const auto &arm : match.arms) {
    put(opcode::arm);
    write_pattern(write_pattern, arm.pattern);
    if (arm.guard) {
      put(opcode::guard);
      encode_expr(arm.guard);
      put(opcode::close);
    }
    encode_stmt(arm.body);
    put(opcode::close);
  }
}

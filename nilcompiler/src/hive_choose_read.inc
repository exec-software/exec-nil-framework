// Included in graph_reader::instructions. Each arm owns its effect chain and
// yields into a value switch, so only the selected arm can run at runtime.
case opcode::g_choose: {
  sequence();
  auto condition = operand();
  ++choice_depth;
  // Loops defined outside the value switch are not legal break targets.
  auto yes = region(incoming, false, true);
  auto no = region(incoming, false, true);
  --choice_depth;
  std::vector<ny::ast_switch_arm> arms{
      {std::make_shared<ny::ast_boolean_literal>(true, line), yes, yes->line, {}},
      {nullptr, no, no->line, {}}};
  result = std::make_shared<ny::ast_switch_expr>(
      std::move(condition), std::move(arms), line);
  break;
}
case opcode::g_yield: {
  if (!needs_yield)
    r.error(n.start, "graph yield outside a choice arm");
  sequence();
  auto exit = std::make_shared<ny::ast_break_stmt>(line);
  exit->target = ny::break_target_kind::switch_;
  exit->value = operand();
  out.push_back(std::move(exit));
  terminated = true;
  break;
}

// The protected body, ordered handlers and cleanup are independent scopes.
// The attempt is the only effect that escapes. Runtime fault dispatch and
// unwinding use the same checked nodes as binary tree source.
case opcode::g_attempt: {
  sequence();
  auto body = region(incoming, in_loop);
  const auto count = natural();
  if (count > 4096)
    r.error(n.start, "graph attempt exceeds 4096 handlers");
  std::vector<std::shared_ptr<ny::ast_fault_handler>> handlers;
  for (std::size_t i = 0; i < count; ++i) {
    auto handler = std::make_shared<ny::ast_fault_handler>(
        std::nullopt, "", nullptr, nullptr, line);
    handler->body = region(incoming, in_loop, false, handler.get());
    handlers.push_back(std::move(handler));
  }
  auto cleanup = r.at(opcode::g_region) ? region(incoming, in_loop) : nullptr;
  if (handlers.empty() && !cleanup)
    r.error(n.start, "graph attempt requires a handler or cleanup");
  out.push_back(std::make_shared<ny::ast_attempt_stmt>(
      std::move(body), std::move(handlers), std::move(cleanup), line));
  break;
}
case opcode::g_handler: {
  if (!active_handler || !active_handler->variable.empty())
    r.error(n.start, "graph handler binding outside handler entry");
  sequence();
  auto type = r.type(true);
  if (!type.empty())
    active_handler->fault_type = std::move(type);
  active_handler->line = line;
  active_handler->variable = "__hvb_" + std::to_string(id);
  live.emplace(id, binding{active_handler->variable, false});
  locals.push_back(id);
  break;
}
case opcode::g_raise:
case opcode::g_rethrow: {
  sequence();
  auto value = operand();
  if (n.op == opcode::g_rethrow &&
      (!active_handler ||
       active_handler->variable !=
           static_cast<const ny::ast_identifier_expr &>(*value).name))
    r.error(n.start, "graph rethrow requires the current handler binding");
  out.push_back(std::make_shared<ny::ast_raise_stmt>(std::move(value), line));
  raised = true;
  break;
}

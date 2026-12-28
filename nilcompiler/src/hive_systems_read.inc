// Included in namespace hive after binary_reader::node. The caller owns the
// outer node, including its close. Tuple positions are implicit in wire order.
ny::ast_expr_ptr binary_reader::decode_system_expr(const node &n) {
  if (n.op != opcode::tuple_lit)
    n.fail("tuple literal");
  std::vector<std::pair<std::string, ny::ast_expr_ptr>> fields;
  while (!at_end() && !at(opcode::close))
    fields.emplace_back(std::to_string(fields.size()), decode_expr());
  if (fields.empty())
    error(n.start, "a tuple requires at least one element");
  auto tuple = std::make_shared<ny::ast_struct_literal_expr>(
      "tuple", std::move(fields), std::vector<std::string>{}, n.line);
  tuple->tuple_literal = true;
  return tuple;
}

ny::ast_decl_ptr binary_reader::decode_system_decl(const node &n, bool pub) {
  if (n.op != opcode::tuple_decl)
    n.fail("tuple declaration");
  if (pub)
    error(n.start, "tuple destructuring cannot be public");
  const bool mut = take(flag::mut);
  const auto bindings = params();
  if (bindings.empty())
    error(n.start, "tuple destructuring requires at least one binding");
  auto decl = std::make_shared<ny::ast_variable_decl>("", nullptr, std::nullopt,
                                                      mut, false, n.line);
  for (const auto &p : bindings) {
    if (p.type_name || p.default_value || p.is_mut || p.is_ref || p.is_variadic)
      error(p.line - 1, "tuple declaration expects a name-only binding");
    decl->tuple_bindings.push_back(std::make_shared<ny::ast_variable_decl>(
        p.name, nullptr, std::nullopt, mut, false, p.line));
  }
  decl->initializer = decode_expr();
  return decl;
}

ny::ast_stmt_ptr binary_reader::decode_system_stmt(const node &n) {
  if (n.op == opcode::asm_stmt) {
    auto target = type();
    // Keep the template byte-exact, including tabs, line breaks and '$'.
    // The common NIL lowering validates the target and bounded instruction set.
    auto assembly = std::make_shared<ny::ast_asm_stmt>(read_string(), n.line);
    assembly->target = std::move(target);
    if (at_string())
      assembly->output = name();
    assembly->inputs = expressions();
    return assembly;
  }
  if (n.op != opcode::for_tuple)
    n.fail("tuple loop");
  auto bindings = params();
  if (bindings.empty())
    error(n.start, "tuple loop requires at least one binding");
  for (const auto &p : bindings) {
    if (p.type_name || p.default_value || p.is_ref || p.is_variadic)
      error(p.line - 1, "tuple loop expects a name and optional mut flag");
  }
  auto iterable = decode_expr();
  auto loop = std::make_shared<ny::ast_for_in_stmt>(
      std::move(bindings), std::move(iterable), decode_block(), n.line);
  loop->tuple_pattern = true; // A singleton still destructures its element.
  return loop;
}

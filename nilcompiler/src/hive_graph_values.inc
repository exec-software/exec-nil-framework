// Cases in graph_reader::instructions. All arguments are already evaluated
// graph values. No strings in a formatted expression are parsed for holes.
case opcode::g_typed_array:
case opcode::g_array:
case opcode::g_tuple:
case opcode::g_struct:
case opcode::g_format: {
  sequence();
  if (n.op == opcode::g_typed_array)
    declared_type = "array<" + r.type() + ">";
  const bool tuple = n.op == opcode::g_tuple;
  const bool record = n.op == opcode::g_struct;
  const auto type_name = record ? r.type() : std::string("tuple");
  const auto count = natural();
  if (count > 65536 || (tuple && !count))
    r.error(n.start, "invalid graph aggregate element count");
  if (record || tuple) {
    std::vector<std::pair<std::string, expr>> fields;
    std::unordered_set<std::string> labels;
    for (std::size_t i = 0; i < count; ++i) {
      auto label = tuple ? std::to_string(i) : r.name();
      if (record && !labels.insert(label).second)
        r.error(n.start, "duplicate graph struct field");
      fields.emplace_back(std::move(label), operand());
    }
    auto value = std::make_shared<ny::ast_struct_literal_expr>(
        type_name, std::move(fields), std::vector<std::string>{}, line);
    value->tuple_literal = tuple;
    result = value;
  } else if (n.op == opcode::g_array || n.op == opcode::g_typed_array) {
    std::vector<expr> elements;
    for (std::size_t i = 0; i < count; ++i)
      elements.push_back(operand());
    result = std::make_shared<ny::ast_array_literal_expr>(std::move(elements), line);
  } else {
    std::vector<ny::interpolated_part> parts;
    for (std::size_t i = 0; i < count; ++i)
      parts.push_back({false, {}, operand()});
    auto text = std::make_shared<ny::ast_interpolated_string_expr>(
        std::move(parts), line);
    text->explicit_syntax = true;
    result = text;
  }
  break;
}
case opcode::g_apply: {
  sequence();
  const auto flags = r.read_byte();
  if (flags & ~7u)
    r.error(n.start, "invalid graph call flags");
  expr receiver = (flags & 2) ? operand() : nullptr;
  auto name = r.name();
  if (name.rfind("__hvb_", 0) == 0)
    r.error(n.start, "reserved graph identifier");
  expr target;
  if (receiver)
    target = std::make_shared<ny::ast_member_access_expr>(receiver, name, line);
  else
    target = std::make_shared<ny::ast_identifier_expr>(name, line);
  const auto parameters = natural();
  if (parameters > 4096)
    r.error(n.start, "too many graph type arguments");
  std::vector<std::string> types, labels;
  for (std::size_t i = 0; i < parameters; ++i)
    types.push_back(r.type());
  const auto count = natural();
  if (count > 4096 || ((flags & 4) && !count))
    r.error(n.start, "invalid graph argument count");
  std::vector<expr> args;
  for (std::size_t i = 0; i < count; ++i) {
    if (flags & 4)
      labels.push_back(r.type(true));
    args.push_back(operand(role::argument));
  }
  auto call = std::make_shared<ny::ast_call_expr>(
      target, std::move(args), std::move(types), line);
  call->argument_names = std::move(labels);
  if (flags & 1)
    discard(call);
  else
    result = call;
  break;
}
case opcode::g_asm: {
  sequence();
  auto target = r.type();
  auto assembly = std::make_shared<ny::ast_asm_stmt>(r.read_string(), line);
  assembly->target = std::move(target);
  if (const auto output = operand(role::cell, true))
    assembly->output = static_cast<const ny::ast_identifier_expr &>(*output).name;
  const auto count = natural();
  if (count > 4096)
    r.error(n.start, "too many graph assembly inputs");
  for (std::size_t i = 0; i < count; ++i)
    assembly->inputs.push_back(operand());
  out.push_back(std::move(assembly));
  break;
}

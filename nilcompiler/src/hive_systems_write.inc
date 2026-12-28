// Included in namespace hive alongside the source AST validation helpers.
// Each encoder emits the opcode and payload, leaving the final close to its
// caller.
void binary_writer::encode_system_expr(const ny::ast_expr &e) {
  if (e.kind != kind::struct_literal_expr_node)
    unsupported(e);
  const auto &tuple = static_cast<const ny::ast_struct_literal_expr &>(e);
  require(tuple.tuple_literal && tuple.type_name == "tuple" &&
              tuple.type_args.empty() && !tuple.fields.empty(),
          "expected a nonempty structural tuple");
  put(opcode::tuple_lit);
  for (std::size_t i = 0; i < tuple.fields.size(); ++i) {
    require(tuple.fields[i].first == std::to_string(i),
            "tuple fields must be in positional order");
    encode_expr(tuple.fields[i].second);
  }
}

void binary_writer::encode_system_decl(const ny::ast_decl &d) {
  if (d.kind != kind::variable_decl_node)
    unsupported(d);
  const auto &tuple = static_cast<const ny::ast_variable_decl &>(d);
  require(!tuple.is_public() && !tuple.is_const && tuple.name.empty() &&
              !tuple.tuple_bindings.empty(),
          "expected a local tuple declaration");
  put(opcode::tuple_decl);
  if (tuple.is_mut)
    put(flag::mut);
  for (const auto &binding : tuple.tuple_bindings) {
    const auto &v = checked(binding, "missing tuple binding");
    require(!v.name.empty() && !v.is_public() && !v.is_const &&
                v.is_mut == tuple.is_mut && !v.initializer &&
                v.tuple_bindings.empty(),
            "expected a plain tuple binding");
    encode_param(
        ny::ast_param(v.name, std::nullopt, false, v.line, std::nullopt));
  }
  encode_expr(tuple.initializer);
}

void binary_writer::encode_system_stmt(const ny::ast_stmt &s) {
  if (s.kind == kind::asm_stmt_node) {
    const auto &a = static_cast<const ny::ast_asm_stmt &>(s);
    require(!a.target.empty() && (!a.output || !a.output->empty()),
            "expected an assembly target and optional output name");
    put(opcode::asm_stmt);
    put_string(a.target);
    put_string(a.assembly_code);
    if (a.output)
      put_string(*a.output);
    for (const auto &input : a.inputs)
      encode_expr(input);
    return;
  }
  if (s.kind != kind::for_in_stmt_node)
    unsupported(s);
  const auto &loop = static_cast<const ny::ast_for_in_stmt &>(s);
  require(!loop.variables.empty() &&
              (loop.tuple_pattern || loop.variables.size() > 1),
          "expected a tuple loop");
  put(opcode::for_tuple);
  for (const auto &p : loop.variables) {
    require(!p.name.empty() && !p.default_value && !p.is_ref && !p.is_variadic,
            "expected a tuple loop binding");
    // Loop element types are inferred by the checker, never written bindings.
    encode_param(
        ny::ast_param(p.name, std::nullopt, p.is_mut, p.line, std::nullopt));
  }
  encode_expr(loop.iterable);
  encode_body(loop.body);
}

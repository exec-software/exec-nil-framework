// Included in namespace hive alongside the source AST validation helpers.
// encode_decl writes the outer close. Each nested method owns its own close.
void binary_writer::encode_object(const ny::ast_decl &d) {
  auto begin = [&](opcode op, const ny::ast_decl &decl) {
    put(op);
    if (decl.is_public())
      put(flag::public_);
  };
  auto callable = [&](const ny::ast_function_decl &f) {
    require(f.visibility == ny::visibility_kind::visibility_private ||
                f.visibility == ny::visibility_kind::visibility_public,
            "restricted method visibility is unsupported");
    require(!f.ai_context, "opaque AI context metadata is unsupported");
    require(d.kind == kind::class_decl_node ||
                (!f.is_virtual && !f.is_abstract && !f.is_override),
            "only class methods can carry dispatch flags");
    const bool imported = f.has_annotations() &&
                          f.annotations.front().has_name("nil_import");
    if (imported) {
      require(d.kind == kind::function_decl_node && !f.body &&
                  f.generic_params.empty() && f.proof_clauses.empty() &&
                  f.test_blocks.empty() && f.example_blocks.empty(),
              "NIL imports are bodiless, non-generic declarations");
      for (const auto &p : f.params)
        require(p.type_name && !p.default_value && !p.is_variadic && !p.is_mut,
                "NIL imports require fixed, typed parameters");
    }
    begin(imported ? opcode::nil_import : opcode::function_decl, f);
    if (f.is_virtual)
      put(flag::virtual_);
    if (f.is_abstract)
      put(flag::abstract_);
    if (f.is_override)
      put(flag::override_);
    put_string(f.name);
    encode_generics(f.generic_params);
    for (const auto &p : f.params)
      encode_param(p);
    if (f.return_type)
      put_string(*f.return_type);
    if (imported)
      return;
    for (const auto &proof : f.proof_clauses) {
      require(d.kind == kind::function_decl_node, "postconditions need a free function");
      put(opcode::postcondition);
      put_string(proof.binder);
      encode_expr(proof.predicate);
      if (proof.guard)
        encode_expr(proof.guard);
      put(opcode::close);
    }
    if (f.is_abstract || d.kind == kind::trait_decl_node)
      require(!f.body, "abstract and trait methods cannot have a body");
    else
      encode_body(f.body);
    for (const auto &test : f.test_blocks)
      encode_decl(test);
    for (const auto &example : f.example_blocks)
      encode_decl(example);
  };
  auto methods =
      [&](const std::vector<std::shared_ptr<ny::ast_function_decl>> &items) {
        for (const auto &method : items) {
          callable(checked(method, "missing method"));
          put(opcode::close);
        }
      };

  switch (d.kind) {
  case kind::function_decl_node:
    callable(static_cast<const ny::ast_function_decl &>(d));
    break;
  case kind::class_decl_node: {
    const auto &c = static_cast<const ny::ast_class_decl &>(d);
    begin(opcode::class_decl, c);
    if (c.is_abstract)
      put(flag::abstract_);
    put_string(c.name);
    encode_generics(c.generic_params);
    for (const auto &base : c.base_classes) {
      put(opcode::base_class);
      put_string(base);
      put(opcode::close);
    }
    for (const auto &field : c.fields) {
      put_string(field.name);
      put_string(field.type_name);
    }
    methods(c.methods);
    break;
  }
  case kind::trait_decl_node: {
    const auto &t = static_cast<const ny::ast_trait_decl &>(d);
    begin(opcode::trait_decl, t);
    put_string(t.name);
    encode_generics(t.generic_params);
    methods(t.methods);
    break;
  }
  case kind::impl_decl_node: {
    const auto &i = static_cast<const ny::ast_impl_decl &>(d);
    require(!i.is_public(),
            "set visibility on individual implementation methods");
    put(opcode::impl_decl);
    put_string(i.target_type);
    if (i.trait_name)
      put_string(*i.trait_name);
    encode_generics(i.generic_params);
    methods(i.methods);
    break;
  }
  default:
    unsupported(d);
  }
}

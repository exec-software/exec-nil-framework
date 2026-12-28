// Included in namespace hive after binary_reader::node is defined.
// The caller owns the outer node and has consumed its visibility flag.
ny::ast_decl_ptr binary_reader::decode_object(const node &n, bool pub) {
  // A method reuses function_decl. Only its enclosing object determines
  // whether a signature needs a body and which dispatch flags are legal.
  auto callable = [&](const node &fn, bool visible) {
    const bool member = n.op == opcode::class_decl;
    const bool virt = member && take(flag::virtual_);
    const bool abstract = member && take(flag::abstract_);
    const bool replacement = member && take(flag::override_);
    auto id = name();
    auto gp = generics();
    auto args = params();
    auto ret = optional_type();
    std::vector<ny::ast_proof_clause> proofs;
    while (at(opcode::postcondition)) {
      node claim(*this);
      if (n.op != opcode::function_decl)
        error(claim.start, "postconditions require a free function");
      ny::ast_proof_clause proof;
      proof.line = claim.line;
      proof.binder = name();
      proof.predicate = decode_expr();
      if (!at(opcode::close))
        proof.guard = decode_expr();
      proofs.push_back(std::move(proof));
      claim.close();
    }
    ny::ast_stmt_ptr body;
    if (abstract || n.op == opcode::trait_decl) {
      if (at(opcode::block) || at(opcode::graph))
        error(pos_, "abstract and trait methods cannot have a body");
    } else {
      body = decode_function_body(args);
    }
    auto function = std::make_shared<ny::ast_function_decl>(
        std::move(id), std::move(args), std::move(ret), std::move(body),
        std::move(gp), visible, fn.line);
    function->proof_clauses = std::move(proofs);
    while (at(opcode::test_block)) {
      auto test = decode_test();
      auto &tests = test->type == ny::test_type::example ? function->example_blocks
                                                        : function->test_blocks;
      tests.push_back(std::move(test));
    }
    function->is_virtual = virt;
    function->is_abstract = abstract;
    function->is_override = replacement;
    function->source_file = filename_;
    return function;
  };
  if (n.op == opcode::function_decl)
    return callable(n, pub);

  auto methods = [&]() {
    std::vector<std::shared_ptr<ny::ast_function_decl>> result;
    while (at(opcode::function_decl)) {
      node fn(*this);
      result.push_back(callable(fn, take(flag::public_)));
      fn.close();
    }
    return result;
  };

  if (n.op == opcode::impl_decl) {
    if (pub)
      error(n.start, "set visibility on individual implementation methods");
    auto target = type();
    auto trait = optional_type();
    auto gp = generics();
    return std::make_shared<ny::ast_impl_decl>(
        std::move(target), std::move(trait), std::move(gp), methods(), n.line);
  }
  if (n.op == opcode::trait_decl) {
    auto id = name();
    auto gp = generics();
    return std::make_shared<ny::ast_trait_decl>(std::move(id), std::move(gp),
                                                methods(), pub, n.line);
  }

  const bool abstract = take(flag::abstract_);
  auto id = name();
  auto gp = generics();
  std::vector<std::string> bases;
  while (at(opcode::base_class)) {
    node base(*this);
    bases.push_back(type());
    base.close();
  }
  std::vector<ny::ast_struct_field> fields;
  while (at_string()) {
    const auto line = static_cast<int>(pos_ + 1);
    fields.push_back({name(), type(), line, {}});
  }
  auto result = std::make_shared<ny::ast_class_decl>(
      std::move(id), std::move(bases), std::move(fields), methods(),
      std::move(gp), abstract, n.line);
  result->is_pub = pub;
  result->visibility = pub ? ny::visibility_kind::visibility_public
                           : ny::visibility_kind::visibility_private;
  return result;
}

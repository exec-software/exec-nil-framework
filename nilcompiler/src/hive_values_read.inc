// Structured values use the same checking and lowering paths as the other
// frontends. Literal fields are already separated from expressions on the wire.
ny::ast_expr_ptr binary_reader::decode_value(const node &n) {
  if (n.op == opcode::named_call) {
    auto callee = decode_expr();
    auto types = type_args();
    std::vector<ny::ast_expr_ptr> args;
    std::vector<std::string> labels;
    while (at_string()) {
      labels.push_back(type(true));
      args.push_back(decode_expr());
    }
    if (labels.empty())
      error(n.start, "a named call requires arguments");
    auto call = std::make_shared<ny::ast_call_expr>(
        callee, std::move(args), std::move(types), n.line);
    call->argument_names = std::move(labels);
    return call;
  }
  if (n.op == opcode::interpolation) {
    const auto mode = read_byte();
    if (mode > 1)
      error(n.start, "invalid interpolation mode");
    std::vector<ny::interpolated_part> parts;
    while (!at_end() && !at(opcode::close)) {
      if (at_string())
        parts.push_back({true, read_string(), nullptr});
      else
        parts.push_back({false, {}, decode_expr()});
    }
    auto text = std::make_shared<ny::ast_interpolated_string_expr>(
        std::move(parts), n.line);
    text->explicit_syntax = mode != 0;
    return text;
  }
  if (n.op == opcode::query) {
    auto query = std::make_shared<ny::ast_query_expr>(n.line);
    query->binding.line = static_cast<int>(pos_ + 1);
    query->binding.name = name();
    query->source = decode_expr();
    const auto flags = read_byte();
    if ((flags & ~31u) || ((flags & 4) && !(flags & 2)))
      error(pos_ - 1, "invalid query clauses");
    if (flags & 1)
      query->predicate = decode_expr();
    if (flags & 2)
      query->order_key = decode_expr();
    query->descending = (flags & 4) != 0;
    if (flags & 8)
      query->skip = decode_expr();
    if (flags & 16)
      query->take = decode_expr();
    query->projection = decode_expr();
    return query;
  }
  if (n.op == opcode::hotreload) {
    auto method = name();
    return std::make_shared<ny::ast_hotreload_expr>(
        std::move(method), expressions(), n.line);
  }
  ny::markup_structure document;
  std::size_t directives = 0;
  while (!at_end() && !at(opcode::close)) {
    const auto line = static_cast<int>(pos_ + 1);
    if (at_string()) {
      document.literal(read_string(), line);
    } else {
      node item(*this, opcode::markup_item);
      const auto tag = read_byte();
      if ((tag == 3 || tag == 7) && ++directives > 128)
        error(item.start, "markup directive nesting exceeds 128");
      switch (tag) {
      case 1: case 2: document.hole(decode_expr(), tag == 2, line); break;
      case 3: document.open_when(decode_expr(), line); break;
      case 4: document.else_arm(decode_expr(), line); break;
      case 5: document.else_arm(nullptr, line); break;
      case 6: case 8:
        if (!directives)
          error(item.start, "unmatched markup close");
        --directives;
        document.close_directive(tag == 6 ? 1 : 2, line);
        break;
      case 7: {
        auto row = name();
        document.open_repeat(std::move(row), decode_expr(), line);
        break;
      }
      default: error(item.start, "invalid markup item kind");
      }
      item.close();
    }
    if (document.failed())
      error(line - 1, document.error);
  }
  document.finish(n.line);
  if (document.failed())
    error(n.start, document.error);
  auto markup = std::make_shared<ny::ast_markup_expr>(n.line);
  markup->items = std::move(document.items);
  return markup;
}

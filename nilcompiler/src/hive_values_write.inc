void binary_writer::encode_value(const ny::ast_expr &e) {
  if (e.kind == kind::interpolated_string_expr_node) {
    const auto &s = static_cast<const ny::ast_interpolated_string_expr &>(e);
    put(opcode::interpolation);
    put(s.explicit_syntax ? 1 : 0);
    for (const auto &part : s.parts) {
      if (part.is_literal)
        put_string(part.literal_value);
      else
        encode_expr(part.expression);
    }
    return;
  }
  if (e.kind == kind::hotreload_expr_node) {
    const auto &h = static_cast<const ny::ast_hotreload_expr &>(e);
    put(opcode::hotreload);
    put_string(h.method);
    for (const auto &arg : h.args)
      encode_expr(arg);
    return;
  }
  if (e.kind == kind::query_expr_node) {
    const auto &q = static_cast<const ny::ast_query_expr &>(e);
    require(!q.descending || q.order_key, "descending query needs an order key");
    put(opcode::query);
    put_string(q.binding.name);
    encode_expr(q.source);
    put((q.predicate ? 1 : 0) | (q.order_key ? 2 : 0) |
        (q.descending ? 4 : 0) | (q.skip ? 8 : 0) | (q.take ? 16 : 0));
    for (const auto &clause : {q.predicate, q.order_key, q.skip, q.take})
      if (clause)
        encode_expr(clause);
    encode_expr(q.projection);
    return;
  }
  const auto &doc = static_cast<const ny::ast_markup_expr &>(e);
  put(opcode::markup);
  using item_kind = ny::ast_markup_item::item_kind;
  for (const auto &item : doc.items) {
    if (item.kind == item_kind::literal) {
      put_string(item.text);
      continue;
    }
    put(opcode::markup_item);
    switch (item.kind) {
    case item_kind::hole:
      put(item.escape == "raw" ? 2 : 1);
      encode_expr(item.expr);
      break;
    case item_kind::when_begin:
    case item_kind::else_when:
      put(item.kind == item_kind::when_begin ? 3 : 4);
      encode_expr(item.expr);
      break;
    case item_kind::else_arm: put(5); break;
    case item_kind::end_when: put(6); break;
    case item_kind::repeat_begin:
      put(7);
      put_string(item.binding);
      encode_expr(item.expr);
      break;
    case item_kind::end_repeat: put(8); break;
    default: unsupported(e);
    }
    put(opcode::close);
  }
}

#include "hive_codec.hpp"
#include "numeric_literal.hpp"

#include <limits>
#include <stdexcept>
#include <utility>

namespace hive {
namespace {

using kind = ny::ast_node_kind;

void require(bool condition, const char *message) {
  if (!condition)
    throw std::invalid_argument(std::string("cannot encode Hivemind: ") +
                                message);
}

template <typename T>
const T &checked(const std::shared_ptr<T> &node, const char *missing) {
  require(node != nullptr, missing);
  require(!node->has_annotations(), "annotations are unsupported");
  return *node;
}

[[noreturn]] void unsupported(const ny::ast_node &node) {
  throw std::invalid_argument(
      "cannot encode Hivemind: unsupported AST node kind " +
      std::to_string(static_cast<int>(node.kind)) + " at line " +
      std::to_string(node.line));
}

} // namespace

#include "hive_objects_write.inc"
#include "hive_systems_write.inc"
#include "hive_patterns_write.inc"
#include "hive_values_write.inc"

void binary_writer::put_string(const std::string &s) {
  if (s.size() <= std::numeric_limits<std::uint8_t>::max()) {
    put(opcode::str);
    put(static_cast<std::uint8_t>(s.size()));
  } else {
    require(s.size() <= std::numeric_limits<std::uint32_t>::max(),
            "string length exceeds the 32-bit wire limit");
    put(opcode::long_str);
    for (unsigned shift = 0; shift < 32; shift += 8)
      put(static_cast<std::uint8_t>(s.size() >> shift));
  }
  out_.append(s);
}

void binary_writer::put_number(const std::string &s) {
  // Preserve the literal's original digits and exponent through serialization.
  require(!s.empty() && s.size() <= std::numeric_limits<std::uint8_t>::max(),
          "a numeric literal must contain 1 to 255 bytes");
  double real;
  ny::integer_literal_info integer;
  const auto *error = ny::is_floating_literal_spelling(s)
                          ? ny::parse_floating_literal(s, real)
                          : ny::parse_integer_literal(s, integer);
  if (error)
    throw std::invalid_argument(std::string("cannot encode Hivemind: ") +
                                error);
  put(opcode::num);
  put(static_cast<std::uint8_t>(s.size()));
  out_.append(s);
}

std::string binary_writer::encode(const ny::ast_program &program) {
  out_.clear();
  require(!program.declarations.empty(), "empty program");
  require(!program.has_annotations(), "program annotations are unsupported");
  for (const auto &decl : program.declarations)
    encode_decl(decl);
  return std::move(out_);
}

void binary_writer::encode_generics(
    const std::vector<ny::ast_generic_param> &params) {
  for (const auto &param : params) {
    put(opcode::generic_param);
    put_string(param.name);
    for (const auto &bound : param.bounds)
      put_string(bound);
    put(opcode::close);
  }
}

void binary_writer::encode_type_args(const std::vector<std::string> &args) {
  for (const auto &type : args) {
    put(flag::type_arg);
    put_string(type);
  }
}

void binary_writer::encode_param(const ny::ast_param &p) {
  put(opcode::param);
  put_string(p.name);
  if (p.type_name)
    put_string(*p.type_name);
  if (p.is_mut)
    put(flag::mut);
  if (p.is_variadic)
    put(flag::variadic);
  if (p.is_ref)
    put(flag::ref);
  if (p.default_value)
    encode_expr(*p.default_value);
  put(opcode::close);
}

void binary_writer::encode_decl(const ny::ast_decl_ptr &declaration) {
  require(declaration != nullptr, "missing declaration");
  const auto &d = *declaration;
  const bool imported = d.has_annotations() &&
      d.annotations.front().has_name("nil_import");
  if (imported) {
    require(d.kind == kind::function_decl_node && d.annotations.size() == 1 &&
                !d.annotations.front().args,
            "expected a bare NIL import");
  } else if (d.has_annotations()) {
    put(opcode::decorated_decl);
    for (const auto &attribute : d.annotations) {
      require(attribute.typed_arguments && !attribute.has_name("nil_import") &&
                  !attribute.has_name("nil_binding_cell"),
              "expected typed source annotation arguments");
      put(opcode::annotation);
      put_string(attribute.name);
      put(attribute.args ? 1 : 0);
      require(attribute.args || attribute.typed_arguments->empty(),
              "unmarked annotation arguments");
      for (const auto &arg : *attribute.typed_arguments) {
        put_string(arg.name.value_or(""));
        put_string(arg.kind);
        put_string(arg.value);
      }
      put(opcode::close);
    }
  }
  require(d.visibility == ny::visibility_kind::visibility_private ||
              d.visibility == ny::visibility_kind::visibility_public,
          "restricted visibility is unsupported");
  auto begin = [&](opcode op, const std::string &name) {
    put(op);
    if (d.is_public())
      put(flag::public_);
    put_string(name);
  };

  switch (d.kind) {
  case kind::module_decl_node:
    begin(opcode::module_decl,
          static_cast<const ny::ast_module_decl &>(d).name);
    break;
  case kind::function_decl_node:
  case kind::class_decl_node:
  case kind::trait_decl_node:
  case kind::impl_decl_node:
    encode_object(d);
    break;
  case kind::variable_decl_node: {
    const auto &v = static_cast<const ny::ast_variable_decl &>(d);
    require(!v.is_mut || !v.is_const, "a constant cannot be mutable");
    if (!v.tuple_bindings.empty()) {
      encode_system_decl(d);
      break;
    }
    begin(opcode::variable_decl, v.name);
    if (v.type_name)
      put_string(*v.type_name);
    if (v.is_mut)
      put(flag::mut);
    if (v.is_const)
      put(flag::constant);
    if (v.initializer)
      encode_expr(v.initializer);
    break;
  }
  case kind::import_decl_node: {
    const auto &i = static_cast<const ny::ast_import_decl &>(d);
    begin(opcode::import_decl, i.module_path);
    for (const auto &name : i.names)
      put_string(name);
    if (i.is_glob)
      put(flag::glob);
    break;
  }
  case kind::namespace_alias_decl_node: {
    const auto &a = static_cast<const ny::ast_namespace_alias_decl &>(d);
    require(a.imports_target, "namespace aliases must import their target");
    begin(opcode::namespace_alias, a.alias);
    put_string(a.target_module);
    break;
  }
  case kind::struct_decl_node: {
    const auto &s = static_cast<const ny::ast_struct_decl &>(d);
    require(!s.concrete_generic_type, "cannot serialize a synthesized struct");
    begin(opcode::struct_decl, s.name);
    encode_generics(s.generic_params);
    for (const auto &field : s.fields) {
      put_string(field.name);
      put_string(field.type_name);
    }
    break;
  }
  case kind::enum_decl_node: {
    const auto &e = static_cast<const ny::ast_enum_decl &>(d);
    begin(opcode::enum_decl, e.name);
    encode_generics(e.generic_params);
    for (const auto &variant : e.variants) {
      put_string(variant.name);
      require(!variant.associated_type || !variant.associated_type->empty(),
              "empty enum variant payload type");
      // An explicit empty field distinguishes adjacent payload-free variants.
      put_string(variant.associated_type.value_or(""));
    }
    break;
  }
  case kind::type_alias_decl_node: {
    const auto &a = static_cast<const ny::ast_type_alias_decl &>(d);
    begin(opcode::type_alias_decl, a.name);
    encode_generics(a.generic_params);
    put_string(a.target_type);
    break;
  }
  case kind::test_block_node: {
    const auto &t = static_cast<const ny::ast_test_block &>(d);
    require(!t.is_public() && t.generators.empty(),
            "public tests and custom generators are unsupported");
    require(t.type >= ny::test_type::unit &&
                t.type <= ny::test_type::integration,
            "invalid test type");
    put(opcode::test_block);
    put_string(t.description);
    put(static_cast<std::uint8_t>(t.type));
    encode_body(t.body);
    break;
  }
  default:
    unsupported(d);
  }
  put(opcode::close);
  if (d.has_annotations() && !imported)
    put(opcode::close);
}

void binary_writer::encode_body(const ny::ast_stmt_ptr &body) {
  require(body && body->kind == kind::block_stmt_node, "expected a block body");
  if (const auto *graph = dynamic_cast<const graph_block *>(body.get())) {
    out_.append(graph->wire);
    return;
  }
  encode_stmt(body);
}

void binary_writer::encode_stmt(const ny::ast_stmt_ptr &statement) {
  const auto &s = checked(statement, "missing statement");
  switch (s.kind) {
  case kind::block_stmt_node:
    put(opcode::block);
    for (const auto &child :
         static_cast<const ny::ast_block_stmt &>(s).statements)
      encode_stmt(child);
    break;
  case kind::return_stmt_node: {
    const auto &r = static_cast<const ny::ast_return_stmt &>(s);
    put(opcode::return_);
    if (r.value)
      encode_expr(r.value);
    break;
  }
  case kind::println_stmt_node:
    put(opcode::println);
    for (const auto &arg : static_cast<const ny::ast_println_stmt &>(s).args)
      encode_expr(arg);
    break;
  case kind::expr_stmt_node:
    put(opcode::expr_stmt);
    encode_expr(static_cast<const ny::ast_expr_stmt &>(s).expression);
    break;
  case kind::decl_stmt_node:
    put(opcode::decl_stmt);
    encode_decl(static_cast<const ny::ast_decl_stmt &>(s).declaration);
    break;
  case kind::if_stmt_node: {
    const auto &i = static_cast<const ny::ast_if_stmt &>(s);
    put(opcode::if_stmt);
    encode_expr(i.condition);
    encode_body(i.then_branch);
    if (i.else_branch) {
      if (i.else_branch->kind == kind::if_stmt_node)
        encode_stmt(i.else_branch);
      else
        encode_body(i.else_branch);
    }
    break;
  }
  case kind::while_stmt_node: {
    const auto &w = static_cast<const ny::ast_while_stmt &>(s);
    put(opcode::while_stmt);
    encode_expr(w.condition);
    encode_body(w.body);
    break;
  }
  case kind::for_in_stmt_node: {
    const auto &f = static_cast<const ny::ast_for_in_stmt &>(s);
    if (f.tuple_pattern || f.variables.size() > 1) {
      encode_system_stmt(s);
      break;
    }
    const auto &v = f.variables.empty() ? f.variable : f.variables.front();
    require(!v.type_name && !v.default_value && !v.is_mut && !v.is_ref &&
                !v.is_variadic,
            "expected a plain loop binding");
    put(opcode::for_in);
    put_string(v.name);
    encode_expr(f.iterable);
    encode_body(f.body);
    break;
  }
  case kind::loop_stmt_node:
    put(opcode::loop);
    encode_body(static_cast<const ny::ast_loop_stmt &>(s).body);
    break;
  case kind::asm_stmt_node:
    encode_system_stmt(s);
    break;
  case kind::match_stmt_node:
  case kind::switch_stmt_node:
  case kind::break_stmt_node:
    encode_pattern_stmt(s);
    break;
  case kind::continue_stmt_node:
    put(opcode::continue_);
    break;
  case kind::raise_stmt_node: {
    const auto &r = static_cast<const ny::ast_raise_stmt &>(s);
    put(opcode::raise_stmt);
    if (r.fault_expr)
      encode_expr(r.fault_expr);
    break;
  }
  case kind::deallocate_stmt_node:
    put(opcode::deallocate_stmt);
    encode_expr(static_cast<const ny::ast_deallocate_stmt &>(s).ptr);
    break;
  case kind::attempt_stmt_node: {
    const auto &a = static_cast<const ny::ast_attempt_stmt &>(s);
    put(opcode::attempt_stmt);
    encode_body(a.body);
    for (const auto &handler : a.handlers) {
      const auto &h = checked(handler, "missing fault handler");
      put(opcode::handler);
      require(!h.fault_type || !h.fault_type->empty(), "empty fault type");
      put_string(h.fault_type.value_or(""));
      put_string(h.variable);
      if (h.guard)
        encode_expr(h.guard);
      encode_body(h.body);
      put(opcode::close);
    }
    if (a.recover)
      encode_body(a.recover);
    break;
  }
  case kind::inline_test_stmt_node:
    put(opcode::inline_test_stmt);
    encode_decl(static_cast<const ny::ast_inline_test_stmt &>(s).test);
    break;
  default:
    unsupported(s);
  }
  put(opcode::close);
}

void binary_writer::encode_expr(const ny::ast_expr_ptr &expression) {
  const auto &e = checked(expression, "missing expression");
  switch (e.kind) {
  // Leaf nodes end at the end of their immediate field.
  case kind::identifier_expr_node:
    put(opcode::identifier);
    put_string(static_cast<const ny::ast_identifier_expr &>(e).name);
    return;
  case kind::string_literal_node:
    put(opcode::string_lit);
    put_string(static_cast<const ny::ast_string_literal &>(e).value);
    return;
  case kind::char_literal_node: {
    const auto &value = static_cast<const ny::ast_char_literal &>(e).value;
    require(value.size() == 1, "a character must contain one byte");
    put(opcode::char_lit);
    put_string(value);
    return;
  }
  case kind::number_literal_node:
    put(opcode::number_lit);
    put_number(static_cast<const ny::ast_number_literal &>(e).value);
    return;
  case kind::boolean_literal_node:
    put(opcode::boolean_lit);
    put(opcode::byte_);
    put(static_cast<const ny::ast_boolean_literal &>(e).value ? 1 : 0);
    return;
  case kind::markup_expr_node:
  case kind::query_expr_node:
  case kind::hotreload_expr_node:
  case kind::interpolated_string_expr_node:
    encode_value(e);
    break;
  case kind::match_expr_node:
  case kind::switch_expr_node:
    encode_pattern_expr(e);
    break;
  case kind::call_expr_node: {
    const auto &c = static_cast<const ny::ast_call_expr &>(e);
    require(c.argument_names.empty() || c.argument_names.size() == c.args.size(),
            "wrong number of call labels");
    put(c.argument_names.empty() ? opcode::call : opcode::named_call);
    encode_expr(c.callee);
    encode_type_args(c.type_args);
    for (std::size_t i = 0; i < c.args.size(); ++i) {
      if (!c.argument_names.empty())
        put_string(c.argument_names[i]);
      encode_expr(c.args[i]);
    }
    break;
  }
  case kind::binary_expr_node: {
    const auto &b = static_cast<const ny::ast_binary_expr &>(e);
    require(valid_operator(b.op, false), "invalid binary operator");
    put(opcode::binary);
    put(static_cast<std::uint8_t>(b.op));
    encode_expr(b.left);
    encode_expr(b.right);
    break;
  }
  case kind::unary_expr_node: {
    const auto &u = static_cast<const ny::ast_unary_expr &>(e);
    require(valid_operator(u.op, true), "invalid unary operator");
    put(opcode::unary);
    put(static_cast<std::uint8_t>(u.op));
    encode_expr(u.operand);
    break;
  }
  case kind::member_access_expr_node: {
    const auto &m = static_cast<const ny::ast_member_access_expr &>(e);
    put(opcode::member_access);
    encode_expr(m.object);
    put_string(m.member_name);
    break;
  }
  case kind::cast_expr_node: {
    const auto &c = static_cast<const ny::ast_cast_expr &>(e);
    put(opcode::cast);
    encode_expr(c.operand);
    put_string(c.target_type);
    break;
  }
  case kind::assignment_expr_node: {
    const auto &a = static_cast<const ny::ast_assignment_expr &>(e);
    put(opcode::assignment);
    encode_expr(a.target);
    encode_expr(a.value);
    break;
  }
  case kind::array_literal_expr_node:
    put(opcode::array_lit);
    for (const auto &item :
         static_cast<const ny::ast_array_literal_expr &>(e).elements)
      encode_expr(item);
    break;
  case kind::struct_literal_expr_node: {
    const auto &s = static_cast<const ny::ast_struct_literal_expr &>(e);
    if (s.tuple_literal) {
      encode_system_expr(e);
      break;
    }
    put(opcode::struct_lit);
    put_string(s.type_name);
    encode_type_args(s.type_args);
    for (const auto &field : s.fields) {
      put_string(field.first);
      encode_expr(field.second);
    }
    break;
  }
  case kind::if_expr_node: {
    const auto &i = static_cast<const ny::ast_if_expr &>(e);
    put(opcode::if_expr);
    encode_expr(i.condition);
    encode_expr(i.then_expr);
    encode_expr(i.else_expr);
    break;
  }
  case kind::index_expr_node: {
    const auto &i = static_cast<const ny::ast_index_expr &>(e);
    put(opcode::index_expr);
    encode_expr(i.object);
    encode_expr(i.index);
    break;
  }
  case kind::lambda_expr_node: {
    const auto &l = static_cast<const ny::ast_lambda_expr &>(e);
    put(opcode::lambda);
    for (const auto &p : l.params)
      encode_param(p);
    if (l.return_type)
      put_string(*l.return_type);
    encode_body(l.body);
    break;
  }
  case kind::assert_expr_node: {
    const auto &a = static_cast<const ny::ast_assert_expr &>(e);
    put(opcode::assert_expr);
    put_string(a.method);
    for (const auto &arg : a.args)
      encode_expr(arg);
    break;
  }
  case kind::ref_expr_node:
    put(opcode::ref_expr);
    encode_expr(static_cast<const ny::ast_ref_expr &>(e).operand);
    break;
  case kind::allocate_expr_node: {
    const auto &a = static_cast<const ny::ast_allocate_expr &>(e);
    put(opcode::allocate_expr);
    put_string(a.type_name);
    encode_expr(a.size);
    break;
  }
  case kind::try_expr_node:
    put(opcode::try_expr);
    encode_expr(static_cast<const ny::ast_try_expr &>(e).inner);
    break;
  default:
    unsupported(e);
  }
  put(opcode::close);
}

} // namespace hive

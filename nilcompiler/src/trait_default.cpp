/*
 * Copyright (C) 2008 - 2026 Execute Software.  All rights reserved.
 * SPDX-License-Identifier: MIT
 * See the LICENSE file in the project root for license terms.
 */
#include "trait_default.hpp"
#include <unordered_map>

namespace ny {
namespace {
using type_bindings = std::map<std::string, std::string>;

// A normal AST copy retains shared_ptr children. Both checking and lowering
// annotate those children, so a second implementation could silently change
// the receiver or result of a call in the first. Preserve any sharing *within*
// one method (e.g. test blocks), but never with its template or other impls.
class method_copy final : public ast_node::ast_visitor {
  type_bindings bindings_;
  std::unordered_map<const ast_node *, ast_node_ptr> copies_;

  template <class T> T &copy(const T &source) {
    auto result = std::make_shared<T>(source);
    copies_.emplace(&source, result);
    return *result;
  }

  template <class T> void clone(std::shared_ptr<T> &child) {
    if (!child) return;
    if (!copies_.count(child.get())) child->accept(*this);
    child = std::static_pointer_cast<T>(copies_.at(child.get()));
  }

  template <class T> void clone(std::vector<std::shared_ptr<T>> &children) {
    for (auto &child : children) clone(child);
  }

  // Type annotations are stored as text. Replace whole paths in a single
  // pass, including inside generic arguments, pointers and callback types.
  // Item must not replace lib::Item, or rewrite an inserted implementation
  // parameter that happens to have the same name as a trait parameter.
  void type(std::string &name) const {
    constexpr auto delimiters = "<>,()*&[]- \t\r\n";
    std::string result;
    std::size_t cursor = 0;
    while (cursor < name.size()) {
      const auto start = name.find_first_not_of(delimiters, cursor);
      result.append(name, cursor, start - cursor);
      if (start == std::string::npos) break;
      cursor = name.find_first_of(delimiters, start);
      const auto path = name.substr(start, cursor - start);
      const auto bound = bindings_.find(path);
      result += bound == bindings_.end() ? path : bound->second;
    }
    name = std::move(result);
  }

  void type(std::optional<std::string> &name) const {
    if (name) type(*name);
  }

  void types(std::vector<std::string> &names) const {
    for (auto &name : names) type(name);
  }

  void parameter(ast_param &param) {
    type(param.type_name);
    if (param.default_value) clone(*param.default_value);
  }

  void requirements(std::vector<ast_precondition> &conditions) {
    for (auto &condition : conditions) clone(condition.predicate);
  }

  template <class T> void switch_body(T &node) {
    clone(node.target);
    for (auto &arm : node.arms) {
      clone(arm.label);
      clone(arm.body);
    }
  }

  void visit(ast_variable_decl &d) override {
    auto &node = copy(d);
    type(node.type_name);
    clone(node.initializer);
    clone(node.tuple_bindings);
  }

  void visit(ast_type_alias_decl &d) override {
    auto &node = copy(d);
    auto outer = bindings_;
    for (const auto &param : d.generic_params) bindings_.erase(param.name);
    for (auto &param : node.generic_params) types(param.bounds);
    type(node.target_type);
    bindings_ = std::move(outer);
    // A local alias can shadow a bare type parameter for the rest of its
    // block. The qualified Self::Item spelling still refers to the trait.
    bindings_.erase(node.name);
  }

  void visit(ast_block_stmt &s) override {
    auto outer = bindings_;
    clone(copy(s).statements);
    bindings_ = std::move(outer);
  }

  void visit(ast_module_decl &d) override { copy(d); }
  void visit(ast_import_decl &d) override { copy(d); }
  void visit(ast_namespace_alias_decl &d) override { copy(d); }
  void visit(ast_expr_stmt &s) override { clone(copy(s).expression); }
  void visit(ast_println_stmt &s) override { clone(copy(s).args); }
  void visit(ast_asm_stmt &s) override { clone(copy(s).inputs); }
  void visit(ast_decl_stmt &s) override { clone(copy(s).declaration); }
  void visit(ast_return_stmt &s) override { clone(copy(s).value); }
  void visit(ast_loop_stmt &s) override { clone(copy(s).body); }
  void visit(ast_continue_stmt &s) override { copy(s); }
  void visit(ast_deallocate_stmt &s) override { clone(copy(s).ptr); }
  void visit(ast_test_block &s) override { clone(copy(s).body); }
  void visit(ast_inline_test_stmt &s) override { clone(copy(s).test); }
  void visit(ast_switch_stmt &s) override { switch_body(copy(s)); }

  void visit(ast_break_stmt &s) override {
    auto &node = copy(s);
    node.checked_target = nullptr;
    clone(node.value);
  }

  void visit(ast_if_stmt &s) override {
    auto &node = copy(s);
    clone(node.condition);
    clone(node.then_branch);
    clone(node.else_branch);
  }

  void visit(ast_while_stmt &s) override {
    auto &node = copy(s);
    clone(node.condition);
    requirements(node.invariants);
    clone(node.body);
  }

  void visit(ast_for_in_stmt &s) override {
    auto &node = copy(s);
    parameter(node.variable);
    for (auto &binding : node.variables) parameter(binding);
    clone(node.iterable);
    clone(node.body);
  }

  void visit(ast_match_stmt &s) override {
    auto &node = copy(s);
    clone(node.target);
    for (auto &arm : node.arms) {
      clone(arm.guard);
      clone(arm.body);
    }
  }

  void visit(ast_attempt_stmt &s) override {
    auto &node = copy(s);
    clone(node.body);
    clone(node.handlers);
    clone(node.recover);
  }

  void visit(ast_fault_handler &s) override {
    auto &node = copy(s);
    type(node.fault_type);
    clone(node.guard);
    clone(node.body);
  }

  void visit(ast_raise_stmt &s) override {
    auto &node = copy(s);
    node.checked_rethrow_handler = nullptr;
    clone(node.fault_expr);
  }

  void visit(ast_identifier_expr &e) override { copy(e); }
  void visit(ast_string_literal &e) override { copy(e); }
  void visit(ast_number_literal &e) override { copy(e); }
  void visit(ast_char_literal &e) override { copy(e); }
  void visit(ast_boolean_literal &e) override { copy(e); }
  void visit(ast_unary_expr &e) override { clone(copy(e).operand); }
  void visit(ast_ref_expr &e) override { clone(copy(e).operand); }
  void visit(ast_try_expr &e) override { clone(copy(e).inner); }
  void visit(ast_assert_expr &e) override { clone(copy(e).args); }
  void visit(ast_hotreload_expr &e) override { clone(copy(e).args); }
  void visit(ast_array_literal_expr &e) override { clone(copy(e).elements); }
  void visit(ast_switch_expr &e) override { switch_body(copy(e)); }

  void visit(ast_binary_expr &e) override {
    auto &node = copy(e);
    clone(node.left);
    clone(node.right);
  }

  void visit(ast_assignment_expr &e) override {
    auto &node = copy(e);
    clone(node.target);
    clone(node.value);
  }

  void visit(ast_call_expr &e) override {
    auto &node = copy(e);
    types(node.type_args);
    clone(node.callee);
    clone(node.args);
  }

  void visit(ast_member_access_expr &e) override {
    auto &node = copy(e);
    clone(node.object);
    clone(node.resolved_module_function);
  }

  void visit(ast_struct_literal_expr &e) override {
    auto &node = copy(e);
    type(node.type_name);
    types(node.type_args);
    for (auto &field : node.fields) clone(field.second);
  }

  void visit(ast_index_expr &e) override {
    auto &node = copy(e);
    clone(node.object);
    clone(node.index);
  }

  void visit(ast_if_expr &e) override {
    auto &node = copy(e);
    clone(node.condition);
    clone(node.then_expr);
    clone(node.else_expr);
  }

  void visit(ast_match_expr &e) override {
    auto &node = copy(e);
    clone(node.target);
    for (auto &arm : node.cases) {
      clone(arm.pattern);
      clone(arm.guard);
      clone(arm.body);
    }
  }

  void visit(ast_allocate_expr &e) override {
    auto &node = copy(e);
    type(node.type_name);
    clone(node.size);
  }

  void visit(ast_cast_expr &e) override {
    auto &node = copy(e);
    type(node.target_type);
    clone(node.operand);
  }

  void visit(ast_lambda_expr &e) override {
    auto &node = copy(e);
    for (auto &param : node.params) parameter(param);
    type(node.return_type);
    clone(node.body);
  }

  void visit(ast_interpolated_string_expr &e) override {
    for (auto &part : copy(e).parts) clone(part.expression);
  }

  void visit(ast_markup_expr &e) override {
    for (auto &item : copy(e).items) clone(item.expr);
  }

  void visit(ast_query_expr &e) override {
    auto &node = copy(e);
    parameter(node.binding);
    clone(node.source);
    clone(node.predicate);
    clone(node.order_key);
    clone(node.skip);
    clone(node.take);
    clone(node.projection);
  }

public:
  explicit method_copy(const type_bindings &bindings) : bindings_(bindings) {}

  std::shared_ptr<ast_function_decl> instantiate(const ast_function_decl &method) {
    auto result = std::make_shared<ast_function_decl>(method);
    for (const auto &param : result->generic_params) bindings_.erase(param.name);
    for (auto &param : result->generic_params) types(param.bounds);
    for (auto &param : result->params) parameter(param);
    type(result->return_type);
    requirements(result->preconditions);
    for (auto &clause : result->proof_clauses) {
      clone(clause.predicate);
      clone(clause.guard);
    }
    clone(result->body);
    clone(result->test_blocks);
    clone(result->example_blocks);
    return result;
  }
};
} // namespace

std::shared_ptr<ast_function_decl> instantiate_trait_default(
    const ast_function_decl &method, const type_bindings &substitutions) {
  return method_copy(substitutions).instantiate(method);
}
} // namespace ny

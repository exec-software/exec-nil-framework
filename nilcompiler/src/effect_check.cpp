/*
 * Copyright (C) 2008 - 2026 Execute Software.  All rights reserved.
 * SPDX-License-Identifier: MIT
 * See the LICENSE file in the project root for license terms.
 */
#include "effect_check.hpp"
#include "concurrency_contract.hpp"
#include <algorithm>
#include <set>
#include <utility>

namespace ny {
namespace {
using kind = ast_node_kind;
using limit = effect_limit;
using names_by_function = std::map<const ast_function_decl *, std::string>;

class effect_checker {
  const names_by_function &names_;
  effect_check_result result_;
  std::map<std::string, const ast_function_decl *> definitions_;
  bool has_globals_ = false;

  // A helper reached from an output-capable caller may need a second, stricter
  // check. Keying the worklist by both values handles recursive groups without
  // accepting a wider contract or recursively expanding every path.
  struct task {
    const ast_function_decl *function;
    limit allowed;
    std::size_t parent;
  };
  std::vector<task> tasks_;
  std::set<std::pair<const ast_function_decl *, limit>> seen_;
  std::size_t current_ = 0;
  std::vector<std::set<std::string>> scopes_;

  void enqueue(const ast_function_decl *fn, limit allowed, std::size_t parent) {
    if (seen_.emplace(fn, allowed).second) tasks_.push_back({fn, allowed, parent});
  }

  void reject(int line, const std::string &reason) {
    if (result_.error) return;
    const auto &here = tasks_[current_];
    std::string path = here.function->name;
    for (auto index = current_; tasks_[index].parent != index;) {
      index = tasks_[index].parent;
      if (path.size() > 512) { path = "... -> " + path; break; }
      path = tasks_[index].function->name + " -> " + path;
    }
    result_.error = effect_diagnostic{line, "Effect limit '" +
        std::string(here.allowed == limit::none ? "none" : "output") +
        "' in " + path + ": " + reason, here.function->source_file};
  }

  void declaration(ast_decl &decl, bool free_function, const std::string &path,
                   bool enabled) {
    auto *fn = free_function ? static_cast<ast_function_decl *>(&decl) : nullptr;
    if (fn) {
      fn->declared_effects.reset();
      fn->checked_effects = false;
    }
    for (const auto &a : decl.annotations) {
      if (!a.has_name("effects")) continue;
      const auto invalid = [&](const std::string &message) {
        if (!result_.error)
          result_.error = effect_diagnostic{a.line ? a.line : decl.line, message, path};
      };
      if (!fn) {
        invalid("Effect limits require a free function declaration");
        continue;
      }
      if (fn->declared_effects) {
        invalid("Effect limits may be declared only once per function");
        continue;
      }
      const auto *arg = a.typed_arguments && a.typed_arguments->size() == 1
                            ? &a.typed_arguments->front() : nullptr;
      if (!arg || arg->name || arg->kind != "symbol" ||
          (arg->value != "none" && arg->value != "output")) {
        invalid("Effect limit must be @effects(none) or @effects(output)");
        continue;
      }
      fn->declared_effects = arg->value == "none" ? limit::none : limit::output;
      result_.subjects.push_back(fn);
      if (!enabled) invalid("Effect limits are disabled by --no-effects");
    }
  }

  bool local(const std::string &name) const {
    return std::any_of(scopes_.rbegin(), scopes_.rend(),
                       [&](const auto &scope) { return scope.count(name); });
  }

  void identifier(const ast_identifier_expr &id) {
    if (id.resolved_global_name || !local(id.name))
      reject(id.line, "only local scalar bindings are allowed, found '" + id.name + "'");
  }

  void call(const ast_call_expr &value) {
    if (!value.callee || value.callee->kind != kind::identifier_expr_node ||
        !value.type_args.empty() || value.parallel_worker || !value.ownership_operation.empty())
      return reject(value.line, "only direct calls to ordinary scalar functions are allowed");
    const auto &id = static_cast<const ast_identifier_expr &>(*value.callee);
    const auto found = definitions_.find(id.resolved_function_name.value_or(""));
    if (!id.resolved_function_name || found == definitions_.end() || !found->second)
      return reject(value.line, "call to '" + id.name + "' needs an unambiguous source body");
    const auto *target = found->second;
    // Synthesized builtins (for example Matrix's clock) may not have a
    // source location. Point at the attempted call, not a synthetic line.
    if (!target->body || external(*target))
      return reject(value.line, "call to '" + id.name + "' has no checked source implementation");
    if (target->params.size() != value.args.size())
      return reject(value.line, "call to '" + id.name + "' requires exact arity");
    const auto allowed = tasks_[current_].allowed;
    if (allowed == limit::none && target->declared_effects == limit::output)
      return reject(value.line, "call to '" + id.name + "' permits output");
    for (const auto &argument : value.args) expr(argument.get());
    enqueue(target, target->declared_effects.value_or(allowed), current_);
  }

  void expr(const ast_expr *node) {
    if (!node || result_.error) return;
    switch (node->kind) {
    case kind::number_literal_node:
    case kind::boolean_literal_node:
      break;
    case kind::identifier_expr_node:
      identifier(static_cast<const ast_identifier_expr &>(*node)); break;
    case kind::call_expr_node:
      call(static_cast<const ast_call_expr &>(*node)); break;
    case kind::assignment_expr_node: {
      const auto &assignment = static_cast<const ast_assignment_expr &>(*node);
      if (!assignment.target || assignment.target->kind != kind::identifier_expr_node)
        return reject(node->line, "only assignments to local scalars are allowed");
      identifier(static_cast<const ast_identifier_expr &>(*assignment.target));
      expr(assignment.value.get()); break;
    }
    case kind::binary_expr_node: {
      const auto &binary = static_cast<const ast_binary_expr &>(*node);
      expr(binary.left.get()); expr(binary.right.get()); break;
    }
    case kind::unary_expr_node: {
      const auto &unary = static_cast<const ast_unary_expr &>(*node);
      if (unary.op == token_kind::amp || unary.op == token_kind::star)
        return reject(node->line, "address and pointer operations are unavailable");
      expr(unary.operand.get()); break;
    }
    case kind::cast_expr_node: {
      const auto &cast = static_cast<const ast_cast_expr &>(*node);
      if (!is_parallel_scalar(cast.inferred_type.value_or("")))
        return reject(node->line, "casts must remain scalar");
      expr(cast.operand.get()); break;
    }
    case kind::if_expr_node: {
      const auto &branch = static_cast<const ast_if_expr &>(*node);
      expr(branch.condition.get()); expr(branch.then_expr.get()); expr(branch.else_expr.get());
      break;
    }
    case kind::switch_expr_node: {
      const auto &value = static_cast<const ast_switch_expr &>(*node);
      cases(value.target, value.arms); break;
    }
    default:
      reject(node->line, "expression is outside the checked scalar operations");
    }
  }

  void scoped(const ast_stmt *body) {
    scopes_.emplace_back();
    stmt(body);
    scopes_.pop_back();
  }

  void cases(const ast_expr_ptr &target, const std::vector<ast_switch_arm> &arms) {
    expr(target.get());
    for (const auto &arm : arms) {
      expr(arm.label.get()); scoped(arm.body.get());
    }
  }

  void range_loop(const ast_for_in_stmt &loop) {
    const auto *range = loop.iterable && loop.iterable->kind == kind::call_expr_node
        ? static_cast<const ast_call_expr *>(loop.iterable.get()) : nullptr;
    if (!range || !range->callee || range->callee->kind != kind::identifier_expr_node ||
        range->args.empty() || range->args.size() > 2 || loop.tuple_pattern || loop.variables.size() != 1)
      return reject(loop.line, "only scalar range loops are supported");
    const auto &id = static_cast<const ast_identifier_expr &>(*range->callee);
    if (id.name != "range" || id.resolved_function_name || local(id.name))
      return reject(loop.line, "a counted loop requires the built-in range");
    for (const auto &bound : range->args) expr(bound.get());
    scopes_.emplace_back();
    scopes_.back().insert(loop.variables.front().name);
    stmt(loop.body.get());
    scopes_.pop_back();
  }

  void stmt(const ast_stmt *node) {
    if (!node || result_.error) return;
    switch (node->kind) {
    case kind::block_stmt_node:
      scopes_.emplace_back();
      for (const auto &item : static_cast<const ast_block_stmt &>(*node).statements)
        stmt(item.get());
      scopes_.pop_back();
      break;
    case kind::decl_stmt_node: {
      const auto &decl = static_cast<const ast_decl_stmt &>(*node).declaration;
      if (!decl || decl->kind != kind::variable_decl_node)
        return reject(node->line, "expected a local scalar declaration");
      const auto &value = static_cast<const ast_variable_decl &>(*decl);
      if (!value.initializer || !value.tuple_bindings.empty() ||
          !is_parallel_scalar(value.type_name.value_or("")))
        return reject(value.line, "local '" + value.name + "' needs an initialized scalar");
      expr(value.initializer.get());
      scopes_.back().insert(value.name);
      break;
    }
    case kind::expr_stmt_node:
      expr(static_cast<const ast_expr_stmt &>(*node).expression.get()); break;
    case kind::println_stmt_node: {
      if (tasks_[current_].allowed != limit::output)
        return reject(node->line, "console output requires @effects(output)");
      if (definitions_.count("println") || local("println"))
        return reject(node->line, "output requires the unshadowed println operation");
      for (const auto &arg : static_cast<const ast_println_stmt &>(*node).args) expr(arg.get());
      break;
    }
    case kind::return_stmt_node:
      expr(static_cast<const ast_return_stmt &>(*node).value.get()); break;
    case kind::if_stmt_node: {
      const auto &value = static_cast<const ast_if_stmt &>(*node);
      expr(value.condition.get()); scoped(value.then_branch.get()); scoped(value.else_branch.get());
      break;
    }
    case kind::while_stmt_node: {
      const auto &value = static_cast<const ast_while_stmt &>(*node);
      expr(value.condition.get()); scoped(value.body.get()); break;
    }
    case kind::loop_stmt_node:
      scoped(static_cast<const ast_loop_stmt &>(*node).body.get()); break;
    case kind::for_in_stmt_node:
      range_loop(static_cast<const ast_for_in_stmt &>(*node)); break;
    case kind::break_stmt_node:
      expr(static_cast<const ast_break_stmt &>(*node).value.get()); break;
    case kind::continue_stmt_node:
      break;
    case kind::switch_stmt_node: {
      const auto &value = static_cast<const ast_switch_stmt &>(*node);
      cases(value.target, value.arms); break;
    }
    case kind::match_stmt_node: {
      const auto &match = static_cast<const ast_match_stmt &>(*node);
      expr(match.target.get());
      for (const auto &arm : match.arms) {
        const auto &pattern = arm.pattern;
        if (pattern.kind == ast_pattern_kind::constructor_pattern ||
            (pattern.kind == ast_pattern_kind::literal_pattern &&
             pattern.literal_kind != kind::number_literal_node &&
             pattern.literal_kind != kind::boolean_literal_node))
          return reject(node->line, "only scalar match patterns are supported");
        scopes_.emplace_back();
        if (pattern.kind == ast_pattern_kind::variable_pattern)
          scopes_.back().insert(pattern.name);
        expr(arm.guard.get()); stmt(arm.body.get()); scopes_.pop_back();
      }
      break;
    }
    default:
      reject(node->line, "statement is outside the checked scalar operations");
    }
  }

  static bool external(const ast_function_decl &fn) {
    return std::any_of(fn.annotations.begin(), fn.annotations.end(), [](const auto &a) {
      return a.has_name("intrinsic") || a.has_name("interop") || a.has_name("extern");
    });
  }

  void function(const ast_function_decl &fn) {
    const auto name = names_.find(&fn);
    if (name == names_.end() || definitions_.at(name->second) != &fn)
      return reject(fn.line, "function must resolve to a unique module-level definition");
    if (!fn.body || !fn.generic_params.empty())
      return reject(fn.line, "expected a nongeneric source body");
    if (fn.name == "main" && has_globals_)
      return reject(fn.line, "main performs global initialization before its body");
    if (external(fn))
      return reject(fn.line, "external or intrinsic functions have no checked source body");
    if (fn.return_type && *fn.return_type != "void" && !is_parallel_scalar(*fn.return_type))
      return reject(fn.line, "only scalar or void results are supported");
    scopes_.clear();
    scopes_.emplace_back();
    for (const auto &param : fn.params) {
      if (param.is_ref || param.default_value || param.is_variadic ||
          !is_parallel_scalar(param.type_name.value_or("")))
        return reject(fn.line, "parameter '" + param.name + "' must be a copied scalar without a default");
      scopes_.back().insert(param.name);
    }
    stmt(fn.body.get());
  }

public:
  explicit effect_checker(const names_by_function &names) : names_(names) {}

  effect_check_result run(ast_program &program, bool enabled) {
    for (const auto &decl : program.declarations) {
      if (!decl) continue;
      declaration(*decl, decl->kind == kind::function_decl_node, decl->source_file, enabled);
      has_globals_ |= decl->kind == kind::variable_decl_node;
      const auto methods = [&](auto &owner) {
        for (const auto &method : owner.methods)
          if (method) declaration(*method, false, decl->source_file, enabled);
      };
      switch (decl->kind) {
      case kind::class_decl_node: methods(static_cast<ast_class_decl &>(*decl)); break;
      case kind::impl_decl_node: methods(static_cast<ast_impl_decl &>(*decl)); break;
      case kind::trait_decl_node: methods(static_cast<ast_trait_decl &>(*decl)); break;
      default: break;
      }
    }
    if (result_.subjects.empty() || result_.error) return std::move(result_);
    for (const auto &[fn, name] : names_) {
      auto [entry, unique] = definitions_.emplace(name, fn);
      if (!unique) entry->second = nullptr;
    }
    for (const auto *fn : result_.subjects)
      enqueue(fn, *fn->declared_effects, tasks_.size());
    for (; current_ < tasks_.size() && !result_.error; ++current_)
      function(*tasks_[current_].function);
    return std::move(result_);
  }
};
} // namespace

effect_check_result check_effects(ast_program &program, const names_by_function &names,
                                  bool enabled) {
  return effect_checker(names).run(program, enabled);
}
} // namespace ny

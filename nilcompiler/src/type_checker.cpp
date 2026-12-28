/*
 * Copyright (C) 2008 - 2026 Execute Software.  All rights reserved.
 * SPDX-License-Identifier: MIT
 * See the LICENSE file in the project root for license terms.
 */
#include "type_checker.hpp"
#include "definite_assignment.hpp"
#include "diagnostics.hpp"
#include "dynamic_type.hpp"
#include "checked_conversion_intrinsic.hpp"
#include "ui_intrinsic.hpp"
#include "game_intrinsic.hpp"
#include "webview_intrinsic.hpp"
#include "display_intrinsic.hpp"
#include "nil_contract.hpp"
#include "numeric_literal.hpp"
#include "scalar_text.hpp"
#include "ownership_check.hpp"
#include "effect_check.hpp"
#include "standard_namespace.hpp"
#include <algorithm>
#include <cctype>
#include <cstring> // for strlen
#include <functional>
#include <iostream>
#include <sstream>
#include <unordered_set>

namespace ny {

// Return only a known literal value. Computed numeric conversions retain the
// runtime 0/1 check; they must never acquire conventional nonzero truthiness.
static std::optional<double> numeric_boolean_literal(const ast_expr *value) {
  if (!value) return std::nullopt;
  if (value->kind == ast_node_kind::unary_expr_node) {
    const auto &unary = static_cast<const ast_unary_expr &>(*value);
    if (unary.op == token_kind::minus) {
      const auto operand = numeric_boolean_literal(unary.operand.get());
      if (operand) return -*operand;
    }
    return std::nullopt;
  }
  if (value->kind != ast_node_kind::number_literal_node) return std::nullopt;
  const auto &literal = static_cast<const ast_number_literal &>(*value).value;
  if (is_floating_literal_spelling(literal)) {
    double result = 0;
    if (!parse_floating_literal(literal, result)) return result;
  } else {
    integer_literal_info integer;
    if (!parse_integer_literal(literal, integer))
      return integer.negative ? -static_cast<double>(integer.magnitude)
                              : static_cast<double>(integer.magnitude);
  }
  return std::nullopt;
}

// Empty module markers are source-unit boundaries in a merged AST. They
// restore the root context without creating a module named "" or "::name".
static std::optional<std::string> module_context(const std::string &name) {
  return name.empty() ? std::nullopt : std::optional<std::string>(name);
}

// Conditional expressions use the same symmetric scalar promotion as
// arithmetic; branch order must never choose the result's physical width.
static std::optional<std::string> promoted_scalar_join(const std::string &left,
                                                       const std::string &right) {
  const auto numeric = [](const std::string &type) {
    return type == "i32" || type == "i64" || type == "u8" ||
           type == "u16" || type == "u32" || type == "u64" ||
           type == "f32" || type == "f64";
  };
  if (!numeric(left) || !numeric(right))
    return std::nullopt;
  // Promotion follows the NIL-0180 ladder: f64, then f32, then the widest
  // signed type that can represent both operands; then the widest unsigned
  // type.  u64 has no wider signed type, so a u64 operand forces u64 (or a
  // refusal elsewhere) rather than silently narrowing to i64.
  if (left == "f64" || right == "f64")
    return "f64";
  if (left == "f32" || right == "f32")
    return "f32";
  if (left == "u64" || right == "u64")
    return "u64";
  if (left == "i64" || right == "i64")
    return "i64";
  if (left == "u32" || right == "u32")
    return "u32";
  if (left == "i32" || right == "i32")
    return "i32";
  if (left == "u16" || right == "u16")
    return "u16";
  return "u8";
}

// Function values carry structural signatures, including nested tuple/generic
// and function parameters. Split only at the outer parameter-list boundary.
static std::optional<std::pair<std::vector<std::string>, std::string>>
parse_callable_signature(const std::string &type) {
  if (type.rfind("fn(", 0) != 0) return std::nullopt;
  const auto trim = [](const std::string &value) {
    const auto first = value.find_first_not_of(" \t");
    return first == std::string::npos ? std::string() :
        value.substr(first, value.find_last_not_of(" \t") - first + 1);
  };
  std::vector<std::string> parameters;
  std::size_t start = 3;
  unsigned parentheses = 1, angles = 0;
  for (std::size_t index = start; index < type.size(); ++index) {
    const char value = type[index];
    if (value == '(') ++parentheses;
    else if (value == ')') {
      if (--parentheses == 0) {
        const auto last = trim(type.substr(start, index - start));
        if (!last.empty()) parameters.push_back(last);
        else if (!parameters.empty()) return std::nullopt;
        const auto remainder = trim(type.substr(index + 1));
        if (remainder.rfind("->", 0) != 0) return std::nullopt;
        const auto result = trim(remainder.substr(2));
        if (result.empty()) return std::nullopt;
        return std::make_pair(std::move(parameters), result);
      }
    } else if (value == '<') ++angles;
    else if (value == '>' && index && type[index - 1] != '-' && angles) --angles;
    else if (value == ',' && parentheses == 1 && angles == 0) {
      const auto parameter = trim(type.substr(start, index - start));
      if (parameter.empty()) return std::nullopt;
      parameters.push_back(parameter);
      start = index + 1;
    }
  }
  return std::nullopt;
}

type_checker::type_checker(bool collect_semantics,
                           std::optional<completion_request> completion,
                           std::optional<signature_request> signature)
    : collect_semantics_(collect_semantics), completion_request_(std::move(completion)),
      signature_request_(std::move(signature)) {
  for (const auto *name : {"owned", "borrow", "borrow_mut"})
    symbols_.insert_symbol_with_context(name, symbol_kind::type_symbol, nullptr,
        std::nullopt, false, visibility_kind::visibility_public, std::nullopt);
  // Register built-in types as public for the symbol table
  symbols_.insert_symbol_with_context(
      "i8", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "i16", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "i32", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "i64", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "u8", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "u16", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "u32", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "u64", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "f32", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "f64", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "bool", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "char", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "any", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "anything", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "String", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);

  // Built-in container/compound types
  symbols_.insert_symbol_with_context(
      "vec", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "tuple", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "array", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "slice", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "ref", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "ptr", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "Self", symbol_kind::type_symbol, nullptr, std::nullopt, false,
      visibility_kind::visibility_public, std::nullopt);
  // symbols_.insert_symbol_with_context(
  //     "option", symbol_kind::type_symbol, nullptr, std::nullopt, false,
  //     visibility_kind::visibility_public, std::nullopt);

  // Aliases (text -> String, int -> i32) - register as public aliases
  symbols_.insert_type_alias_in_module("text", "String", true);
  symbols_.insert_type_alias_in_module("int", "i32", true);
  symbols_.insert_type_alias_in_module("boolean", "bool", true);
  symbols_.insert_type_alias_in_module("flag", "bool", true);

  // Built-in functions
  // panic(msg: String) -> any (diverging)
  symbols_.insert_symbol_with_context(
      "panic", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("any"), false,
      visibility_kind::visibility_public, std::nullopt);

  // Built-in range iterator helper: range(start: i32, end: i32) -> range
  symbols_.insert_symbol_with_context(
      "range", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("range"), false,
      visibility_kind::visibility_public, std::nullopt);

  // Built-in zip helper: zip(iter1, iter2, ...) -> any (iterator/tuple)
  // This avoids 'Undefined identifier' errors for common iterator helpers
  // used in tests and desugaring code.
  // Built-in zip helper: zip(iter1, iter2, ...) -> any (iterator/tuple)
  // This avoids 'Undefined identifier' errors for common iterator helpers
  // used in tests and desugaring code.
  symbols_.insert_symbol_with_context(
      "zip", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("any"), false,
      visibility_kind::visibility_public, std::nullopt);

  // Memory intrinsics (alloc, free, read_i32, write_i32) for native JIT tests
  symbols_.insert_symbol_with_context(
      "alloc", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("ptr<i32>"), false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "free", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("void"), false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "read_i32", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("i32"), false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "write_i32", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("void"), false,
      visibility_kind::visibility_public, std::nullopt);

  // Mimic interoperability test
  symbols_.insert_symbol_with_context(
      "ny_mimic_sleep", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("void"), false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "ny_mimic_get_ticks", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("i32"), false,
      visibility_kind::visibility_public, std::nullopt);

  // Core Window
  symbols_.insert_symbol_with_context(
      "ny_mimic_create_window", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("i64"), false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "ny_mimic_poll", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("i32"), false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "ny_mimic_get_p1", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("i32"), false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "ny_mimic_get_p2", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("i32"), false,
      visibility_kind::visibility_public, std::nullopt);

  // Drawing
  symbols_.insert_symbol_with_context(
      "ny_mimic_clear", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("void"), false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "ny_mimic_fill_rect", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("void"), false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "ny_mimic_fill_circle", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("void"), false,
      visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol_with_context(
      "ny_mimic_draw_text", symbol_kind::function_symbol, nullptr,
      std::optional<std::string>("void"), false,
      visibility_kind::visibility_public, std::nullopt);
}

void type_checker::capture_completion(const ast_identifier_expr &expression) {
  if (!completion_request_ || !expression.name_span ||
      expression.name.find("::") != std::string::npos) return;
  const auto &request = *completion_request_;
  const auto span = *expression.name_span;
  const auto &path = expression.source_file.empty() ? diagnostic_source_file_ : expression.source_file;
  if (path != request.path || !span.length || request.cursor <= span.start ||
      request.cursor - span.start > span.length) return;
  if (completion_) {
    // Generic instantiation or another lowering may revisit the same physical
    // token under a different inferred scope. No single visit is authoritative.
    completion_->available = false;
    completion_->candidates.clear();
    return;
  }
  completion_ = completion_result{true, path, expression.name, span, {}};
  auto &result = *completion_;
  // Scope state after an earlier error is not a completion contract. The
  // identifier being queried may itself be unfinished and fail immediately
  // after this snapshot; that failure does not invalidate the scope before it.
  if (!diagnostics_.empty() || !semantics_.available) {
    result.available = false;
    return;
  }
  std::set<std::string> names;
  for (const auto *value : symbols_.visible_symbols()) {
    const auto split = value->name.rfind("::");
    names.insert(split == std::string::npos ? value->name : value->name.substr(split + 2));
    if (names.size() > 32768) { result.available = false; return; }
  }
  if (const auto imports = imports_.find(current_module_.value_or("<global>"));
      imports != imports_.end())
    for (const auto &[name, entry] : imports->second)
      if (!entry.target_path.empty() && entry.target_path != "*") {
        names.insert(name);
        if (names.size() > 32768) { result.available = false; return; }
      }
  std::size_t bytes = 0;
  for (const auto &name : names) {
    const symbol *binding = nullptr;
    // Match identifier lookup, including ambiguous imported globals, without
    // retaining speculative diagnostics or performing expression/type checks.
    if (!symbols_.lookup_non_global(name)) {
      const auto before = diagnostics_.size();
      const auto global = resolve_source_global(name, expression.line);
      const bool ambiguous = diagnostics_.size() != before;
      diagnostics_.resize(before);
      if (ambiguous) continue;
      if (global) {
        binding = symbols_.lookup(*global);
        if (!binding || !binding->type_name) continue;
      }
    }
    if (!binding) {
      binding = symbols_.lookup(name);
      if (binding && current_module_ && binding->module &&
          *binding->module != *current_module_) binding = nullptr;
      if (!binding && current_module_) binding = symbols_.lookup(*current_module_ + "::" + name);
      if (!binding)
        if (const auto imported = resolve_imported_declaration(name, symbol_kind::function_symbol))
          binding = symbols_.lookup(*imported);
    }
    if (!binding || binding->kind == symbol_kind::type_symbol ||
        !is_symbol_visible(binding, current_module_.value_or(""))) continue;
    auto id = binding->semantic_id;
    if (!id && binding->defining_node) {
      const auto &node = *binding->defining_node;
      if (node.kind == ast_node_kind::function_decl_node) {
        const auto &function = static_cast<const ast_function_decl &>(node);
        id = semantic_node(node, function.name, "function", function.return_type.value_or("void"));
      } else if (node.kind == ast_node_kind::variable_decl_node) {
        const auto &variable = static_cast<const ast_variable_decl &>(node);
        id = semantic_node(node, variable.name, "variable", binding->type_name.value_or(""));
      }
    }
    if (!id || *id >= semantics_.symbols.size()) continue;
    const auto &declaration = semantics_.symbols[*id];
    bytes += name.size() + declaration.kind.size() + declaration.type.size() + declaration.path.size();
    if (bytes > 4 * 1024 * 1024 || result.candidates.size() >= 32768) {
      result.available = false; result.candidates.clear(); return;
    }
    result.candidates.push_back({name, declaration.kind, binding->type_name.value_or(declaration.type),
                                declaration.path, declaration.span});
  }
}

void type_checker::capture_member_completion(
    const ast_member_access_expr &expression, const type_info &receiver) {
  if (!completion_request_ || !expression.name_span) return;
  const auto &request = *completion_request_;
  const auto span = *expression.name_span;
  const auto &path = expression.source_file.empty() ? diagnostic_source_file_ : expression.source_file;
  if (path != request.path || !span.length || request.cursor <= span.start ||
      request.cursor - span.start > span.length) return;
  if (completion_) {
    completion_->available = false;
    completion_->candidates.clear();
    return;
  }
  if (!diagnostics_.empty() || !semantics_.available) return;

  // A type/namespace expression has different callable rules from a value.
  // Leave those positions to the structural provider until they have their
  // own query contract; do not mistake a same-named local for the type.
  if (expression.object->kind == ast_node_kind::identifier_expr_node) {
    const auto &id = static_cast<const ast_identifier_expr &>(*expression.object);
    const symbol *binding = symbols_.lookup_non_global(id.name);
    if (!binding) binding = symbols_.lookup(resolve_type(id.name).name);
    if (binding && binding->kind == symbol_kind::type_symbol) return;
  }

  auto parts = parse_generic_type_string(resolve_type(receiver.name).name);
  const bool wrapped_receiver = parts.base_name == "ref" || parts.base_name == "ptr";
  for (unsigned depth = 0; depth < 32 &&
      (parts.base_name == "ref" || parts.base_name == "ptr") && parts.type_args.size() == 1; ++depth)
    parts = parse_generic_type_string(resolve_type(parts.type_args.front()).name);
  if (!wrapped_receiver && parts.base_name == "array" && parts.type_args.size() == 1) {
    completion_ = completion_result{true, path, expression.member_name, span, {}, true};
    std::size_t builtin_bytes = 0;
    // These operations have concrete checker and lowering contracts. Do not
    // expose the broader container-member heuristics as executable methods.
    for (const auto *name : {"len", "length", "get", "set", "push", "capacity", "reserve"}) {
      const auto before = diagnostics_.size();
      const auto type = resolve_member_type(receiver, name, expression.line);
      const bool invalid = diagnostics_.size() != before;
      diagnostics_.resize(before);
      if (type && !invalid) {
        builtin_bytes += std::string(name).size() + 6 + type->size();
        if (builtin_bytes > 4 * 1024 * 1024) {
          completion_->available = false;
          completion_->candidates.clear();
          return;
        }
        completion_->candidates.push_back(
            {name, "method", *type, {}, {}, completion_origin::builtin});
      }
    }
  }
  const symbol *owner = symbols_.lookup(parts.base_name);
  if (!owner || !owner->defining_node) {
    if (const auto imported = resolve_type_name_with_imports(parts.base_name)) {
      const symbol *declared = symbols_.lookup(*imported);
      if (declared && declared->kind == symbol_kind::type_symbol && declared->defining_node)
        owner = declared;
    }
  }
  if (!owner || owner->kind != symbol_kind::type_symbol) return;
  const auto node_kind = owner->defining_node ? owner->defining_node->kind : ast_node_kind::program_node;
  const bool record = node_kind == ast_node_kind::struct_decl_node;
  const bool class_type = node_kind == ast_node_kind::class_decl_node;
  if (!record && !class_type && (owner->defining_node || owner->members.empty())) return;
  if (!completion_)
    completion_ = completion_result{true, path, expression.member_name, span, {}, true};
  auto &result = *completion_;

  std::set<std::string> names;
  for (const auto &[name, binding] : owner->members) names.insert(name);
  if (record)
    for (const auto &field : static_cast<const ast_struct_decl &>(*owner->defining_node).fields)
      names.insert(field.name);
  if (class_type) {
    std::set<const ast_node *> visited;
    std::function<void(const symbol &)> collect = [&](const symbol &type) {
      if (!visited.insert(type.defining_node).second || names.size() > 32768) return;
      const auto &decl = static_cast<const ast_class_decl &>(*type.defining_node);
      for (const auto &field : decl.fields) names.insert(field.name);
      for (const auto &method : decl.methods) names.insert(method->name);
      for (const auto &base : decl.base_classes)
        if (const symbol *parent = resolve_class_symbol(base)) collect(*parent);
    };
    collect(*owner);
  }
  if (names.size() > 32768) { result.available = false; return; }

  std::size_t bytes = 0;
  for (const auto &candidate : result.candidates)
    bytes += candidate.name.size() + candidate.kind.size() + candidate.type.size() + candidate.path.size();
  for (const auto &name : names) {
    const ast_node *declaration = nullptr;
    std::optional<source_span> declaration_span;
    std::string kind;
    if (class_type) {
      const auto before = diagnostics_.size();
      const auto selected = resolve_class_member(*owner, name, expression.line);
      const bool ambiguous = diagnostics_.size() != before;
      diagnostics_.resize(before);
      if (ambiguous) continue;
      if (selected.field) {
        declaration = selected.owner->defining_node;
        declaration_span = selected.field->name_span;
        kind = "field";
      } else if (selected.method) {
        if (wrapped_receiver || !selected.method->generic_params.empty() ||
            !owner->generic_params.empty() ||
            (!selected.method->is_public() && current_class_name_ != selected.owner->name) ||
            selected.method->params.empty() || selected.method->params.front().name != "self" ||
            std::any_of(selected.method->params.begin(), selected.method->params.end(),
                [](const ast_param &parameter) { return parameter.is_variadic; })) continue;
        declaration = selected.method;
        declaration_span = selected.method->name_span;
        kind = "method";
      }
    }
    if (!declaration) {
      const auto member = owner->members.find(name);
      if (member != owner->members.end()) {
        const auto &binding = member->second;
        if (wrapped_receiver || binding.kind != symbol_kind::function_symbol ||
            !is_symbol_visible(&binding, current_module_.value_or("")) ||
            !binding.defining_node) continue;
        declaration = binding.defining_node;
        declaration_span = declaration->name_span;
        kind = "method";
      } else if (record) {
        for (const auto &field : static_cast<const ast_struct_decl &>(*owner->defining_node).fields)
          if (field.name == name) {
            declaration = owner->defining_node;
            declaration_span = field.name_span;
            kind = "field";
            break;
          }
      }
    }
    if (!declaration || !declaration_span) continue;
    const auto before = diagnostics_.size();
    const auto type = resolve_member_type(receiver, name, expression.line);
    const bool invalid = diagnostics_.size() != before;
    diagnostics_.resize(before);
    if (!type || invalid) continue;
    const auto &declaration_path = declaration->source_file;
    if (declaration_path.empty()) continue;
    bytes += name.size() + kind.size() + type->size() + declaration_path.size();
    if (bytes > 4 * 1024 * 1024 || result.candidates.size() >= 32768) {
      result.available = false; result.candidates.clear(); return;
    }
    result.candidates.push_back({name, kind, *type, declaration_path, *declaration_span});
  }
}

void type_checker::disable_semantics() {
  semantics_.available = false;
  semantics_.symbols.clear();
  semantics_.references.clear();
  semantic_nodes_.clear();
  semantic_declarations_.clear();
  semantic_occurrences_.clear();
}

std::optional<std::size_t> type_checker::semantic_declaration(
    const std::string &name, const std::string &kind, const std::string &type,
    const std::string &path, const std::optional<source_span> &span) {
  if (!collect_semantics_ || !semantics_.available || path.empty() ||
      !span || !span->length) return std::nullopt;
  const auto key = std::make_tuple(path, span->start, span->length);
  if (const auto existing = semantic_declarations_.find(key);
      existing != semantic_declarations_.end()) return existing->second;
  const auto bytes = name.size() + kind.size() + type.size() + path.size();
  if (semantics_.symbols.size() >= 32768 || bytes > 4 * 1024 * 1024 - semantic_bytes_) {
    disable_semantics();
    return std::nullopt;
  }
  const auto id = semantics_.symbols.size();
  semantics_.symbols.push_back({id, kind, name, type, path, *span});
  semantic_bytes_ += bytes;
  semantic_declarations_.emplace(key, id);
  return id;
}

std::optional<std::size_t> type_checker::semantic_node(
    const ast_node &node, const std::string &name, const std::string &kind,
    const std::string &type, const std::string &fallback_path) {
  if (!collect_semantics_ || !semantics_.available) return std::nullopt;
  if (const auto existing = semantic_nodes_.find(&node);
      existing != semantic_nodes_.end()) return existing->second;
  auto id = semantic_declaration(name, kind, type,
      node.source_file.empty() ? fallback_path : node.source_file, node.name_span);
  if (id) semantic_nodes_.emplace(&node, *id);
  return id;
}

void type_checker::semantic_reference_to(const ast_node &node,
    const std::string &name, const symbol &binding) {
  if (!collect_semantics_ || !semantics_.available) return;
  auto id = binding.semantic_id;
  if (!id && binding.defining_node) {
    const auto &declaration = *binding.defining_node;
    if (declaration.kind == ast_node_kind::function_decl_node) {
      const auto &function = static_cast<const ast_function_decl &>(declaration);
      id = semantic_node(declaration, function.name, "function",
                         binding.type_name.value_or(""));
    } else if (declaration.kind == ast_node_kind::variable_decl_node) {
      const auto &variable = static_cast<const ast_variable_decl &>(declaration);
      id = semantic_node(declaration, variable.name, "variable",
                         binding.type_name.value_or(""));
    }
  }
  if (!id || *id >= semantics_.symbols.size()) return;
  if (!node.name_span || !node.name_span->length) {
    semantics_.symbols[*id].all_uses_located = false;
    return;
  }
  const auto path = node.source_file.empty() ? diagnostic_source_file_ : node.source_file;
  if (path.empty()) {
    semantics_.symbols[*id].all_uses_located = false;
    return;
  }
  const auto key = std::make_tuple(path, node.name_span->start,
                                  node.name_span->length, *id);
  if (semantic_occurrences_.count(key)) return;
  const auto bytes = path.size() + name.size();
  if (semantics_.references.size() >= 131072 || bytes > 4 * 1024 * 1024 - semantic_bytes_) {
    disable_semantics();
    return;
  }
  semantics_.references.push_back({*id, path, name, *node.name_span});
  semantic_occurrences_.insert(key);
  semantic_bytes_ += bytes;
}

bool type_checker::check(ast_program &program, proof_record *record,
                         compiler_features features) {
  // Every check is a fresh semantic session. In particular, AST addresses
  // must never be remembered process-wide or across reused checker instances.
  *this = type_checker(collect_semantics_, completion_request_, signature_request_);
  features_ = features;
  // Check the declarations before any early diagnostic can stop the normal
  // passes. Diagnostic recovery must never emit an unchecked specialization.
  for (const auto &decl : program.declarations) {
    if (!decl) continue;
    diagnostic_source_file_ = decl->source_file;
    if (decl->kind == ast_node_kind::trait_decl_node) {
      const auto &trait = static_cast<const ast_trait_decl &>(*decl);
      if (!trait.associated_types.empty()) {
        requires_feature_check_ = true;
        if (!features.associated_types)
          add_error(trait.associated_types.front().line, "Associated types are disabled by --no-associated-types");
      }
      for (const auto &method : trait.methods) {
        if (!method->body) continue;
        requires_feature_check_ = true;
        if (!features.trait_defaults)
          add_error(method->line, "Default trait methods are disabled by --no-trait-defaults");
      }
    } else if (decl->kind == ast_node_kind::impl_decl_node) {
      auto &impl = static_cast<ast_impl_decl &>(*decl);
      impl.methods.erase(std::remove_if(impl.methods.begin(), impl.methods.end(),
          [](const auto &method) { return method->default_origin.has_value(); }), impl.methods.end());
      if (!impl.associated_types.empty()) {
        requires_feature_check_ = true;
        if (!features.associated_types)
          add_error(impl.associated_types.front().line, "Associated types are disabled by --no-associated-types");
      }
    }
  }
  diagnostic_source_file_.clear();
  if (record) *record = {};
  program.accept(*this);
  validate_scalar_text_calls();
  for (const auto &diagnostic : detail::check_definite_assignment(program, assignment_patterns_))
    diagnostics_.push_back({diagnostic.line, diagnostic.message,
                            diagnostic.source_file, diagnostic.hint});
  auto ownership = check_ownership(program, features_.branch_ownership);
  if (!features_.branch_ownership && !ownership.diagnostics.empty())
    requires_feature_check_ = true;
  for (const auto &diagnostic : ownership.diagnostics)
    diagnostics_.push_back({diagnostic.line, diagnostic.message, diagnostic.source_file, {}});
  auto effects = check_effects(program, function_declaration_names_, features_.effects);
  if (!effects.subjects.empty() || effects.error) requires_feature_check_ = true;
  if (effects.error) {
    const auto &error = *effects.error;
    diagnostics_.push_back({error.line, error.message, error.source_file, {}});
  }
  // A wider declared bound is incompatible with worker isolation, even
  // when the current implementation happens not to print. Existing workers
  // still use the full NIL verifier for their instruction-level checks.
  if (diagnostics_.empty() && !parallel_roots_.empty()) {
    std::set<const ast_function_decl *> seen;
    for (std::size_t i = 0; i < parallel_roots_.size(); ++i) {
      const auto *fn = parallel_roots_[i];
      if (!seen.insert(fn).second) continue;
      if (fn->declared_effects == effect_limit::output) {
        diagnostics_.push_back({fn->line, "Effect limit 'output' on '" + fn->name +
            "' is incompatible with a parallel worker", fn->source_file, {}});
        break;
      }
      const auto children = effect_callees_.find(fn);
      if (children != effect_callees_.end())
        parallel_roots_.insert(parallel_roots_.end(), children->second.begin(), children->second.end());
    }
  }
  // Resolve types and ownership first. A property belongs to its original
  // free function and must succeed before any backend can use that body.
  std::vector<ast_function_decl *> subjects;
  for (const auto &declaration : program.declarations) {
    if (!declaration || declaration->kind != ast_node_kind::function_decl_node) continue;
    auto &fn = static_cast<ast_function_decl &>(*declaration);
    fn.checked_proofs = false;
    if (fn.has_contract()) subjects.push_back(&fn);
  }
  requires_proof_check_ = !subjects.empty() || !invariant_loops_.empty();
  if (!features_.proofs && requires_proof_check_) {
    const ast_node &first = subjects.empty()
        ? static_cast<const ast_node &>(*invariant_loops_.front())
        : static_cast<const ast_node &>(*subjects.front());
    diagnostics_.push_back({first.line, "Proof contracts are disabled by --no-proofs",
                            first.source_file, "Enable --proofs to check these obligations."});
  }
  if (diagnostics_.empty()) {
    for (const auto *fn : subjects) {
      if (auto error = check_properties(*fn, proof_calls_, record)) {
        diagnostics_.push_back({error->line, "Proof of '" + fn->name + "' failed: " +
            error->message, fn->source_file, {}});
        break;
      }
    }
    // Only a call actually visited by symbolic execution has a path proof.
    // An enclosing declaration alone tells us nothing about nested lambdas,
    // tests, examples or other execution contexts.
    if (diagnostics_.empty()) {
      for (auto *call : partial_calls_) {
        const auto &edge = proof_calls_.at(call);
        if (edge.discharged) continue;
        if (auto error = check_closed_call(*call, proof_calls_, record)) {
          diagnostics_.push_back({error->line, "Call to '" + edge.target->name +
              "' failed: " + error->message, edge.source_file, {}});
          break;
        }
      }
    }
    if (diagnostics_.empty()) {
      for (const auto *loop : invariant_loops_) {
        if (!loop->checked_invariants) {
          add_error(loop->line, "Loop invariant needs a verified function body");
          break;
        }
      }
    }
    if (diagnostics_.empty()) {
      for (auto *fn : subjects) fn->checked_proofs = true;
      for (auto *fn : effects.subjects) fn->checked_effects = true;
      for (auto *call : partial_calls_) call->checked_preconditions = true;
    }
  }
  if (!diagnostics_.empty()) {
    if (record) *record = {};
    for (auto *loop : invariant_loops_) loop->checked_invariants = false;
    for (auto *expression : ownership.expressions) expression->checked_ownership = false;
    for (auto *function : ownership.functions) function->checked_ownership = false;
    for (auto *call : checked_parallel_calls_) {
      call->parallel_worker.reset();
      call->parallel_input_type.clear();
      call->parallel_output_type.clear();
    }
    for (auto &declaration : program.declarations)
      if (declaration && declaration->kind == ast_node_kind::class_decl_node)
        static_cast<ast_class_decl &>(*declaration).checked_name.reset();
    // --no-typecheck is diagnostic continuation, not permission to fabricate
    // a fault ABI or bypass opaque-token and cleanup proofs.
    for (auto *proof : checked_switches_) *proof = false;
    for (auto *proof : checked_matches_) *proof = false;
    for (auto *proof : checked_tests_) *proof = false;
    for (auto *attempt : checked_attempts_) attempt->fault_checked = false;
    for (auto *handler : checked_fault_handlers_) handler->fault_checked = false;
    for (auto *raise : checked_raises_) raise->fault_checked = false;
    for (auto *value : checked_class_conversions_) value->checked_class_upcast.reset();
    for (auto *value : checked_scalar_conversions_) value->checked_scalar_destination.reset();
    for (auto *value : checked_any_boxes_) {
      value->checked_any_box_type.reset();
      value->rejected_dynamic_operation = "anything boxing requires successful type checking";
    }
    for (auto *value : checked_any_casts_) {
      value->checked_any_cast = false;
      value->rejected_dynamic_operation = "anything conversion requires successful type checking";
    }
    for (auto *value : checked_any_tests_) {
      value->checked_any_type_test.reset();
      value->rejected_dynamic_operation = "anything type tests require successful type checking";
    }
    for (auto *value : checked_reference_handles_)
      value->checked_reference_handle = false;
    for (auto *value : checked_binding_references_)
      value->checked_binding_reference = false;
    for (auto *parameter : checked_reference_parameters_)
      parameter->checked_binding_reference = false;
    for (auto *call : checked_class_calls_) {
      call->concrete_class_receiver.reset();
      call->class_method_owner.reset();
      call->class_virtual_call = false;
    }
  }
  return diagnostics_.empty();
}

namespace {
struct diagnostic_source_scope {
  std::string &current;
  std::string previous;
  diagnostic_source_scope(std::string &destination, const std::string &path)
      : current(destination), previous(destination) { if (!path.empty()) current = path; }
  ~diagnostic_source_scope() { current = previous; }
};
}

void type_checker::add_error(int line, const std::string &msg) {
  diagnostics_.push_back({line, msg, diagnostic_source_file_, {}});
}

void type_checker::add_error(int line, const std::string &msg,
                             const std::string &hint) {
  diagnostics_.push_back({line, msg, diagnostic_source_file_, hint});
}

// Fold an identifier the way the Matrix surface folds names, so a leaf
// written 'ok' still finds the variant declared 'Ok'.
static std::string lowered_identifier(std::string name) {
  std::transform(name.begin(), name.end(), name.begin(),
                 [](unsigned char c) { return std::tolower(c); });
  return name;
}

bool type_checker::diagnostic_surface_is_matrix() const {
  const auto dot = diagnostic_source_file_.rfind('.');
  if (dot == std::string::npos) return false;
  const auto extension = lowered_identifier(diagnostic_source_file_.substr(dot));
  return extension == ".matrix" || extension == ".mat";
}

std::string type_checker::enum_owner_read_hint(const std::string &owner) {
  // Only the standard library needs an import named in a hint; an
  // application's own choices are declared on the page being compiled.
  if (owner == "Result") return "read nil.std.core.result";
  if (owner == "Option") return "read nil.std.core.option";
  return {};
}

std::string type_checker::variant_leaf_hint(const std::string &leaf) const {
  // The owner itself goes undefined when its 'read' is missing entirely: with
  // no import, the standard library is never compiled, so there is no
  // declaration to have recorded a leaf from. Answer from the static set.
  if (const auto read = enum_owner_read_hint(leaf); !read.empty())
    return "'" + leaf + "' is a standard-library choice; bring it into scope "
           "with '" + read + "'";
  auto found = variant_owners_.find(leaf);
  if (found == variant_owners_.end())
    found = variant_owners_.find(lowered_identifier(leaf));
  if (found == variant_owners_.end() || found->second.empty()) return {};

  // Name the owner, or every candidate owner when the leaf is ambiguous --
  // an ambiguous leaf is exactly why construction is qualified at all.
  const bool matrix = diagnostic_surface_is_matrix();
  std::string owners;
  std::string reads;
  for (const auto &owner : found->second) {
    if (!owners.empty()) owners += " or ";
    owners += matrix ? owner + "." + leaf + " holding <value>"
                     : owner + "::" + leaf + "(<value>)";
    const auto read = enum_owner_read_hint(owner);
    if (!read.empty() && reads.find(read) == std::string::npos) {
      if (!reads.empty()) reads += ", ";
      reads += "'" + read + "'";
    }
  }

  std::string hint = "a choice variant is always written through its owner: '" +
                     owners + "'";
  if (matrix)
    hint += ", or just '" + *found->second.begin() + "." + leaf +
            "' when the variant carries no payload";
  if (!reads.empty()) hint += ". The owner must be in scope: " + reads;
  return hint;
}

// Debug helper
static thread_local std::vector<std::string> resolution_stack;

type_info type_checker::resolve_type(const std::string &name) {
  // Language type spellings remain types even when a value binding has the
  // same name (for example `let flag: boolean = no`).
  if (name == "boolean" || name == "flag") return type_bool;
  if (name == "anything") return {"anything", true};
  // Recursion guard with stack dump
  // std::cerr << "[resolve_type] ENTRY '" << name << "'\n";

  static thread_local int loop_guard_rt = 0;
  loop_guard_rt++;
  if (loop_guard_rt > 10000) {
    if (loop_guard_rt % 1000 ==
        0) /* std::cerr << "resolve_type looping! " << name << "\n"; */
      if (loop_guard_rt > 20000)
        return {"<error>", false};
  }
  struct LoopGuardRT {
    ~LoopGuardRT() { loop_guard_rt--; }
  } lg_rt;

  if (resolution_stack.size() > 50) {
    /* std::cerr << "Recursion limit exceeded! Stack:\n"; */
    /* for (const auto& s : resolution_stack) std::cerr << "  " << s << "\n"; */
    /* std::cerr << "  Current: " << name << "\n"; */
    return {"<error>", false};
  }
  resolution_stack.push_back(name);
  struct StackGuard {
    ~StackGuard() { resolution_stack.pop_back(); }
  } guard;

  // Debug: show the input and current module, then attempt to resolve the
  // requested type using imports and module qualification before
  // canonicalizing.
  // std::cerr << "[type_checker] resolve_type: input='" << name << "'";
  // if (current_module_)
  //   std::cerr << " current_module='" << *current_module_ << "'";
  // std::cerr << std::endl;

  if (const auto item = scoped_items_.find(name); item != scoped_items_.end()) return {item->second, false};
  if (auto projected = associated_projection(name)) return {*projected, false};

  // Special handling for Self alias - expand to actual type
  if (name == "Self") {
    const symbol *self_sym = symbols_.lookup("Self");
    if (self_sym && self_sym->type_name.has_value()) {
      // Recursively resolve the underlying type
      return resolve_type(*self_sym->type_name);
    }
  }

  if (const auto function = parse_callable_signature(name)) {
    std::string canonical = "fn(";
    for (std::size_t index = 0; index < function->first.size(); ++index) {
      if (index) canonical += ", ";
      canonical += resolve_type(function->first[index]).name;
    }
    return {canonical + ") -> " + resolve_type(function->second).name, true};
  }

  // Enum metadata uses parentheses for several independent payload fields.
  // Source tuple types have already become tuple<T, U>; retain that distinction
  // while resolving each field, including tuple/generic fields with commas.
  // Treating the whole list as a generic name drops its closing parenthesis.
  if (name.size() >= 2 && name.front() == '(' && name.back() == ')') {
    const auto fields = parse_generic_type_string(
        "tuple<" + name.substr(1, name.size() - 2) + ">");
    std::string canonical = "(";
    for (std::size_t index = 0; index < fields.type_args.size(); ++index) {
      if (index) canonical += ", ";
      canonical += resolve_type(fields.type_args[index]).name;
    }
    return {canonical + ")", false};
  }

  const auto structural_tuple = parse_generic_type_string(name);
  if (structural_tuple.base_name == "tuple") {
    if (structural_tuple.type_args.empty()) return {"tuple", false};
    std::string canonical = "tuple<";
    for (size_t index = 0; index < structural_tuple.type_args.size(); ++index) {
      if (index) canonical += ", ";
      canonical += resolve_type(structural_tuple.type_args[index]).name;
    }
    return {canonical + ">", false};
  }

  // User aliases are declarations, not context-free textual substitutions.
  // Expand them in their owning module, preserving nominal targets and
  // generic arguments even when the importing module reuses a short name.
  const auto alias_parts = parse_generic_type_string(name);
  const auto alias_name = resolve_type_name_with_imports(alias_parts.base_name);
  const symbol *alias_symbol =
      symbols_.lookup(alias_name.value_or(alias_parts.base_name));
  if (alias_symbol && alias_symbol->defining_node &&
      alias_symbol->defining_node->kind == ast_node_kind::type_alias_decl_node) {
    const auto &alias =
        static_cast<const ast_type_alias_decl &>(*alias_symbol->defining_node);
    const std::string resolved_alias = normalize_trait_type(name);
    if (resolved_alias.find("<invalid-trait-type>") != std::string::npos)
      add_error(alias.line, "Type alias '" + alias.name +
                               "' is cyclic or exceeds the alias resolution limit");
    return {resolved_alias, true};
  }

  std::string candidate = name;

  if (alias_parts.base_name == "owned" || alias_parts.base_name == "borrow" ||
      alias_parts.base_name == "borrow_mut") {
    if (alias_parts.type_args.empty()) return {alias_parts.base_name, true};
    if (alias_parts.type_args.size() != 1) {
      add_error(0, "Ownership types require exactly one scalar element type");
      return {"<unknown>", false};
    }
    const auto inner = resolve_type(alias_parts.type_args.front()).name;
    if (inner != "i32" && inner != "i64" && inner != "u8")
      add_error(0, "Owned buffers support only i32, i64, or u8 elements");
    return {alias_parts.base_name + "<" + inner + ">", true};
  }

  // Handle built-in generic types ptr<T> and ref<T>
  if (name.rfind("ptr<", 0) == 0 || name.rfind("ref<", 0) == 0) {
    // These are built-in types, no need to resolve via imports
    // But we should resolve the inner type T
    std::string inner = name.substr(4, name.length() - 5);
    type_info inner_type = resolve_type(inner);
    std::string prefix = name.substr(0, 4);
    return {prefix + inner_type.name + ">", true};
  }

  // Handle alternate pointer and reference syntax: *(T) and &(T)
  if (name.rfind("*(", 0) == 0) {
    // Pointer type: *(T) -> ptr<T>
    std::string inner =
        name.substr(2, name.length() - 3); // Remove "*(" and ")"
    type_info inner_type = resolve_type(inner);
    return {"ptr<" + inner_type.name + ">", true};
  }

  if (name.rfind("&(", 0) == 0) {
    // Reference type: &(T) -> ref<T>
    std::string inner =
        name.substr(2, name.length() - 3); // Remove "&(" and ")"
    type_info inner_type = resolve_type(inner);
    return {"ref<" + inner_type.name + ">", true};
  }

  // Handle direct pointer syntax: *T (from let* declarations)
  if (!name.empty() && name[0] == '*') {
    // Pointer type: *T -> ptr<T>
    std::string inner = name.substr(1); // Remove "*"
    type_info inner_type = resolve_type(inner);
    return {"ptr<" + inner_type.name + ">", true};
  }

  // Handle generic types (e.g. vec<T>)
  auto parts = parse_generic_type_string(name);
  if (!parts.type_args.empty()) {
    // fprintf(stderr, "[resolve_type] GENERIC '%s' base='%s' nargs=%zu\n",
    //        name.c_str(), parts.base_name.c_str(), parts.type_args.size());
    // fflush(stderr);

    // Resolve base name
    type_info base_info = resolve_type(parts.base_name);
    /* fprintf(stderr, "[resolve_type] base resolved='%s'\n",
     * base_info.name.c_str()); */
    /* fflush(stderr); */

    // Resolve args - use 'any' fallback if arg resolution returns error type
    std::string resolved_name = base_info.name + "<";
    for (size_t i = 0; i < parts.type_args.size(); ++i) {
      if (i > 0)
        resolved_name += ", ";
      // fprintf(stderr, "[resolve_type] resolving arg[%zu]='%s'\n", i,
      // parts.type_args[i].c_str()); std::cerr << "[resolve_type] resolving
      // arg[" << i << "]='" << parts.type_args[i] << "'\n";
      /* fflush(stderr); */
      type_info arg_info = resolve_type(parts.type_args[i]);
      // CASCADING ERROR FIX: If the resolved arg is an error/unknown type
      // marker, substitute 'any' to prevent the error from infecting the entire
      // module. Error markers start with '<' (e.g. "<error>", "<unknown>")
      if (!arg_info.name.empty() && arg_info.name[0] == '<') {
        resolved_name += "any";
      } else {
        resolved_name += arg_info.name;
      }
    }
    resolved_name += ">";
    // fprintf(stderr, "[resolve_type] final resolved='%s'\n",
    // resolved_name.c_str()); fflush(stderr);

    // Instantiate the generic struct if needed
    if (!symbols_.lookup(resolved_name)) {
      std::string base_for_instantiation;

      // Strategy 1: Try the resolved base name (FQN)
      if (symbols_.lookup(base_info.name)) {
        base_for_instantiation = base_info.name;
      }
      // Strategy 2: Try the input base name (if it was an alias)
      else if (symbols_.lookup(parts.base_name)) {
        base_for_instantiation = parts.base_name;
      }
      // Strategy 3: Try to find a visible alias that maps to the FQN
      // This handles fully qualified names like 'core::option::option' which
      // aren't direct keys, but have a local alias 'option' that points to
      // them.
      else {
        std::string suffix = base_info.name;
        std::unordered_set<std::string> visited_aliases; // Cycle detection

        // fprintf(stderr, "[resolve_type] Strat 3: base='%s'\n",
        // suffix.c_str());
        while (suffix.find("::") != std::string::npos) {
          if (visited_aliases.count(suffix))
            break; // Cycle detected
          visited_aliases.insert(suffix);

          // Strategy 3: Try to resolve as an imported type alias.
          // This handles cases where 'suffix' (e.g., 'option') is an alias for
          // a fully qualified generic type (e.g., 'core::option').
          auto imported = resolve_type_name_with_imports(suffix);
          if (imported) {
            std::string canonical = symbols_.canonicalize_type_name(*imported);
            if (canonical == base_info.name) {
              const symbol *fqn_sym = symbols_.lookup(*imported);
              if (fqn_sym) {
                base_for_instantiation = *imported;
                break;
              }
            }
          }

          const symbol *sym = symbols_.lookup(suffix);
          if (sym && sym->kind == symbol_kind::type_symbol) {
            std::string canonical = symbols_.canonicalize_type_name(suffix);
            if (canonical == base_info.name) {
              base_for_instantiation = suffix;
              break;
            }
          }

          // CRITICAL FIX: Strip the first segment from suffix to make progress
          // e.g., "core::option::option" -> "option::option" -> "option"
          size_t pos = suffix.find("::");
          if (pos != std::string::npos) {
            suffix = suffix.substr(pos + 2);
          } else {
            break; // No more segments, exit loop
          }
        }
      }

      if (!base_for_instantiation.empty()) {
        std::vector<std::string> args;
        for (const auto &arg : parts.type_args) {
          args.push_back(resolve_type(arg).name);
        }
        instantiate_generic_node(base_for_instantiation, resolved_name, args);
      }
    }
    return {resolved_name, true};
  }

  if (name.find("::") == std::string::npos) {
    // Try resolving using imports / module qualification
    auto resolved = resolve_type_name_with_imports(name);
    if (resolved.has_value()) {
      candidate = *resolved;
    } else if (current_module_) {
      std::string qual = *current_module_ + "::" + name;
      if (symbols_.lookup(qual)) {
        candidate = qual;
      }
    }
  } else {
    candidate = expand_module_alias(name);
    if (candidate == name && !symbols_.lookup(candidate)) {
      const auto split = name.find("::");
      if (auto prefix = resolve_type_name_with_imports(name.substr(0, split)))
        candidate = *prefix + name.substr(split);
    }
  }

  // std::cerr << "[resolve_type] PRE-CANON '" << candidate << "'\n";
  std::string canonical = symbols_.canonicalize_type_name(candidate);

  // global_flood removed: was a monotonically increasing counter that never
  // reset, causing false <error> returns after ~3000 total resolve_type calls
  // across all modules. Recursion safety is already handled by loop_guard_rt
  // (depth-based, line 207) and resolution_stack (cycle detection, line 215).

  return {canonical, true};
}

// Attempt to resolve an unqualified type name using the current module's
// import map. This handles cases like `import lib::{mytext}` or
// `import lib` and falling back to `lib::mytext` if appropriate. Returns
// a fully-qualified candidate name (e.g., `lib::mytext`) when a mapping is
// found, or `std::nullopt` if no cross-module mapping could be determined.
std::optional<std::string> type_checker::resolve_type_name_with_imports(
    const std::string &type_name) const {
  if (type_name.find("::") != std::string::npos)
    return expand_module_alias(type_name);
  if (current_module_) {
    const auto local = *current_module_ + "::" + type_name;
    if (const auto *s = symbols_.lookup(local); s && s->defining_node)
      return local;
  }
  if (auto imported = resolve_imported_symbol(type_name)) return imported;

  // A page such as nilshell.types may declare records in the parent book
  // nilshell. Only a type declaration can answer a shortened path. A module
  // called nil.std.text must never rename the primitive text.
  const auto imports = imports_.find(current_module_.value_or("<global>"));
  if (imports != imports_.end()) {
    for (const auto &[path, entry] : imports->second) {
      if (!entry.target_path.empty() && entry.target_path != "*") continue;
      auto prefix = path;
      for (;;) {
        const auto split = prefix.rfind("::");
        if (split == std::string::npos) break;
        prefix.resize(split);
        const auto shortened = prefix + "::" + type_name;
        const auto *outer = symbols_.lookup_type(shortened);
        if (!outer || !outer->defining_node) continue;
        switch (outer->defining_node->kind) {
        case ast_node_kind::struct_decl_node:
        case ast_node_kind::class_decl_node:
        case ast_node_kind::enum_decl_node:
        case ast_node_kind::type_alias_decl_node:
          return shortened;
        default: break;
        }
      }
    }
  }
  if (symbols_.lookup(type_name)) return type_name;
  return std::nullopt;
}

bool type_checker::are_types_compatible(const type_info &t1,
                                        const type_info &t2) {
  // A projection is opaque until its receiver is specialized. In particular
  // the old short-name fallback would conflate T::Item with U::Item.
  if (contains_projection(t1.name) || contains_projection(t2.name))
    return resolve_type(t1.name).name == resolve_type(t2.name).name;

  // Dynamic values have their own representation. Only an explicit checked
  // boundary can box a concrete source; `any` must not erase that distinction.
  if (t1.name == "anything" || t2.name == "anything")
    return t1.name == t2.name;
  // Affine resources cannot disappear through any, generic wildcards, or
  // containers. Their ownership pass proves transfers, not representation.
  if (contains_ownership_type(t1.name) || contains_ownership_type(t2.name))
    return resolve_type(t1.name).name == resolve_type(t2.name).name;
  if (ny::is_debug_enabled()) {
    ny::diag_debug("[compat] Checking compatibility: '" + t1.name + "' vs '" +
                   t2.name + "'");
  }

  // The proof assumes a real, typed array. Preserve its representation
  // through nested containers, conditional joins, and writes as well as calls.
  if (has_array_contracts_ && (t1.name.find("array<i64>") != std::string::npos ||
                               t2.name.find("array<i64>") != std::string::npos))
    return resolve_type(t1.name).name == resolve_type(t2.name).name;

  // Aggregate/function containers holding classes are invariant. In
  // particular a single-letter class name must not become a generic wildcard.
  if (type_contains_class(t1.name) || type_contains_class(t2.name))
    return resolve_type(t1.name).name == resolve_type(t2.name).name;

  // Tuple storage shapes are invariant. Literal construction can convert
  // individual elements, but an existing handle cannot change its layout.
  const auto tuple_left = parse_generic_type_string(t1.name);
  const auto tuple_right = parse_generic_type_string(t2.name);
  if (tuple_left.base_name == "tuple" || tuple_right.base_name == "tuple")
    return resolve_type(t1.name).name == resolve_type(t2.name).name;

  if (t1.name == "any" || t2.name == "any") {
    if (ny::is_debug_enabled())
      ny::diag_debug("[compat] EARLY any");
    return true;
  }
  if (t1.name == "<unknown>" || t2.name == "<unknown>") {
    if (ny::is_debug_enabled())
      ny::diag_debug("[compat] EARLY unknown");
    return true; // Don't cascade errors
  }
  if (t1 == t2) {
    if (ny::is_debug_enabled())
      ny::diag_debug("[compat] EARLY equal");
    return true;
  }

  // Allow array<any> (produced by empty array literal []) to be compatible with
  // any typed array (array<T>). Handles: let mut xs: array<json_field> = []
  {
    auto p1 = parse_generic_type_string(t1.name);
    auto p2 = parse_generic_type_string(t2.name);
    bool is_array1 = (p1.base_name == "array" || p1.base_name == "vec");
    bool is_array2 = (p2.base_name == "array" || p2.base_name == "vec");
    bool any1 = (!p1.type_args.empty() && p1.type_args[0] == "any");
    bool any2 = (!p2.type_args.empty() && p2.type_args[0] == "any");
    if (is_array1 && is_array2 && (any1 || any2)) {
      if (ny::is_debug_enabled())
        ny::diag_debug("[compat] array<any> wildcard: COMPATIBLE");
      return true;
    }
  }

  // Canonicalize both type names before comparison.
  // This handles cases where one type is "Color" and the other is
  // "engine::color::Color"
  // - both should resolve to the same fully-qualified type name.
  type_info c1 = resolve_type(t1.name);
  type_info c2 = resolve_type(t2.name);

  if (ny::is_debug_enabled()) {
    ny::diag_debug("[compat] Canonicalized: '" + c1.name + "' vs '" + c2.name +
                   "'");
  }

  if (c1 == c2) {
    if (ny::is_debug_enabled())
      ny::diag_debug("[compat] CANONICAL equal");
    return true;
  }

  // A concrete class carries its exact NIL schema, not a polymorphic base
  // view. Inheritance supplies members; it is not a representation-changing
  // coercion. This also prevents equally spelled classes in different modules
  // from being confused by the legacy generic short-name compatibility below.
  if (resolve_class_symbol(c1.name) || resolve_class_symbol(c2.name))
    return false;

  // Raw pointers are invariant. Pointer arithmetic has its own deliberately
  // narrow rule in visit(ast_binary_expr); assignment and other general type
  // compatibility must never use numeric coercions or generic wildcards to
  // convert ptr<T> to ptr<S> (including ptr<T> to an instantiated pointer).
  const auto is_raw_pointer = [](const std::string &name) {
    return name.rfind("ptr<", 0) == 0;
  };
  if (is_raw_pointer(t1.name) || is_raw_pointer(t2.name) ||
      is_raw_pointer(c1.name) || is_raw_pointer(c2.name)) {
    if (ny::is_debug_enabled())
      ny::diag_debug("[compat] non-identical raw pointers: INCOMPATIBLE");
    return false;
  }

  // @ai_context(
  //   intent="Allow implicit conversion between bool and i32",
  //   assumptions=["VM represents bool as i32 (0 or 1)", "Comparison operators
  //   return i32"], rationale="The VM and comparison operators use i32 for
  //   boolean values, so we need implicit conversion"
  // )
  // Allow bool ↔ i32 implicit conversion to fix the type system inconsistency
  if ((t1.name == "bool" && t2.name == "i32") ||
      (t1.name == "i32" && t2.name == "bool")) {
    if (ny::is_debug_enabled())
      ny::diag_debug("[compat] EARLY bool<->i32 conversion");
    return true;
  }

  // Allow i32 ↔ i64 implicit conversion (integer literal coercion).
  // Small integer literals infer i32; comparing them to i64 variables
  // (e.g. `handle < 0`) is valid and common.
  if ((t1.name == "i32" && t2.name == "i64") ||
      (t1.name == "i64" && t2.name == "i32")) {
    if (ny::is_debug_enabled())
      ny::diag_debug("[compat] EARLY i32<->i64 conversion");
    return true;
  }

  // Generic Compatibility Check:
  // If we have 'option<T>' vs 'option', treat them as compatible.
  // This allows assigning 'option::none' (resolved as 'option') to
  // 'option<i32>'.
  auto parts1 = parse_generic_type_string(t1.name);
  auto parts2 = parse_generic_type_string(t2.name);

  if (ny::is_debug_enabled() && (t1.name.find("option") != std::string::npos ||
                                 t2.name.find("option") != std::string::npos)) {
    std::string b1 = parts1.base_name.substr(parts1.base_name.rfind(':') + 1);
    std::string b2 = parts2.base_name.substr(parts2.base_name.rfind(':') + 1);
    ny::diag_debug("Generic Check: base1='" + parts1.base_name + "'->" + b1 +
                   " base2='" + parts2.base_name + "'->" + b2 +
                   " args1=" + std::to_string(parts1.type_args.size()) +
                   " args2=" + std::to_string(parts2.type_args.size()));
  }
  if (parts1.base_name == parts2.base_name ||
      parts1.base_name.substr(parts1.base_name.rfind(':') + 1) ==
          parts2.base_name.substr(parts2.base_name.rfind(':') + 1)) {
    // If one is generic and the other is just the base, we accept it for now.
    // Ideally we would verify that the generic args match the variant payload,
    // but for 'none' or simple variants, strict checking requires more
    // inference.
    if (parts1.type_args.empty() != parts2.type_args.empty()) {
      if (ny::is_debug_enabled())
        ny::diag_debug("Generic Check: COMPATIBLE");
      return true;
    }

    // If both have no generic args and the unqualified names match,
    // treat them as compatible. This handles cases like:
    // - engine::color::Color vs Color
    // - foo::bar::Type vs Type
    if (parts1.type_args.empty() && parts2.type_args.empty()) {
      if (ny::is_debug_enabled())
        ny::diag_debug("[compat] Unqualified names match: COMPATIBLE");
      return true;
    }

    // Both have type_args and base names match.
    // Treat single uppercase letters as uninstantiated generic parameters
    // (wildcards). This makes 'core::vec<T>' (returned by vec::new() before
    // instantiation) compatible with 'vec<i32>' (the annotated target type).
    if (parts1.type_args.size() == parts2.type_args.size()) {
      bool args_compat = true;
      for (size_t i = 0; i < parts1.type_args.size(); ++i) {
        const auto &a1 = parts1.type_args[i];
        const auto &a2 = parts2.type_args[i];
        if (a1 == a2)
          continue;
        // Single uppercase letter = uninstantiated type parameter (T, E, K, V,
        // etc.)
        bool a1_param = (a1.size() == 1 && std::isupper((unsigned char)a1[0]));
        bool a2_param = (a2.size() == 1 && std::isupper((unsigned char)a2[0]));
        if (a1_param || a2_param)
          continue;
        args_compat = false;
        break;
      }
      if (args_compat) {
        if (ny::is_debug_enabled())
          ny::diag_debug("[compat] Generic param wildcard: COMPATIBLE");
        return true;
      }
    }
  }
  // If both have args and neither is a generic parameter wildcard, stay strict.

  return false;
}

// Parse generic type string like "Box<i32>" into base name and type args
type_checker::generic_type_parts
type_checker::parse_generic_type_string(const std::string &type_name) {
  // std::cerr << "[parse] START '" << type_name << "'\n";
  generic_type_parts result;

  // Find the first '<'
  size_t open_bracket = type_name.find('<');
  if (open_bracket == std::string::npos) {
    // No generics, just return the base name
    result.base_name = type_name;
    // fprintf(stderr, "[parse] END (no generics)\n"); fflush(stderr);
    return result;
  }

  // Extract base name
  result.base_name = type_name.substr(0, open_bracket);

  // Find the matching '>'
  size_t close_bracket = type_name.rfind('>');
  if (close_bracket == std::string::npos || close_bracket <= open_bracket) {
    // Malformed, return what we have
    return result;
  }

  // Extract the argument list
  std::string args_str =
      type_name.substr(open_bracket + 1, close_bracket - open_bracket - 1);

  // Split by comma respecting nested brackets
  int depth = 0;
  std::string current;
  for (char c : args_str) {
    if (c == '<' || c == '(')
      depth++;
    else if (c == ')' || (c == '>' && (current.empty() || current.back() != '-')))
      depth--;

    if (c == ',' && depth == 0) {
      // Trim whitespace
      size_t start = current.find_first_not_of(" \t");
      size_t end = current.find_last_not_of(" \t");
      if (start != std::string::npos && end != std::string::npos) {
        result.type_args.push_back(current.substr(start, end - start + 1));
      }
      current.clear();
    } else {
      current += c;
    }
  }

  // Push last arg
  if (!current.empty()) {
    size_t start = current.find_first_not_of(" \t");
    size_t end = current.find_last_not_of(" \t");
    if (start != std::string::npos && end != std::string::npos) {
      result.type_args.push_back(current.substr(start, end - start + 1));
    }
  }

  // fprintf(stderr, "[parse] END (generic)\n"); fflush(stderr);
  return result;
}

const symbol *type_checker::resolve_class_symbol(const std::string &name) {
  auto parts = parse_generic_type_string(resolve_type(name).name);
  if (parts.base_name == "ref" && parts.type_args.size() == 1)
    return resolve_class_symbol(parts.type_args.front());
  const symbol *candidate = symbols_.lookup(parts.base_name);
  return candidate && candidate->defining_node &&
                 candidate->defining_node->kind == ast_node_kind::class_decl_node
             ? candidate : nullptr;
}

bool type_checker::class_assignable(const std::string &expected,
                                    const std::string &actual) {
  const auto target = resolve_type(expected).name;
  const auto source = resolve_type(actual).name;
  // This relation is only for plain class handles, never reference, pointer,
  // generic-container, or function-signature covariance.
  const auto target_parts = parse_generic_type_string(target);
  const auto source_parts = parse_generic_type_string(source);
  if (!target_parts.type_args.empty() || !source_parts.type_args.empty()) return false;
  const auto *target_class = resolve_class_symbol(target);
  const auto *source_class = resolve_class_symbol(source);
  if (!target_class || !source_class || !target_class->generic_params.empty() ||
      !source_class->generic_params.empty()) return false;
  std::set<const ast_node *> visited;
  std::function<bool(const symbol &)> ancestor = [&](const symbol &candidate) {
    if (candidate.name == target_class->name) return true;
    if (!visited.insert(candidate.defining_node).second) return false;
    const auto &decl = static_cast<const ast_class_decl &>(*candidate.defining_node);
    for (const auto &base : decl.base_classes)
      if (const auto *parent = resolve_class_symbol(base))
        if (ancestor(*parent)) return true;
    return false;
  };
  return ancestor(*source_class);
}

bool type_checker::type_contains_class(const std::string &type) {
  const auto canonical = resolve_type(type).name;
  if (resolve_class_symbol(canonical)) return true;
  const auto parts = parse_generic_type_string(canonical);
  for (const auto &argument : parts.type_args)
    if (type_contains_class(argument)) return true;
  if (canonical.rfind("fn(", 0) == 0) {
    // Function signatures have no covariance either. Tokenize their nominal
    // names without interpreting a source expression or guessing a runtime ABI.
    std::string token;
    for (const char character : canonical + " ") {
      if (std::isalnum(static_cast<unsigned char>(character)) || character == '_' || character == ':') {
        token += character;
      } else {
        if (!token.empty() && resolve_class_symbol(token)) return true;
        token.clear();
      }
    }
  }
  return false;
}

bool type_checker::type_contains_tuple(const std::string &type) {
  const auto parts = parse_generic_type_string(resolve_type(type).name);
  if (parts.base_name == "tuple") return true;
  for (const auto &argument : parts.type_args)
    if (type_contains_tuple(argument)) return true;
  return false;
}

bool type_checker::valid_dynamic_type(const std::string &written, bool allow_anything) {
  const auto type = resolve_type(written).name;
  if (!dynamic_type_syntax_supported(type, allow_anything)) return false;
  if (!checking_dynamic_types_.insert(type).second) return true;
  struct dynamic_type_guard {
    std::set<std::string> &active;
    std::string type;
    ~dynamic_type_guard() { active.erase(type); }
  } guard{checking_dynamic_types_, type};
  if (const auto callable = parse_callable_signature(type)) {
    for (const auto &parameter : callable->first)
      if (!valid_dynamic_type(parameter, true)) return false;
    return callable->second == "void" || valid_dynamic_type(callable->second, true);
  }
  const auto parts = parse_generic_type_string(type);
  if (parts.base_name == "array" || parts.base_name == "ptr")
    return parts.type_args.size() == 1 && valid_dynamic_type(parts.type_args.front(), true);
  if (parts.base_name == "tuple") {
    if (parts.type_args.empty()) return false;
  } else {
    const auto *symbol = symbols_.lookup_type(parts.base_name);
    if (!symbol) return false;
    if (symbol->generic_params.size() != parts.type_args.size()) return false;
    std::map<std::string, std::string> substitutions;
    for (std::size_t i = 0; i < parts.type_args.size(); ++i)
      substitutions[symbol->generic_params[i].name] = parts.type_args[i];
    const auto valid_field = [&](const ast_struct_field &field) {
      return valid_dynamic_type(instantiate_generic_type(field.type_name, substitutions), true);
    };
    if (symbol->defining_node && symbol->defining_node->kind == ast_node_kind::struct_decl_node) {
      for (const auto &field : static_cast<const ast_struct_decl &>(*symbol->defining_node).fields)
        if (!valid_field(field)) return false;
    } else if (symbol->defining_node && symbol->defining_node->kind == ast_node_kind::class_decl_node) {
      for (const auto &field : class_fields(*symbol, 0))
        if (!valid_field(field)) return false;
    } else if (symbol->defining_node && symbol->defining_node->kind == ast_node_kind::enum_decl_node) {
      for (const auto &variant : static_cast<const ast_enum_decl &>(*symbol->defining_node).variants)
        if (variant.associated_type) {
          auto payload = instantiate_generic_type(*variant.associated_type, substitutions);
          if (!payload.empty() && payload.front() == '(' && payload.back() == ')')
            payload = "tuple<" + payload.substr(1, payload.size() - 2) + ">";
          if (!valid_dynamic_type(payload, true)) return false;
        }
    }
  }
  for (const auto &argument : parts.type_args)
    if (!valid_dynamic_type(argument, true)) return false;
  return true;
}

// An aggregate with a dynamic slot cannot use the historical zero-filled
// default. Traverse nominal fields as well as structural tuple/array types;
// pointer targets are separate storage with their existing lifetime contract.
bool type_checker::type_requires_dynamic_initialization(const std::string &written) {
  std::set<std::string> active;
  std::function<bool(const std::string &)> contains = [&](const std::string &name) {
    const auto type = resolve_type(name).name;
    if (type == "anything") return true;
    if (!active.insert(type).second) return false;
    const auto parts = parse_generic_type_string(type);
    if (parts.base_name == "ptr" || parts.base_name == "ref" ||
        parse_callable_signature(type)) return false;
    for (const auto &argument : parts.type_args)
      if (contains(argument)) return true;
    const auto *symbol = symbols_.lookup_type(parts.base_name);
    if (!symbol || !symbol->defining_node) return false;
    std::map<std::string, std::string> substitutions;
    for (std::size_t i = 0; i < symbol->generic_params.size() && i < parts.type_args.size(); ++i)
      substitutions[symbol->generic_params[i].name] = parts.type_args[i];
    const auto field_contains = [&](const ast_struct_field &field) {
      return contains(instantiate_generic_type(field.type_name, substitutions));
    };
    if (symbol->defining_node->kind == ast_node_kind::struct_decl_node) {
      for (const auto &field : static_cast<const ast_struct_decl &>(*symbol->defining_node).fields)
        if (field_contains(field)) return true;
    } else if (symbol->defining_node->kind == ast_node_kind::class_decl_node) {
      for (const auto &field : class_fields(*symbol, 0))
        if (field_contains(field)) return true;
    } else if (symbol->defining_node->kind == ast_node_kind::enum_decl_node) {
      for (const auto &variant : static_cast<const ast_enum_decl &>(*symbol->defining_node).variants)
        if (variant.associated_type) {
          auto payload = instantiate_generic_type(*variant.associated_type, substitutions);
          if (!payload.empty() && payload.front() == '(' && payload.back() == ')')
            payload = "tuple<" + payload.substr(1, payload.size() - 2) + ">";
          if (contains(payload)) return true;
        }
    }
    return false;
  };
  return contains(written);
}

// Both contextual checking and inference must recognize the same constructor.
// In particular a same-named lexical receiver is still an ordinary value.
const ast_enum_variant *type_checker::constructor_variant(
    const ast_expr &callee, const symbol &owner) const {
  if (!owner.defining_node || owner.defining_node->kind != ast_node_kind::enum_decl_node)
    return nullptr;
  const auto &declaration = static_cast<const ast_enum_decl &>(*owner.defining_node);
  std::string variant_name;
  std::string written_owner;
  if (callee.kind == ast_node_kind::member_access_expr_node) {
    const auto &member = static_cast<const ast_member_access_expr &>(callee);
    if (!member.object || member.object->kind != ast_node_kind::identifier_expr_node)
      return nullptr;
    written_owner = static_cast<const ast_identifier_expr &>(*member.object).name;
    if (const auto *binding = symbols_.lookup(written_owner);
        binding && binding->kind != symbol_kind::type_symbol)
      return nullptr;
    variant_name = member.member_name;
  } else if (callee.kind == ast_node_kind::identifier_expr_node) {
    const auto &id = static_cast<const ast_identifier_expr &>(callee);
    if (id.resolved_function_name) return nullptr;
    const auto separator = id.name.rfind("::");
    if (separator != std::string::npos) {
      written_owner = id.name.substr(0, separator);
      variant_name = id.name.substr(separator + 2);
    } else {
      const auto *binding = symbols_.lookup(id.name);
      if (!binding || binding->defining_node || !binding->type_name ||
          *binding->type_name != owner.name)
        return nullptr;
      variant_name = id.name;
    }
  } else return nullptr;
  if (!written_owner.empty()) {
    const auto *declared = resolve_pattern_type_symbol(written_owner);
    if (!declared || declared->defining_node != owner.defining_node)
      return nullptr;
  }
  const auto variant = std::find_if(declaration.variants.begin(), declaration.variants.end(),
      [&](const ast_enum_variant &candidate) { return candidate.name == variant_name; });
  return variant == declaration.variants.end() ? nullptr : &*variant;
}

std::vector<std::string> type_checker::enum_payload_fields(const ast_enum_variant &variant) {
  if (!variant.associated_type) return {};
  const auto &payload = *variant.associated_type;
  // A declared (A,B) is two fields. A tuple<A,B> is exactly one.
  if (payload.size() >= 2 && payload.front() == '(' && payload.back() == ')')
    return parse_generic_type_string("tuple<" + payload.substr(1, payload.size() - 2) + ">").type_args;
  return {payload};
}

// Only infer a fresh generic constructor when there is no destination type.
// An annotation such as Option<i64> must still supply the width of Some(1).
std::optional<type_info> type_checker::infer_enum_initializer(ast_call_expr &call) {
  if (!call.callee) return std::nullopt;
  const auto &result = call.callee->kind == ast_node_kind::member_access_expr_node
      ? call.callee->inferred_type : call.inferred_type;
  if (!result || result->find('<') != std::string::npos) return std::nullopt;
  const auto *owner = symbols_.lookup_type(*result);
  if (!owner || owner->generic_params.empty()) return std::nullopt;
  const auto *variant = constructor_variant(*call.callee, *owner);
  if (!variant) return std::nullopt;
  const auto fields = enum_payload_fields(*variant);
  if (fields.size() != call.args.size()) {
    add_error(call.line, "Enum variant '" + variant->name + "' requires " +
        std::to_string(fields.size()) + " initialized payload values");
    return std::nullopt;
  }

  auto arguments = call.type_args;
  if (arguments.empty()) {
    std::map<std::string, std::string> inferred;
    for (const auto &param : owner->generic_params) inferred.emplace(param.name, "");
    const auto infer = [&](const auto &self, const std::string &expected,
                           const std::string &actual) -> void {
      if (actual == "any" || actual.empty() || actual.front() == '<') return;
      if (auto param = inferred.find(expected); param != inferred.end()) {
        if (param->second.empty()) param->second = actual;
        else if (param->second != actual)
          add_error(call.line, "Conflicting types inferred for generic parameter '" +
              expected + "' in enum variant '" + variant->name + "'");
        return;
      }
      const auto pattern = parse_generic_type_string(expected);
      const auto value = parse_generic_type_string(actual);
      if (pattern.base_name == value.base_name && pattern.type_args.size() == value.type_args.size())
        for (std::size_t i = 0; i < pattern.type_args.size(); ++i)
          self(self, pattern.type_args[i], value.type_args[i]);
    };
    for (std::size_t i = 0; i < fields.size(); ++i)
      if (call.args[i] && call.args[i]->inferred_type)
        infer(infer, fields[i], *call.args[i]->inferred_type);
    for (const auto &param : owner->generic_params) {
      // One arm of Result<T,E>, for example, cannot identify both T and E.
      if (inferred.at(param.name).empty()) return std::nullopt;
      arguments.push_back(inferred.at(param.name));
    }
  }
  if (arguments.size() != owner->generic_params.size()) {
    add_error(call.line, "Enum '" + owner->name + "' expects " +
        std::to_string(owner->generic_params.size()) + " type arguments");
    return std::nullopt;
  }
  if (!validate_generic_args(owner->generic_params, arguments, call.line)) return std::nullopt;
  std::string type = owner->name + "<";
  for (std::size_t i = 0; i < arguments.size(); ++i) {
    if (i) type += ", ";
    type += arguments[i];
  }
  const auto concrete = resolve_type(type + ">");
  check_enum_constructor(call, concrete.name);
  return concrete;
}

// Only a fresh constructor may acquire the destination's generic arguments.
// nullopt leaves ordinary calls, existing values and unrelated enum inference
// to the normal compatibility rules. A checked constructor returns its verdict.
std::optional<bool> type_checker::check_enum_constructor(
    ast_expr &value, const std::string &target) {
  auto *call = value.kind == ast_node_kind::call_expr_node
      ? &static_cast<ast_call_expr &>(value) : nullptr;
  auto *callee = call ? call->callee.get() : &value;
  if (!callee || (callee->kind != ast_node_kind::member_access_expr_node &&
                  callee->kind != ast_node_kind::identifier_expr_node))
    return std::nullopt;
  const auto parts = parse_generic_type_string(target);
  const auto *owner = symbols_.lookup_type(parts.base_name);
  const auto *variant = owner ? constructor_variant(*callee, *owner) : nullptr;
  if (!variant) return std::nullopt;
  const auto &declaration = static_cast<const ast_enum_decl &>(*owner->defining_node);

  std::map<std::string, std::string> substitutions;
  const auto &arguments = parts.type_args.empty() && call ? call->type_args : parts.type_args;
  for (std::size_t i = 0; i < declaration.generic_params.size() && i < arguments.size(); ++i)
    substitutions[declaration.generic_params[i].name] = arguments[i];
  auto fields = enum_payload_fields(*variant);
  for (auto &field : fields)
    field = instantiate_generic_type(field, substitutions);
  // Check both arms of Result<Class, Error>, including the non-class arm.
  // Existing containers still require identical types at assignment.
  const bool class_context = type_contains_class(target);
  // Even a non-generic enum can carry a managed field. Give fresh tuple
  // and array literals the same context as an ordinary typed argument.
  const bool managed_payload = std::any_of(fields.begin(), fields.end(), [&](const auto &field) {
    const auto type = resolve_type(field).name;
    return type.find("anything") != std::string::npos || type_contains_class(type) ||
           type_contains_tuple(type) || parse_generic_type_string(type).base_name == "array";
  });
  // Payload count is a property of the declaration even for scalar-only
  // variants. Do not emit a count that contradicts the selected schema.
  if (!class_context && !managed_payload && (!call || fields.size() == call->args.size()))
    return std::nullopt;
  if (class_context) {
    requires_feature_check_ = true;
    if (declaration.generic_params.size() != parts.type_args.size()) {
      add_error(value.line, "Class-bearing enum constructor requires a complete destination type");
      return false;
    }
    if (call && !call->type_args.empty()) {
      bool same = call->type_args.size() == parts.type_args.size();
      for (std::size_t i = 0; same && i < parts.type_args.size(); ++i)
        same = resolve_type(call->type_args[i]).name == parts.type_args[i];
      if (!same) {
        add_error(value.line, "Enum constructor type arguments disagree with '" + target + "'");
        return false;
      }
    }
  }
  if (fields.size() != (call ? call->args.size() : 0U)) {
    add_error(value.line, "Enum variant '" + variant->name + "' requires " +
        std::to_string(fields.size()) + " initialized payload values");
    if (managed_payload) value.rejected_dynamic_operation = "Incomplete dynamic enum payload";
    return false;
  }
  for (std::size_t i = 0; i < fields.size(); ++i) {
    const auto expected = resolve_type(fields[i]);
    auto &argument = *call->args[i];
    const auto actual = resolve_type(argument.inferred_type.value_or("<unknown>"));
    if (!check_assignment_type(expected, actual, &argument)) {
      add_error(value.line, "Enum payload requires '" + expected.name + "', got '" + actual.name + "'");
      return false;
    }
  }
  if (!class_context) return std::nullopt;
  value.inferred_type = target;
  return true;
}

bool type_checker::check_assignment_type(const type_info &expected,
                                         const type_info &actual,
                                         ast_expr *value) {
  if (value) {
    value->checked_class_upcast.reset();
    value->checked_scalar_destination.reset();
    value->checked_any_box_type.reset();
  }
  const auto target = resolve_type(expected.name).name;
  const auto source = resolve_type(actual.name).name;
  const auto numeric_storage = [](const std::string &type) {
    return type == "i32" || type == "i64" || type == "u8" || type == "f32" || type == "f64";
  };
  // An f32 destination is a rounding boundary. Whole arrays remain invariant;
  // only individual scalar values can narrow, and widening f32 to f64 is exact.
  if ((target == "f32" && numeric_storage(source)) ||
      (target == "f64" && source == "f32")) {
    if (value) {
      value->checked_scalar_destination = target;
      checked_scalar_conversions_.push_back(value);
    }
    return true;
  }
  // A legacy wildcard cannot establish the representation a checked array
  // read relies on. A fresh empty array takes its type from its destination.
  if (has_array_contracts_ && target.rfind("array<", 0) == 0 &&
      target.find("array<i64>") != std::string::npos && value &&
      value->kind == ast_node_kind::array_literal_expr_node &&
      static_cast<const ast_array_literal_expr &>(*value).elements.empty()) {
    value->inferred_type = target;
    return true;
  }
  if ((has_preconditions_ || has_array_contracts_) && parse_callable_signature(target) &&
      !parse_callable_signature(source)) {
    if (value) add_error(value->line, "A callback needs a function value to preserve preconditions");
    return false;
  }
  if (value) {
    if (const auto checked = check_enum_constructor(*value, target)) return *checked;
  }
  if (target == "anything") {
    if (source == "anything") return true;
    if (!value || !valid_dynamic_type(source)) {
      if (value) value->rejected_dynamic_operation =
          "Cannot box '" + source + "' as anything; a concrete value with a non-borrowed lifetime is required";
      return false;
    }
    value->checked_any_box_type = source;
    checked_any_boxes_.push_back(value);
    return true;
  }
  if (source == "anything") {
    if (value) {
      const auto message = "Extract anything with a checked cast or try_as before using it as '" + target + "'";
      value->rejected_dynamic_operation = message;
      add_error(value->line, message);
    }
    return false;
  }
  if (target == "bool") {
    if (const auto literal = numeric_boolean_literal(value)) {
      if (*literal == 0.0 || *literal == 1.0) return true;
      add_error(value->line, "Boolean numeric values must be exactly 0 or 1");
      return false;
    }
  }
  const auto target_tuple = parse_generic_type_string(target);
  const auto reject_tuple = [&]() {
    if (value) value->rejected_tuple_operation = "Tuple storage type mismatch: expected '" + target + "', got '" + source + "'";
    return false;
  };
  // Empty and partially empty nested literals gain their destination shape
  // recursively. A nonliteral child is still an invariant existing handle,
  // and a concrete scalar-element child cannot change its element width.
  if (target_tuple.base_name == "array" && target_tuple.type_args.size() == 1 && value &&
      value->kind == ast_node_kind::array_literal_expr_node) {
    auto &array = static_cast<ast_array_literal_expr &>(*value);
    if (array.elements.empty()) {
      value->inferred_type = target;
      return true;
    }
    if (parse_generic_type_string(target_tuple.type_args.front()).base_name == "array") {
      for (auto &element : array.elements)
        if (!element || !check_assignment_type(resolve_type(target_tuple.type_args.front()),
              resolve_type(element->inferred_type.value_or("<unknown>")), element.get()))
          return false;
      value->inferred_type = target;
      return true;
    }
  }
  // A newly constructed array can contextualize each fresh tuple. Existing
  // arrays retain invariant element layouts; no array handle is reinterpreted.
  if (target_tuple.base_name == "array" && target_tuple.type_args.size() == 1 &&
      (type_contains_tuple(target_tuple.type_args.front()) ||
       target_tuple.type_args.front() == "anything" || target_tuple.type_args.front() == "bool" ||
       target_tuple.type_args.front() == "f32" || target_tuple.type_args.front() == "f64" ||
       resolve_class_symbol(target_tuple.type_args.front()) != nullptr) && value &&
      value->kind == ast_node_kind::array_literal_expr_node) {
    auto &array = static_cast<ast_array_literal_expr &>(*value);
    for (auto &element : array.elements) {
      if (!element || !check_assignment_type(resolve_type(target_tuple.type_args.front()),
            resolve_type(element->inferred_type.value_or("<unknown>")), element.get()))
        return reject_tuple();
    }
    value->inferred_type = target;
    return true;
  }
  const auto source_shape = parse_generic_type_string(source);
  if ((target_tuple.base_name == "array" || source_shape.base_name == "array") &&
      (target.find("anything") != std::string::npos || source.find("anything") != std::string::npos))
    return target == source;
  if ((target_tuple.base_name == "array" || source_shape.base_name == "array") &&
      (type_contains_tuple(target) || type_contains_tuple(source))) {
    // The historical array<any> compatibility rule applies to freshly
    // constructed empty literals, not aliases of an existing storage handle.
    if (target != source) return reject_tuple();
    return true;
  }
  if (target_tuple.base_name == "tuple" && value &&
      value->kind == ast_node_kind::struct_literal_expr_node) {
    auto &tuple = static_cast<ast_struct_literal_expr &>(*value);
    if (tuple.tuple_literal) {
      if (target_tuple.type_args.size() != tuple.fields.size()) return reject_tuple();
      for (size_t index = 0; index < tuple.fields.size(); ++index) {
        auto &element = tuple.fields[index].second;
        if (!element || !check_assignment_type(resolve_type(target_tuple.type_args[index]),
              resolve_type(element->inferred_type.value_or("<unknown>")), element.get()))
          return reject_tuple();
      }
      value->inferred_type = target;
      return true;
    }
  }
  const bool target_class = resolve_class_symbol(target) != nullptr;
  const bool source_class = resolve_class_symbol(source) != nullptr;
  if (target_class || source_class) {
    if (target == source) return true;
    if (!value || !class_assignable(target, source)) return false;
    value->checked_class_upcast = target;
    checked_class_conversions_.push_back(value);
    return true;
  }
  const bool compatible = are_types_compatible(expected, actual);
  if (!compatible && (type_contains_tuple(target) || type_contains_tuple(source)))
    return reject_tuple();
  return compatible;
}

bool type_checker::class_method_is_virtual(const symbol &receiver,
                                           const std::string &name) {
  std::set<const ast_node *> visited;
  std::function<bool(const symbol &)> find = [&](const symbol &owner) {
    if (!visited.insert(owner.defining_node).second) return false;
    const auto &decl = static_cast<const ast_class_decl &>(*owner.defining_node);
    for (const auto &method : decl.methods)
      if (method->name == name && (method->is_virtual || method->is_abstract ||
                                  method->is_override)) return true;
    for (const auto &base : decl.base_classes)
      if (const auto *parent = resolve_class_symbol(base))
        if (find(*parent)) return true;
    return false;
  };
  return find(receiver);
}

type_checker::class_member type_checker::resolve_class_member(
    const symbol &receiver, const std::string &name, int line) {
  std::set<const ast_node *> path;
  std::function<class_member(const symbol &)> find = [&](const symbol &owner) {
    class_member result;
    if (!path.insert(owner.defining_node).second)
      return result; // Declaration validation reports inheritance cycles.
    const auto &decl = static_cast<const ast_class_decl &>(*owner.defining_node);
    for (const auto &field : decl.fields)
      if (field.name == name)
        result = {&owner, &field, nullptr};
    for (const auto &method : decl.methods)
      if (method->name == name)
        result = {&owner, nullptr, method.get()};
    if (!result.owner) {
      for (const auto &base : decl.base_classes) {
        const symbol *base_symbol = resolve_class_symbol(base);
        if (!base_symbol) continue;
        const auto inherited = find(*base_symbol);
        if (!inherited.owner) continue;
        if (result.owner) {
          add_error(line, "Ambiguous inherited class member '" + name + "'");
          path.erase(owner.defining_node);
          return class_member{};
        }
        result = inherited;
      }
    }
    path.erase(owner.defining_node);
    return result;
  };
  return find(receiver);
}

std::vector<ast_struct_field> type_checker::class_fields(
    const symbol &receiver, int line) {
  std::vector<ast_struct_field> fields;
  std::set<std::string> names;
  std::set<const ast_node *> path;
  std::function<void(const symbol &)> collect = [&](const symbol &owner) {
    if (!path.insert(owner.defining_node).second) return;
    const auto &decl = static_cast<const ast_class_decl &>(*owner.defining_node);
    for (const auto &base : decl.base_classes)
      if (const auto *base_symbol = resolve_class_symbol(base)) collect(*base_symbol);
    for (const auto &field : decl.fields) {
      if (!names.insert(field.name).second)
        add_error(line, "Duplicate or ambiguous inherited class field '" + field.name + "'");
      else
        fields.push_back(field);
    }
    path.erase(owner.defining_node);
  };
  collect(receiver);
  return fields;
}

// Resolve the type of a member in a generic struct
std::optional<std::string>
type_checker::resolve_member_type(const type_info &struct_type,
                                  const std::string &member_name, int line) {
  // Recursion depth guard to prevent infinite loops
  static thread_local int rmt_depth = 0;
  rmt_depth++;
  struct RMT_Guard {
    ~RMT_Guard() { rmt_depth--; }
  } rmt_guard;

  if (rmt_depth > 100) {
    /* fprintf(stderr, "[resolve_member_type] DEPTH LIMIT! depth=%d type='%s'
     * member='%s'\n", */
    /* rmt_depth, struct_type.name.c_str(), member_name.c_str()); */
    /* fflush(stderr); */
    return std::nullopt;
  }

  // Parse the struct type to get base name and type arguments
  auto parts = parse_generic_type_string(struct_type.name);

  // Handle 'Self' type alias in method context
  if (parts.base_name == "Self" && current_class_name_ && *current_class_name_ != "Self") {
    type_info replacement{*current_class_name_, false};
    return resolve_member_type(replacement, member_name, line);
  }

  if (ny::is_debug_enabled()) {
    std::cerr << "[resolve_member_type] ENTRY base='" << struct_type.name
              << "' member='" << member_name << "' depth=" << rmt_depth
              << std::endl;
  }
  // fprintf(stderr, "[resolve_member_type] ENTRY base='%s' member='%s'
  // depth=%d\n",
  //         struct_type.name.c_str(), member_name.c_str(), rmt_depth);
  // fflush(stderr);

  // Auto-dereference for ref<T>: treat member access on ref<T> as access on T
  if (parts.base_name == "ref" && !parts.type_args.empty()) {
    // fprintf(stderr, "[resolve_member_type] REF auto-deref\n");
    // std::cerr << "[resolve_member_type] REF auto-deref\n";
    /* fflush(stderr); */
    // Create type_info for the inner type (T) and recurse
    // We assume inner type string is valid; resolve_type usually returns
    // canonical but here we might have raw string. Ideally resolve it first.
    type_info inner_info = resolve_type(parts.type_args[0]);
    return resolve_member_type(inner_info, member_name, line);
  }

  // Auto-dereference for ptr<T>: treat member access on ptr<T> as access on T
  if (parts.base_name == "ptr" && !parts.type_args.empty()) {
    type_info inner_info = resolve_type(parts.type_args[0]);
    return resolve_member_type(inner_info, member_name, line);
  }

  // The receiver can be a function parameter, an impl parameter or the
  // abstract Self in a default body. All three use the same bound lookup.
  const auto *parameter = symbols_.lookup(parts.base_name);
  if (parameter && parameter->kind == symbol_kind::type_symbol && !parameter->bounds.empty()) {
    for (const auto &bound : parameter->bounds) {
      const auto *owner = find_trait(bound);
      if (!owner) continue;
      const auto &trait = static_cast<const ast_trait_decl &>(*owner->defining_node);
      for (const auto &method : trait.methods) {
        if (method->name != member_name) continue;
        const auto args = parse_generic_type_string(normalize_trait_type(bound)).type_args;
        std::map<std::string, std::string> types{{"Self", struct_type.name}};
        for (size_t i = 0; i < args.size(); ++i) types[trait.generic_params[i].name] = args[i];
        for (const auto &item : trait.associated_types)
          types[item.name] = types["Self::" + item.name] = struct_type.name + "::" + item.name;
        return normalize_trait_type(method->return_type.value_or("void"), types);
      }
    }
  }

  // Look up the struct declaration in the symbol table
  // Use resolve_type to handle imports/aliases
  /* fprintf(stderr, "[resolve_member_type] LOOKUP base='%s'\n",
   * parts.base_name.c_str()); fflush(stderr); */
  type_info base_info = resolve_type(parts.base_name);
  const symbol *struct_sym = symbols_.lookup(base_info.name);
  if (const symbol *class_symbol = resolve_class_symbol(base_info.name)) {
    const auto member = resolve_class_member(*class_symbol, member_name, 0);
    if (member.field) return member.field->type_name;
    if (member.method) {
      return instantiate_generic_type(member.method->return_type.value_or("void"),
          {{"Self", class_symbol->name}});
    }
    // A class may also be EXTENDED, exactly as a record may be. A class
    // declaration knows only the members written inside it, so a member it
    // does not recognise is not yet an error: fall through to the impl method
    // table, which is where an extension's paragraphs are registered. Without
    // this the lookup returned early and "X begin extension" on a class
    // failed with "has no member", in its own book as well as another's.
    // An extension's methods are attached to the TYPE symbol's member table,
    // the same place a record's are, rather than registered as free mangled
    // functions. The class declaration cannot know about them, so consult the
    // table before concluding the member does not exist.
    if (const symbol *type_sym = symbols_.lookup(base_info.name)) {
      const auto extended = type_sym->members.find(member_name);
      if (extended != type_sym->members.end()) {
        if (!is_symbol_visible(&extended->second, current_module_.value_or(""))) {
          add_error(line, "Method '" + base_info.name + "." + member_name + "' is private to module '" +
                          extended->second.module.value_or("<unknown>") + "'");
          return std::nullopt;
        }
        if (extended->second.type_name)
          return instantiate_generic_type(*extended->second.type_name,
                                          {{"Self", class_symbol->name}});
        return std::string("any");
      }
    }
    return std::nullopt;
  }
  // Parser/runtime container placeholders (notably vec) do not describe the
  // imported library declaration's generic parameters or member contracts.
  if (!struct_sym || !struct_sym->defining_node) {
    if (auto imported = resolve_type_name_with_imports(parts.base_name)) {
      const symbol *declared = symbols_.lookup(*imported);
      if (declared && declared->kind == symbol_kind::type_symbol &&
          declared->defining_node)
        struct_sym = declared;
    }
  }
  // fprintf(stderr, "[resolve_member_type] AFTER LOOKUP found=%d\n", struct_sym
  // ? 1 : 0); std::cerr << "[resolve_member_type] AFTER LOOKUP found=" <<
  // (struct_sym ? 1 : 0) << "\n";
  /* fflush(stderr); */

  if (struct_sym && struct_sym->kind == symbol_kind::type_symbol) {
    // std::cerr << "[resolve_member_type] Found symbol '" << struct_sym->name
    // << "' bounds=" << struct_sym->bounds.size() << "\n";
  }
  if (!struct_sym || struct_sym->kind != symbol_kind::type_symbol) {
    /* std::cerr << "[resolve_member_type] struct symbol '" << base_info.name */
    /* << "' not found or not a type. Sym=" << (struct_sym ? "found" : "null")
     */
    /* << " Kind=" << (struct_sym ? std::to_string((int)struct_sym->kind) :
     * std::string("N/A")) << "\n"; */
    // Don't return nullopt yet, try heuristics
  } else {
    // Check if we have the struct definition
    if (!struct_sym->defining_node ||
        (struct_sym->defining_node->kind != ast_node_kind::struct_decl_node &&
         struct_sym->defining_node->kind != ast_node_kind::class_decl_node &&
         struct_sym->defining_node->kind != ast_node_kind::enum_decl_node)) {
      /* std::cerr << "[resolve_member_type] struct symbol '" << base_info.name
       */
      /* << "' has no defining node or not a struct/class/enum. Node=" <<
       * (struct_sym->defining_node ? "yes" : "no") */
      /* << " Kind=" << (struct_sym->defining_node ?
       * std::to_string((int)struct_sym->defining_node->kind) :
       * std::string("N/A")) */
      /* << (struct_sym->defining_node && struct_sym->defining_node->kind ==
       * ast_node_kind::trait_decl_node ? " (TRAIT!)" : "") */
      /* << "\n"; */
    }

    // Check symbol members map (explicitly populated by impl blocks or native
    // fields)
    auto mem_it = struct_sym->members.find(member_name);
    if (mem_it != struct_sym->members.end()) {
      if (!is_symbol_visible(&mem_it->second, current_module_.value_or(""))) {
        add_error(line, "Method '" + base_info.name + "." + member_name + "' is private to module '" +
                        mem_it->second.module.value_or("<unknown>") + "'");
        return std::nullopt;
      }
      if (mem_it->second.type_name) {
        // Member tables store declaration signatures, not concrete receiver
        // types. Preserve vec<u8>.get -> Option<u8> (and nested equivalents)
        // even when lookup reaches the table before an out-of-module method.
        std::map<std::string, std::string> substitutions{{"Self", struct_type.name}};
        for (size_t i = 0; i < struct_sym->generic_params.size() &&
                           i < parts.type_args.size(); ++i)
          substitutions[struct_sym->generic_params[i].name] = parts.type_args[i];
        return instantiate_generic_type(*mem_it->second.type_name, substitutions);
      }
      return std::string("any");
    }

    // Fallback: check AST fields (critical for generic structs like vec<T>
    // where fields are in AST)
    if (struct_sym->defining_node &&
        struct_sym->defining_node->kind == ast_node_kind::struct_decl_node) {
      const auto &decl =
          static_cast<const ast_struct_decl &>(*struct_sym->defining_node);
      for (const auto &field : decl.fields) {
        if (field.name == member_name) {
          // Found field! Resolve its type with generic substitutions if needed.
          if (!decl.generic_params.empty() &&
              decl.generic_params.size() == parts.type_args.size()) {
            std::map<std::string, std::string> substitutions;
            for (size_t i = 0; i < decl.generic_params.size(); ++i) {
              substitutions[decl.generic_params[i].name] = parts.type_args[i];
            }
            return instantiate_generic_type(field.type_name, substitutions);
          }
          return field.type_name;
        }
      }
    }
  }

  // Heuristic member resolution check for common built-in shapes
  // (vec/array/slice/string) and tuple numeric access. If none of these
  // heuristics apply we return `std::nullopt` to indicate unknown member type.
  auto to_lower = [](std::string s) {
    for (auto &c : s)
      c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
  };

  std::string base = to_lower(parts.base_name);
  std::string mem = to_lower(member_name);

  if (base == "any") {
    return std::string("any");
  }

  // Container-like types: vec/array/slice -> length/len -> i32
  if (base == "vec" || base == "vector" || base == "array" || base == "slice" ||
      base == "core::vec") {
    if (mem == "len" || mem == "length" || mem == "size")
      return std::string("i32");
    if (base == "array" && member_name == "capacity")
      return std::string("i32");
    if (base == "array" && member_name == "reserve")
      return std::string("void");
    if (mem == "push" || mem == "add") {
      return std::string("void");
    }
    if (mem == "set") {
      return std::string("void");
    }
    if (mem == "pop") {
      if (!parts.type_args.empty())
        return std::string("option<") + parts.type_args[0] + ">";
      return std::string("any");
    }
    if (mem == "get" || mem == "at" || mem == "index") {
      // The built-in array.get primitive shares indexed access semantics:
      // return the element (or its zero/empty default out of range), not an
      // Option. Library vec.get retains its checked Option contract.
      if (base == "array" && mem == "get" && !parts.type_args.empty())
        return parts.type_args[0];
      if (!parts.type_args.empty())
        // Return option<T> - rely on 'import core::{option}' being present
        return std::string("option<") + parts.type_args[0] + ">";
      return std::string("any");
    }
    if (mem == "insert" || mem == "remove" || mem == "clear" ||
        mem == "resize") {
      return std::string("void");
    }
    if (mem == "contains") {
      return std::string("bool");
    }
    if (mem == "iter") {
      return std::string("any");
    }
  }

  // Strings: length -> i32, substr -> String, predicates -> bool
  if (base == "string" || base == "text" || base == "core::string") {
    if (mem == "capacity" || mem == "reserve")
      return std::nullopt;
    if (mem == "len" || mem == "length" || mem == "size")
      return std::string("i32");
    if (mem == "substr" || mem == "substring" || mem == "concat" ||
        mem == "fmt" || mem == "to_upper" || mem == "to_lower" ||
        mem == "trim" || mem == "trim_start" || mem == "trim_end" ||
        mem == "replace" || mem == "replace_all")
      return std::string("String");
    if (mem == "starts_with" || mem == "ends_with" || mem == "contains" ||
        mem == "is_empty" || mem == "is_ascii")
      return std::string("bool");
    if (mem == "split" || mem == "chars" || mem == "bytes")
      return std::string("vec<String>");
    if (mem == "find" || mem == "rfind" || mem == "index_of")
      return std::string("option<i32>");
    if (mem == "parse_i32" || mem == "parse_i64")
      return std::string("option<i32>");
    if (mem == "to_i32")
      return std::string("i32");
    if (mem == "to_i64")
      return std::string("i64");
    if (mem == "to_f64")
      return std::string("f64");
    // Any other method call on a string — return String (method chaining)
    return std::string("any");
  }

  // Tuples: numeric index access (e.g., `.0`, `"0"` in heuristic)
  if (base == "tuple") {
    bool is_digits =
        !member_name.empty() &&
        std::all_of(member_name.begin(), member_name.end(), [](char c) {
          return std::isdigit(static_cast<unsigned char>(c));
        });
    if (is_digits) {
      if (member_name.size() > 1 && member_name.front() == '0') return std::nullopt;
      // Bound the parse by the actual arity; enormous source positions must
      // produce a diagnostic rather than throw from stoul.
      size_t idx = 0;
      for (const char digit : member_name) {
        if (idx >= parts.type_args.size()) return std::nullopt;
        idx = idx * 10 + static_cast<size_t>(digit - '0');
      }
      if (idx < parts.type_args.size()) return parts.type_args[idx];
      return std::nullopt;
    }
  }

  // Option/Result convenience checks
  if (base == "option" || base == "result" || base == "core::option" ||
      base == "core::result") {
    if (mem == "is_some" || mem == "is_none" || mem == "is_ok" ||
        mem == "is_error" || mem == "is_err")
      return std::string("bool");
    if (mem == "unwrap" || mem == "unwrap_or" || mem == "expect") {
      if (!parts.type_args.empty())
        return parts.type_args[0]; // Returns T
      return std::string("any");
    }
    // unwrap_err / unwrap_error returns E (second type arg of result<T,E>)
    if (mem == "unwrap_err" || mem == "unwrap_error") {
      if (parts.type_args.size() >= 2)
        return parts.type_args[1]; // Returns E
      return std::string("any");
    }
  }

  // User-defined struct/class member lookup
  if (struct_sym && struct_sym->defining_node) {
    if (struct_sym->defining_node->kind == ast_node_kind::struct_decl_node) {
      const auto &struct_decl =
          static_cast<const ast_struct_decl &>(*struct_sym->defining_node);

      for (const auto &field : struct_decl.fields) {
        if (field.name == member_name) {
          // Found the field. Now we need to instantiate its type if it uses
          // generic parameters.
          if (parts.type_args.empty()) {
            return field.type_name;
          }

          // Create substitution map
          std::map<std::string, std::string> substitutions;
          for (size_t i = 0; i < struct_decl.generic_params.size(); ++i) {
            if (i < parts.type_args.size()) {
              substitutions[struct_decl.generic_params[i].name] =
                  parts.type_args[i];
            }
          }

          return instantiate_generic_type(field.type_name, substitutions);
        }
      }
    } else if (struct_sym->defining_node->kind ==
               ast_node_kind::class_decl_node) {
      const auto &class_decl =
          static_cast<const ast_class_decl &>(*struct_sym->defining_node);

      // Check local fields
      for (const auto &field : class_decl.fields) {
        if (field.name == member_name) {
          if (parts.type_args.empty()) {
            return field.type_name;
          }
          std::map<std::string, std::string> substitutions;
          for (size_t i = 0; i < class_decl.generic_params.size(); ++i) {
            if (i < parts.type_args.size()) {
              substitutions[class_decl.generic_params[i].name] =
                  parts.type_args[i];
            }
          }
          return instantiate_generic_type(field.type_name, substitutions);
        }
      }

      // Recursive check in base classes
      for (const auto &base : class_decl.base_classes) {
        // Resolve base type to find its symbol
        // Note: base might be generic, e.g. Base<T>
        // For MVP we assume simple names or handle generic bases later.
        // We need to look up the base symbol.
        // If base is "Base<T>", we need "Base".
        auto base_parts = parse_generic_type_string(base);
        type_info base_info = {base_parts.base_name, false}; // simplified

        auto res = resolve_member_type(base_info, member_name, line);
        if (res.has_value()) {
          return res;
        }
      }
    }
  }

  // Check for impl method: TypeName__memberName
  std::string mangled_method_name = parts.base_name + "__" + member_name;
  const symbol *method_sym = symbols_.lookup(mangled_method_name);
  if (method_sym && method_sym->kind == symbol_kind::function_symbol) {
    if (!is_symbol_visible(method_sym, current_module_.value_or(""))) {
      add_error(line, "Method '" + parts.base_name + "." + member_name + "' is private to module '" +
                      method_sym->module.value_or("<unknown>") + "'");
      return std::nullopt;
    }
    // Return the method's return type (or 'any' if unknown)
    if (method_sym->type_name) {
      return *method_sym->type_name;
    }
    if (method_sym->defining_node &&
        method_sym->defining_node->kind == ast_node_kind::function_decl_node)
      return std::string("void");
    return std::string("any");
  }

  // Unknown member type for best-effort analysis
  return std::nullopt;
}

// -------------------------------
// Pattern matching / match helpers
// -------------------------------
//
// The following helpers are conservative and best-effort; they infer types
// where obvious (literal numbers => i32/f64, strings => String, boolean
// literals -> bool), will construct tuple-typed names when tuple patterns are
// entirely literal/typed, and bind variable names found in patterns into the
// parser's symbol table scope so match arm bodies can see them. This is a
// minimal, safe path that avoids complex exhaustiveness or constructor lookup.
//
// These helpers intentionally prefer `any` for unknown types to avoid cascading
// errors across a large number of tests.

static inline bool is_primitive_name(const std::string &n) {
  return n == "i8" || n == "i16" || n == "i32" || n == "i64" || n == "u8" ||
         n == "u16" || n == "u32" || n == "u64" || n == "f32" || n == "f64" ||
         n == "bool" || n == "char" || n == "String" || n == "any" || n == "anything";
}

type_info type_checker::infer_literal_type(const std::string &literal) const {
  // boolean literal
  if (literal == "true" || literal == "false")
    return type_bool;

  if (is_floating_literal_spelling(literal)) {
    double value = 0.0;
    if (!parse_floating_literal(literal, value)) return type_f64;
  }
  integer_literal_info integer;
  if (!parse_integer_literal(literal, integer))
    return integer.inferred_type() == std::string_view("i64") ? type_i64 : type_i32;

  // Fallback to string
  return type_string;
}

std::optional<type_info>
type_checker::infer_type_from_pattern(const ast_pattern &pattern) {
  switch (pattern.kind) {
  case ast_pattern_kind::wildcard_pattern:
    return std::nullopt;
  case ast_pattern_kind::literal_pattern: {
    if (pattern.literal_kind == ast_node_kind::string_literal_node)
      return type_string;
    if (pattern.literal_kind == ast_node_kind::boolean_literal_node)
      return type_bool;
    if (pattern.literal_kind == ast_node_kind::char_literal_node)
      return resolve_type("u8");
    type_info lit_type = infer_literal_type(pattern.literal_value);
    return std::optional<type_info>(lit_type);
  }
  case ast_pattern_kind::variable_pattern:
    // variable binding doesn't constrain type, it inherits from the match
    // target or from a guard; return nullopt to indicate not explicit.
    return std::nullopt;
  case ast_pattern_kind::constructor_pattern: {
    // If pattern looks like a tuple (unnamed constructor) we can infer a
    // composite tuple<...> type if all subpatterns yield types.
    if (pattern.name.empty()) {
      std::vector<std::string> parts;
      for (const auto &sp : pattern.subpatterns) {
        auto st = infer_type_from_pattern(sp);
        if (!st.has_value())
          return std::nullopt;
        parts.push_back(st->name);
      }
      // Build tuple textual name like 'tuple<i32, String>'
      std::ostringstream oss;
      oss << "tuple<";
      for (size_t i = 0; i < parts.size(); ++i) {
        if (i)
          oss << ", ";
        oss << parts[i];
      }
      oss << ">";
      return std::optional<type_info>(type_info{oss.str(), false});
    }

    // For named constructors (e.g., Some(...)), we cannot reliably infer the
    // type without symbol/type metadata; return nullopt for now.
    return std::nullopt;
  }
  default:
    return std::nullopt;
  }
}

const symbol *type_checker::resolve_pattern_type_symbol(std::string name) const {
  const auto lookup = [&](const std::string &candidate) -> const symbol * {
    if (candidate.find("::") != std::string::npos)
      return resolve_qualified_name(candidate);
    const auto qualified = resolve_type_name_with_imports(candidate);
    if (const auto *found = symbols_.lookup_type(qualified.value_or(candidate)))
      return found;
    // An impl can add its receiver to the current namespace. Match owners
    // still resolve in the enclosing module's type scope.
    std::string scope = current_module_.value_or("");
    while (!scope.empty()) {
      if (const auto *found = symbols_.lookup_type(scope + "::" + candidate))
        return found;
      const auto separator = scope.rfind("::");
      if (separator == std::string::npos) break;
      scope.resize(separator);
    }
    // The standard built-ins remain available for matching returned values
    // when a caller imports only the provider (for example nil.std.io.file).
    if (candidate == "Option" || candidate == "Result")
      return symbols_.lookup_type("nil::std::core::" + candidate);
    return nullptr;
  };
  const symbol *found = lookup(name);
  if (!found) {
    const auto separator = name.rfind("::");
    const auto leaf_start = separator == std::string::npos ? 0 : separator + 2;
    const auto leaf = name.substr(leaf_start);
    if (leaf == "option" || leaf == "result") {
      name[leaf_start] = static_cast<char>(std::toupper(name[leaf_start]));
      found = lookup(name);
    }
  }
  return found && found->kind == symbol_kind::type_symbol ? found : nullptr;
}

void type_checker::bind_pattern_to_type(ast_pattern &pattern,
                                        const type_info &inferred_type,
                                        int line) {
  switch (pattern.kind) {
  case ast_pattern_kind::wildcard_pattern:
    // Nothing to bind
    return;
  case ast_pattern_kind::variable_pattern: {
    // If the pattern name refers to an existing enum variant (e.g. `none`),
    // treat it as a unit-variant match rather than a variable binding.
    // Without this guard, `none ->` in a match arm would shadow the global
    // `none` enum variant with a local variable typed as the matched value.
    {
      const symbol *existing = symbols_.lookup(pattern.name);
      if (existing && existing->type_name.has_value()) {
        const symbol *enum_type_sym = symbols_.lookup(*existing->type_name);
        if (enum_type_sym && enum_type_sym->defining_node &&
            enum_type_sym->defining_node->kind ==
                ast_node_kind::enum_decl_node) {
          // It's a unit enum variant – don't bind as a local variable.
          return;
        }
      }
    }
    std::optional<std::string> type_name =
        std::optional<std::string>(inferred_type.name);
    if (!symbols_.insert_symbol_with_context(
            pattern.name, symbol_kind::variable_symbol, nullptr, type_name,
            false, visibility_kind::visibility_private, std::nullopt)) {
      add_error(line, "Pattern variable '" + pattern.name +
                          "' already declared in this scope");
    }
    return;
  }
  case ast_pattern_kind::literal_pattern: {
    const auto literal_type = infer_type_from_pattern(pattern);
    if (literal_type && !are_types_compatible(inferred_type, *literal_type))
      add_error(line, "Pattern literal is incompatible with tuple element type '" + inferred_type.name + "'");
    return;
  }
  case ast_pattern_kind::constructor_pattern: {
    // If the inferred_type is a 'tuple<...>' textual form, attempt to bind
    // subpatterns to element types. Otherwise bind subpatterns using the
    // inferred_type itself (best-effort fallback).
    auto parts = parse_generic_type_string(inferred_type.name);

    if (pattern.name.empty()) {
      if (parts.base_name != "tuple" || parts.type_args.size() != pattern.subpatterns.size()) {
        add_error(line, "Tuple pattern arity does not match type '" + inferred_type.name + "'");
        return;
      }
      for (size_t i = 0; i < pattern.subpatterns.size(); ++i) {
        std::string arg_type =
            (i < parts.type_args.size() ? parts.type_args[i]
                                        : std::string("any"));
        type_info tinfo{arg_type, is_primitive_name(arg_type)};
        bind_pattern_to_type(pattern.subpatterns[i], tinfo, line);
      }
      return;
    }

    std::string path = pattern.name;
    for (auto dot = path.find('.'); dot != std::string::npos;
         dot = path.find('.', dot + 2))
      path.replace(dot, 1, "::");
    path = canonical_std_namespace(std::move(path));
    const auto owner_end = path.rfind("::");
    if (owner_end != std::string::npos) {
      const auto owner = path.substr(0, owner_end);
      const auto variant = path.substr(owner_end + 2);
      const symbol *owner_symbol = resolve_pattern_type_symbol(owner);
      if (!owner_symbol || (owner_symbol->defining_node &&
          owner_symbol->defining_node->kind != ast_node_kind::enum_decl_node)) {
        // The owner of a standard-library variant is the usual casualty of a
        // missing 'read'. Name the line to add rather than leaving the reader
        // to guess whether the enum, the variant or the import is at fault.
        const auto leaf = owner.rfind("::") == std::string::npos
            ? owner : owner.substr(owner.rfind("::") + 2);
        const auto read = enum_owner_read_hint(leaf);
        add_error(line, "Unknown enum owner '" + owner + "' in match pattern",
                  read.empty()
                      ? "declare the choice, or give the compiler the file "
                        "that declares it"
                      : "'" + leaf + "' is a standard-library choice; bring it "
                        "into scope with '" + read + "'");
      } else {
        // Variant symbols are predeclared, so this also checks enums whose
        // declaration follows the matching function in source order.
        if (!symbols_.lookup(owner_symbol->name + "::" + variant))
          add_error(line, "Unknown variant '" + variant + "' in match pattern for enum '" + owner + "'");
        else if (!pattern.subpatterns.empty() && owner_symbol->defining_node) {
          const auto &decl = static_cast<const ast_enum_decl &>(*owner_symbol->defining_node);
          for (const auto &entry : decl.variants) {
            if (entry.name == variant && !entry.associated_type) {
              add_error(line, "Variant '" + owner + "." + variant + "' has no payload to bind");
              break;
            }
          }
        }
        const auto target_parts = parse_generic_type_string(resolve_type(inferred_type.name).name);
        const symbol *target_symbol = resolve_pattern_type_symbol(target_parts.base_name);
        const bool unknown_target = inferred_type.name == "<unknown>" ||
            inferred_type.name == "<error>" || inferred_type.name == "any";
        if (!unknown_target && (!target_symbol ||
            target_symbol->name != owner_symbol->name))
          add_error(line, "Match pattern enum '" + owner +
              "' does not match target type '" + inferred_type.name + "'");
        // Retain the checked declaration identity for lowering, including
        // namespace aliases whose spelling has no standalone runtime meaning.
        pattern.name = owner_symbol->name + "::" + variant;
      }
    }

    // Handle enum constructor patterns like "EnumName::VariantName"
    // Look up the variant to get its associated type for subpattern binding
    // Handle enum constructor patterns like "EnumName::VariantName" or just
    // "VariantName" We trust that the inferred_type tells us which Enum we are
    // matching against.
    if (!pattern.name.empty()) {
      type_info actual_type = resolve_type(inferred_type.name);
      auto type_parts = parse_generic_type_string(actual_type.name);
      const size_t last_colon = pattern.name.rfind("::");
      const size_t last_dot = pattern.name.rfind('.');
      size_t variant_start = 0;
      if (last_colon != std::string::npos)
        variant_start = last_colon + 2;
      if (last_dot != std::string::npos && last_dot + 1 > variant_start)
        variant_start = last_dot + 1;
      const std::string variant_name = pattern.name.substr(variant_start);

      // Option and Result are compiler-recognized generic enums and may be
      // canonicalized to their lowercase built-in names even when the source
      // declaration is imported as `Option`/`Result`. Preserve the concrete
      // payload type without depending on a case-sensitive symbol lookup.
      std::string generic_base = type_parts.base_name;
      if (const auto separator = generic_base.rfind("::");
          separator != std::string::npos) {
        generic_base = generic_base.substr(separator + 2);
      }
      std::transform(generic_base.begin(), generic_base.end(),
                     generic_base.begin(), [](unsigned char character) {
                       return static_cast<char>(std::tolower(character));
                     });
      std::string generic_variant = variant_name;
      std::transform(generic_variant.begin(), generic_variant.end(),
                     generic_variant.begin(), [](unsigned char character) {
                       return static_cast<char>(std::tolower(character));
                     });
      std::optional<std::size_t> payload_index;
      if (generic_base == "option" && generic_variant == "some" &&
          !type_parts.type_args.empty()) {
        payload_index = 0;
      } else if (generic_base == "result" && generic_variant == "ok" &&
                 !type_parts.type_args.empty()) {
        payload_index = 0;
      } else if (generic_base == "result" && generic_variant == "error" &&
                 type_parts.type_args.size() >= 2) {
        payload_index = 1;
      }
      if (payload_index.has_value()) {
        if (pattern.subpatterns.size() != 1) {
          add_error(line, "Enum pattern '" + pattern.name +
              "' requires 1 payload pattern, got " + std::to_string(pattern.subpatterns.size()));
          return;
        }
        const std::string &payload_name = type_parts.type_args[*payload_index];
        const type_info payload_type{payload_name,
                                     is_primitive_name(payload_name)};
        bind_pattern_to_type(pattern.subpatterns.front(), payload_type, line);
        return;
      }

      // Look up the enum symbol via the inferred type base name
      const symbol *enum_sym = symbols_.lookup(type_parts.base_name);
      // Also try fully qualified lookup if needed (e.g. last_expr_type_ might
      // be fully qualified)
      if (!enum_sym && current_module_) {
        enum_sym =
            symbols_.lookup(*current_module_ + "::" + type_parts.base_name);
      }

      if (enum_sym && enum_sym->defining_node &&
          enum_sym->defining_node->kind == ast_node_kind::enum_decl_node) {
        const auto &enum_decl =
            static_cast<const ast_enum_decl &>(*enum_sym->defining_node);
        // The parser deliberately accepts both `Enum::Variant` and
        // `Enum.Variant`.  Keep the two spellings type-equivalent just as
        // code generation does; otherwise dot-style patterns fall through
        // and bind their payload as the entire enum value.
        // Find the variant in the enum declaration
        for (const auto &v : enum_decl.variants) {
          if (v.name == variant_name) {
            auto payload_types = enum_payload_fields(v);
            std::map<std::string, std::string> substitutions;
            for (std::size_t index = 0; index < enum_decl.generic_params.size() &&
                 index < type_parts.type_args.size(); ++index)
              substitutions[enum_decl.generic_params[index].name] = type_parts.type_args[index];
            for (auto &field : payload_types)
              field = instantiate_generic_type(field, substitutions);
            if (payload_types.size() != pattern.subpatterns.size()) {
              add_error(line, "Enum pattern '" + pattern.name + "' requires " +
                  std::to_string(payload_types.size()) + " payload patterns, got " +
                  std::to_string(pattern.subpatterns.size()));
              return;
            }
            for (std::size_t index = 0; index < payload_types.size(); ++index)
              bind_pattern_to_type(pattern.subpatterns[index], resolve_type(payload_types[index]), line);
            return;
          }
        }
      }
    }

    // Fallback: bind each subpattern to the broader inferred_type
    for (auto &sp : pattern.subpatterns) {
      bind_pattern_to_type(sp, inferred_type, line);
    }
    return;
  }
  }
}

void type_checker::check_test_target(const ast_decl &declaration) {
  for (const auto &annotation : declaration.annotations) {
    if (annotation.has_name("test") &&
        declaration.kind != ast_node_kind::function_decl_node &&
        declaration.kind != ast_node_kind::test_block_node)
      add_error(annotation.line ? annotation.line : declaration.line,
          "@test can only annotate functions or test blocks");
    if (annotation.has_name("if_test_mode") &&
        declaration.kind != ast_node_kind::function_decl_node)
      add_error(annotation.line ? annotation.line : declaration.line,
          "@if_test_mode can only annotate functions");
  }
}

void type_checker::check_test_annotations(const std::vector<ast_annotation> &annotations, int line) {
  bool suite = false;
  for (const auto &annotation : annotations) {
    if (annotation.has_name("generate") ||
        annotation.has_name("property"))
      add_error(annotation.line ? annotation.line : line,
          "Property generators are not supported by niltest; write deterministic test cases");
    if (!annotation.has_name("suite")) continue;
    if (suite) add_error(line, "A test may specify only one suite");
    suite = true;
    const auto parsed = parse_annotation_arguments(annotation.args.value_or(""));
    const auto &arguments = annotation.typed_arguments ? *annotation.typed_arguments : parsed.arguments;
    if ((!annotation.typed_arguments && !parsed.error.empty()) || arguments.size() != 1 ||
        arguments.front().name || arguments.front().kind != "text" || arguments.front().value.empty())
      add_error(line, "@suite requires one nonempty text name, for example @suite(\"arithmetic\")");
  }
}

void type_checker::visit(ast_test_block &p) {
  p.checked_test = false;
  checked_tests_.push_back(&p.checked_test);
  const auto test_errors_before = diagnostics_.size();
  auto saved_controls = std::move(control_contexts_);
  const bool saved_loop = in_loop_, saved_inline = inline_test_;
  control_contexts_.clear(); in_loop_ = false; inline_test_ = false;
  diagnostic_source_scope source_scope(diagnostic_source_file_, p.source_file);
  check_test_annotations(p.annotations, p.line);
  if (p.type == test_type::property || !p.generators.empty())
    add_error(p.line, "Property generators are not supported by niltest; write deterministic test cases");
  symbols_.enter_scope();
  const auto saved_return = current_function_return_type_;
  current_function_return_type_ = type_void;
  if (p.body) p.body->accept(*this);
  current_function_return_type_ = saved_return;
  symbols_.leave_scope();
  control_contexts_ = std::move(saved_controls); in_loop_ = saved_loop; inline_test_ = saved_inline;
  p.checked_test = diagnostics_.size() == test_errors_before;
}

void type_checker::visit(ast_inline_test_stmt &s) {
  s.checked_test = false;
  checked_tests_.push_back(&s.checked_test);
  const auto before = diagnostics_.size();
  auto saved_controls = std::move(control_contexts_);
  const bool saved_loop = in_loop_, saved_inline = inline_test_;
  control_contexts_.clear(); in_loop_ = false; inline_test_ = true;
  symbols_.enter_scope();
  if (s.test) {
    check_test_annotations(s.test->annotations, s.line);
    if (s.test->type == test_type::property || !s.test->generators.empty())
      add_error(s.line, "Property generators are not supported by niltest; write deterministic test cases");
    if (s.test->body) s.test->body->accept(*this);
  }
  symbols_.leave_scope();
  control_contexts_ = std::move(saved_controls); in_loop_ = saved_loop; inline_test_ = saved_inline;
  s.checked_test = diagnostics_.size() == before;
}

void type_checker::visit(ast_program &p) {
  for (const auto &declaration : p.declarations) if (declaration) {
    diagnostic_source_scope source_scope(diagnostic_source_file_, declaration->source_file);
    check_test_target(*declaration);
  }
  // A value/function cannot replace a nominal type's symbol. Otherwise
  // module-member preregistration can erase a record's fields before any body
  // is checked. Repeated imports of the same kind remain harmless here.
  std::unordered_map<std::string, const ast_decl *> declaration_owners;
  std::string declaration_module;
  bool declaration_conflict = false;
  for (const auto &declaration : p.declarations) {
    if (!declaration) continue;
    if (declaration->kind == ast_node_kind::module_decl_node) {
      declaration_module = static_cast<const ast_module_decl &>(*declaration).name;
      continue;
    }
    std::string name;
    switch (declaration->kind) {
    case ast_node_kind::function_decl_node: name = static_cast<const ast_function_decl &>(*declaration).name; break;
    case ast_node_kind::variable_decl_node: name = static_cast<const ast_variable_decl &>(*declaration).name; break;
    case ast_node_kind::struct_decl_node: name = static_cast<const ast_struct_decl &>(*declaration).name; break;
    case ast_node_kind::class_decl_node: name = static_cast<const ast_class_decl &>(*declaration).name; break;
    case ast_node_kind::enum_decl_node: {
      const auto &enumeration = static_cast<const ast_enum_decl &>(*declaration);
      name = enumeration.name;
      // Record leaves in the declaration pre-pass, not in visit(). A body is
      // checked before the enums declared after it -- the standard library is
      // compiled last -- so a map filled during visit() is still empty at the
      // moment a bare 'Ok' is rejected, and the hint comes out blank.
      for (const auto &variant : enumeration.variants) {
        variant_owners_[variant.name].insert(enumeration.name);
        variant_owners_[lowered_identifier(variant.name)].insert(enumeration.name);
      }
      break;
    }
    case ast_node_kind::trait_decl_node: name = static_cast<const ast_trait_decl &>(*declaration).name; break;
    case ast_node_kind::type_alias_decl_node: name = static_cast<const ast_type_alias_decl &>(*declaration).name; break;
    default: continue;
    }
    const auto qualified = declaration_module.empty() ? name : declaration_module + "::" + name;
    const auto [previous, inserted] = declaration_owners.emplace(qualified, declaration.get());
    if (!inserted && declaration->kind == ast_node_kind::function_decl_node &&
        previous->second->kind == declaration->kind &&
        (static_cast<const ast_function_decl &>(*declaration).has_contract() ||
         static_cast<const ast_function_decl &>(*previous->second).has_contract())) {
      diagnostic_source_scope source_scope(diagnostic_source_file_, declaration->source_file);
      add_error(declaration->line, "Duplicate declaration of contracted function '" + qualified + "'");
      declaration_conflict = true;
    }
    if (!inserted && previous->second->kind != declaration->kind) {
      diagnostic_source_scope source_scope(diagnostic_source_file_, declaration->source_file);
      add_error(declaration->line, "Declaration '" + qualified +
          "' conflicts with another declaration kind on line " + std::to_string(previous->second->line) +
          "; types, functions, and values in one module must have distinct names");
      declaration_conflict = true;
    }
  }
  if (declaration_conflict) return;

  // Keep declared module identities independently of symbol registration
  // order. Never select a global merely because its suffix matches a name.
  std::string global_module;
  for (const auto &declaration : p.declarations) {
    if (!declaration) continue;
    if (declaration->kind == ast_node_kind::module_decl_node)
      global_module = static_cast<const ast_module_decl &>(*declaration).name;
    else if (declaration->kind == ast_node_kind::variable_decl_node) {
      const auto &variable = static_cast<const ast_variable_decl &>(*declaration);
      global_declarations_.emplace(global_module.empty() ? variable.name
          : global_module + "::" + variable.name, &variable);
    } else if (declaration->kind == ast_node_kind::function_decl_node) {
      const auto &function = static_cast<const ast_function_decl &>(*declaration);
      has_preconditions_ |= !function.preconditions.empty();
      has_effect_limits_ |= std::any_of(function.annotations.begin(), function.annotations.end(),
          [](const auto &a) { return a.has_name("effects"); });
      if (!function.preconditions.empty() &&
          ((global_module.empty() &&
            (function.name == "panic" || function.name.rfind("__ritual_", 0) == 0)) ||
           function.name.rfind("ny_mimic", 0) == 0)) {
        diagnostic_source_scope source_scope(diagnostic_source_file_, function.source_file);
        add_error(function.contract_line(), "Runtime hooks cannot declare input preconditions");
      }
      function_declaration_names_[&function] = global_module.empty() ? function.name
          : global_module + "::" + function.name;
    } else if (declaration->kind == ast_node_kind::import_decl_node) {
      global_imports_[global_module].push_back(
          &static_cast<const ast_import_decl &>(*declaration));
    } else if (declaration->kind == ast_node_kind::namespace_alias_decl_node) {
      const auto &alias = static_cast<const ast_namespace_alias_decl &>(*declaration);
      global_namespace_aliases_[global_module][alias.alias] = alias.target_module;
    }
  }
  // Propagate public declarations along reverse import edges. Only a new
  // spelling extends the worklist. A diamond reaches a binding once, and a
  // cycle cannot keep adding aliases. Never clone partially checked symbols.
  struct export_edge {
    std::string owner;
    const ast_import_decl *declaration;
  };
  std::map<std::string, std::vector<export_edge>> dependents;
  for (const auto &[owner, imports] : global_imports_) {
    if (owner.empty()) continue;
    for (const auto *edge : imports) {
      if (edge->get_visibility() == visibility_kind::visibility_public)
        dependents[edge->module_path].push_back({owner, edge});
    }
  }
  if (!dependents.empty()) {
    std::vector<std::string> pending;
    for (const auto &[path, declaration] : declaration_owners) {
      if (declaration->get_visibility() == visibility_kind::visibility_public &&
          dependents.count(path.substr(0, path.rfind("::"))))
        pending.push_back(path);
    }
    std::sort(pending.begin(), pending.end());
    for (size_t index = 0; index < pending.size(); ++index) {
      const auto path = pending[index];
      const auto split = path.rfind("::");
      if (split == std::string::npos) continue;
      const auto edges = dependents.find(path.substr(0, split));
      if (edges == dependents.end()) continue;
      const auto name = path.substr(split + 2);
      const auto original = export_target(path);
      for (const auto &[owner, edge] : edges->second) {
        if (!edge->names.empty() &&
            std::find(edge->names.begin(), edge->names.end(), name) == edge->names.end())
          continue;
        const auto exposed = owner + "::" + name;
        if (exposed == original) continue;
        const auto [binding, inserted] = reexports_.emplace(exposed, original);
        if (declaration_owners.count(exposed) || binding->second != original) {
          diagnostic_source_scope scope(diagnostic_source_file_, edge->source_file);
          const auto other = declaration_owners.count(exposed) ? exposed : binding->second;
          add_error(edge->line, "Ambiguous re-export '" + exposed + "' from '" +
              other + "' and '" + original + "'");
          declaration_conflict = true;
        } else if (inserted) {
          pending.push_back(exposed);
        }
      }
    }
    // Reject bad selectors even if no caller uses the missing name.
    for (const auto &[target, edges] : dependents) {
      for (const auto &binding : edges) {
        const auto *edge = binding.declaration;
        for (const auto &name : edge->names) {
          const auto path = target + "::" + name;
          const auto found = declaration_owners.find(export_target(path));
          if (found != declaration_owners.end() &&
              found->second->get_visibility() == visibility_kind::visibility_public)
            continue;
          diagnostic_source_scope scope(diagnostic_source_file_, edge->source_file);
          add_error(edge->line, "Cannot re-export " +
              std::string(found == declaration_owners.end() ? "unknown" : "private") +
              " declaration '" + path + "'");
          declaration_conflict = true;
        }
      }
    }
    if (declaration_conflict) return;
  }
  // First pass: register impl methods with mangled names
  std::optional<std::string> module_ctx = std::nullopt;
  for (auto &decl : p.declarations) {
    diagnostic_source_scope source_scope(diagnostic_source_file_, decl ? decl->source_file : std::string());
    if (decl && decl->kind == ast_node_kind::module_decl_node) {
      auto &mod = static_cast<ast_module_decl &>(*decl);
      module_ctx = module_context(mod.name);
      if (!module_ctx) continue;
      // Also register the module symbol for static dispatch
      symbol mod_sym(mod.name, symbol_kind::type_symbol, &mod, std::nullopt,
                     false, visibility_kind::visibility_public, std::nullopt);
      symbols_.insert_symbol(mod_sym);
    } else if (decl && decl->kind == ast_node_kind::import_decl_node) {
      // Imports participate in name resolution while function bodies are
      // checked.  Record them in the predeclaration pass so combined programs
      // remain independent of source/worklist order, just like their function
      // and type declarations.
      auto &import_decl = static_cast<ast_import_decl &>(*decl);
      std::string importer = module_ctx.value_or("<global>");
      auto &import_map = imports_[importer];
      visibility_kind visibility = import_decl.get_visibility();
      if (import_decl.is_glob) {
        import_map[import_decl.module_path] =
            import_entry{std::string("*"), visibility};
      } else if (!import_decl.names.empty()) {
        for (const auto &name : import_decl.names) {
          std::string qualified = import_decl.module_path.empty()
                                      ? name
                                      : import_decl.module_path + "::" + name;
          import_map[name] = import_entry{qualified, visibility};
        }
      } else {
        import_map[import_decl.module_path] =
            import_entry{std::string(), visibility};
      }
    } else if (decl && decl->kind == ast_node_kind::variable_decl_node) {
      auto &variable = static_cast<ast_variable_decl &>(*decl);
      const auto name = module_ctx ? *module_ctx + "::" + variable.name : variable.name;
      symbols_.insert_symbol_with_context(name, symbol_kind::variable_symbol,
          &variable, variable.type_name, variable.is_mut,
          variable.get_visibility(), module_ctx);
    } else if (decl && decl->kind == ast_node_kind::type_alias_decl_node) {
      // Type aliases participate in signatures, including nested generic
      // inference, so retain their declaration and complete generic contract
      // during the same order-independent predeclaration pass as functions and
      // nominal types.
      auto &alias = static_cast<ast_type_alias_decl &>(*decl);
      std::string alias_name = alias.name;
      if (module_ctx)
        alias_name = *module_ctx + "::" + alias.name;
      if (!symbols_.lookup(alias_name)) {
        symbols_.insert_symbol_with_context(
            alias_name, symbol_kind::type_symbol, &alias, alias.target_type,
            false, alias.get_visibility(), module_ctx, alias.generic_params);
      }
    } else if (decl && decl->kind == ast_node_kind::function_decl_node) {
      // Pre-register top-level functions so they can be called from other
      // functions
      auto &fn = static_cast<ast_function_decl &>(*decl);
      if (fn.name == "main" && !fn.params.empty()) {
        add_error(fn.line,
                  "Entry function 'main' must not declare parameters; use the "
                  "runtime argument intrinsics");
      }
      std::string name = fn.name;
      if (module_ctx) {
        name = *module_ctx + "::" + name;
      }
      symbols_.insert_symbol_with_context(
          name, symbol_kind::function_symbol, &fn, fn.return_type, false,
          fn.get_visibility(), module_ctx, fn.generic_params, fn.params);

      // Also add public functions to module members for static dispatch
      if (module_ctx &&
          fn.get_visibility() == visibility_kind::visibility_public) {
        symbol *mod_sym = symbols_.lookup_mut(*module_ctx);
        if (mod_sym && mod_sym->kind == symbol_kind::type_symbol) {
          symbol func_member(fn.name, symbol_kind::function_symbol, &fn,
                             fn.return_type, false, fn.get_visibility(),
                             module_ctx, fn.generic_params, fn.params);
          mod_sym->members[fn.name] = func_member;
        }
      }
    } else if (decl && decl->kind == ast_node_kind::impl_decl_node) {
      auto &impl = static_cast<ast_impl_decl &>(*decl);
      for (auto &method : impl.methods) {
        auto parts = parse_generic_type_string(impl.target_type);
        std::string mangled_name = parts.base_name + "__" + method->name;

        std::string full_name = mangled_name;
        if (module_ctx) {
          full_name = *module_ctx + "::" + mangled_name;
        }

        symbols_.insert_symbol_with_context(
            full_name, symbol_kind::function_symbol, method.get(),
            method->return_type, false, method->get_visibility(),
            module_ctx, method->generic_params, method->params);
      }
    } else if (decl && decl->kind == ast_node_kind::trait_decl_node) {
      // Trait bounds must be available before any implementation body is
      // checked, regardless of source/worklist order.  Store the real node so
      // member lookup on a bounded generic can inspect the trait signature.
      auto &trait = static_cast<ast_trait_decl &>(*decl);
      std::string trait_name = trait.name;
      if (module_ctx)
        trait_name = *module_ctx + "::" + trait.name;
      if (!symbols_.lookup(trait_name)) {
        symbols_.insert_symbol_with_context(
            trait_name, symbol_kind::type_symbol, &trait, std::nullopt, false,
            trait.get_visibility(), module_ctx, trait.generic_params);
      }
    } else if (decl && decl->kind == ast_node_kind::struct_decl_node) {
      // Pre-register both the name and declaration. Split modules may use a
      // struct's fields before the source file containing the declaration is
      // reached in the second pass, so a name-only placeholder is insufficient.
      auto &s = static_cast<ast_struct_decl &>(*decl);
      std::string struct_name = s.name;
      if (module_ctx) {
        struct_name = *module_ctx + "::" + s.name;
      }
      if (!symbols_.lookup(struct_name)) {
        symbols_.insert_symbol_with_context(
            struct_name, symbol_kind::type_symbol, &s, std::nullopt, false,
            s.get_visibility(), module_ctx, s.generic_params);
      }
    } else if (decl && decl->kind == ast_node_kind::class_decl_node) {
      auto &cls = static_cast<ast_class_decl &>(*decl);
      const std::string name = module_ctx ? *module_ctx + "::" + cls.name : cls.name;
      if (!symbols_.lookup(name))
        symbols_.insert_symbol_with_context(
            name, symbol_kind::type_symbol, &cls, std::nullopt, false,
            cls.get_visibility(), module_ctx, cls.generic_params);
    } else if (decl && decl->kind == ast_node_kind::enum_decl_node) {
      // Keep the declaration available for order-independent case/member validation.
      auto &e = static_cast<ast_enum_decl &>(*decl);
      std::string enum_name = e.name;
      if (module_ctx) {
        enum_name = *module_ctx + "::" + e.name;
      }
      if (!symbols_.lookup(enum_name)) {
        symbols_.insert_symbol_with_context(
            enum_name, symbol_kind::type_symbol, &e, std::nullopt, false,
            e.get_visibility(), module_ctx, e.generic_params);

        // Pre-register enum variants so they can be referenced out-of-order
        for (const auto &variant : e.variants) {
          std::string variant_fqn = enum_name + "::" + variant.name;
          symbol_kind vkind = variant.associated_type.has_value()
                                  ? symbol_kind::function_symbol
                                  : symbol_kind::variable_symbol;

          symbols_.insert_symbol_with_context(
              variant_fqn, vkind, nullptr,
              std::optional<std::string>(enum_name), false, e.get_visibility(),
              module_ctx);

          symbols_.insert_symbol_with_context(
              variant.name, vkind, nullptr,
              std::optional<std::string>(enum_name), false, e.get_visibility(),
              module_ctx);
        }
      }
    }
  }

  prepare_trait_members(p);

  // Resolve callable signatures in their declaration module before any body
  // or forward call consumes copied symbol metadata. Parser-preserved aliases
  // must never be reinterpreted in the caller's module.
  current_module_ = std::nullopt;
  const auto normalize_signature =
      [&](ast_function_decl &function,
          const std::vector<ast_generic_param> &outer_parameters) {
    signature_parameters_ = outer_parameters;
    signature_parameters_.insert(signature_parameters_.end(),
                                 function.generic_params.begin(), function.generic_params.end());
    std::map<std::string, std::string> parameters;
    for (const auto &parameter : signature_parameters_)
      parameters[parameter.name] = parameter.name;
    for (auto &parameter : function.params)
      if (parameter.type_name)
        parameter.type_name = normalize_trait_type(*parameter.type_name, parameters);
    if (function.return_type)
      function.return_type = normalize_trait_type(*function.return_type, parameters);
    signature_parameters_.clear();
  };
  const auto refresh_callable = [&](ast_function_decl &function,
                                     const std::string &name,
                                     bool module_function) {
    const std::string qualified = current_module_ ? *current_module_ + "::" + name : name;
    if (symbol *existing = symbols_.lookup_mut(qualified)) {
      existing->defining_node = &function;
      existing->params = function.params;
      existing->type_name = function.return_type;
    }
    if (module_function && current_module_ &&
        function.get_visibility() == visibility_kind::visibility_public) {
      if (symbol *module = symbols_.lookup_mut(*current_module_))
        module->members[function.name] = symbol(
            function.name, symbol_kind::function_symbol, &function,
            function.return_type, false, function.get_visibility(), current_module_,
            function.generic_params, function.params);
    }
  };
  for (auto &decl : p.declarations) {
    diagnostic_source_scope source_scope(diagnostic_source_file_, decl ? decl->source_file : std::string());
    if (!decl)
      continue;
    if (decl->kind == ast_node_kind::module_decl_node) {
      current_module_ = module_context(static_cast<ast_module_decl &>(*decl).name);
    } else if (decl->kind == ast_node_kind::function_decl_node) {
      auto &function = static_cast<ast_function_decl &>(*decl);
      normalize_signature(function, {});
      // Check canonical signatures so aliases carry the same obligations.
      if (function.has_contract()) {
        for (const auto &param : function.params)
          if (param.type_name == "array<i64>") has_array_contracts_ = true;
      }
      refresh_callable(function, function.name, true);
    } else if (decl->kind == ast_node_kind::impl_decl_node) {
      auto &impl = static_cast<ast_impl_decl &>(*decl);
      const auto target = parse_generic_type_string(impl.target_type);
      for (const auto &slot : impl.associated_types)
        if (slot.type_name) scoped_items_[slot.name] = scoped_items_["Self::" + slot.name] = *slot.type_name;
      for (auto &method : impl.methods) {
        if (method->default_origin) {
          const auto local_name = target.base_name + "__" + method->name;
          const auto full_name = current_module_ ? *current_module_ + "::" + local_name : local_name;
          symbols_.insert_symbol_with_context(full_name, symbol_kind::function_symbol, method.get(),
              method->return_type, false, method->get_visibility(), current_module_,
              method->generic_params, method->params);
        }
        const auto module = current_module_;
        if (method->default_origin) current_module_ = module_context(*method->default_origin);
        normalize_signature(*method, impl.generic_params);
        current_module_ = module;
        refresh_callable(*method, target.base_name + "__" + method->name, false);
      }
      scoped_items_.clear();
    } else if (decl->kind == ast_node_kind::class_decl_node) {
      auto &class_decl = static_cast<ast_class_decl &>(*decl);
      const std::string owner = current_module_ ? *current_module_ + "::" + class_decl.name
                                                : class_decl.name;
      std::map<std::string, std::string> parameters{{"Self", owner}};
      for (const auto &parameter : class_decl.generic_params)
        parameters[parameter.name] = parameter.name;
      for (auto &base : class_decl.base_classes)
        base = normalize_trait_type(base, parameters);
      for (auto &field : class_decl.fields)
        field.type_name = normalize_trait_type(field.type_name, parameters);
      for (auto &method : class_decl.methods)
        normalize_signature(*method, class_decl.generic_params);
    }
  }
  current_module_ = std::nullopt;

  // Populate type member tables only after every type declaration has been
  // predeclared.  Method lookup must not depend on whether an impl block's
  // source file happened to be merged before or after a consumer function.
  // This also makes primitive extension methods (for example i32.to_text)
  // visible while earlier module bodies are checked.
  module_ctx = std::nullopt;
  for (auto &decl : p.declarations) {
    diagnostic_source_scope source_scope(diagnostic_source_file_, decl ? decl->source_file : std::string());
    if (!decl)
      continue;
    if (decl->kind == ast_node_kind::module_decl_node) {
      module_ctx = module_context(static_cast<ast_module_decl &>(*decl).name);
      continue;
    }
    if (decl->kind != ast_node_kind::impl_decl_node)
      continue;

    auto &impl = static_cast<ast_impl_decl &>(*decl);
    auto parts = parse_generic_type_string(impl.target_type);
    if (!impl.generic_params.empty() && parts.type_args.size() == impl.generic_params.size() &&
        std::equal(parts.type_args.begin(), parts.type_args.end(), impl.generic_params.begin(),
                   [](const auto &arg, const auto &param) { return arg == param.name; }))
      for (const auto &method : impl.methods) generic_receivers_[method.get()] = &impl;
    symbol *type_sym = symbols_.lookup_mut(parts.base_name);
    if ((!type_sym || type_sym->kind != symbol_kind::type_symbol) &&
        module_ctx) {
      type_sym = symbols_.lookup_mut(*module_ctx + "::" + parts.base_name);
    }
    // Last resort: the target is declared in another book, so it carries that
    // book's prefix while the extension names it unqualified. Without this the
    // methods were silently dropped and the type simply had no such member.
    if (!type_sym || type_sym->kind != symbol_kind::type_symbol)
      type_sym = symbols_.lookup_type_suffix_mut(parts.base_name);
    if (!type_sym || type_sym->kind != symbol_kind::type_symbol)
      continue;

    for (auto &method : impl.methods) {
      auto prior = type_sym->members.find(method->name);
      if (prior != type_sym->members.end() && prior->second.defining_node &&
          prior->second.defining_node->kind == ast_node_kind::function_decl_node) {
        const auto &other = static_cast<const ast_function_decl &>(*prior->second.defining_node);
        if (other.default_origin || method->default_origin)
          add_error(impl.line, "Ambiguous default method '" + method->name +
                    "' on '" + impl.target_type + "' across implementation blocks");
      }
      symbol method_sym(method->name, symbol_kind::function_symbol,
                        method.get(), method->return_type, false,
                        method->get_visibility(), module_ctx,
                        method->generic_params, method->params);
      type_sym->members[method->name] = std::move(method_sym);
    }
  }

  // Validate and register all trait contracts before any function body uses
  // a bound. Source order must not decide whether an implementation exists.
  current_module_ = std::nullopt;
  for (auto &decl : p.declarations) {
    diagnostic_source_scope source_scope(diagnostic_source_file_, decl ? decl->source_file : std::string());
    if (!decl)
      continue;
    if (decl->kind == ast_node_kind::module_decl_node)
      current_module_ = module_context(static_cast<ast_module_decl &>(*decl).name);
    else if (decl->kind == ast_node_kind::impl_decl_node)
      register_trait_implementation(static_cast<ast_impl_decl &>(*decl));
  }
  trait_registry_ready_ = true;
  for (const auto &requirement : pending_alias_requirements_) {
    const auto &alias = *requirement.alias;
    diagnostic_source_scope source_scope(diagnostic_source_file_, alias.source_file);
    current_module_ = requirement.module;
    symbols_.enter_scope();
    for (const auto &parameter : requirement.caller_parameters)
      symbols_.insert_symbol_with_context(parameter.name, symbol_kind::type_symbol,
          nullptr, std::nullopt, false, visibility_kind::visibility_private,
          std::nullopt, {}, {}, parameter.bounds);
    validate_generic_args(alias.generic_params, requirement.arguments, alias.line);
    symbols_.leave_scope();
  }
  pending_alias_requirements_.clear();
  for (const auto &implementation : trait_impls_) {
    current_module_ = implementation.module;
    symbols_.enter_scope();
    for (const auto &parameter : implementation.generic_bounds)
      symbols_.insert_symbol_with_context(
          parameter.first, symbol_kind::type_symbol, nullptr, std::nullopt,
          false, visibility_kind::visibility_private, std::nullopt, {}, {},
          parameter.second);
    for (const auto &requirement : implementation.required_bounds)
      if (!check_trait_bound(requirement.first, requirement.second))
        add_error(implementation.line, "Trait implementation argument '" +
                  requirement.first + "' does not implement required trait '" +
                  requirement.second + "'");
    symbols_.leave_scope();
  }
  current_module_ = std::nullopt;

  // Second pass: visit all declarations
  // We use indices here because new declarations might be added during
  // visitation (e.g. via generic struct instantiation).
  size_t current_idx = 0;
  while (current_idx < p.declarations.size() || !new_declarations_.empty()) {
    // Move any new declarations into the main list
    if (!new_declarations_.empty()) {
      /* std::cerr << "[check] Processing " << new_declarations_.size() << " new
       * declarations. Total: " << p.declarations.size() << std::endl; */
      for (auto &new_decl : new_declarations_) {
        p.declarations.push_back(std::move(new_decl));
      }
      new_declarations_.clear();
    }

    // Process pending declarations
    while (current_idx < p.declarations.size()) {
      if (p.declarations[current_idx]) {
        p.declarations[current_idx]->accept(*this);
      }
      current_idx++;
    }
  }
}

void type_checker::visit(ast_function_decl &p) {
  struct inline_scope { bool &value; bool saved; ~inline_scope() { value = saved; } } inline_guard{inline_test_, inline_test_};
  inline_test_ = false;
  struct control_scope {
    std::vector<control_context> &contexts;
    std::vector<control_context> saved;
    bool &in_loop;
    bool saved_loop;
    ~control_scope() { contexts = std::move(saved); in_loop = saved_loop; }
  } controls{control_contexts_, std::move(control_contexts_), in_loop_, in_loop_};
  control_contexts_.clear();
  in_loop_ = false;

  struct function_scope {
    const ast_function_decl *&current;
    const ast_function_decl *previous;
    ~function_scope() { current = previous; }
  } format_scope{scalar_text_function_, scalar_text_function_};
  scalar_text_function_ = &p;
  diagnostic_source_scope source_scope(diagnostic_source_file_, p.source_file);
  semantic_node(p, p.name, "function", p.return_type.value_or(""), diagnostic_source_file_);
  if (p.name == "owned" || p.name == "owned_move" || p.name == "owned_borrow" ||
      p.name == "owned_borrow_mut" || p.name == "parallel_map" || p.name == "anything_is")
    add_error(p.line, "Function name '" + p.name + "' is reserved for a checked language operation");
  if (current_class_name_ && (!p.test_blocks.empty() || !p.example_blocks.empty()))
    add_error(p.line, "Attached tests on methods are not supported; use a module-level test and construct the receiver explicitly");
  p.checked_test_function = false;
  const auto test_errors_before = diagnostics_.size();
  check_test_annotations(p.annotations, p.line);
  const bool test_function = std::any_of(p.annotations.begin(), p.annotations.end(),
      [](const auto &a) { return a.has_name("test"); });
  if (test_function && (!p.params.empty() || !p.generic_params.empty() ||
      resolve_type(p.return_type.value_or("void")).name != "void" || !p.body || current_class_name_))
    add_error(p.line, "@test requires a module-level, zero-argument, non-generic function returning void with a body");
  std::size_t native_dispatch_annotations = 0;
  for (const auto &annotation : p.annotations) {
    if (annotation.name == "intrinsic" || annotation.name == "@intrinsic" ||
        annotation.name == "interop" || annotation.name == "@interop") {
      ++native_dispatch_annotations;
    }
  }
  if (test_function && native_dispatch_annotations)
    add_error(p.line, "@test functions cannot use intrinsic or interop dispatch");
  if (test_function) {
    p.checked_test_function = diagnostics_.size() == test_errors_before;
    checked_tests_.push_back(&p.checked_test_function);
  }
  if (native_dispatch_annotations > 1) {
    add_error(p.line, "Function '" + p.name +
                          "' has multiple native dispatch annotations; use "
                          "exactly one of @intrinsic or @interop");
  }

  // Only register global/module-level functions. Methods in impl blocks are
  // handled by visit(ast_impl_decl) and shouldn't pollute the global scope.
  if (!current_class_name_) {
    // Register function name and visibility
    std::string name = p.name;
    if (current_module_) {
      name = *current_module_ + "::" + name;
    }

    // Try to register the function - it may already be pre-registered from
    // the first pass in visit(ast_program), so we don't error on duplicates.
    symbols_.insert_symbol_with_context(
        name, symbol_kind::function_symbol, nullptr, p.return_type, false,
        p.get_visibility(), current_module_, p.generic_params, p.params);
    // Note: duplicate registration is expected for pre-registered functions

    // Add public functions to the module's members map for static dispatch.
    // This enables `module::function()` syntax for module-level functions.
    if (current_module_ &&
        p.get_visibility() == visibility_kind::visibility_public) {
      symbol *mod_sym = symbols_.lookup_mut(*current_module_);
      if (mod_sym && mod_sym->kind == symbol_kind::type_symbol) {
        // Create a member symbol for the function
        symbol func_member(p.name, symbol_kind::function_symbol, &p,
                           p.return_type, false, p.get_visibility(),
                           current_module_, p.generic_params, p.params);
        mod_sym->members[p.name] = func_member;
      }
    }
  }

  symbols_.enter_scope();

  // Register generic parameters and validate their bounds
  for (const auto &gen_param : p.generic_params) {
    symbols_.insert_symbol_with_context(
        gen_param.name, symbol_kind::type_symbol, nullptr, std::nullopt, false,
        visibility_kind::visibility_private, std::nullopt, {}, {},
        gen_param.bounds);
    if (auto *parameter = symbols_.lookup_mut(gen_param.name))
      parameter->is_generic_parameter = true;

    // Note: Bounds will be checked when the generic function is instantiated
    // For now, we just ensure the trait names in bounds are valid
    for (const auto &bound : gen_param.bounds) {
      if (!find_trait(bound)) {
        add_error(p.line, "Unknown trait '" + bound + "' in generic bound");
      }
    }
  }

  // Implicit 'self' for class methods
  if (current_class_name_.has_value()) {
    bool has_explicit_self = false;
    for (const auto &param : p.params) {
      if (param.name == "self") {
        has_explicit_self = true;
        break;
      }
    }

    if (!has_explicit_self) {
      // Insert implicit 'self'
      // For now, we assume 'self' is immutable by default.
      // TODO: Handle 'mut self' semantics if we add that later.
      symbols_.insert_symbol_with_context(
          "self", symbol_kind::variable_symbol, nullptr, current_class_name_,
          false, visibility_kind::visibility_private, std::nullopt);
    }
  }

  // Register parameters
  for (auto &param : p.params) {
    param.checked_binding_reference = false;
    // Resolve canonical parameter type if a type annotation is provided.
    std::optional<std::string> canonical_param_type = std::nullopt;
    if (param.type_name.has_value()) {
      canonical_param_type = resolve_type(*param.type_name).name;
    } else if (param.name == "self" && current_class_name_.has_value()) {
      // Implicit type for 'self' in class methods
      canonical_param_type = current_class_name_;
    }
    if (canonical_param_type)
      param.type_name = canonical_param_type;
    if (param.is_ref) {
      const auto errors_before = diagnostics_.size();
      if (!p.body || native_dispatch_annotations || current_class_name_ ||
          !p.generic_params.empty() || p.is_virtual || p.is_abstract || p.is_override)
        add_error(param.line, "Reference parameters require an ordinary non-generic function body; methods and foreign dispatch are unavailable");
      if (param.is_variadic || param.default_value)
        add_error(param.line, "Reference parameters cannot be variadic or have defaults");
      const auto type = canonical_param_type.value_or("");
      if (type != "i32" && type != "i64" && type != "u8" && type != "bool" &&
          type != "f64" && type != "String" && type != "anything")
        add_error(param.line, "Reference parameters currently support i32, i64, u8, bool, f64, text and anything bindings");
      param.is_mut = true;
      param.checked_binding_reference = diagnostics_.size() == errors_before;
      checked_reference_parameters_.push_back(&param);
    }
    // Preserve `is_mut` on parameter symbols so the symbol table accurately
    // reflects parameter mutability for later analysis.
    if (!symbols_.insert_symbol_with_context(
            param.name, symbol_kind::variable_symbol, nullptr,
            canonical_param_type, param.is_mut,
            visibility_kind::visibility_private, std::nullopt)) {
      add_error(param.line, "Parameter '" + param.name + "' already declared");
    } else if (auto *binding = symbols_.lookup_mut(param.name)) {
      binding->semantic_id = semantic_declaration(param.name, "parameter",
          canonical_param_type.value_or(""), diagnostic_source_file_, param.name_span);
    }
  }

  // Set current return type
  if (p.return_type) {
    current_function_return_type_ = resolve_type(*p.return_type);
    p.return_type = current_function_return_type_->name;
  } else {
    current_function_return_type_ = type_void;
  }

  for (const auto &annotation : p.annotations) {
    if (!annotation.has_name("intrinsic")) continue;
    const auto parsed = parse_annotation_arguments(annotation.args.value_or(""));
    const auto &arguments = annotation.typed_arguments ? *annotation.typed_arguments : parsed.arguments;
    if (arguments.size() != 1 || arguments.front().name ||
        (arguments.front().kind != "text" && arguments.front().kind != "symbol")) continue;
    const auto &provider = arguments.front().value;
    const auto payload = checked_conversion::payload(provider);
    if (!payload) continue;
    bool standard_owner = false;
    if (p.return_type) {
      const auto parts = parse_generic_type_string(*p.return_type);
      const auto *owner = resolve_pattern_type_symbol(parts.base_name);
      standard_owner = owner && owner->defining_node &&
          owner->defining_node->kind == ast_node_kind::enum_decl_node &&
          canonical_std_namespace(owner->name) == "nil::std::core::Result";
      if (standard_owner &&
          parts.type_args.size() == 2) {
        p.return_type = "nil::std::core::Result<" + parts.type_args[0] + "," + parts.type_args[1] + ">";
        current_function_return_type_ = type_info{*p.return_type, true};
      }
    }
    const bool ordinary = !current_class_name_ && p.generic_params.empty() &&
        p.params.size() == 1 && !p.params[0].is_ref && !p.params[0].is_variadic &&
        !p.params[0].default_value &&
        checked_conversion::abi_type(p.params[0].type_name.value_or("")) == "text";
    if (!standard_owner || !ordinary || !checked_conversion::result_matches(p.return_type.value_or("void"), *payload))
      add_error(p.line, checked_conversion::requirement(provider) +
          "; use a module-level, non-generic function with one text parameter and import nil.std.core.result");
  }

  for (const auto &annotation : p.annotations) {
    if (!annotation.has_name("intrinsic")) continue;
    const auto parsed = parse_annotation_arguments(annotation.args.value_or(""));
    const auto &arguments = annotation.typed_arguments ? *annotation.typed_arguments : parsed.arguments;
    if (arguments.size() != 1 || arguments.front().name || arguments.front().kind != "text") continue;
    const auto &provider = arguments.front().value;
    const bool is_display = provider.rfind("display.v1.", 0) == 0;
    const bool is_webview = provider.rfind("webview.v1.", 0) == 0;
    const bool is_game = provider.rfind("game.v1.", 0) == 0;
    if (!is_display && !is_webview && !is_game && provider.rfind("ui.v1.", 0) != 0) continue;
    const auto contract = is_display ? display::intrinsic(provider) :
        is_webview ? webview::intrinsic(provider) : ui::intrinsic(provider);
    const auto game = game::intrinsic(provider);
    const std::string family = is_display ? "display" : is_webview ? "WebView" : is_game ? "game" : "UI";
    if (!contract && !game) {
      add_error(p.line, "Unknown " + family + " intrinsic '" + provider + "'");
      continue;
    }
    // Core Result may remain a short built-in name after ordinary import
    // resolution. Prove its declaration owner before qualifying the ABI;
    // never accept an unrelated user enum merely because its leaf is Result.
    const bool returns_result = game ? game->output != game::Output::capability : contract->output != ui::Output::capability;
    if (returns_result && p.return_type) {
      const auto parts = parse_generic_type_string(*p.return_type);
      const auto *owner = resolve_pattern_type_symbol(parts.base_name);
      if (owner && canonical_std_namespace(owner->name) == "nil::std::core::Result" &&
          parts.type_args.size() == 2) {
        p.return_type = "nil::std::core::Result<" + parts.type_args[0] + "," + parts.type_args[1] + ">";
        current_function_return_type_ = type_info{*p.return_type, true};
      }
    }
    std::vector<std::string> parameters;
    bool ordinary = !current_class_name_ && p.generic_params.empty();
    for (const auto &parameter : p.params) {
      parameters.push_back(parameter.type_name.value_or(""));
      ordinary = ordinary && !parameter.is_ref && !parameter.is_variadic && !parameter.default_value;
    }
    const auto returned = p.return_type.value_or("void");
    if (!ordinary || !(game ? game::signature_matches(*game, parameters, returned) : ui::signature_matches(*contract, parameters, returned)))
      add_error(p.line, provider + " requires the exact " + family + " ABI " + (game ? game::signature(*game) : ui::signature(*contract)) +
          "; use a module-level, non-generic function without reference, variadic, or default parameters and import nil.std.core.result");
  }

  // Bind parameter uses in guards and predicates for the same source index
  // used by the editor. The result has its own scope in each predicate.
  for (auto &requirement : p.preconditions)
    if (requirement.predicate) requirement.predicate->accept(*this);
  for (auto &clause : p.proof_clauses) {
    if (clause.guard) clause.guard->accept(*this);
    symbols_.enter_scope();
    if (symbols_.insert_symbol_with_context(clause.binder, symbol_kind::variable_symbol,
          nullptr, p.return_type, false, visibility_kind::visibility_private, std::nullopt)) {
      if (auto *binding = symbols_.lookup_mut(clause.binder))
        binding->semantic_id = semantic_declaration(clause.binder, "variable",
            p.return_type.value_or(""), diagnostic_source_file_, clause.binder_span);
    } else {
      add_error(clause.line, "Cannot bind property result '" + clause.binder + "'");
    }
    if (clause.predicate) clause.predicate->accept(*this);
    symbols_.leave_scope();
  }
  p.invariant_lines.clear();
  if (p.body) {
    auto *previous_owner = proof_owner_;
    proof_owner_ = &p;
    p.body->accept(*this);
    proof_owner_ = previous_owner;
  }

  symbols_.leave_scope();
  current_function_return_type_ = std::nullopt;

  // Visit attached Ny test blocks.
  // Crucially, we visit these AFTER leaving the function scope, so they CANNOT
  // access function parameters. They run in the parent (module) scope, allowing
  // them to call the function itself.
  for (auto &test : p.test_blocks) {
    if (test)
      test->accept(*this);
  }
  for (auto &example : p.example_blocks) {
    if (example)
      example->accept(*this);
  }
}

void type_checker::visit(ast_variable_decl &p) {
  diagnostic_source_scope source_scope(diagnostic_source_file_, p.source_file);
  if (!p.tuple_bindings.empty()) {
    const auto before = diagnostics_.size();
    if (!current_function_return_type_)
      add_error(p.line, "Tuple destructuring is only supported for local bindings");
    if (p.initializer) p.initializer->accept(*this);
    const auto type = last_expr_type_.value_or(type_unknown);
    const auto tuple = parse_generic_type_string(resolve_type(type.name).name);
    if (tuple.base_name != "tuple" || tuple.type_args.size() != p.tuple_bindings.size()) {
      add_error(p.line, "Tuple destructuring requires a tuple with exactly " +
          std::to_string(p.tuple_bindings.size()) + " elements; got '" + type.name + "'");
      if (p.initializer) p.initializer->rejected_tuple_operation = "Invalid tuple destructuring arity or source type";
      last_expr_type_ = type_void;
      return;
    }
    p.type_name = resolve_type(type.name).name;
    for (size_t index = 0; index < p.tuple_bindings.size(); ++index) {
      auto &binding = p.tuple_bindings[index];
      binding->type_name = tuple.type_args[index];
      binding->source_file = p.source_file;
      if (binding->name != "_") {
        const bool saved = checking_tuple_binding_;
        checking_tuple_binding_ = true;
        binding->accept(*this);
        checking_tuple_binding_ = saved;
      }
    }
    if (diagnostics_.size() != before && p.initializer)
      p.initializer->rejected_tuple_operation = "Invalid tuple destructuring binding";
    last_expr_type_ = type_void;
    return;
  }
  if (p.name == "owned" || p.name == "owned_move" || p.name == "owned_borrow" ||
      p.name == "owned_borrow_mut" || p.name == "parallel_map" || p.name == "anything_is")
    add_error(p.line, "Variable name '" + p.name + "' is reserved for a checked language operation");
  // Check if trying to shadow intrinsic keywords
  if (p.name == "assert") {
    add_error(p.line, "Cannot shadow intrinsic class 'assert'");
    return;
  }

  if (p.name == "hotreload") {
    add_error(p.line, "Cannot shadow intrinsic class 'hotreload'");
    return;
  }

  std::string var_name = p.name;
  if (!current_function_return_type_ && current_module_)
    var_name = *current_module_ + "::" + var_name;

  const auto *previous_declaration = symbols_.lookup_current_scope(var_name);
  if (previous_declaration && previous_declaration->defining_node != &p) {
    add_error(p.line,
              "Variable '" + p.name + "' already declared in this scope");
    last_expr_type_ = type_void;
    return;
  }
  // Check initializer if present
  const auto before_initializer = diagnostics_.size();
  type_info init_type = type_unknown;
  if (p.initializer) {
    if (p.type_name && p.initializer->kind == ast_node_kind::array_literal_expr_node) {
      const auto declared = resolve_type(*p.type_name);
      const auto context = parse_generic_type_string(declared.name);
      if (context.base_name == "array" && context.type_args.size() == 1 &&
          (type_contains_tuple(context.type_args.front()) || context.type_args.front() == "anything" ||
           context.type_args.front() == "bool" ||
           context.type_args.front() == "f32" || context.type_args.front() == "f64" ||
           resolve_class_symbol(context.type_args.front()) != nullptr ||
           parse_generic_type_string(context.type_args.front()).base_name == "array"))
        p.initializer->inferred_type = declared.name;
    }
    p.initializer->accept(*this);
    if (last_expr_type_) {
      init_type = *last_expr_type_;
    }
  }

  // Determine variable type
  std::string var_type_name = "any";
  std::string candidate_type = "<none>";
  if (p.type_name) {
    // Try to resolve the type via imports first (e.g., `mytext` imported from a
    // different module), otherwise use the provided name directly. After we
    // select a candidate name, pass it through the symbol table canonicalizer.
    std::optional<std::string> resolved =
        resolve_type_name_with_imports(*p.type_name);

    candidate_type = resolved.has_value() ? *resolved : *p.type_name;
    var_type_name = resolve_type(candidate_type).name;
    type_info declared_type = {var_type_name, true};
    if (!p.initializer && !checking_tuple_binding_ && has_array_contracts_ &&
        var_type_name.rfind("array<", 0) == 0 && var_type_name.find("array<i64>") != std::string::npos)
      add_error(p.line, "A checked array requires an initial value, use [] for an empty array");
    if (!p.initializer && !checking_tuple_binding_ && type_requires_dynamic_initialization(var_type_name)) {
      p.rejected_dynamic_initializer = true;
      add_error(p.line, "Binding of type '" + var_type_name +
          "' requires an initial value for its anything storage; use an explicit Option.None for absence");
    }

    // std::cerr << "[type_checker] visit(variable_decl): var='" << p.name
    //           << "' annotated='" << *p.type_name << "' candidate='"
    //           << candidate_type << "' canonical='" << var_type_name
    //           << "' init='" << init_type.name << "'"
    //           << " mut=" << (p.is_mut ? "true" : "false");
    // if (current_module_)
    //   std::cerr << " current_module='" << *current_module_ << "'";
    // std::cerr << " line=" << p.line << std::endl;

    if (ny::is_debug_enabled()) {
      ny::diag_debug("[visit] var='" + p.name +
                     "' checking type compatibility");
    }

    if (p.initializer && !check_assignment_type(declared_type, init_type, p.initializer.get())) {
      if (ny::is_debug_enabled()) {
        ny::diag_debug("[visit] var='" + p.name + "' COMPAT FAILED");
      }
      add_error(p.line, "Type mismatch in variable initialization. Expected '" +
                            declared_type.name + "', got '" + init_type.name +
                            "'");
    }
  } else if (p.initializer) {
    // Inference: take initializer's deduced/known type
    if (p.initializer->kind == ast_node_kind::call_expr_node)
      if (auto inferred = infer_enum_initializer(static_cast<ast_call_expr &>(*p.initializer)))
        init_type = *inferred;
    var_type_name = init_type.name;
    // std::cerr << "[type_checker] visit(variable_decl): var='" << p.name
    //           << "' inferred_type='" << var_type_name << "'";
    // if (current_module_)
    //   std::cerr << " current_module='" << *current_module_ << "'";
    // std::cerr << " line=" << p.line << std::endl;
  }

  // A void call leaves no operand for the binding's STORE_LOCAL. Keep the
  // original error if checking the call or its declared type already failed.
  if (p.initializer && p.initializer->kind == ast_node_kind::call_expr_node &&
      init_type == type_void && diagnostics_.size() == before_initializer) {
    const auto &call = static_cast<const ast_call_expr &>(*p.initializer);
    const auto dot = diagnostic_source_file_.rfind('.');
    const bool graph = p.name.rfind("__hvb_", 0) == 0 &&
        dot != std::string::npos &&
        lowered_identifier(diagnostic_source_file_.substr(dot)) == ".hvb";
    const bool method = call.callee &&
        call.callee->kind == ast_node_kind::member_access_expr_node;
    add_error(call.line, "Cannot bind the result of a void call",
              graph ? (method ? "Use g_do_method for a void method."
                              : "Use g_invoke for a void function.")
                    : "Use the call as a standalone statement.");
  }

  // Annotate the initializer expression with the resolved type
  // This enables codegen to determine type arguments for generic calls
  const auto scalar_type = [](const std::string &type) {
    return type == "i32" || type == "i64" || type == "u8" ||
           type == "bool" || type == "f32" || type == "f64";
  };
  const auto canonical_variable_type = resolve_type(var_type_name).name;
  // Lowering must see the same nominal identities as the checked binding.
  // Keeping a written Option<Widget> here while the symbol holds a qualified
  // Widget lets its initializer materialize a different generic enum schema.
  if (p.type_name && canonical_variable_type != "any" &&
      !canonical_variable_type.empty() && canonical_variable_type.front() != '<')
    p.type_name = canonical_variable_type;
  if (contains_ownership_type(canonical_variable_type))
    p.type_name = canonical_variable_type;
  if (scalar_type(canonical_variable_type) || canonical_variable_type == "anything") {
    // Storage conversion happens after expression evaluation. Do not change
    // an arithmetic expression's width merely because its destination differs.
    p.type_name = canonical_variable_type;
  }
  if (p.initializer && var_type_name != "any" && var_type_name != "<none>" &&
      !p.initializer->checked_class_upcast &&
      !p.initializer->checked_any_box_type &&
      !(scalar_type(init_type.name) && scalar_type(canonical_variable_type))) {
    p.initializer->inferred_type = var_type_name;
  }

  // The checker owns its symbol table; parser registration is not shared.
  // Insert exactly once and never mutate a different declaration's symbol.
  if (previous_declaration) {
    // Fill the exact predeclared global after checking its initializer; never
    // mutate a lexical outer declaration merely because it shares a spelling.
    symbols_.lookup_mut(var_name)->type_name = var_type_name;
  } else if (!symbols_.insert_symbol_with_context(
                 var_name, symbol_kind::variable_symbol, &p,
                 std::optional<std::string>(var_type_name), p.is_mut,
                 current_function_return_type_
                     ? visibility_kind::visibility_private
                     : p.get_visibility(),
                 current_module_)) {
    add_error(p.line,
              "Variable '" + p.name + "' already declared in this scope");
  }
  if (auto *binding = symbols_.lookup_mut(var_name);
      binding && binding->defining_node == &p) {
    binding->checked_callable_parameters.reset();
    // Structural function types do not declare labels. An immutable local
    // may retain its initializer's proven names; mutable or externally
    // supplied values need a future explicit labelled function-type contract.
    if (!p.is_mut && current_function_return_type_ && p.initializer)
      binding->checked_callable_parameters = p.initializer->checked_callable_parameters;
    binding->semantic_id = semantic_node(p, p.name, "variable", var_type_name,
                                         diagnostic_source_file_);
  }
  last_expr_type_ = type_void;
}

void type_checker::visit(ast_module_decl &p) {
  diagnostic_source_scope source_scope(diagnostic_source_file_, p.source_file);
  // Set the current module context
  current_module_ = module_context(p.name);
  if (!current_module_) return;

  // Register the module as a type_symbol to enable static dispatch for
  // module-level functions. This allows `module::function()` syntax to work
  // even for modules that don't define any structs.
  // The module symbol will have functions added to its `members` map
  // as they are declared in visit(ast_function_decl).
  symbol mod_sym(p.name, symbol_kind::type_symbol, &p, std::nullopt, false,
                 visibility_kind::visibility_public, std::nullopt);
  symbols_.insert_symbol(mod_sym);

  // TODO: Validate module name matches file path (requires file path context)
}

void type_checker::visit(ast_import_decl &p) {
  diagnostic_source_scope source_scope(diagnostic_source_file_, p.source_file);
  // Record imports keyed by the importer module (the module performing the
  // `import` statement). This allows us to do per-module import resolution
  // when resolving identifiers during type checking.
  std::string importer = current_module_.value_or("<global>");
  auto &import_map = imports_[importer];

  visibility_kind vis = p.get_visibility();

  if (p.is_glob) {
    // Glob import: `import module::*` -> store '*' sentinel under module key
    // for later resolution attempts.
    import_map[p.module_path] = import_entry{std::string("*"), vis};
  } else if (!p.names.empty()) {
    // Named imports: `import module::{a, b}` map local name -> fully-qualified
    // source path for quicker resolution.
    for (const auto &name : p.names) {
      std::string fq =
          p.module_path.empty() ? name : p.module_path + "::" + name;
      import_map[name] = import_entry{fq, vis};
    }
  } else {
    // Module import: `import module` -> store the module path with an empty
    // value (indicates module import). Lookups will attempt `module::type`.
    import_map[p.module_path] = import_entry{std::string(), vis};
  }
}

void type_checker::visit(ast_class_decl &p) {
  if (p.name == "tuple") {
    add_error(p.line, "Type name 'tuple' is reserved for structural tuples");
    return;
  }
  if (p.name == "anything" || p.name == "boolean" || p.name == "flag") {
    add_error(p.line, "Type name '" + p.name + "' is reserved for a built-in type");
    return;
  }
  diagnostic_source_scope source_scope(diagnostic_source_file_, p.source_file);
  // Register class name
  std::string name = p.name;
  if (current_module_) {
    name = *current_module_ + "::" + name;
  }

  // Native scalar/handle aliases are case-insensitive. Reject bare nominal
  // collisions before they can serialize into a container its readers reject.
  // Check the canonical name: names::Text remains an ordinary distinct class.
  if (is_reserved_nil_class_name(name)) {
    p.checked_name.reset();
    p.checked_fields.clear();
    p.checked_virtual_methods.clear();
    add_error(p.line, "Class name '" + name +
                         "' conflicts with a reserved scalar or handle type");
    return;
  }

  const symbol *existing_class = symbols_.lookup(name);
  if (existing_class && existing_class->defining_node != &p) {
    add_error(p.line, "Class '" + p.name + "' already declared");
  } else if (!existing_class) {
    symbols_.insert_symbol_with_context(
        name, symbol_kind::type_symbol, &p, std::nullopt, false,
        p.get_visibility(), current_module_, p.generic_params);
  }
  const auto class_module = current_module_;
  const symbol *class_symbol = symbols_.lookup(name);
  const auto resolve_class = [&](const std::string &base,
                                 const std::optional<std::string> &module) {
    const auto saved_module = current_module_;
    current_module_ = module;
    const std::string resolved = normalize_trait_type(base);
    current_module_ = saved_module;
    const symbol *candidate = symbols_.lookup(resolved);
    if (!candidate || !candidate->defining_node ||
        candidate->defining_node->kind != ast_node_kind::class_decl_node)
      return static_cast<const symbol *>(nullptr);
    return candidate;
  };

  symbols_.enter_scope();

  // Set current class context
  auto old_class_name = current_class_name_;
  current_class_name_ = name;
  symbols_.insert_type_alias_in_module("Self", name,
      visibility_kind::visibility_private, current_module_);

  // Generic params
  for (const auto &gen_param : p.generic_params) {
    symbols_.insert_symbol_with_context(
        gen_param.name, symbol_kind::type_symbol, nullptr, std::nullopt, false,
        visibility_kind::visibility_private, std::nullopt, {}, {},
        gen_param.bounds);
    if (auto *parameter = symbols_.lookup_mut(gen_param.name))
      parameter->is_generic_parameter = true;
    for (const auto &bound : gen_param.bounds) {
      if (!find_trait(bound))
        add_error(p.line, "Unknown trait '" + bound + "' in generic bound");
    }
  }

  // Predeclared class names allow forward inheritance. Bound traversal even
  // for rejected cycles, so diagnostics cannot turn into recursive overflow.
  std::set<const ast_class_decl *> inheritance_path{&p};
  std::set<const ast_class_decl *> validated_inheritance;
  std::function<void(const ast_class_decl &, const std::optional<std::string> &)>
      validate_inheritance = [&](const ast_class_decl &decl,
                                 const std::optional<std::string> &module) {
    for (const auto &base : decl.base_classes) {
      const symbol *base_sym = resolve_class(base, module);
      if (!base_sym)
        continue;
      const auto &base_decl =
          static_cast<const ast_class_decl &>(*base_sym->defining_node);
      if (inheritance_path.count(&base_decl)) {
        add_error(p.line, "Inheritance cycle involving class '" + base_sym->name + "'");
        continue;
      }
      if (!validated_inheritance.insert(&base_decl).second)
        continue;
      inheritance_path.insert(&base_decl);
      validate_inheritance(base_decl, base_sym->module);
      inheritance_path.erase(&base_decl);
    }
  };
  validate_inheritance(p, class_module);

  // Base classes validation
  std::set<std::string> visited_bases;
  for (const auto &base : p.base_classes) {
    type_info base_type = resolve_type(base);
    if (base_type.name == "<unknown>") {
      add_error(p.line, "Unknown base class '" + base + "'");
      continue;
    }

    // Verify base is a class
    const symbol *base_sym = symbols_.lookup(base_type.name);
    if (!base_sym || !base_sym->defining_node ||
        base_sym->defining_node->kind != ast_node_kind::class_decl_node) {
      add_error(p.line, "Base type '" + base + "' is not a class");
      continue;
    }
    if (!is_symbol_visible(base_sym, current_module_.value_or("")))
      add_error(p.line, "Base class '" + base_type.name + "' is private");
    if (!base_sym->generic_params.empty())
      add_error(p.line, "Generic class inheritance is not supported");

    // Cycle detection (simple transitive check)
    if (base_type.name == name) {
      add_error(p.line, "Class '" + name + "' cannot inherit from itself");
    }

    // Check for duplicate direct bases
    if (visited_bases.count(base_type.name)) {
      add_error(p.line, "Duplicate base class '" + base_type.name + "'");
    }
    visited_bases.insert(base_type.name);
  }

  // MRO / Diamond Problem Detection
  // We collect all methods from all direct bases and check for ambiguities.
  std::map<std::string, std::vector<std::string>> method_sources;

  for (const auto &base : p.base_classes) {
    const symbol *base_sym = resolve_class(base, class_module);
    if (base_sym && base_sym->defining_node &&
        base_sym->defining_node->kind == ast_node_kind::class_decl_node) {
      const auto &base_decl =
          static_cast<const ast_class_decl &>(*base_sym->defining_node);

      // Collect all methods available in this base (recursive)
      std::set<std::string> base_methods;
      std::set<const ast_class_decl *> collected_classes;
      std::function<void(const ast_class_decl &, const std::optional<std::string> &)> collect =
          [&](const ast_class_decl &d, const std::optional<std::string> &module) {
            if (!collected_classes.insert(&d).second)
              return;
            for (const auto &m : d.methods)
              base_methods.insert(m->name);
            for (const auto &b : d.base_classes) {
              const symbol *bs = resolve_class(b, module);
              if (bs && bs->defining_node &&
                  bs->defining_node->kind == ast_node_kind::class_decl_node) {
                collect(
                    static_cast<const ast_class_decl &>(*bs->defining_node),
                    bs->module);
              }
            }
          };
      collect(base_decl, base_sym->module);

      for (const auto &m : base_methods) {
        method_sources[m].push_back(base);
      }
    }
  }

  // Check for conflicts
  for (const auto &[m_name, sources] : method_sources) {
    // If a method comes from multiple bases, we must ensure it is either:
    // 1. Overridden in the current class.
    // 2. Or all sources point to the same implementation (diamond).
    // For MVP, we require override if there's ambiguity from >1 direct base
    // paths.
    if (sources.size() > 1) {
      bool overridden = false;
      for (const auto &m : p.methods) {
        if (m->name == m_name) {
          overridden = true;
          break;
        }
      }

      if (!overridden) {
        // We could check if they are actually the same method from a common
        // base, but that requires full graph traversal. For safety/simplicity,
        // we warn/error.
        // Actually, let's just warn for now or error? Error is safer.
        // But wait, if Diamond inherits A, B. A inherits Base, B inherits Base.
        // Base has 'foo'. A and B don't override 'foo'.
        // method_sources['foo'] will have [A, B].
        // This is valid in many languages (virtual inheritance).
        // If we error here, we force the user to override 'foo' in Diamond.
        // That is a safe conservative default.
        std::string msg =
            "Ambiguous method '" + m_name + "' inherited from multiple bases: ";
        for (size_t i = 0; i < sources.size(); ++i) {
          if (i > 0)
            msg += ", ";
          msg += sources[i];
        }
        msg += ". Override it to resolve ambiguity.";
        add_error(p.line, msg);
      }
    }
  }

  // Fields
  if (const symbol *class_symbol = symbols_.lookup(name)) {
    p.checked_fields = class_fields(*class_symbol, p.line);
    p.checked_name = name;
  }
  for (const auto &field : p.checked_fields)
    if (method_sources.count(field.name))
      add_error(field.line, "Class member '" + field.name + "' is both a field and an inherited method");
  for (auto &field : p.fields) {
    field.type_name = resolve_type(field.type_name).name;
    if (!symbols_.insert_symbol_with_context(
            field.name, symbol_kind::variable_symbol, nullptr,
            std::optional<std::string>(field.type_name), false,
            visibility_kind::visibility_public, std::nullopt)) {
      add_error(p.line, "Field '" + field.name + "' already declared");
    }
  }

  // Methods
  std::set<std::string> implemented_methods;
  for (auto &method : p.methods) {
    if (!implemented_methods.insert(method->name).second)
      add_error(method->line, "Duplicate class method '" + method->name + "'");
    for (const auto &field : p.checked_fields)
      if (field.name == method->name)
        add_error(method->line, "Class member '" + method->name + "' is both a field and a method");
    method->accept(*this);

    // A name match does not prove an override contract. Check every inherited
    // virtual/abstract declaration, including an implementation that omitted
    // the optional override marker. Otherwise a wrong-signature method could
    // also satisfy the abstract-method check below merely by sharing a name.
    bool found_base = false;
    std::set<std::string> checked_bases;
    std::function<void(const std::string &, const std::optional<std::string> &)> check_in_base =
        [&](const std::string &base_name, const std::optional<std::string> &module) {
        const symbol *base_sym = resolve_class(base_name, module);
        if (!base_sym)
          return;
        const std::string resolved_base = base_sym->name;
        if (!checked_bases.insert(resolved_base).second)
          return;
        if (!base_sym || !base_sym->defining_node ||
            base_sym->defining_node->kind != ast_node_kind::class_decl_node) {
          return;
        }
        const auto &base_decl =
            static_cast<const ast_class_decl &>(*base_sym->defining_node);
        for (const auto &m : base_decl.methods) {
          if (m->name != method->name)
            continue;
          if (!class_method_is_virtual(*base_sym, m->name)) {
            add_error(method->line, "Cannot hide non-virtual inherited method '" + method->name + "'");
            continue;
          }
          if (m->is_public() && !method->is_public())
            add_error(method->line, "Override cannot reduce visibility of public method '" + method->name + "'");
          found_base = true;

          std::map<std::string, std::string> inherited_substitutions;
          std::map<std::string, std::string> override_substitutions;
          inherited_substitutions["Self"] = "$ny.override.self";
          override_substitutions["Self"] = "$ny.override.self";
          for (size_t i = 0; i < m->generic_params.size(); ++i)
            inherited_substitutions[m->generic_params[i].name] =
                "$ny.override.generic." + std::to_string(i);
          for (size_t i = 0; i < method->generic_params.size(); ++i)
            override_substitutions[method->generic_params[i].name] =
                "$ny.override.generic." + std::to_string(i);
          const auto canonical_signature_type =
              [&](const std::string &type,
                  const std::map<std::string, std::string> &substitutions,
                  const std::optional<std::string> &owner_module) {
                const auto saved_module = current_module_;
                current_module_ = owner_module;
                const std::string result = normalize_trait_type(type, substitutions);
                current_module_ = saved_module;
                return result;
              };
          const auto parameter_type =
              [&](const ast_param &parameter, const std::string &owner,
                  const std::map<std::string, std::string> &substitutions,
                  const std::optional<std::string> &owner_module) {
                std::string type = parameter.type_name.value_or(
                    parameter.name == "self" ? "Self" : "any");
                type = canonical_signature_type(type, substitutions, owner_module);
                if (parameter.name == "self")
                  type = instantiate_generic_type(type, {{owner, "$ny.override.self"}});
                return type;
              };
          bool compatible = m->params.size() == method->params.size() &&
                            m->generic_params.size() == method->generic_params.size();
          if (compatible) {
            compatible = canonical_signature_type(
                             m->return_type.value_or("void"), inherited_substitutions, base_sym->module) ==
                         canonical_signature_type(
                             method->return_type.value_or("void"), override_substitutions, class_module);
          }
          for (size_t i = 0; compatible && i < m->params.size(); ++i) {
            const auto &inherited_parameter = m->params[i];
            const auto &override_parameter = method->params[i];
            compatible = (inherited_parameter.name == "self") ==
                             (override_parameter.name == "self") &&
                         inherited_parameter.is_mut == override_parameter.is_mut &&
                         inherited_parameter.is_variadic == override_parameter.is_variadic &&
                         parameter_type(inherited_parameter, resolved_base,
                                        inherited_substitutions, base_sym->module) ==
                             parameter_type(override_parameter, name,
                                            override_substitutions, class_module);
          }
          for (size_t i = 0; compatible && i < m->generic_params.size(); ++i) {
            std::set<std::string> inherited_bounds;
            std::set<std::string> override_bounds;
            for (const auto &bound : m->generic_params[i].bounds)
              inherited_bounds.insert(canonical_signature_type(
                  bound, inherited_substitutions, base_sym->module));
            for (const auto &bound : method->generic_params[i].bounds)
              override_bounds.insert(canonical_signature_type(
                  bound, override_substitutions, class_module));
            compatible = inherited_bounds == override_bounds;
          }
          if (!compatible) {
            add_error(method->line, "Method '" + method->name +
                "' has an incompatible override signature for base class '" +
                resolved_base + "'; parameter, return, receiver and generic "
                "contracts must match");
            }
        }
        for (const auto &b : base_decl.base_classes) {
          check_in_base(b, base_sym->module);
        }
      };

      for (const auto &base : p.base_classes) {
        check_in_base(base, class_module);
      }

      if (method->is_override && !found_base) {
        add_error(method->line, "Method '" + method->name +
                                    "' marked override but does not override "
                                    "any base method");
      }
  }

  p.checked_virtual_methods.clear();
  if (class_symbol)
    for (const auto &method : p.methods)
      if (class_method_is_virtual(*class_symbol, method->name))
        p.checked_virtual_methods.insert(method->name);

  // Abstract obligations follow the same nearest-declaration rule as member
  // dispatch, not a union of every ancestor's concrete method names. A nearer
  // abstract override intentionally removes an older concrete implementation.
  if (!p.is_abstract && class_symbol) {
    std::set<std::string> method_names;
    for (const auto &entry : method_sources) method_names.insert(entry.first);
    for (const auto &method : p.methods) method_names.insert(method->name);
    for (const auto &method_name : method_names) {
      const auto effective = resolve_class_member(*class_symbol, method_name, p.line);
      if (effective.method && effective.method->is_abstract) {
        add_error(p.line, "Class '" + p.name +
                              "' must implement abstract method '" + method_name +
                              "'");
      }
    }
  }

  current_class_name_ = old_class_name;
  symbols_.leave_scope();
}

void type_checker::visit(ast_type_alias_decl &p) {
  if (p.name == "anything" || p.name == "boolean" || p.name == "flag") {
    add_error(p.line, "Type name '" + p.name + "' is reserved for a built-in type");
    return;
  }
  if (p.name == "tuple") {
    add_error(p.line, "Type name 'tuple' is reserved for structural tuples");
    return;
  }
  diagnostic_source_scope source_scope(diagnostic_source_file_, p.source_file);
  // Register type alias preserving its visibility
  std::string name = p.name;
  if (current_module_) {
    name = *current_module_ + "::" + name;
  }

  auto vis_to_str = [](visibility_kind vk) {
    switch (vk) {
    case visibility_kind::visibility_private:
      return "private";
    case visibility_kind::visibility_public:
      return "pub";
    case visibility_kind::visibility_crate:
      return "pub(crate)";
    case visibility_kind::visibility_super:
      return "pub(super)";
    default:
      return "unknown";
    }
  };
  /* std::cerr << "[type_checker] visit(type_alias): declaring alias name='" */
  /* << name << "' target='" << p.target_type */
  /* << "' visibility=" << vis_to_str(p.get_visibility()); */
  /* if (current_module_) */
  /* std::cerr << " module='" << *current_module_ << "'"; */
  /* std::cerr << " line=" << p.line << std::endl; */

  const symbol *existing_alias = symbols_.lookup(name);
  const bool is_own_predeclaration =
      existing_alias && existing_alias->defining_node == &p;
  if (!is_own_predeclaration &&
      !symbols_.insert_symbol_with_context(
          name, symbol_kind::type_symbol, &p, p.target_type, false,
          p.get_visibility(), current_module_, p.generic_params)) {
    add_error(p.line, "Type alias '" + p.name + "' already declared");
  } else {
    /* std::cerr << "[type_checker] visit(type_alias): registered alias -> '" */
    /* << name << "' -> '" << p.target_type << "'" << std::endl; */
  }

  // Validate target type (including generic parameters)
  symbols_.enter_scope();
  for (const auto &gen_param : p.generic_params) {
    symbols_.insert_symbol_with_context(
        gen_param.name, symbol_kind::type_symbol, nullptr, std::nullopt, false,
        visibility_kind::visibility_private, std::nullopt, {}, {}, gen_param.bounds);
    if (auto *parameter = symbols_.lookup_mut(gen_param.name))
      parameter->is_generic_parameter = true;
  }
  for (const auto &gen_param : p.generic_params)
    for (const auto &bound : gen_param.bounds)
      if (!find_trait(bound))
        add_error(p.line, "Unknown trait '" + bound + "' in generic bound");
  // Alias expansion is bounded even if no function happens to use the alias.
  // Unknown target-type validation remains separate from this cycle guard.
  const auto normalized = normalize_trait_type(p.target_type, {}, 0, p.is_public() ? &p : nullptr);
  if (normalized.find("<invalid-trait-type>") != std::string::npos)
    add_error(p.line, "Type alias '" + p.name +
                         "' is cyclic or exceeds the alias resolution limit");
  symbols_.leave_scope();
}

void type_checker::visit(ast_block_stmt &s) {
  symbols_.enter_scope();
  for (auto &stmt : s.statements) {
    if (stmt)
      stmt->accept(*this);
  }
  symbols_.leave_scope();
}

void type_checker::visit(ast_expr_stmt &s) {
  if (s.expression) {
    s.expression->accept(*this);
  }
}

void type_checker::visit(ast_println_stmt &s) {
  if (s.args.size() != 1) {
    add_error(s.line, "println expects exactly 1 argument, got " +
                          std::to_string(s.args.size()));
  }
  for (auto &arg : s.args) {
    if (arg)
      arg->accept(*this);
  }
}

void type_checker::visit(ast_decl_stmt &s) {
  if (s.declaration) check_test_target(*s.declaration);
  if (s.declaration) {
    s.declaration->accept(*this);
    // Prove lexical provenance from a declaration statement in a body, not
    // from ambient return-type state while some declaration is being checked.
    // A global initializer resolved from inside a function must never acquire
    // a closed-local editing capability.
    if (collect_semantics_ && semantics_.available && current_function_return_type_ &&
        s.declaration->kind == ast_node_kind::variable_decl_node) {
      const auto declaration = semantic_nodes_.find(s.declaration.get());
      if (declaration != semantic_nodes_.end())
        semantics_.symbols[declaration->second].lexical_local = true;
    }
  }
}

void type_checker::visit(ast_asm_stmt &s) {
  for (auto &input : s.inputs) {
    last_expr_type_.reset();
    if (input)
      input->accept(*this);
    if (!last_expr_type_ || last_expr_type_->name != "i64")
      add_error(s.line, "Inline assembly inputs must have type i64");
  }
  if (s.output) {
    const symbol *output = symbols_.lookup(*s.output);
    if (!output || output->kind != symbol_kind::variable_symbol ||
        !output->is_mut || !output->type_name ||
        resolve_type(*output->type_name).name != "i64") {
      add_error(s.line,
                "Inline assembly output must be an existing mutable i64 local");
    }
  }
}

void type_checker::visit(ast_return_stmt &s) {
  if (inline_test_) add_error(s.line, "return cannot leave an inline test block; use an assertion or a nested function");
  type_info ret_type = type_void;
  if (s.value) {
    if (s.value->kind == ast_node_kind::array_literal_expr_node &&
        current_function_return_type_) {
      auto &array = static_cast<ast_array_literal_expr &>(*s.value);
      const auto context =
          parse_generic_type_string(current_function_return_type_->name);
      if ((array.elements.empty() || type_contains_tuple(current_function_return_type_->name) ||
           (context.type_args.size() == 1 && (context.type_args[0] == "anything" || context.type_args[0] == "bool" ||
            context.type_args[0] == "f32" || context.type_args[0] == "f64" ||
            resolve_class_symbol(context.type_args[0]) != nullptr ||
            parse_generic_type_string(context.type_args[0]).base_name == "array"))) &&
          context.base_name == "array" &&
          context.type_args.size() == 1 && context.type_args[0] != "any" &&
          context.type_args[0] != "<unknown>") {
        s.value->inferred_type = current_function_return_type_->name;
      }
    }
    s.value->accept(*this);
    if (last_expr_type_) {
      ret_type = *last_expr_type_;
    }
  }

  if (current_function_return_type_) {
    if (!check_assignment_type(*current_function_return_type_, ret_type, s.value.get())) {
      add_error(s.line, "Return type mismatch. Expected '" +
                            current_function_return_type_->name + "', got '" +
                            ret_type.name + "'");
    }
  }
}

void type_checker::visit(ast_if_stmt &s) {
  if (s.condition) {
    s.condition->accept(*this);
    if (last_expr_type_ && last_expr_type_->name != "bool" &&
        last_expr_type_->name != "any") {
      add_error(s.line, "If condition must be boolean, got '" +
                            last_expr_type_->name + "'");
    }
  }
  if (s.then_branch)
    s.then_branch->accept(*this);
  if (s.else_branch)
    s.else_branch->accept(*this);
}

std::shared_ptr<ast_identifier_expr>
type_checker::module_function_reference(const ast_member_access_expr &member) const {
  std::string path, root;
  const std::function<bool(const ast_expr *)> collect = [&](const ast_expr *expression) {
    if (!expression) return false;
    if (expression->kind == ast_node_kind::identifier_expr_node) {
      root = path = static_cast<const ast_identifier_expr &>(*expression).name;
      return true;
    }
    if (expression->kind != ast_node_kind::member_access_expr_node) return false;
    const auto &part = static_cast<const ast_member_access_expr &>(*expression);
    if (!collect(part.object.get())) return false;
    path += "::" + part.member_name;
    return true;
  };
  if (!collect(member.object.get()) || symbols_.lookup_non_global(root)) return nullptr;
  const auto module = current_module_.value_or("");
  // A value in the current module is a receiver even if a namespace alias
  // has the same spelling. Imported globals keep their normal resolution too.
  if (global_declarations_.count(module.empty() ? root : module + "::" + root))
    return nullptr;
  if (const auto imported = resolve_imported_symbol(root)) {
    const auto *value = symbols_.lookup(*imported);
    if (value && value->kind == symbol_kind::variable_symbol) return nullptr;
  }
  const auto aliases = global_namespace_aliases_.find(module);
  const auto prefix = root.substr(0, root.find("::"));
  const bool alias = aliases != global_namespace_aliases_.end() && aliases->second.count(prefix);
  const symbol *owner = symbols_.lookup(path);
  if (!owner && !module.empty()) owner = symbols_.lookup(module + "::" + path);
  const bool namespace_owner = owner && owner->defining_node &&
      owner->defining_node->kind == ast_node_kind::module_decl_node;
  if (!alias && !namespace_owner) return nullptr;
  path += "::" + member.member_name;
  const auto *function = resolve_qualified_name(path);
  if (function && (function->kind != symbol_kind::function_symbol ||
      !function->defining_node ||
      function->defining_node->kind != ast_node_kind::function_decl_node ||
      !function_declaration_names_.count(
          static_cast<const ast_function_decl *>(function->defining_node))))
    return nullptr;
  auto reference = std::make_shared<ast_identifier_expr>(path, member.line);
  reference->source_file = member.source_file;
  reference->name_span = member.name_span;
  return reference;
}

void type_checker::visit(ast_member_access_expr &e) {
  e.resolved_module_function.reset();
  if (auto reference = module_function_reference(e)) {
    reference->accept(*this);
    e.inferred_type = reference->inferred_type;
    e.checked_callable_parameters = reference->checked_callable_parameters;
    e.resolved_module_function = std::move(reference);
    return;
  }
  // std::cerr << "[type_checker] visit(member_access) member='" <<
  // e.member_name << "'" << std::endl; Check if object is a type (e.g. Enum
  // name)
  if (e.object->kind == ast_node_kind::identifier_expr_node) {
    auto id = std::static_pointer_cast<ast_identifier_expr>(e.object);
    const symbol *sym = symbols_.lookup(id->name);
    if (!sym) sym = resolve_class_symbol(id->name);
    if (!sym) {
      // Resolve additional enum owners only for actual variants. Associated
      // functions (for example imported http_method.parse) must retain the
      // ordinary member/call-resolution path instead of being mistaken for a
      // misspelled variant. Existing lexical value bindings still win.
      const auto *owner = resolve_pattern_type_symbol(id->name);
      if (owner && owner->defining_node &&
          owner->defining_node->kind == ast_node_kind::enum_decl_node) {
        const auto &enumeration = static_cast<const ast_enum_decl &>(*owner->defining_node);
        if (std::any_of(enumeration.variants.begin(), enumeration.variants.end(),
            [&](const ast_enum_variant &variant) { return variant.name == e.member_name; }))
          sym = owner;
      }
    }
    if (sym && sym->kind == symbol_kind::type_symbol) {
      if (sym->defining_node && sym->defining_node->kind == ast_node_kind::class_decl_node) {
        const auto member = resolve_class_member(*sym, e.member_name, e.line);
        if (member.method) {
          id->inferred_type = sym->name;
          last_expr_type_ = resolve_type(member.method->return_type.value_or("void"));
          e.inferred_type = last_expr_type_->name;
          if (!checking_class_call_)
            add_error(e.line, "Class method values are unsupported; call the method directly");
          return;
        }
      }
      // Static access on a type
      if (sym->defining_node &&
          sym->defining_node->kind == ast_node_kind::enum_decl_node) {
        const auto &enum_decl =
            static_cast<const ast_enum_decl &>(*sym->defining_node);
        // Check if member is a variant
        for (const auto &v : enum_decl.variants) {
          if (v.name == e.member_name) {
            // A dotted constructor is a call through a static receiver. Losing
            // that receiver here used to turn Op.Two(...) into an untyped call
            // even though Op::Two(...) already retained the same declaration.
            last_expr_type_ = resolve_type(sym->name);
            if (enum_decl.generic_params.empty())
              id->inferred_type = last_expr_type_->name;
            e.inferred_type = last_expr_type_->name;
            return;
          }
        }
        add_error(e.line, "Enum '" + id->name + "' has no variant '" +
                              e.member_name + "'");
        last_expr_type_ = type_unknown;
        return;
      }
    }
  }

  // Resolve object type
  e.object->accept(*this);
  if (!last_expr_type_) {
    last_expr_type_ = type_unknown;
    return;
  }
  type_info obj_type = *last_expr_type_;

  if (obj_type.name == "anything") {
    const std::string message = "Extract anything with a checked cast or try_as before accessing a member";
    add_error(e.line, message);
    e.rejected_dynamic_operation = message;
    last_expr_type_ = type_unknown;
    e.inferred_type = last_expr_type_->name;
    return;
  }

  capture_member_completion(e, obj_type);

  if (const symbol *class_symbol = resolve_class_symbol(obj_type.name)) {
    const auto member = resolve_class_member(*class_symbol, e.member_name, e.line);
    if (member.method) {
      if (!member.method->is_public() && current_class_name_ != member.owner->name)
        add_error(e.line, "Class method '" + member.owner->name + "::" + e.member_name + "' is private");
      if (!checking_class_call_)
        add_error(e.line, "Class method values are unsupported; call the method directly");
    }
  }

  // Imported enum types carry their canonical name as the receiver type. Unit
  // variants and payload constructors are members of the enum declaration,
  // not ordinary fields or impl methods, so recognize them before generic
  // member lookup.
  {
    auto enum_parts = parse_generic_type_string(obj_type.name);
    const symbol *type_sym = symbols_.lookup(enum_parts.base_name);
    if (type_sym && type_sym->kind == symbol_kind::type_symbol &&
        type_sym->defining_node &&
        type_sym->defining_node->kind == ast_node_kind::enum_decl_node) {
      const auto &enum_decl =
          static_cast<const ast_enum_decl &>(*type_sym->defining_node);
      for (const auto &variant : enum_decl.variants) {
        if (variant.name == e.member_name) {
          last_expr_type_ = resolve_type(obj_type.name);
          e.inferred_type = last_expr_type_->name;
          return;
        }
      }
    }
  }

  // Resolve member type
  auto member_type_name = resolve_member_type(obj_type, e.member_name, e.line);
  if (!member_type_name) {
    if (parse_generic_type_string(obj_type.name).base_name == "tuple")
      e.rejected_tuple_operation = "Invalid tuple member '" + e.member_name + "'";
    add_error(e.line, "Type '" + obj_type.name + "' has no member '" +
                          e.member_name + "'");
    last_expr_type_ = type_unknown;
    return;
  }
  last_expr_type_ = resolve_type(*member_type_name);
  e.inferred_type = last_expr_type_->name;
}

void type_checker::visit(ast_struct_literal_expr &e) {
  if (e.tuple_literal) {
    const auto before = diagnostics_.size();
    std::string type = "tuple<";
    for (size_t index = 0; index < e.fields.size(); ++index) {
      auto &element = e.fields[index].second;
      if (element) element->accept(*this);
      const auto part = last_expr_type_.value_or(type_unknown);
      if (part.name == "void" || contains_ownership_type(part.name))
        add_error(e.line, "Tuple elements must be values and cannot contain owned buffers or borrows");
      if (index) type += ", ";
      type += resolve_type(part.name).name;
    }
    if (e.fields.empty()) add_error(e.line, "A tuple requires at least one element");
    type += ">";
    if (diagnostics_.size() != before)
      e.rejected_tuple_operation = "Invalid tuple element type";
    e.inferred_type = type;
    last_expr_type_ = type_info{type, false};
    return;
  }
  if (parse_generic_type_string(e.type_name).base_name == "tuple") {
    e.rejected_tuple_operation = "Construct structural tuples with '(value, ...)', not record syntax";
    add_error(e.line, *e.rejected_tuple_operation);
    last_expr_type_ = type_unknown;
    return;
  }
  // A constructor is a type reference even if a local value has exactly the
  // same spelling. Resolve its owner before alias expansion and field checks.
  if (e.type_name.find("::") == std::string::npos &&
      !symbols_.lookup_type(e.type_name) &&
      !(current_module_ && symbols_.lookup_type(*current_module_ + "::" + e.type_name))) {
    if (auto imported = resolve_imported_declaration(e.type_name, symbol_kind::type_symbol, e.line)) {
      if (imported->empty()) {
        last_expr_type_ = type_unknown;
        e.inferred_type.reset();
        return;
      }
      if (symbols_.lookup_type(*imported)) e.type_name = *imported;
    }
  }

  // Build full type name with generic args
  std::string full_type_name = e.type_name;
  if (!e.type_args.empty()) {
    full_type_name += "<";
    for (size_t i = 0; i < e.type_args.size(); ++i) {
      if (i > 0)
        full_type_name += ", ";
      full_type_name += e.type_args[i];
    }
    full_type_name += ">";
  }

  // Parse the generic type to get base name and type args
  auto parts = parse_generic_type_string(full_type_name);

  // A constructor through a source alias still constructs the exact declared
  // record/class. Resolve the alias in its defining scope before looking up
  // fields: otherwise aliases bypass field checks, and nested constructors
  // retain the alias spelling in NIL when no local binding supplies context.
  const auto constructor_name = resolve_type_name_with_imports(parts.base_name);
  const auto *constructor_symbol =
      symbols_.lookup_type(constructor_name.value_or(parts.base_name));
  if (constructor_symbol && constructor_symbol->defining_node &&
      constructor_symbol->defining_node->kind == ast_node_kind::type_alias_decl_node) {
    const auto constructor_type = resolve_type(full_type_name);
    if (!constructor_type.name.empty() && constructor_type.name.front() == '<') {
      last_expr_type_ = constructor_type;
      e.inferred_type = constructor_type.name;
      return;
    }
    full_type_name = constructor_type.name;
    parts = parse_generic_type_string(full_type_name);
    e.type_name = parts.base_name;
    e.type_args = parts.type_args;
  }

  // Look up struct declaration to get field types
  // Try unqualified name first, then module-qualified
  const symbol *sym = symbols_.lookup_type(parts.base_name);
  std::string qualified_base_name =
      parts.base_name; // Track the fully qualified name
  if (!sym && current_module_) {
    qualified_base_name = *current_module_ + "::" + parts.base_name;
    sym = symbols_.lookup_type(qualified_base_name);
  }

  // Also try via import resolution
  if (!sym) {
    if (auto imported = resolve_type_name_with_imports(parts.base_name)) {
      qualified_base_name = *imported;
      sym = symbols_.lookup_type(qualified_base_name);
    }
  }

  // The built-in range constructor has an intrinsic result with its own
  // name and no separate record declaration. Ordinary functions and lexical
  // values must never stand in for a missing type.
  if (!sym) {
    const auto *intrinsic = symbols_.lookup(parts.base_name);
    if (intrinsic && intrinsic->kind == symbol_kind::function_symbol &&
        !intrinsic->defining_node && intrinsic->type_name == parts.base_name)
      sym = intrinsic;
  }

  if (const auto *class_symbol = resolve_class_symbol(parts.base_name))
    sym = class_symbol;

  if (sym && sym->defining_node &&
      sym->defining_node->kind == ast_node_kind::class_decl_node) {
    const auto &class_decl = static_cast<const ast_class_decl &>(*sym->defining_node);
    if (!is_symbol_visible(sym, current_module_.value_or("")))
      add_error(e.line, "Class '" + sym->name + "' is private");
    if (class_decl.is_abstract)
      add_error(e.line, "Cannot construct abstract class '" + sym->name + "'");
    if (!class_decl.generic_params.empty() || !parts.type_args.empty())
      add_error(e.line, "Generic class construction is not supported");
    const auto fields = class_fields(*sym, e.line);
    std::set<std::string> initialized;
    for (auto &field : e.fields) {
      if (!initialized.insert(field.first).second)
        add_error(e.line, "Class literal initializes field '" + field.first + "' more than once");
      const auto declared = std::find_if(fields.begin(), fields.end(),
          [&](const ast_struct_field &item) { return item.name == field.first; });
      if (declared == fields.end())
        add_error(e.line, "Class literal contains unknown field '" + field.first + "'");
      else if (field.second && resolve_type(declared->type_name).name != "anything")
        field.second->inferred_type = declared->type_name;
      if (field.second) field.second->accept(*this);
      if (declared != fields.end() &&
          !check_assignment_type(resolve_type(declared->type_name),
                                last_expr_type_.value_or(type_unknown), field.second.get()))
        add_error(e.line, "Type mismatch in class field '" + field.first + "'");
    }
    for (const auto &field : fields)
      if (!initialized.count(field.name)) {
        add_error(e.line, "Class literal is missing required field '" + field.name + "' of type '" + field.type_name + "'");
        if (type_requires_dynamic_initialization(field.type_name))
          e.rejected_dynamic_operation = "Class construction requires an initialized value for field '" + field.name + "'";
      }
    e.type_name = sym->name;
    e.inferred_type = sym->name;
    last_expr_type_ = type_info{sym->name, false};
    return;
  }

  const ast_struct_decl *struct_decl = nullptr;
  if (sym && sym->defining_node &&
      sym->defining_node->kind == ast_node_kind::struct_decl_node) {
    struct_decl = &static_cast<const ast_struct_decl &>(*sym->defining_node);
    if (!is_symbol_visible(sym, current_module_.value_or(""))) {
      add_error(e.line, "Record '" + sym->name + "' is private to its module");
      requires_feature_check_ = true;
    }

    // Update the AST with the fully qualified struct name so codegen can use it
    // Rebuild full_type_name with qualified base + generics
    if (qualified_base_name != parts.base_name) {
      full_type_name = qualified_base_name;
      if (!parts.type_args.empty()) {
        full_type_name += "<";
        for (size_t i = 0; i < parts.type_args.size(); ++i) {
          if (i > 0)
            full_type_name += ", ";
          full_type_name += parts.type_args[i];
        }
        full_type_name += ">";
      }
      e.type_name = qualified_base_name; // Update AST with qualified name (no
                                         // generics appended to type_name)
    }

    // Build generic substitution map
    std::map<std::string, std::string> generic_subs;
    if (struct_decl->generic_params.size() > 0 && parts.type_args.empty()) {
      // INFERENCE: Try to infer generic args from field types
      for (const auto &f : e.fields) {
        if (f.second) {
          f.second->accept(*this);
          type_info field_val_type = last_expr_type_.value_or(type_unknown);
          for (const auto &decl_field : struct_decl->fields) {
            if (decl_field.name == f.first) {
              for (const auto &gp : struct_decl->generic_params) {
                if (decl_field.type_name == gp.name) {
                  generic_subs[gp.name] = field_val_type.name;
                }
              }
              break;
            }
          }
        }
      }
      // Rebuild full_type_name with inferred args
      if (generic_subs.size() == struct_decl->generic_params.size()) {
        full_type_name = qualified_base_name + "<";
        for (size_t i = 0; i < struct_decl->generic_params.size(); ++i) {
          if (i > 0)
            full_type_name += ", ";
          full_type_name += generic_subs[struct_decl->generic_params[i].name];
        }
        full_type_name += ">";
      }
    } else {
      for (size_t i = 0;
           i < struct_decl->generic_params.size() && i < parts.type_args.size();
           ++i) {
        generic_subs[struct_decl->generic_params[i].name] = parts.type_args[i];
      }
    }

    // A struct literal is a complete construction, not a sparse update.  Keep
    // the validation here (in addition to native backend hardening) so every
    // execution route observes the same source-language contract.
    std::unordered_set<std::string> initialized_fields;

    // For each field in the literal, find its expected type and set
    // inferred_type
    for (auto &f : e.fields) {
      const auto declared_field = std::find_if(
          struct_decl->fields.begin(), struct_decl->fields.end(),
          [&](const ast_struct_field &field) { return field.name == f.first; });

      if (!initialized_fields.insert(f.first).second) {
        add_error(e.line, "Struct literal for '" + full_type_name +
                              "' initializes field '" + f.first +
                              "' more than once");
      }
      if (declared_field == struct_decl->fields.end()) {
        add_error(e.line, "Struct literal for '" + full_type_name +
                              "' contains unknown field '" + f.first + "'");
      }

      if (f.second) {
        std::optional<type_info> expected_type;
        if (declared_field != struct_decl->fields.end() &&
            !declared_field->type_name.empty()) {
          expected_type = resolve_type(
              instantiate_generic_type(declared_field->type_name, generic_subs));
          if (expected_type->name != "anything")
            f.second->inferred_type = expected_type->name;
        }
        // Now visit the field expression
        f.second->accept(*this);
        const type_info value_type = last_expr_type_.value_or(type_unknown);
        if (expected_type && !check_assignment_type(*expected_type, value_type, f.second.get())) {
          add_error(e.line, "Type mismatch in struct field '" + f.first +
                                "'. Expected '" + expected_type->name +
                                "', got '" + value_type.name + "'");
        }
      }
    }

    for (const auto &decl_field : struct_decl->fields) {
      if (initialized_fields.count(decl_field.name) == 0) {
        if (type_requires_dynamic_initialization(instantiate_generic_type(decl_field.type_name, generic_subs)))
          e.rejected_dynamic_operation = "Struct construction requires an initialized value for field '" + decl_field.name + "'";
        add_error(e.line, "Struct literal for '" + full_type_name +
                              "' is missing required field '" +
                              decl_field.name + "' of type '" +
                              instantiate_generic_type(decl_field.type_name, generic_subs) + "'");
      }
    }

    // Validate generic args ONLY if provided explicitly
    if (!parts.type_args.empty()) {
      validate_generic_args(struct_decl->generic_params, parts.type_args,
                            e.line);
    }
  } else {
    // Fallback: just visit fields without type propagation
    for (auto &f : e.fields) {
      if (f.second) {
        f.second->accept(*this);
      }
    }
  }

  // Constructing a type nothing declares used to be accepted in silence, and
  // the only sign of it was a later "has no member" on the value it produced
  // -- which points at the type's definition rather than at the real fault,
  // a misspelled name or a file that was never given to the compiler. Report
  // it where the mistake is. Only a name that resolves to nothing at all is
  // reported, so an alias or a declaration this pass cannot classify still
  // behaves as before.
  if (!sym && !struct_decl)
    add_error(e.line, "Unknown type '" + parts.base_name +
                          "'. Nothing in scope declares it; if it is declared "
                          "elsewhere, that file must also be given to the "
                          "compiler.");

  last_expr_type_ = resolve_type(full_type_name);
  e.inferred_type = last_expr_type_->name;
}

void type_checker::visit(ast_while_stmt &s) {
  s.checked_invariants = false;
  if (!s.invariants.empty()) {
    invariant_loops_.push_back(&s);
    if (!proof_owner_ || !proof_owner_->has_contract())
      add_error(s.invariants.front().line, "Loop invariants require a function contract");
    for (const auto &clause : s.invariants) {
      if (proof_owner_) proof_owner_->invariant_lines.emplace_back(s.line, clause.line);
      if (clause.predicate) clause.predicate->accept(*this);
    }
  }
  if (s.condition) {
    s.condition->accept(*this);
    if (last_expr_type_ && last_expr_type_->name != "bool" &&
        last_expr_type_->name != "any") {
      add_error(s.line, "While condition must be boolean, got '" +
                            last_expr_type_->name + "'");
    }
  }
  bool prev_loop = in_loop_;
  in_loop_ = true;
  control_contexts_.push_back({&s, true, false, {}});
  if (s.body)
    s.body->accept(*this);
  control_contexts_.pop_back();
  in_loop_ = prev_loop;
}

void type_checker::visit(ast_for_in_stmt &s) {
  // Evaluate the iterable expression first to set last_expr_type_ where
  // possible.
  if (s.iterable)
    s.iterable->accept(*this);
  const auto iterable_type = last_expr_type_;

  // Helper: parse an element type from a textual container type name, such
  // as `array<i32, 10>` or `array<i32>` or `vec<i32>` or `slice<i32>`,
  // returning the textual element type (e.g., "i32") if found.
  auto parse_element_type_from_type_name =
      [&](const std::string &t) -> std::optional<std::string> {
    const auto parsed = parse_generic_type_string(resolve_type(t).name);
    const auto separator = parsed.base_name.rfind("::");
    const auto base = separator == std::string::npos ? parsed.base_name
                                                    : parsed.base_name.substr(separator + 2);
    if ((base == "array" || base == "vec" || base == "vector" || base == "slice") &&
        !parsed.type_args.empty())
      return parsed.type_args.front();
    auto name = t;
    // Remove whitespace
    auto trim_local = [](std::string s) {
      const char *ws = " \t\r\n";
      size_t b = s.find_first_not_of(ws);
      size_t e = s.find_last_not_of(ws);
      if (b == std::string::npos)
        return std::string();
      return s.substr(b, e - b + 1);
    };

    name = trim_local(name);

    // Lower-case prefix match checks for common container types.
    // We support patterns like 'array<elem, ...>' or 'array<elem>',
    // 'vec<elem>', 'vector<elem>', 'slice<elem>', '[]' suffix (e.g. 'i32[]').

    // Pattern: array<elem, ...> or array<elem>
    auto pos_array = name.find("array<");
    if (pos_array != std::string::npos) {
      size_t start = pos_array + strlen("array<");
      size_t end = name.find('>', start);
      if (end != std::string::npos && end > start) {
        std::string inner = name.substr(start, end - start);
        // inner may be "i32, 10" or "i32"
        auto comma = inner.find(',');
        std::string elem =
            (comma != std::string::npos) ? inner.substr(0, comma) : inner;
        elem = trim_local(elem);
        if (!elem.empty())
          return std::optional<std::string>(elem);
      }
    }

    // Pattern: vec<elem> or vector<elem>
    auto pos_vec = name.find("vec<");
    if (pos_vec != std::string::npos) {
      size_t start = pos_vec + strlen("vec<");
      size_t end = name.find('>', start);
      if (end != std::string::npos && end > start) {
        std::string elem = trim_local(name.substr(start, end - start));
        if (!elem.empty())
          return std::optional<std::string>(elem);
      }
    }
    auto pos_vector = name.find("vector<");
    if (pos_vector != std::string::npos) {
      size_t start = pos_vector + strlen("vector<");
      size_t end = name.find('>', start);
      if (end != std::string::npos && end > start) {
        std::string elem = trim_local(name.substr(start, end - start));
        if (!elem.empty())
          return std::optional<std::string>(elem);
      }
    }

    // Pattern: slice<elem>
    auto pos_slice = name.find("slice<");
    if (pos_slice != std::string::npos) {
      size_t start = pos_slice + strlen("slice<");
      size_t end = name.find('>', start);
      if (end != std::string::npos && end > start) {
        std::string elem = trim_local(name.substr(start, end - start));
        if (!elem.empty())
          return std::optional<std::string>(elem);
      }
    }

    // Pattern: trailing [] (i32[] or i32 [] with whitespace)
    if (!name.empty()) {
      // find '[]' suffix
      auto pos_sq = name.rfind("[]");
      if (pos_sq != std::string::npos && pos_sq >= 1) {
        std::string elem = trim_local(name.substr(0, pos_sq));
        if (!elem.empty())
          return std::optional<std::string>(elem);
      }
    }
    return std::nullopt;
  };

  // Determine element type textual name (e.g., "i32", "f64", "String", etc.)
  std::optional<std::string> elem_type_name = std::nullopt;

  // Quick path: if iterable is `range(...)` then the element type is `i32`
  // Extended: If iterable is `zip(...)`, try to deduce a tuple<...> element
  // type where each tuple entry reflects the element type of the respective
  // argument to `zip`. Fallback to `any` when a component element type cannot
  // be inferred.
  if (s.iterable && s.iterable->kind == ast_node_kind::call_expr_node) {
    const auto &call = static_cast<const ast_call_expr &>(*s.iterable);
    if (call.callee &&
        call.callee->kind == ast_node_kind::identifier_expr_node) {
      const auto &callee_id =
          static_cast<const ast_identifier_expr &>(*call.callee);
      if (callee_id.name == "range" && !symbols_.lookup_non_global("range")) {
        // range produces integer indices; choose i32 for now
        elem_type_name = std::optional<std::string>("i32");
      } else if (callee_id.name == "zip" && !symbols_.lookup_non_global("zip")) {
        // Each argument to zip is expected to be an iterable. Attempt to infer
        // each iterable's element type and build a tuple type string like:
        //   tuple<i32, String, ...>
        std::vector<std::string> element_types;
        element_types.reserve(call.args.size());

        for (const auto &arg : call.args) {
          std::optional<std::string> elem = std::nullopt;
          if (arg && arg->kind == ast_node_kind::call_expr_node) {
            // Example: zip(range(2), range(2)) -> range(...) produces i32
            const auto &arg_call = static_cast<const ast_call_expr &>(*arg);
            if (arg_call.callee &&
                arg_call.callee->kind == ast_node_kind::identifier_expr_node) {
              const auto &arg_callee_id =
                  static_cast<const ast_identifier_expr &>(*arg_call.callee);
              if (arg_callee_id.name == "range" &&
                  !symbols_.lookup_non_global("range")) {
                elem = std::optional<std::string>("i32");
              }
            }
          } else if (arg && arg->kind == ast_node_kind::identifier_expr_node) {
            // If arg is an identifier, try to resolve the symbol's type and
            // parse its element type
            const auto &id_arg = static_cast<const ast_identifier_expr &>(*arg);
            const symbol *sarg = symbols_.lookup(id_arg.name);
            if (sarg && sarg->type_name.has_value()) {
              auto parsed = parse_element_type_from_type_name(*sarg->type_name);
              if (parsed.has_value())
                elem = parsed;
            }
          } else if (arg &&
                     arg->kind == ast_node_kind::member_access_expr_node) {
            // For member access (foo.bar), attempt to extract type from symbol
            // name by resolving a possible canonical type. We only do a
            // conservative fallback: in many cases the type will be recorded on
            // symbol table entries for member values.
            const auto &ma = static_cast<const ast_member_access_expr &>(*arg);
            // Resolve the left-hand symbol if it's a simple identifier
            // expression
            if (ma.object &&
                ma.object->kind == ast_node_kind::identifier_expr_node) {
              const auto &obj =
                  static_cast<const ast_identifier_expr &>(*ma.object);
              const symbol *sobj = symbols_.lookup(obj.name);
              if (sobj && sobj->type_name.has_value()) {
                auto parsed =
                    parse_element_type_from_type_name(*sobj->type_name);
                if (parsed.has_value())
                  elem = parsed;
              }
            }
          }

          // Fallback to "any" when we could not deduce a more specific type.
          if (!elem.has_value())
            elem = std::optional<std::string>("any");

          element_types.push_back(*elem);
        } // for call.args

        // Build tuple textual representation
        std::string tuple_type = "tuple<";
        for (size_t i = 0; i < element_types.size(); ++i) {
          if (i)
            tuple_type += ", ";
          tuple_type += element_types[i];
        }
        tuple_type += ">";
        elem_type_name = std::optional<std::string>(tuple_type);
      }
    }
  }

  // Second path: if iterable is an identifier report then look up its symbol
  // entry to extract a canonical element if its type reveals a container.
  if (!elem_type_name.has_value() && s.iterable &&
      s.iterable->kind == ast_node_kind::identifier_expr_node) {
    const auto &id = static_cast<const ast_identifier_expr &>(*s.iterable);
    const symbol *sym = symbols_.lookup(id.name);
    if (sym && sym->type_name.has_value()) {
      // Attempt to extract element-type if it's recorded as a parametric type
      auto parsed = parse_element_type_from_type_name(*sym->type_name);
      if (parsed.has_value()) {
        elem_type_name = parsed;
      }
    }
  }

  // Literal and computed iterables already carry their full inferred type.
  // Do not discard array<array<i32>> merely because it is not an identifier.
  if (!elem_type_name && iterable_type)
    elem_type_name = parse_element_type_from_type_name(iterable_type->name);

  // Enter lexical scope for the loop body and declare loop variables. When an
  // element type has been identified, bind it to loop variables so subsequent
  // body checks use an inferred type.
  symbols_.enter_scope();

  std::vector<ast_param> vars = s.get_variables();
  if (elem_type_name && (s.tuple_pattern || vars.size() > 1)) {
    const auto element = parse_generic_type_string(*elem_type_name);
    if (element.base_name == "tuple" && element.type_args.size() != vars.size()) {
      const std::string message = "Tuple loop binding arity does not match its element type";
      add_error(s.line, message);
      if (s.iterable) s.iterable->rejected_tuple_operation = message;
    } else if (element.base_name != "tuple" && element.base_name != "array") {
      const std::string message = "Tuple loop bindings require tuple or array elements, found '" +
                                  *elem_type_name + "'";
      add_error(s.line, message);
      if (s.iterable) s.iterable->rejected_tuple_operation = message;
    }
  }
  for (size_t i = 0; i < vars.size(); ++i) {
    const ast_param &var = vars[i];
    std::optional<std::string> var_type = std::nullopt;

    // Tuple-unpack: if elem type is a tuple, attempt to split (rudimentary).
    if ((s.tuple_pattern || vars.size() > 1) && elem_type_name.has_value()) {
      const auto element = parse_generic_type_string(*elem_type_name);
      if (element.base_name == "tuple" && i < element.type_args.size())
        var_type = element.type_args[i];
      else if (element.base_name == "array" && element.type_args.size() == 1)
        // Existing interpreter tuple unpacking also accepts homogeneous arrays.
        var_type = element.type_args.front();
      // Try to parse a simple tuple type syntax like 'tuple<i32, String>'
      std::string t = *elem_type_name;
      auto pos_tuple = t.find("tuple<");
      if (pos_tuple != std::string::npos) {
        size_t start = pos_tuple + strlen("tuple<");
        size_t end = t.find('>', start);
        if (end != std::string::npos && end > start) {
          std::string inner = t.substr(start, end - start);
          // split on comma to get element types
          std::vector<std::string> parts;
          std::istringstream iss(inner);
          std::string p;
          while (std::getline(iss, p, ',')) {
            const char *ws = " \t\r\n";
            size_t b = p.find_first_not_of(ws);
            size_t e = p.find_last_not_of(ws);
            if (b == std::string::npos) {
              parts.push_back(std::string());
            } else {
              parts.push_back(p.substr(b, e - b + 1));
            }
          }
          if (!var_type && i < parts.size())
            var_type = std::optional<std::string>(parts[i]);
        }
      }
    }

    // Single-variable case: if we discovered an element type, use it
    if (!var_type.has_value() && elem_type_name.has_value() &&
        vars.size() == 1) {
      var_type = elem_type_name;
    }

    // Fallback: keep as "any"
    std::string type_to_register =
        var_type.has_value() ? *var_type : std::string("any");

    // A tuple-loop wildcard consumes its position without introducing a
    // binding, matching tuple declaration and match-pattern destructuring.
    if (var.name == "_" && (s.tuple_pattern || vars.size() > 1)) {
      if (s.variables.size() > i)
        s.variables[i].type_name = type_to_register;
      continue;
    }

    // Insert variable symbol with inferred type and preserve mutability
    symbol sym(var.name, symbol_kind::variable_symbol, nullptr,
               std::optional<std::string>(type_to_register), var.is_mut, false,
               std::nullopt);
    sym.semantic_id = semantic_declaration(var.name, "variable", type_to_register,
                                           diagnostic_source_file_, var.name_span);
    if (sym.semantic_id)
      semantics_.symbols[*sym.semantic_id].lexical_local = true;
    if (!symbols_.insert_symbol(sym)) {
      const std::string message = "Loop variable '" + var.name +
                                  "' already declared in this scope";
      add_error(var.line, message);
      if (s.iterable && (s.tuple_pattern || vars.size() > 1))
        s.iterable->rejected_tuple_operation = "Invalid tuple loop binding: " + message;
    }

    // Mutate AST so future type-checking sees the variable type when it checks
    // a reference to the same name inside the loop. Assign into actual AST
    // nodes (works whether `variables` vector is used or single `variable`).
    if (!s.is_tuple_unpack()) {
      // single variable form: update s.variable.type_name
      s.variable.type_name = std::optional<std::string>(type_to_register);
    } else {
      if (s.variables.size() > i) {
        s.variables[i].type_name = std::optional<std::string>(type_to_register);
      }
    }
  }

  // Enable in-loop checks for break/continue semantics
  bool prev_loop = in_loop_;
  in_loop_ = true;
  control_contexts_.push_back({&s, true, false, {}});

  if (s.body)
    s.body->accept(*this);
  control_contexts_.pop_back();
  in_loop_ = prev_loop;

  symbols_.leave_scope();
}

void type_checker::visit(ast_loop_stmt &s) {
  if (s.pattern_loop && !features_.pattern_loops) {
    requires_feature_check_ = true;
    add_error(s.line, "Pattern loops are disabled by --no-pattern-loops",
              "Enable --pattern-loops or use an explicit loop and match.");
  }
  bool prev_loop = in_loop_;
  in_loop_ = true;
  control_contexts_.push_back({&s, true, false, {}});
  if (s.body)
    s.body->accept(*this);
  control_contexts_.pop_back();
  in_loop_ = prev_loop;
}

void type_checker::visit(ast_break_stmt &s) {
  s.checked_target = nullptr;
  std::size_t destination = control_contexts_.size();
  while (destination) {
    --destination;
    const auto &context = control_contexts_[destination];
    if (s.target == break_target_kind::nearest ||
        (s.target == break_target_kind::loop && context.loop) ||
        (s.target == break_target_kind::switch_ && !context.loop)) break;
  }
  if (control_contexts_.empty() ||
      (s.target == break_target_kind::loop && !control_contexts_[destination].loop) ||
      (s.target == break_target_kind::switch_ && control_contexts_[destination].loop)) {
    if (s.value) s.value->accept(*this);
    add_error(s.line, s.target == break_target_kind::loop
        ? "Loop break outside of a loop" : s.target == break_target_kind::switch_
        ? "Switch break outside of a switch" : "Break statement outside of a loop or switch");
    return;
  }
  s.checked_target = control_contexts_[destination].node;
  if (std::any_of(control_contexts_.begin() + destination + 1, control_contexts_.end(),
      [](const control_context &context) { return context.value_switch; })) {
    add_error(s.line, "A loop exit cannot cross a switch expression; produce a result and exit the loop afterward");
  }
  const bool value_switch = control_contexts_[destination].value_switch;
  if (s.value) {
    // Visiting the value may push nested switches, so reacquire by index.
    last_expr_type_.reset();
    s.value->accept(*this);
    const auto value = last_expr_type_.value_or(type_unknown);
    if (!value_switch) {
      add_error(s.line, "A break value requires the targeted construct to be a switch expression");
      return;
    }
    if (value.name == "void" || value.name == "any" || value.name == "<unknown>" ||
        value.name == "<error>" || contains_ownership_type(value.name)) {
      add_error(s.line, "Switch expression break must produce a concrete, non-owned value");
      return;
    }
    auto &result = control_contexts_[destination].result_type;
    if (!result) result = value;
    else if (const auto promoted = promoted_scalar_join(result->name, value.name))
      result = resolve_type(*promoted);
    else if (result->name != value.name)
      add_error(s.line, "Switch result types must agree; expected '" + result->name +
          "', found '" + value.name + "'");
  } else if (value_switch) {
    add_error(s.line, "Switch expression requires a value when breaking out of it");
  }
}

void type_checker::visit(ast_continue_stmt &s) {
  const auto destination = std::find_if(control_contexts_.rbegin(), control_contexts_.rend(),
      [](const control_context &context) { return context.loop; });
  if (destination == control_contexts_.rend()) {
    add_error(s.line, "Continue statement outside of loop");
  } else if (std::any_of(control_contexts_.rbegin(), destination,
      [](const control_context &context) { return context.value_switch; })) {
    add_error(s.line, "Continue cannot cross a switch expression; produce a result and continue the loop afterward");
  }
}

// Conservative structural proof: inner loops and statement switches can reach
// their successor; direct transfers leave this case. This intentionally does
// not infer termination from conditions or assume a loop executes at least once.
static bool switch_body_can_fall_through(const ast_stmt *statement) {
  if (!statement) return true;
  switch (statement->kind) {
  case ast_node_kind::break_stmt_node:
  case ast_node_kind::continue_stmt_node:
  case ast_node_kind::return_stmt_node:
  case ast_node_kind::raise_stmt_node:
    return false;
  case ast_node_kind::block_stmt_node:
    for (const auto &item : static_cast<const ast_block_stmt &>(*statement).statements)
      if (!switch_body_can_fall_through(item.get())) return false;
    return true;
  case ast_node_kind::if_stmt_node: {
    const auto &value = static_cast<const ast_if_stmt &>(*statement);
    return switch_body_can_fall_through(value.then_branch.get()) ||
           switch_body_can_fall_through(value.else_branch.get());
  }
  case ast_node_kind::match_stmt_node: {
    const auto &match = static_cast<const ast_match_stmt &>(*statement);
    for (const auto &arm : match.arms) {
      if (switch_body_can_fall_through(arm.body.get())) return true;
      if (!arm.guard && (arm.pattern.kind == ast_pattern_kind::wildcard_pattern ||
                         arm.pattern.kind == ast_pattern_kind::variable_pattern))
        return false;
    }
    return true;
  }
  case ast_node_kind::attempt_stmt_node: {
    const auto &value = static_cast<const ast_attempt_stmt &>(*statement);
    if (!switch_body_can_fall_through(value.recover.get())) return false;
    if (switch_body_can_fall_through(value.body.get())) return true;
    for (const auto &handler : value.handlers)
      if (handler && switch_body_can_fall_through(handler->body.get())) return true;
    return false;
  }
  default: return true;
  }
}

std::optional<type_info> type_checker::check_switch(ast_node &node,
    ast_expr_ptr &target, std::vector<ast_switch_arm> &arms,
    bool value_switch, bool &checked) {
  checked = false;
  checked_switches_.push_back(&checked);
  const auto before = diagnostics_.size();
  last_expr_type_.reset();
  if (target) target->accept(*this);
  const auto target_type = last_expr_type_.value_or(type_unknown);
  const auto integral = [](const std::string &type) {
    return type == "i32" || type == "i64" || type == "u8";
  };
  const auto enum_parts = parse_generic_type_string(target_type.name);
  const symbol *enum_symbol = resolve_pattern_type_symbol(enum_parts.base_name);
  const ast_enum_decl *enumeration = enum_symbol && enum_symbol->defining_node &&
      enum_symbol->defining_node->kind == ast_node_kind::enum_decl_node
      ? static_cast<const ast_enum_decl *>(enum_symbol->defining_node) : nullptr;
  if (!target || (!integral(target_type.name) && target_type.name != "bool" &&
      target_type.name != "String" && target_type.name != "text" && !enumeration))
    add_error(node.line, "Switch selector requires an integer, bool, text, or payload-free enum value");
  if (enumeration && std::any_of(enumeration->variants.begin(), enumeration->variants.end(),
      [](const ast_enum_variant &variant) { return variant.associated_type.has_value(); }))
    add_error(node.line, "Switch selectors require a payload-free enum; use match for payload variants");
  std::set<std::string> labels;
  bool has_default = false;
  // Labels are all checked before any case body creates local bindings.
  for (auto &arm : arms) {
    arm.enum_variant.clear();
    if (!arm.label) {
      if (has_default) add_error(arm.line, "Switch has more than one default case");
      has_default = true;
      continue;
    }
    last_expr_type_.reset();
    arm.label->accept(*this);
    const auto label_type = last_expr_type_.value_or(type_unknown);
    std::string key;
    if (enumeration) {
      std::string path;
      if (arm.label->kind == ast_node_kind::identifier_expr_node)
        path = static_cast<const ast_identifier_expr &>(*arm.label).name;
      else if (arm.label->kind == ast_node_kind::member_access_expr_node) {
        const auto &member = static_cast<const ast_member_access_expr &>(*arm.label);
        if (member.object && member.object->kind == ast_node_kind::identifier_expr_node)
          path = static_cast<const ast_identifier_expr &>(*member.object).name + "::" + member.member_name;
      }
      const auto separator = path.rfind("::");
      const auto owner = separator == std::string::npos ? nullptr :
          resolve_pattern_type_symbol(path.substr(0, separator));
      const auto variant = separator == std::string::npos ? std::string() : path.substr(separator + 2);
      const auto found = std::find_if(enumeration->variants.begin(), enumeration->variants.end(),
          [&](const ast_enum_variant &item) { return item.name == variant; });
      if (!owner || owner->name != enum_symbol->name || found == enumeration->variants.end() ||
          found->associated_type || label_type.name != target_type.name) {
        add_error(arm.line, "Switch enum case requires a qualified payload-free variant of '" + target_type.name + "'");
      } else {
        key = "enum:" + (arm.enum_variant = enum_symbol->name + "::" + variant);
      }
    } else if (arm.label->kind == ast_node_kind::string_literal_node) {
      key = "text:" + static_cast<const ast_string_literal &>(*arm.label).value;
      if (target_type.name != "String" && target_type.name != "text")
        add_error(arm.line, "Switch text case is incompatible with selector type '" + target_type.name + "'");
    } else if (arm.label->kind == ast_node_kind::boolean_literal_node) {
      key = static_cast<const ast_boolean_literal &>(*arm.label).value ? "bool:1" : "bool:0";
      if (target_type.name != "bool")
        add_error(arm.line, "Switch bool case requires a bool selector");
    } else {
      std::string spelling;
      if (arm.label->kind == ast_node_kind::number_literal_node)
        spelling = static_cast<const ast_number_literal &>(*arm.label).value;
      else if (arm.label->kind == ast_node_kind::unary_expr_node) {
        const auto &unary = static_cast<const ast_unary_expr &>(*arm.label);
        if (unary.op == token_kind::minus && unary.operand &&
            unary.operand->kind == ast_node_kind::number_literal_node)
          spelling = "-" + static_cast<const ast_number_literal &>(*unary.operand).value;
      } else if (arm.label->kind == ast_node_kind::char_literal_node) {
        const auto &text = static_cast<const ast_char_literal &>(*arm.label).value;
        unsigned char value = text.empty() ? 0 : text.front();
        if (text.size() == 2 && text[0] == '\\') {
          switch (text[1]) {
          case 'n': value = 10; break; case 'r': value = 13; break;
          case 't': value = 9; break; case '0': value = 0; break;
          case '\\': value = 92; break; case '\'': value = 39; break;
          default: value = static_cast<unsigned char>(text[1]); break;
          }
        }
        spelling = std::to_string(value);
      }
      integer_literal_info integer;
      if (spelling.empty() || is_floating_literal_spelling(spelling) ||
          parse_integer_literal(spelling, integer)) {
        add_error(arm.line, "Switch case requires an integer, bool, text, character literal, or payload-free enum variant");
      } else {
        // Match the source literal's checked arithmetic width, including
        // hexadecimal i32 masks and signed negation wrapping.
        std::int64_t value;
        if (label_type.name == "i32") {
          auto bits = static_cast<std::uint32_t>(integer.magnitude);
          if (integer.negative) bits = std::uint32_t(0) - bits;
          value = bits <= INT32_MAX ? static_cast<std::int64_t>(bits)
                                   : static_cast<std::int64_t>(bits) - (std::int64_t(1) << 32);
        } else if (integer.negative && integer.magnitude == std::uint64_t(INT64_MAX) + 1) {
          value = INT64_MIN;
        } else {
          value = static_cast<std::int64_t>(integer.magnitude);
          if (integer.negative) value = -value;
        }
        key = "integer:" + std::to_string(value);
        if (!integral(target_type.name))
          add_error(arm.line, "Switch integer case requires an integer selector");
      }
    }
    if (!key.empty() && !labels.insert(key).second)
      add_error(arm.line, "Duplicate switch case value");
  }
  if (value_switch && !has_default)
    add_error(node.line, "Switch expression requires a default case");
  control_contexts_.push_back({&node, false, value_switch, {}});
  for (auto &arm : arms) {
    symbols_.enter_scope();
    if (arm.body) arm.body->accept(*this);
    symbols_.leave_scope();
  }
  const auto result = control_contexts_.back().result_type;
  control_contexts_.pop_back();
  if (value_switch) {
    bool suffix_exits = false;
    for (auto arm = arms.rbegin(); arm != arms.rend(); ++arm) {
      suffix_exits = !switch_body_can_fall_through(arm->body.get()) || suffix_exits;
      if (!suffix_exits)
        add_error(arm->line, "Switch expression case can reach the end without producing a value");
    }
    if (!result) add_error(node.line, "Switch expression requires at least one break value to establish its result type");
  }
  checked = diagnostics_.size() == before;
  return result;
}

void type_checker::visit(ast_switch_stmt &s) {
  check_switch(s, s.target, s.arms, false, s.checked_switch);
  last_expr_type_ = type_void;
}

void type_checker::visit(ast_switch_expr &e) {
  last_expr_type_ = check_switch(e, e.target, e.arms, true, e.checked_switch).value_or(type_unknown);
  e.inferred_type = last_expr_type_->name;
}

void type_checker::visit(ast_match_stmt &s) {
  s.checked_exhaustive = false;
  s.checked_exhaustive_arm = 0;
  checked_matches_.push_back(&s.checked_exhaustive);
  s.rejected_pattern.reset();
  const auto tuple_errors_before = diagnostics_.size();
  // Evaluate the match target first; this establishes a type that arms may
  // use for variable bindings when none are explicitly deduced from patterns.
  if (s.target)
    s.target->accept(*this);

  type_info target_type = last_expr_type_.value_or(type_unknown);

  for (auto &arm : s.arms) {
    const auto pattern_errors_before = diagnostics_.size();
    // Infer pattern type if possible
    std::optional<type_info> pattern_type =
        infer_type_from_pattern(arm.pattern);

    // If both pattern and target are known types, ensure they are compatible.
    // Skip validation when either type is unknown or `any` to avoid noisy
    // errors cascading from unrelated issues.
    if (pattern_type.has_value() && target_type.name != "<unknown>" &&
        !(arm.pattern.kind == ast_pattern_kind::constructor_pattern && arm.pattern.name.empty())) {
      if (!are_types_compatible(*pattern_type, target_type)) {
        int ln = (arm.body ? arm.body->line : s.line);
        add_error(ln, "Pattern type '" + pattern_type->name +
                          "' incompatible with match target type '" +
                          target_type.name + "'");
      }
    }

    // Enter a new lexical scope for variables bound by the pattern to avoid
    // leaking them across arms.
    symbols_.enter_scope();

    // Bind against the concrete target whenever it is known. Constructor
    // inference identifies the enum declaration, but it may only recover the
    // open generic (for example Result<T, E>); preferring it would bind an Ok
    // payload as the whole Result instead of the target's concrete T.
    type_info binding_type =
        target_type.name != "<unknown>"
            ? target_type
            : (pattern_type.has_value() ? *pattern_type : type_any);

    // Bind variables present in the pattern into the current scope
    bind_pattern_to_type(arm.pattern, binding_type,
                         arm.body ? arm.body->line : s.line);
    // Remember only errors in the enum pattern itself. A guard or body
    // error must never be attributed to selecting or unpacking a variant.
    if (!s.rejected_pattern && diagnostics_.size() > pattern_errors_before &&
        arm.pattern.kind == ast_pattern_kind::constructor_pattern && !arm.pattern.name.empty())
      s.rejected_pattern = diagnostics_[pattern_errors_before].message;

    // Check guard expression (if any) - must be boolean
    if (arm.guard) {
      arm.guard->accept(*this);
      if (!last_expr_type_.has_value() ||
          last_expr_type_->name != type_bool.name) {
        add_error(arm.guard->line, "Match guard expression must be boolean");
      }
    }

    // Type-check the arm body now that its pattern-variables are bound.
    if (arm.body) {
      arm.body->accept(*this);
    }

    // Clean up the local scope for this arm
    symbols_.leave_scope();
  }
  if (s.target && parse_generic_type_string(target_type.name).base_name == "tuple" &&
      diagnostics_.size() != tuple_errors_before)
    s.target->rejected_tuple_operation = "Invalid tuple pattern or tuple match body";
  if (diagnostics_.size() != tuple_errors_before) return;
  const auto canonical = resolve_type(target_type.name).name;
  const auto parts = parse_generic_type_string(canonical);
  const symbol *owner = resolve_pattern_type_symbol(parts.base_name);
  const ast_enum_decl *enumeration = owner && owner->defining_node &&
      owner->defining_node->kind == ast_node_kind::enum_decl_node
      ? static_cast<const ast_enum_decl *>(owner->defining_node) : nullptr;
  std::set<std::string> covered;
  bool true_arm = false, false_arm = false;
  std::function<bool(const ast_pattern &)> irrefutable = [&](const ast_pattern &pattern) {
    return pattern.kind == ast_pattern_kind::wildcard_pattern ||
        pattern.kind == ast_pattern_kind::variable_pattern ||
        (pattern.kind == ast_pattern_kind::constructor_pattern && pattern.name.empty() &&
         std::all_of(pattern.subpatterns.begin(), pattern.subpatterns.end(), irrefutable));
  };
  for (std::size_t index = 0; index < s.arms.size(); ++index) {
    const auto &arm = s.arms[index];
    if (arm.guard) continue;
    const auto &pattern = arm.pattern;
    if (irrefutable(pattern)) s.checked_exhaustive = true;
    if (canonical == "bool" && pattern.kind == ast_pattern_kind::literal_pattern &&
        pattern.literal_kind == ast_node_kind::boolean_literal_node) {
      true_arm = true_arm || pattern.literal_value == "true";
      false_arm = false_arm || pattern.literal_value == "false";
    }
    if (enumeration && pattern.kind == ast_pattern_kind::constructor_pattern &&
        std::all_of(pattern.subpatterns.begin(), pattern.subpatterns.end(), irrefutable)) {
      for (const auto &variant : enumeration->variants)
        if (pattern.name == owner->name + "::" + variant.name) covered.insert(variant.name);
    }
    s.checked_exhaustive = s.checked_exhaustive || (true_arm && false_arm) ||
        (enumeration && !enumeration->variants.empty() && covered.size() == enumeration->variants.size());
    if (s.checked_exhaustive) { s.checked_exhaustive_arm = index; break; }
  }
}

bool type_checker::check_runtime_primitive(ast_call_expr &e) {
  e.ownership_operation.clear();
  e.parallel_worker.reset();
  e.parallel_input_type.clear();
  e.parallel_output_type.clear();
  if (!e.callee || e.callee->kind != ast_node_kind::identifier_expr_node) return false;
  const auto &name = static_cast<const ast_identifier_expr &>(*e.callee).name;
  const bool ownership = name == "owned" || name == "owned_move" ||
      name == "owned_borrow" || name == "owned_borrow_mut";
  if (!ownership && name != "parallel_map") return false;
  const auto start_errors = diagnostics_.size();
  std::vector<type_info> arguments;
  for (auto &argument : e.args) {
    last_expr_type_.reset();
    if (argument) argument->accept(*this);
    arguments.push_back(last_expr_type_.value_or(type_unknown));
  }
  if (ownership) {
    e.ownership_operation = name;
    if (e.args.size() != 1)
      add_error(e.line, name + " expects exactly one argument");
    if (name == "owned") {
      if (e.type_args.size() != 1) {
        add_error(e.line, "owned<T>(count) requires exactly one element type");
        last_expr_type_ = type_unknown;
      } else {
        const auto element = resolve_type(e.type_args.front()).name;
        if (element != "i32" && element != "i64" && element != "u8")
          add_error(e.line, "Owned buffers support only i32, i64, or u8 elements");
        if (!arguments.empty() && arguments.front().name != "i32" &&
            arguments.front().name != "i64")
          add_error(e.line, "Owned buffer count must be i32 or i64");
        e.type_args.front() = element;
        last_expr_type_ = type_info{"owned<" + element + ">", true};
      }
    } else {
      if (!e.type_args.empty()) add_error(e.line, name + " does not accept type arguments");
      if (arguments.empty() || arguments.front().name.rfind("owned<", 0) != 0) {
        add_error(e.line, name + " requires an owned buffer");
        last_expr_type_ = type_unknown;
      } else {
        const auto element = ownership_element_type(arguments.front().name);
        const auto prefix = name == "owned_move" ? "owned" :
            name == "owned_borrow" ? "borrow" : "borrow_mut";
        last_expr_type_ = type_info{std::string(prefix) + "<" + element + ">", true};
      }
    }
    e.inferred_type = last_expr_type_->name;
    return true;
  }

  // A worker identity comes from exact semantic resolution, never a suffix or
  // an arbitrary function-pointer value. The NIL isolation validator checks
  // the entire transitive worker graph before any thread starts.
  checked_parallel_calls_.push_back(&e);
  const auto scalar = [](const std::string &type) {
    return type == "i32" || type == "i64" || type == "u8" ||
           type == "bool" || type == "f64";
  };
  if (!e.type_args.empty() || e.args.size() != 2)
    add_error(e.line, "parallel_map(worker, inputs) expects two arguments and no type arguments");
  const symbol *worker = nullptr;
  if (!e.args.empty() && e.args.front() &&
      e.args.front()->kind == ast_node_kind::identifier_expr_node) {
    const auto &identifier = static_cast<const ast_identifier_expr &>(*e.args.front());
    if (symbols_.lookup_non_global(identifier.name)) {
      add_error(e.line, "parallel_map requires a static source function, not a local function value");
    } else {
      // The argument visit has already resolved the worker, including any
      // selectors or re-exports. A second name search can pick a different body.
      if (identifier.resolved_function_name)
        worker = symbols_.lookup(*identifier.resolved_function_name);
    }
  }
  if (!worker || worker->kind != symbol_kind::function_symbol ||
      !worker->defining_node || worker->defining_node->kind != ast_node_kind::function_decl_node) {
    add_error(e.line, "parallel_map requires a statically resolved source worker function");
    last_expr_type_ = type_unknown;
    e.inferred_type = last_expr_type_->name;
    return true;
  }
  const auto &function = static_cast<const ast_function_decl &>(*worker->defining_node);
  if (!function.preconditions.empty())
    add_error(e.line, "parallel_map requires a worker without preconditions");
  if (!function.generic_params.empty() || function.params.size() != 1 || !function.body)
    add_error(e.line, "parallel_map worker must be a nongeneric source function with one scalar parameter");
  if (!is_symbol_visible(worker, current_module_.value_or("")))
    add_error(e.line, "parallel_map worker is private to another module");
  const auto caller_module = current_module_;
  current_module_ = worker->module;
  const auto input = function.params.size() == 1
      ? resolve_type(function.params.front().type_name.value_or("any")).name : "any";
  const auto output = resolve_type(function.return_type.value_or("void")).name;
  current_module_ = caller_module;
  if (!scalar(input) || !scalar(output) ||
      (function.params.size() == 1 && (function.params.front().is_variadic ||
                                     function.params.front().default_value)))
    add_error(e.line, "parallel_map worker signature must be (scalar) -> scalar with exact i32/i64/u8/bool/f64 types");
  if (arguments.size() == 2) {
    const auto array = parse_generic_type_string(arguments[1].name);
    if (array.base_name != "array" || array.type_args.size() != 1 || array.type_args.front() != input)
      add_error(e.line, "parallel_map inputs must have exact type array<" + input + ">");
  }
  last_expr_type_ = type_info{"array<" + output + ">", true};
  e.inferred_type = last_expr_type_->name;
  if (diagnostics_.size() == start_errors) {
    if (has_effect_limits_) parallel_roots_.push_back(&function);
    e.parallel_worker = worker->name;
    e.parallel_input_type = input;
    e.parallel_output_type = output;
  }
  return true;
}

bool type_checker::select_signature_call(const ast_call_expr &call) {
  if (!signature_request_ || !call.argument_span) return false;
  const auto &request = *signature_request_;
  const auto span = *call.argument_span;
  if (call.source_file != request.path || request.cursor < span.start ||
      request.cursor - span.start > span.length) return false;
  // Enter every matching parsed call, including unresolved calls. Otherwise
  // an unknown inner callee could incorrectly show its outer call's signature.
  if (signature_ && signature_->span.length < span.length) return false;
  const bool first = signature_visits_.emplace(span.start, span.length).second;
  signature_ = signature_result{};
  signature_->path = call.source_file;
  signature_->span = span;
  return first && diagnostics_.empty();
}

void type_checker::capture_signature(const ast_call_expr &call, const symbol &binding,
                                     std::size_t parameter_offset, bool eligible) {
  if (!eligible || !signature_ || !call.argument_span ||
      signature_->span.start != call.argument_span->start ||
      signature_->span.length != call.argument_span->length ||
      !binding.defining_node || !binding.defining_node->name_span ||
      !is_symbol_visible(&binding, current_module_.value_or(""))) return;
  const auto &node = *binding.defining_node;
  // Only a lexical variable may inherit its current body's source identity.
  // An imported/generated function without provenance is never attributed to
  // the caller, even if a coincidental token there has the same spelling.
  if (node.source_file.empty() && node.kind != ast_node_kind::variable_decl_node) return;
  auto &result = *signature_;
  result.declaration_path = node.source_file.empty() ? diagnostic_source_file_ : node.source_file;
  result.declaration_span = node.name_span;
  if (node.kind == ast_node_kind::function_decl_node) {
    const auto &function = static_cast<const ast_function_decl &>(node);
    if (parameter_offset > binding.params.size() || binding.params.size() - parameter_offset > 256)
      return;
    result.name = function.name;
    result.return_type = binding.type_name.value_or("void");
    for (std::size_t index = parameter_offset; index < binding.params.size(); ++index) {
      const auto &parameter = binding.params[index];
      result.parameters.push_back({parameter.name, parameter.type_name.value_or("any"),
                                   parameter.is_variadic, parameter.name_span, parameter.is_mut,
                                   parameter.is_ref});
    }
  } else if (node.kind == ast_node_kind::variable_decl_node && binding.type_name &&
             binding.checked_callable_parameters && !binding.is_mut) {
    const auto &contract = *binding.checked_callable_parameters;
    const auto &type = *binding.type_name;
    if (type.rfind("fn(", 0) != 0 || contract.names.size() > 256 || contract.variadic) return;
    std::vector<std::string> types;
    std::size_t start = 3, close = std::string::npos;
    unsigned parens = 1, angles = 0;
    for (std::size_t index = start; index < type.size(); ++index) {
      const char value = type[index];
      if (value == '(') ++parens;
      else if (value == ')' && --parens == 0) {
        if (index > start) types.push_back(type.substr(start, index - start));
        close = index;
        break;
      } else if (value == '<') ++angles;
      else if (value == '>' && index && type[index - 1] != '-' && angles) --angles;
      else if (value == ',' && parens == 1 && angles == 0) {
        types.push_back(type.substr(start, index - start));
        start = index + 1;
      }
    }
    if (close == std::string::npos || types.size() != contract.names.size()) return;
    const auto arrow = type.find("->", close);
    if (arrow == std::string::npos) return;
    const auto trim = [](std::string text) {
      const auto begin = text.find_first_not_of(" \t");
      if (begin == std::string::npos) return std::string();
      return text.substr(begin, text.find_last_not_of(" \t") - begin + 1);
    };
    result.name = static_cast<const ast_variable_decl &>(node).name;
    result.return_type = trim(type.substr(arrow + 2));
    for (std::size_t index = 0; index < types.size(); ++index)
      result.parameters.push_back({contract.names[index], trim(types[index]), false, std::nullopt});
  } else return;
  if (result.return_type.empty() || result.name.empty()) return;
  std::size_t slot = 0;
  for (std::size_t index = 0; index < call.argument_starts.size(); ++index)
    if (call.argument_starts[index] <= signature_request_->cursor) slot = index;
  const auto folded = [](const std::string &name) {
    std::string key;
    for (unsigned char c : name)
      if (c != '-' && c != '_') key += static_cast<char>(c >= 'A' && c <= 'Z' ? c + 32 : c);
    return key;
  };
  if (!call.source_argument_names.empty() && slot < call.source_argument_names.size()) {
    const auto &label = call.source_argument_names[slot];
    if (!label.empty()) {
      bool ambiguous = false;
      for (std::size_t index = 0; index < result.parameters.size(); ++index)
        if (!result.parameters[index].variadic && folded(result.parameters[index].name) == folded(label)) {
          if (result.active_parameter) ambiguous = true;
          result.active_parameter = index;
        }
      if (ambiguous) result.active_parameter.reset();
    } else if (!result.parameters.empty() && result.parameters.back().variadic)
      result.active_parameter = result.parameters.size() - 1;
  } else if (slot < result.parameters.size()) result.active_parameter = slot;
  else if (!result.parameters.empty() && result.parameters.back().variadic)
    result.active_parameter = result.parameters.size() - 1;
  std::size_t bytes = result.name.size() + result.return_type.size();
  for (const auto &parameter : result.parameters) bytes += parameter.name.size() + parameter.type.size();
  result.available = bytes <= 1024 * 1024;
}

static callable_parameter_contract callable_parameters(
    const std::vector<ast_param> &parameters, std::size_t offset = 0) {
  callable_parameter_contract result;
  for (std::size_t index = offset; index < parameters.size(); ++index)
    result.names.push_back(parameters[index].name);
  result.variadic = parameters.size() > offset && parameters.back().is_variadic;
  return result;
}

void type_checker::visit(ast_call_expr &e) {
  e.checked_preconditions = false;
  // Dotted namespace syntax is the same static call as `module::function`.
  // Normalize only a proven namespace receiver, before any argument or method
  // checking; lexical object receivers retain their ordinary member path.
  if (e.callee && e.callee->kind == ast_node_kind::member_access_expr_node) {
    if (auto reference = module_function_reference(
            static_cast<const ast_member_access_expr &>(*e.callee)))
      e.callee = std::move(reference);
  }
  e.checked_any_type_test.reset();
  // A constant is not a paragraph. `book::CONSTANT with nothing` used to type
  // check, reach code generation, and fail at run time with "unknown function
  // 'caller__book__CONSTANT'" -- a name nobody wrote, because the call was
  // mangled against the calling module. Rejected here, where the spelling is
  // still on screen. Only qualified names are checked: an unqualified callee
  // reaches this visitor through several other forms, and a value holding a
  // function is a legitimate callee, so a callable type is left alone.
  if (e.callee && e.callee->kind == ast_node_kind::identifier_expr_node) {
    const auto &named = static_cast<const ast_identifier_expr &>(*e.callee);
    if (named.name.find("::") != std::string::npos) {
      const symbol *held = symbols_.lookup(named.name);
      if (held && held->kind == symbol_kind::variable_symbol &&
          held->type_name && held->type_name->rfind("fn(", 0) != 0) {
        add_error(e.line, "'" + named.name + "' is a value of type '" + *held->type_name +
                          "', not a paragraph; use it without 'with'");
        last_expr_type_ = type_unknown;
        e.inferred_type = type_unknown.name;
        return;
      }
    }
  }
  if (e.callee && e.callee->kind == ast_node_kind::identifier_expr_node &&
      static_cast<ast_identifier_expr &>(*e.callee).name == "anything_is") {
    const auto before = diagnostics_.size();
    if (e.type_args.size() != 1 || e.args.size() != 1) {
      add_error(e.line, "anything_is requires one concrete type argument and one anything value");
    }
    if (!e.argument_names.empty() &&
        (e.argument_names.size() != 1 ||
         (!e.argument_names.front().empty() && e.argument_names.front() != "value")))
      add_error(e.line, "anything_is has one parameter named 'value'");
    for (auto &argument : e.type_args) argument = resolve_type(argument).name;
    if (e.type_args.size() == 1 && !valid_dynamic_type(e.type_args.front()))
      add_error(e.line, "anything_is requires a concrete, non-borrowed target type");
    for (auto &argument : e.args) {
      if (argument) argument->accept(*this);
      if (!argument || last_expr_type_.value_or(type_unknown).name != "anything")
        add_error(e.line, "anything_is requires an anything value");
    }
    if (diagnostics_.size() == before) {
      e.checked_any_type_test = e.type_args.front();
      checked_any_tests_.push_back(&e);
    } else e.rejected_dynamic_operation = "Invalid anything type test";
    last_expr_type_ = type_bool;
    e.inferred_type = "bool";
    return;
  }
  const bool signature_selected = select_signature_call(e);
  const auto signature_errors = diagnostics_.size();
  bool named_arguments_handled = e.argument_names.empty();
  struct named_argument_guard {
    std::function<void()> check;
    ~named_argument_guard() { check(); }
  } named_guard{[&] {
    if (!named_arguments_handled)
      add_error(e.line, "Named arguments require a resolved parameter-name contract; "
                        "use positional arguments for this callable");
  }};
  if (check_runtime_primitive(e)) return;
  // Explicit generic arguments belong to the caller's lexical/module
  // context. Preserve their canonical nominal identities on the AST before
  // lowering or specializing a callee declared in a different module.
  for (auto &argument : e.type_args)
    argument = resolve_type(argument).name;
  /* std::cerr << "[type_checker] visit(call_expr) line " << e.line << "
   * callee_kind=" << (int)e.callee->kind << " expected=" <<
   * (int)ast_node_kind::member_access_expr_node << std::endl; */
  e.static_receiver_type.reset();
  const symbol *bounded_receiver = nullptr;
  ast_member_access_expr *bounded_member = nullptr;
  if (e.callee && e.callee->kind == ast_node_kind::member_access_expr_node) {
    auto &member = static_cast<ast_member_access_expr &>(*e.callee);
    if (member.object && member.object->kind == ast_node_kind::identifier_expr_node) {
      const auto &identifier = static_cast<const ast_identifier_expr &>(*member.object);
      const symbol *candidate = symbols_.lookup(identifier.name);
      // An inherited default keeps the spelling Self in expression position.
      // Tag the type alias, never a same-named local value, for specialization.
      if (identifier.name == "Self" && candidate &&
          candidate->kind == symbol_kind::type_symbol && candidate->type_name)
        e.static_receiver_type = "Self";
      static const std::set<std::string> builtin_constructors = {
          "array", "vec", "slice", "tuple", "ref", "ptr", "Self", "void", "any", "anything"};
      if (candidate && candidate->kind == symbol_kind::type_symbol &&
          !candidate->defining_node && !candidate->type_name &&
          !is_primitive_name(identifier.name) &&
          (!builtin_constructors.count(identifier.name) ||
           (identifier.name == "Self" && !candidate->bounds.empty()))) {
        bounded_receiver = candidate;
        bounded_member = &member;
      }
    }
  }
  e.concrete_class_receiver.reset();
  e.class_method_owner.reset();
  e.class_virtual_call = false;
  e.class_instance_call = false;
  e.class_argument_types.clear();
  const bool saved_class_call = checking_class_call_;
  const auto *saved_direct_callee = direct_call_;
  checking_class_call_ = true;
  direct_call_ = &e;
  if (e.callee && !bounded_receiver)
    e.callee->accept(*this);
  if (e.callee && e.callee->inferred_type == std::optional<std::string>("anything")) {
    const std::string message = "Extract anything as a checked function type before calling it";
    add_error(e.line, message);
    e.rejected_dynamic_operation = message;
  }
  checking_class_call_ = saved_class_call;
  direct_call_ = saved_direct_callee;
  if (e.callee && e.callee->kind == ast_node_kind::identifier_expr_node &&
      static_cast<const ast_identifier_expr &>(*e.callee).resolved_function_name == "") {
    // No declaration was selected, so argument inference cannot choose one.
    named_arguments_handled = true;
    last_expr_type_ = type_unknown;
    e.inferred_type = type_unknown.name;
    return;
  }
  const bool signature_eligible = signature_selected && diagnostics_.size() == signature_errors;

  // A direct `ref local` argument can mean an object handle or a caller binding.
  // Delay its handle proof until resolution selects the parameter mode. All
  // other contexts retain the existing aggregate-only reference rules.
  std::vector<ast_ref_expr *> pending_references;
  struct reference_argument_guard {
    std::function<void()> check;
    ~reference_argument_guard() { check(); }
  } reference_guard{[&] {
    for (auto *reference : pending_references) {
      if (!reference->checked_binding_reference && reference->operand)
        check_reference_handle(*reference, *reference->operand,
            resolve_type(reference->operand->inferred_type.value_or("<unknown>")));
    }
  }};
  // Visit arguments first to resolve their types for inference
  std::vector<type_info> arg_types;
  const auto source_signature = e.callee && e.callee->inferred_type
      ? parse_callable_signature(*e.callee->inferred_type) : std::nullopt;
  // Explicit specializations supply literal context before inference visits
  // the elements: identity<array<anything>>([1, "two"]) has a known target.
  std::map<std::string, std::string> source_substitutions;
  if (!e.type_args.empty() && e.callee &&
      e.callee->kind == ast_node_kind::identifier_expr_node) {
    const auto &identifier = static_cast<const ast_identifier_expr &>(*e.callee);
    const auto &name = identifier.resolved_function_name.value_or(identifier.name);
    if (const auto *function = symbols_.lookup(name))
      for (std::size_t i = 0; i < function->generic_params.size() && i < e.type_args.size(); ++i)
        source_substitutions[function->generic_params[i].name] = e.type_args[i];
  }
  const auto concrete_array_context = [&](const auto &self, const std::string &name,
                                          unsigned depth) -> bool {
    if (depth >= 64) return false;
    const auto type = resolve_type(name).name;
    if (type == "any" || type == "<unknown>") return false;
    const auto shape = parse_generic_type_string(type);
    for (const auto &argument : shape.type_args)
      if (!self(self, argument, depth + 1)) return false;
    if (shape.base_name == "array" || shape.base_name == "tuple" ||
        type == "anything" || is_primitive_name(type)) return true;
    const auto *owner = symbols_.lookup_type(shape.base_name);
    return owner && owner->defining_node;
  };
  std::size_t source_argument_index = 0;
  for (auto &arg : e.args) {
    // Fresh array literals can be heterogeneous only when their destination
    // explicitly supplies array<anything>. Existing arrays remain invariant.
    if (arg && arg->kind == ast_node_kind::array_literal_expr_node && source_signature) {
      std::size_t parameter = source_argument_index;
      if (source_argument_index < e.argument_names.size() &&
          !e.argument_names[source_argument_index].empty() &&
          e.callee->checked_callable_parameters) {
        const auto &names = e.callee->checked_callable_parameters->names;
        const auto found = std::find(names.begin(), names.end(), e.argument_names[source_argument_index]);
        parameter = static_cast<std::size_t>(found - names.begin());
      }
      if (parameter < source_signature->first.size()) {
        const auto expected = resolve_type(instantiate_generic_type(
            source_signature->first[parameter], source_substitutions)).name;
        const auto shape = parse_generic_type_string(expected);
        if (shape.base_name == "array" && shape.type_args.size() == 1 &&
            (shape.type_args.front() == "anything" || shape.type_args.front() == "bool" ||
             shape.type_args.front() == "f32" || shape.type_args.front() == "f64" ||
             resolve_class_symbol(shape.type_args.front()) != nullptr ||
             type_contains_tuple(shape.type_args.front()) ||
             (parse_generic_type_string(shape.type_args.front()).base_name == "array" &&
              concrete_array_context(concrete_array_context, expected, 0))))
          arg->inferred_type = expected;
      }
    }
    ++source_argument_index;
    if (arg) {
      if (arg->kind == ast_node_kind::ref_expr_node) {
        auto &reference = static_cast<ast_ref_expr &>(*arg);
        reference.checked_binding_reference = false;
        reference.checked_reference_handle = false;
        if (reference.operand) reference.operand->accept(*this);
        const auto operand = last_expr_type_.value_or(type_unknown);
        last_expr_type_ = resolve_type("ref<" + operand.name + ">");
        reference.inferred_type = last_expr_type_->name;
        pending_references.push_back(&reference);
      } else arg->accept(*this);
      arg_types.push_back(last_expr_type_.value_or(type_unknown));
    } else {
      arg_types.push_back(type_unknown);
    }
  }

  if (e.callee && e.callee->kind == ast_node_kind::identifier_expr_node) {
    const auto &identifier = static_cast<const ast_identifier_expr &>(*e.callee);
    const auto type = resolve_type(identifier.name).name;
    const auto *owner = symbols_.lookup_type(type);
    if (owner && owner->defining_node && owner->defining_node->kind == ast_node_kind::struct_decl_node) {
      const auto &declaration = static_cast<const ast_struct_decl &>(*owner->defining_node);
      std::map<std::string, std::string> substitutions;
      for (std::size_t i = 0; i < declaration.generic_params.size() && i < e.type_args.size(); ++i)
        substitutions[declaration.generic_params[i].name] = e.type_args[i];
      bool dynamic_fields = false;
      for (const auto &field : declaration.fields)
        dynamic_fields = dynamic_fields ||
            type_requires_dynamic_initialization(instantiate_generic_type(field.type_name, substitutions));
      if (dynamic_fields) {
        std::string result = type;
        if (!e.type_args.empty()) {
          result += "<";
          for (std::size_t i = 0; i < e.type_args.size(); ++i) {
            if (i) result += ", ";
            result += e.type_args[i];
          }
          result += ">";
        }
        if (declaration.fields.size() != e.args.size()) {
          add_error(e.line, "Struct '" + type + "' requires one initialized value for each of its " +
              std::to_string(declaration.fields.size()) + " fields");
          e.rejected_dynamic_operation = "Incomplete struct construction containing anything";
        } else for (std::size_t i = 0; i < e.args.size(); ++i) {
          const auto expected = resolve_type(instantiate_generic_type(declaration.fields[i].type_name, substitutions));
          if (!check_assignment_type(expected, arg_types[i], e.args[i].get()))
            add_error(e.line, "Struct field '" + declaration.fields[i].name + "' requires '" + expected.name + "'");
        }
        last_expr_type_ = resolve_type(result);
        e.inferred_type = last_expr_type_->name;
        return;
      }
    }
  }

  // Argument labels select positions only after lexical/imported/member
  // resolution has selected the callable. Reorder inferred types with the
  // expressions so generic inference and call-boundary checks see one order.
  const auto order_named_arguments = [&](const callable_parameter_contract &contract) {
    if (e.argument_names.empty()) return true;
    named_arguments_handled = true;
    if (e.argument_names.size() != e.args.size()) {
      add_error(e.line, "Invalid named argument metadata");
      return false;
    }
    const auto folded = [](const std::string &name) {
      std::string key;
      for (unsigned char c : name) {
        if (c == '-' || c == '_') continue;
        key += static_cast<char>(c >= 'A' && c <= 'Z' ? c + ('a' - 'A') : c);
      }
      return key;
    };
    const auto fixed = contract.names.size() - (contract.variadic ? 1U : 0U);
    std::vector<std::optional<std::size_t>> positions(fixed);
    std::vector<std::size_t> tail;
    bool valid = true;
    for (std::size_t index = 0; index < e.argument_names.size(); ++index) {
      const auto &name = e.argument_names[index];
      if (name.empty()) {
        tail.push_back(index);
        continue;
      }
      std::optional<std::size_t> selected;
      for (std::size_t parameter = 0; parameter < fixed; ++parameter) {
        if (folded(contract.names[parameter]) == folded(name)) {
          if (selected) {
            add_error(e.line, "Ambiguous parameter name '" + name + "'");
            valid = false;
            break;
          }
          selected = parameter;
        }
      }
      if (!selected) {
        add_error(e.line, "No parameter named '" + name + "'");
        valid = false;
      } else if (positions[*selected]) {
        add_error(e.line, "Argument '" + name + "' given more than once");
        valid = false;
      } else {
        positions[*selected] = index;
      }
    }
    for (std::size_t index = 0; index < fixed; ++index)
      if (!positions[index]) {
        add_error(e.line, "Missing argument '" + contract.names[index] + "'");
        valid = false;
      }
    if (!tail.empty() && !contract.variadic) {
      add_error(e.line, "A 'more' argument tail requires a variadic callable");
      valid = false;
    }
    if (!valid) return false;
    std::vector<ast_expr_ptr> ordered;
    std::vector<type_info> ordered_types;
    std::vector<std::string> ordered_names;
    const auto append = [&](std::size_t index) {
      ordered.push_back(e.args[index]);
      ordered_types.push_back(arg_types[index]);
      ordered_names.push_back(e.argument_names[index]);
    };
    for (const auto position : positions) append(*position);
    for (const auto index : tail) append(index);
    e.args = std::move(ordered);
    arg_types = std::move(ordered_types);
    e.argument_names = std::move(ordered_names);
    return true;
  };

  const auto unannotated_return_type = [&](const symbol &callee) {
    // An omitted return annotation on an actual Ny declaration is void,
    // exactly as in NIL lowering. Only unresolved external metadata is any.
    return callee.defining_node &&
                   callee.defining_node->kind == ast_node_kind::function_decl_node
               ? type_void : type_any;
  };

  // Default-parameter expressions are retained by the parser, but the NIL
  // calling convention does not yet carry enough information to evaluate an
  // omitted argument safely. Validate source calls against the arguments that
  // are actually lowered so malformed calls fail at compile time instead of
  // underflowing (or leaking values on) the interpreter operand stack.
  auto validate_call_arity = [&](const symbol &callee, std::size_t provided,
                                 const std::string &display_name) {
    if (!callee.defining_node ||
        callee.defining_node->kind != ast_node_kind::function_decl_node) {
      return;
    }

    const auto &params = callee.params;
    const bool variadic = !params.empty() && params.back().is_variadic;
    const std::size_t required = variadic ? params.size() - 1 : params.size();
    const bool valid = variadic ? provided >= required : provided == required;
    if (valid) {
      return;
    }

    bool omitted_default = false;
    if (provided < params.size()) {
      for (std::size_t i = provided; i < params.size(); ++i) {
        if (params[i].default_value.has_value()) {
          omitted_default = true;
          break;
        }
      }
    }

    if (omitted_default) {
      add_error(e.line, "Default arguments are not lowered yet for function '" +
                            display_name + "'; provide all " +
                            std::to_string(params.size()) + " arguments");
    } else if (variadic) {
      add_error(e.line, "Function '" + display_name + "' expects at least " +
                            std::to_string(required) + " arguments, got " +
                            std::to_string(provided));
    } else {
      add_error(e.line, "Function '" + display_name + "' expects " +
                            std::to_string(params.size()) + " arguments, got " +
                            std::to_string(provided));
    }
  };

  auto apply_argument_array_context =
      [&](const symbol &callee,
          const std::map<std::string, std::string> &substitutions,
          std::size_t parameter_offset = 0) {
        record_scalar_text_call(e, callee, substitutions);
        const bool variadic = !callee.params.empty() && callee.params.back().is_variadic;
        for (std::size_t i = 0; i < e.args.size(); ++i) {
          std::size_t parameter_index = i + parameter_offset;
          if (parameter_index >= callee.params.size()) {
            if (!variadic) break; // The arity diagnostic owns extra fixed arguments.
            parameter_index = callee.params.size() - 1;
          }
          const auto &parameter = callee.params[parameter_index];
          if (!parameter.type_name) continue;
          auto expected = resolve_type(instantiate_generic_type(*parameter.type_name, substitutions));
          if (parameter.is_ref) {
            if (!e.args[i] || e.args[i]->kind != ast_node_kind::ref_expr_node)
              add_error(e.line, "Reference parameter '" + parameter.name +
                  "' requires an explicit reference to a mutable local binding");
            else check_binding_reference_argument(static_cast<ast_ref_expr &>(*e.args[i]), expected);
            continue;
          }
          // Variadic parameters are represented as array<T> in the body, but
          // every source argument in their tail must satisfy the element type.
          if (parameter.is_variadic) {
            const auto array = parse_generic_type_string(expected.name);
            if (array.base_name != "array" || array.type_args.size() != 1) continue;
            expected = resolve_type(array.type_args.front());
          }
          const auto actual = resolve_type(arg_types[i].name);
          const bool tuple_boundary = type_contains_tuple(expected.name) ||
              type_contains_tuple(actual.name);
          const bool class_boundary = type_contains_class(expected.name) ||
              type_contains_class(actual.name);
          // Existing ordinary scalar parameter boundaries support integer
          // widths and integer-to-floating conversion. Never extend that to
          // floating-to-integer, text, pointers, or aggregate handles.
          const auto integer = [](const std::string &name) {
            return name == "i32" || name == "i64" || name == "u8";
          };
          const bool scalar_conversion = !tuple_boundary && !class_boundary &&
              integer(actual.name) && (integer(expected.name) || expected.name == "f64");
          if (!scalar_conversion &&
              !check_assignment_type(expected, actual, e.args[i].get())) {
            add_error(e.line, "Function '" + callee.name + "' argument " +
                std::to_string(i + 1) + " has incompatible " +
                (tuple_boundary ? "tuple storage type" : class_boundary ? "class type" : "type") +
                ". Expected '" + expected.name + "', got '" + actual.name + "'");
            if (tuple_boundary)
              e.rejected_tuple_operation = "Function argument has incompatible tuple storage type";
          } else if (e.args[i] && e.args[i]->kind == ast_node_kind::array_literal_expr_node &&
                     e.args[i]->inferred_type) {
            arg_types[i] = resolve_type(*e.args[i]->inferred_type);
          }
        }
        for (std::size_t argument_index = 0;
             argument_index < e.args.size() &&
             argument_index + parameter_offset < callee.params.size();
             ++argument_index) {
          auto &argument = e.args[argument_index];
          if (!argument ||
              argument->kind != ast_node_kind::array_literal_expr_node)
            continue;
          auto &array = static_cast<ast_array_literal_expr &>(*argument);
          if (!array.elements.empty())
            continue;

          const auto &parameter =
              callee.params[argument_index + parameter_offset];
          if (!parameter.type_name)
            continue;
          const std::string expected_type =
              instantiate_generic_type(*parameter.type_name, substitutions);
          const auto context = parse_generic_type_string(expected_type);
          if (context.base_name != "array" || context.type_args.size() != 1 ||
              context.type_args[0] == "any" ||
              context.type_args[0] == "<unknown>") {
            continue;
          }

          bool has_unresolved_generic = false;
          for (const auto &generic : callee.generic_params) {
            if (context.type_args[0] == generic.name) {
              has_unresolved_generic = true;
              break;
            }
          }
          if (has_unresolved_generic)
            continue;

          const std::string resolved_type = resolve_type(expected_type).name;
          argument->inferred_type = resolved_type;
          arg_types[argument_index] = type_info{resolved_type, false};
        }
      };

  if (e.callee && e.callee->kind == ast_node_kind::member_access_expr_node) {
    auto &member = static_cast<ast_member_access_expr &>(*e.callee);
    const symbol *receiver = member.object && member.object->inferred_type
        ? resolve_class_symbol(*member.object->inferred_type) : nullptr;
    if (receiver) {
      const auto selected = resolve_class_member(*receiver, member.member_name, e.line);
      // A member the class declaration does not know may still be an
      // EXTENSION, which registers exactly as a record's impl method does.
      // Falling through to ordinary method resolution is what lets a class
      // be extended at all; rejecting here made 'X begin extension' on a
      // class fail even inside the book that declared it.
      if (selected.method) {
        const auto &method = *selected.method;
        bool type_receiver = false;
        if (member.object->kind == ast_node_kind::identifier_expr_node) {
          const auto &id = static_cast<const ast_identifier_expr &>(*member.object);
          const symbol *binding = symbols_.lookup_non_global(id.name);
          if (!binding) binding = symbols_.lookup(resolve_type(id.name).name);
          type_receiver = binding && binding->kind == symbol_kind::type_symbol;
        }
        if (type_receiver || method.params.empty() || method.params.front().name != "self")
          add_error(e.line, "Class instance method requires a value receiver and an explicit first self parameter");
        if (!method.generic_params.empty() || !e.type_args.empty() || !receiver->generic_params.empty())
          add_error(e.line, "Generic class method execution is not supported");
        if (std::any_of(method.params.begin(), method.params.end(),
                       [](const ast_param &parameter) { return parameter.is_variadic; }))
          add_error(e.line, "Variadic class method execution is not supported");
        if (!method.is_public() && current_class_name_ != selected.owner->name)
          add_error(e.line, "Class method '" + selected.owner->name + "::" + method.name + "' is private");
        const std::map<std::string, std::string> substitutions{
            {"Self", selected.owner->name}};
        symbol callable(method.name, symbol_kind::function_symbol,
            const_cast<ast_function_decl *>(&method), method.return_type, false,
            method.get_visibility(), selected.owner->module, method.generic_params, method.params);
        capture_signature(e, callable, 1, signature_eligible &&
                          (method.is_public() || current_class_name_ == selected.owner->name));
        if (!order_named_arguments(callable_parameters(method.params, 1))) return;
        validate_call_arity(callable, e.args.size() + 1, receiver->name + "." + method.name);
        apply_argument_array_context(callable, substitutions, 1);
        if (!method.params.empty()) {
          const auto self_type = instantiate_generic_type(
              method.params.front().type_name.value_or("Self"),
              {{"Self", receiver->name}, {selected.owner->name, receiver->name}});
          if (resolve_type(self_type).name != *member.object->inferred_type)
            add_error(e.line, "Class method receiver type mismatch; use its exact concrete class/reference type");
        }
        for (size_t i = 0; i < e.args.size() && i + 1 < method.params.size(); ++i) {
          const auto expected = resolve_type(instantiate_generic_type(
              method.params[i + 1].type_name.value_or("any"), substitutions));
          e.class_argument_types.push_back(expected.name);
          if (!check_assignment_type(expected, arg_types[i], e.args[i].get()))
            add_error(e.line, "Class method '" + method.name + "' argument " +
                                  std::to_string(i + 1) + " has incompatible type");
        }
        const auto result = instantiate_generic_type(method.return_type.value_or("void"), substitutions);
        e.concrete_class_receiver = receiver->name;
        e.class_method_owner = selected.owner->name;
        e.class_virtual_call = class_method_is_virtual(*receiver, method.name);
        e.class_instance_call = true;
        checked_class_calls_.push_back(&e);
        e.inferred_type = resolve_type(result).name;
        member.inferred_type = e.inferred_type;
        last_expr_type_ = resolve_type(result);
        return;
      }
    }
  }

  const bool static_bound_call = bounded_receiver != nullptr;
  if (!static_bound_call && e.callee && e.callee->kind == ast_node_kind::member_access_expr_node) {
    auto &member = static_cast<ast_member_access_expr &>(*e.callee);
    if (member.object && member.object->inferred_type) {
      const auto *type = symbols_.lookup(*member.object->inferred_type);
      if (type && type->kind == symbol_kind::type_symbol && !type->bounds.empty()) {
        bounded_receiver = type;
        bounded_member = &member;
      }
    }
  }
  if (bounded_receiver) {
    const ast_function_decl *selected = nullptr;
    std::map<std::string, std::string> selected_substitutions;
    std::optional<std::string> selected_module;
    std::set<std::pair<const ast_function_decl *, std::string>> seen_methods;
    std::vector<std::string> bounds = bounded_receiver->bounds;
    if (const auto active = active_impl_generic_bounds_.find(bounded_receiver->name);
        active != active_impl_generic_bounds_.end())
      bounds.insert(bounds.end(), active->second.begin(), active->second.end());
    for (const auto &bound : bounds) {
      const symbol *trait_symbol = find_trait(bound);
      if (!trait_symbol) continue;
      const auto &trait = static_cast<const ast_trait_decl &>(*trait_symbol->defining_node);
      const std::string normalized_bound = normalize_trait_type(bound);
      const auto parts = parse_generic_type_string(normalized_bound);
      for (const auto &method : trait.methods) {
        if (method->name != bounded_member->member_name ||
            !seen_methods.emplace(method.get(), normalized_bound).second)
          continue;
        if (selected) {
          add_error(e.line, "Ambiguous associated method '" + bounded_member->member_name +
                                "' across generic trait bounds");
          last_expr_type_ = type_unknown;
          return;
        }
        selected = method.get();
        selected_module = trait_symbol->module;
        selected_substitutions["Self"] = bounded_receiver->name;
        for (const auto &item : trait.associated_types)
          selected_substitutions[item.name] = selected_substitutions["Self::" + item.name] =
              bounded_receiver->name + "::" + item.name;
        for (size_t i = 0; i < trait.generic_params.size(); ++i)
          selected_substitutions[trait.generic_params[i].name] = parts.type_args[i];
      }
    }
    if (!selected) {
      add_error(e.line, "No associated method '" + bounded_member->member_name +
                            "' is declared by the bounds of type parameter '" + bounded_receiver->name + "'");
      last_expr_type_ = type_unknown;
      return;
    }
    const bool instance = !selected->params.empty() && selected->params.front().name == "self";
    if (!instance && !static_bound_call) {
      add_error(e.line, "Associated method '" + selected->name + "' requires a type receiver");
      last_expr_type_ = type_unknown;
      return;
    }
    if (instance && static_bound_call) {
      add_error(e.line, "Instance trait method '" + selected->name +
                            "' requires a value receiver, not a type parameter");
      last_expr_type_ = type_unknown;
      return;
    }
    // A default's abstract self is a bounded binding too. Check it before
    // specialization, even if every implementation overrides this method.
    // Fields and indexed elements retain the existing shared-handle rules.
    if (instance && selected->params.front().is_mut &&
        bounded_member->object->kind == ast_node_kind::identifier_expr_node) {
      const auto &id = static_cast<const ast_identifier_expr &>(*bounded_member->object);
      const auto *binding = symbols_.lookup(id.resolved_global_name.value_or(id.name));
      if (binding && binding->kind == symbol_kind::variable_symbol && !binding->is_mut) {
        requires_feature_check_ = true;
        add_error(e.line, "Trait method '" + selected->name +
                              "' requires a mutable receiver, but '" + id.name + "' is immutable");
        last_expr_type_ = type_unknown;
        return;
      }
    }
    // Method-generic associated dispatch requires an additional specialization
    // contract; reject it rather than dropping type arguments during lowering.
    if (!selected->generic_params.empty() || !e.type_args.empty()) {
      add_error(e.line, "Generic associated methods through trait bounds are not supported");
      last_expr_type_ = type_unknown;
      return;
    }
    symbol method_symbol(selected->name, symbol_kind::function_symbol,
                         const_cast<ast_function_decl *>(selected), selected->return_type,
                         false, selected->get_visibility(), selected_module,
                         selected->generic_params, selected->params);
    const size_t offset = instance ? 1 : 0;
    capture_signature(e, method_symbol, offset, signature_eligible);
    if (!order_named_arguments(callable_parameters(selected->params, offset))) return;
    validate_call_arity(method_symbol, e.args.size() + offset, bounded_receiver->name + "." + selected->name);
    apply_argument_array_context(method_symbol, selected_substitutions, offset);
    const auto caller_module = current_module_;
    current_module_ = selected_module;
    for (size_t i = 0; i < e.args.size() && i + offset < selected->params.size(); ++i) {
      if (!selected->params[i + offset].type_name) continue;
      const std::string expected = normalize_trait_type(*selected->params[i + offset].type_name, selected_substitutions);
      if (!check_assignment_type(type_info{expected, false}, arg_types[i], e.args[i].get()))
        add_error(e.line, "Associated method '" + selected->name + "' argument " +
                              std::to_string(i + 1) + " has incompatible type");
    }
    const std::string result = normalize_trait_type(selected->return_type.value_or("void"), selected_substitutions);
    current_module_ = caller_module;
    bounded_member->object->inferred_type = bounded_receiver->name;
    bounded_member->inferred_type = result;
    e.inferred_type = result;
    if (static_bound_call) e.static_receiver_type = bounded_receiver->name;
    last_expr_type_ = type_info{result, false};
    return;
  }

  // Resolve associated functions on imported, non-generic types before the
  // ordinary object-method path. The receiver is a type, not a runtime value;
  // preserving both its canonical name and the declared return type makes
  // fluent expressions such as `Builder.create().configure()` type-stable.
  if (e.callee && e.type_args.empty() &&
      e.callee->kind == ast_node_kind::member_access_expr_node) {
    auto ma = std::static_pointer_cast<ast_member_access_expr>(e.callee);
    if (ma->object && ma->object->kind == ast_node_kind::identifier_expr_node) {
      auto type_id = std::static_pointer_cast<ast_identifier_expr>(ma->object);
      std::string canonical_type = type_id->name;
      const symbol *type_sym = nullptr;

      if (current_module_) {
        const std::string local_type = *current_module_ + "::" + canonical_type;
        if (const symbol *candidate = symbols_.lookup(local_type)) {
          canonical_type = local_type;
          type_sym = candidate;
        }
      }
      if (!type_sym) {
        if (auto imported = resolve_type_name_with_imports(type_id->name)) {
          if (const symbol *candidate = symbols_.lookup(*imported)) {
            canonical_type = *imported;
            type_sym = candidate;
          }
        }
      }
      if (!type_sym) {
        const symbol *candidate = symbols_.lookup(type_id->name);
        if (candidate && (!current_module_ || !candidate->module ||
                          *candidate->module == *current_module_)) {
          type_sym = candidate;
          canonical_type = candidate->name;
        }
      }

      if (type_sym && type_sym->kind == symbol_kind::type_symbol &&
          type_sym->generic_params.empty()) {
        bool is_enum_variant = false;
        if (type_sym->defining_node &&
            type_sym->defining_node->kind == ast_node_kind::enum_decl_node) {
          const auto &enum_decl =
              static_cast<const ast_enum_decl &>(*type_sym->defining_node);
          for (const auto &variant : enum_decl.variants) {
            if (variant.name == ma->member_name) {
              is_enum_variant = true;
              break;
            }
          }
        }

        if (!is_enum_variant) {
          const symbol *method_sym = nullptr;
          auto member = type_sym->members.find(ma->member_name);
          if (member != type_sym->members.end())
            method_sym = &member->second;
          if (!method_sym)
            method_sym =
                symbols_.lookup(canonical_type + "__" + ma->member_name);

          if (method_sym && method_sym->kind == symbol_kind::function_symbol) {
            if (!is_symbol_visible(method_sym, current_module_.value_or(""))) {
              add_error(e.line, "Method '" + canonical_type + "." + ma->member_name +
                  "' is private to module '" + method_sym->module.value_or("<unknown>") + "'");
              last_expr_type_ = type_unknown;
              return;
            }
            capture_signature(e, *method_sym, 0, signature_eligible);
            if (!order_named_arguments(callable_parameters(method_sym->params))) return;
            validate_call_arity(*method_sym, e.args.size(),
                                type_id->name + "." + ma->member_name);
            apply_argument_array_context(*method_sym, {});
            ma->object->inferred_type = canonical_type;
            if (method_sym->type_name)
              last_expr_type_ = resolve_type(*method_sym->type_name);
            else
              last_expr_type_ = unannotated_return_type(*method_sym);
            ma->inferred_type = last_expr_type_->name;
            e.inferred_type = last_expr_type_->name;
            return;
          }
        }
      }
    }
  }

  // `Type<T>.factory()` keeps the explicit type arguments on the call node,
  // while the member-access object is just the identifier `Type`.  Treat that
  // spelling as static generic dispatch before the ordinary object-method
  // path.  Without this, an imported generic type has no value type of its own,
  // so `Type` degrades to `any`, the factory result becomes `any`, and the next
  // call is lowered as `any__method` even though the source supplied T.
  if (e.callee && !e.type_args.empty() &&
      e.callee->kind == ast_node_kind::member_access_expr_node) {
    auto ma = std::static_pointer_cast<ast_member_access_expr>(e.callee);
    if (ma->object && ma->object->kind == ast_node_kind::identifier_expr_node) {
      auto type_id = std::static_pointer_cast<ast_identifier_expr>(ma->object);
      std::string canonical_type = type_id->name;
      const symbol *type_sym = symbols_.lookup(canonical_type);

      // A same-spelled type from another module is not in scope unless it was
      // imported by the module containing this call.
      if (type_sym && current_module_ && type_sym->module &&
          *type_sym->module != *current_module_) {
        type_sym = nullptr;
      }
      // Prefer the imported declaration over parser-created unqualified type
      // placeholders.  Those placeholders intentionally have no owner or
      // generic contract and cannot describe `Type<T>`.
      if (auto imported = resolve_type_name_with_imports(canonical_type)) {
        if (const symbol *candidate = symbols_.lookup(*imported)) {
          canonical_type = *imported;
          type_sym = candidate;
        }
      }
      if (!type_sym && current_module_) {
        std::string local_type = *current_module_ + "::" + canonical_type;
        if (const symbol *candidate = symbols_.lookup(local_type)) {
          canonical_type = std::move(local_type);
          type_sym = candidate;
        }
      }

      if (type_sym && type_sym->kind == symbol_kind::type_symbol &&
          !type_sym->generic_params.empty()) {
        const symbol *method_sym = nullptr;
        auto member = type_sym->members.find(ma->member_name);
        if (member != type_sym->members.end()) {
          method_sym = &member->second;
        }

        // Impl methods are predeclared before bodies are checked, but the
        // type-member table may not be populated until a later declaration in
        // the combined module.  Use that predeclaration for order-independent
        // checking of imported source.
        if (!method_sym) {
          method_sym = symbols_.lookup(canonical_type + "__" + ma->member_name);
        }
        if (!method_sym) {
          auto parts = parse_generic_type_string(canonical_type);
          method_sym =
              symbols_.lookup(parts.base_name + "__" + ma->member_name);
        }

        if (ny::is_debug_enabled()) {
          ny::diag_debug("[type_checker] static generic call " + type_id->name +
                         "<...>." + ma->member_name +
                         " resolved_type=" + canonical_type + " type_params=" +
                         std::to_string(type_sym->generic_params.size()) +
                         " method=" + (method_sym ? "found" : "missing"));
        }

        if (method_sym && method_sym->kind == symbol_kind::function_symbol) {
          if (!is_symbol_visible(method_sym, current_module_.value_or(""))) {
            add_error(e.line, "Method '" + canonical_type + "." + ma->member_name +
                "' is private to module '" + method_sym->module.value_or("<unknown>") + "'");
            last_expr_type_ = type_unknown;
            return;
          }
          capture_signature(e, *method_sym, 0, signature_eligible);
          if (!order_named_arguments(callable_parameters(method_sym->params))) return;
          validate_call_arity(*method_sym, e.args.size(),
                              type_id->name + "." + ma->member_name);
          validate_generic_args(type_sym->generic_params, e.type_args, e.line);

          std::map<std::string, std::string> substitutions;
          for (size_t i = 0;
               i < type_sym->generic_params.size() && i < e.type_args.size();
               ++i) {
            substitutions[type_sym->generic_params[i].name] = e.type_args[i];
          }
          apply_argument_array_context(*method_sym, substitutions);

          std::string receiver_type = canonical_type + "<";
          for (size_t i = 0; i < e.type_args.size(); ++i) {
            if (i > 0)
              receiver_type += ", ";
            receiver_type += e.type_args[i];
          }
          receiver_type += ">";
          ma->object->inferred_type = receiver_type;

          if (method_sym->type_name) {
            std::string return_type =
                instantiate_generic_type(*method_sym->type_name, substitutions);
            last_expr_type_ = resolve_type(return_type);
          } else {
            last_expr_type_ = unannotated_return_type(*method_sym);
          }
          ma->inferred_type = last_expr_type_.value_or(type_any).name;
          e.inferred_type = last_expr_type_.value_or(type_any).name;
          return;
        }
      }
    }
  }

  /* fprintf(stderr, "[type_checker] Pre-Callee Logic Check..\n");
   * fflush(stderr); */
  if (e.callee && e.callee->kind == ast_node_kind::identifier_expr_node) {
    auto id = std::static_pointer_cast<ast_identifier_expr>(e.callee);
    const symbol *parent_type_sym = nullptr;
    const symbol *s = symbols_.lookup(id->resolved_function_name.value_or(id->name));

    // The symbol table retains unqualified aliases for compatibility. Do not
    // let an alias owned by another module outrank the caller's own module or
    // its explicit imports merely because that declaration was registered
    // later in the combined program.
    if (s && !id->resolved_function_name && id->name.find("::") == std::string::npos && current_module_ &&
        s->module && *s->module != *current_module_)
      s = nullptr;

    // Try current-module qualified lookup for module-local function calls.
    // Functions are registered as "module::name" but callers within the same
    // module use bare names (e.g. AI_REGISTRY_MAX(), SCRIPT_CACHE_MAX()).
    if (!s && current_module_) {
      std::string qualified = *current_module_ + "::" + id->name;
      s = symbols_.lookup(qualified);
      if (s) {
        id->name = qualified; // Rewrite for codegen mangling
      }
    }

    // Imported symbols follow lexical and current-module symbols. Rewrite the
    // AST to the selected fully-qualified name so codegen cannot reintroduce
    // an order-dependent unqualified lookup.
    if (!s) {
      if (auto imported_name = resolve_imported_symbol(id->name)) {
        s = symbols_.lookup(*imported_name);
        if (s)
          id->name = *imported_name;
      }
    }

    // Static Dispatch Lookup (e.g. vec::new) - Always attempt this for
    // qualified names, as it allows resolving struct methods even if a global
    // symbol (e.g. mangled or ghost) exists.
    if (!id->resolved_function_name && id->name.find("::") != std::string::npos) {
      auto last_sep = id->name.rfind("::");
      std::string type_part = id->name.substr(0, last_sep);
      std::string method_part = id->name.substr(last_sep + 2);

      type_info ti = resolve_type(type_part);
      if (ti != type_unknown) {
        std::string canonical = ti.name;
        // Parse potential generics off the canonical name info if needed, but
        // resolve_type usually gives string
        auto parts = parse_generic_type_string(canonical);
        const symbol *type_sym = symbols_.lookup(parts.base_name);
        if (!type_sym && current_module_) {
          type_sym = symbols_.lookup(*current_module_ + "::" + parts.base_name);
        }

        if (type_sym) {
          auto it = type_sym->members.find(method_part);
          if (it != type_sym->members.end()) {
            s = &it->second;
            parent_type_sym = type_sym;
            /* std::cerr << "[type_checker] Resolved static dispatch: " <<
             * id->name << " -> " << canonical << "::" << method_part << "\n";
             */
          }
        }
      }
    }

    if (s && (s->kind == symbol_kind::function_symbol ||
              s->kind == symbol_kind::variable_symbol)) {
      semantic_reference_to(*id, id->name, *s);
      capture_signature(e, *s, 0, signature_eligible);
      // Check if it's a direct function symbol
      if (s->kind == symbol_kind::function_symbol) {
        if (!order_named_arguments(callable_parameters(s->params))) return;
        validate_call_arity(*s, e.args.size(), id->name);
        if (s->defining_node && s->defining_node->kind == ast_node_kind::function_decl_node) {
          const auto *target = static_cast<const ast_function_decl *>(s->defining_node);
          if (has_effect_limits_ && proof_owner_)
            effect_callees_[proof_owner_].push_back(target);
          if (target->has_contract()) {
            auto exact = function_declaration_names_.find(target);
            if (exact == function_declaration_names_.end() || id->resolved_function_name != exact->second) {
              add_error(e.line, "Contracted call needs an exact free function target");
            } else {
              const auto [edge, inserted] = proof_calls_.emplace(
                  &e, proof_call{target, diagnostic_source_file_, false, proof_owner_});
              if (edge->second.target != target)
                add_error(e.line, "Contracted call has inconsistent targets");
              if (inserted && !target->preconditions.empty()) partial_calls_.push_back(&e);
            }
          }
        }
        std::map<std::string, std::string> substitutions;

        const auto generic_inference_errors = diagnostics_.size();

        // Check trait bounds on explicit type arguments, or infer function
        // generics structurally from parameter/argument type pairs. Inference
        // must descend through containers (`array<T>` with `array<u8>`) rather
        // than only matching a parameter whose entire type is `T`.
        if (!e.type_args.empty()) {
          const std::vector<ast_generic_param> *params = &s->generic_params;
          // If the function is not generic but its parent is (for example,
          // vec<T>::new), use the parent's parameters.
          if (params->empty() && parent_type_sym) {
            params = &parent_type_sym->generic_params;
          }

          if (!params->empty()) {
            validate_generic_args(*params, e.type_args, e.line);
            for (size_t i = 0; i < params->size() && i < e.type_args.size();
                 ++i) {
              substitutions[(*params)[i].name] = e.type_args[i];
            }
          } else {
            add_error(e.line,
                      "Function '" + id->name +
                          "' is not generic but type arguments were provided");
          }
        } else if (!s->generic_params.empty()) {
          std::unordered_set<std::string> generic_names;
          for (const auto &generic : s->generic_params)
            generic_names.insert(generic.name);

          auto lookup_inference_type_symbol =
              [&](const std::string &base_name) -> const symbol * {
            if (base_name.find("::") != std::string::npos) {
              const symbol *qualified = symbols_.lookup(base_name);
              return qualified && qualified->kind == symbol_kind::type_symbol
                         ? qualified
                         : nullptr;
            }

            if (current_module_) {
              if (const symbol *local =
                      symbols_.lookup(*current_module_ + "::" + base_name)) {
                if (local->kind == symbol_kind::type_symbol)
                  return local;
              }
            }
            if (auto imported = resolve_type_name_with_imports(base_name)) {
              if (const symbol *candidate = symbols_.lookup(*imported)) {
                if (candidate->kind == symbol_kind::type_symbol)
                  return candidate;
              }
            }

            const symbol *unqualified = symbols_.lookup(base_name);
            if (!unqualified || unqualified->kind != symbol_kind::type_symbol)
              return nullptr;
            if (current_module_ && unqualified->module &&
                *unqualified->module != *current_module_)
              return nullptr;
            return unqualified;
          };

          auto expand_inference_alias =
              [&](const std::string &type_name) -> std::optional<std::string> {
            const auto parsed = parse_generic_type_string(type_name);
            const symbol *type_symbol =
                lookup_inference_type_symbol(parsed.base_name);
            if (!type_symbol || !type_symbol->type_name)
              return std::nullopt;
            if (type_symbol->defining_node &&
                type_symbol->defining_node->kind !=
                    ast_node_kind::type_alias_decl_node)
              return std::nullopt;

            if (type_symbol->generic_params.empty()) {
              if (!parsed.type_args.empty())
                return std::nullopt;
              return *type_symbol->type_name;
            }
            if (parsed.type_args.size() != type_symbol->generic_params.size())
              return std::nullopt;

            std::map<std::string, std::string> alias_substitutions;
            for (std::size_t index = 0; index < parsed.type_args.size();
                 ++index) {
              alias_substitutions[type_symbol->generic_params[index].name] =
                  parsed.type_args[index];
            }
            return instantiate_generic_type(*type_symbol->type_name,
                                            alias_substitutions);
          };

          std::function<std::string(const std::string &, std::size_t)>
              normalize_inference_type;
          normalize_inference_type = [&](const std::string &type_name,
                                         std::size_t depth) {
            if (depth >= 32)
              return type_name;
            if (const auto alias = expand_inference_alias(type_name)) {
              if (*alias != type_name)
                return normalize_inference_type(*alias, depth + 1);
            }

            const auto parsed = parse_generic_type_string(type_name);
            if (parsed.type_args.empty())
              return resolve_type(type_name).name;

            std::string normalized_base = resolve_type(parsed.base_name).name;
            std::string normalized = normalized_base + "<";
            for (std::size_t index = 0; index < parsed.type_args.size();
                 ++index) {
              if (index != 0)
                normalized += ", ";
              normalized +=
                  normalize_inference_type(parsed.type_args[index], depth + 1);
            }
            normalized += ">";
            return normalized;
          };

          std::unordered_set<std::string> conflicting_generics;
          std::function<void(const std::string &, const std::string &)>
              infer_type_arguments;
          infer_type_arguments = [&](const std::string &parameter_type,
                                     const std::string &argument_type) {
            const auto raw_parameter =
                parse_generic_type_string(parameter_type);
            if (raw_parameter.type_args.empty() &&
                generic_names.count(raw_parameter.base_name) != 0) {
              if (argument_type == "any" || argument_type == "<unknown>")
                return;

              const std::string inferred =
                  normalize_inference_type(argument_type, 0);
              const auto existing = substitutions.find(raw_parameter.base_name);
              if (existing == substitutions.end()) {
                substitutions.emplace(raw_parameter.base_name, inferred);
              } else if (normalize_inference_type(existing->second, 0) !=
                             inferred &&
                         conflicting_generics.insert(raw_parameter.base_name)
                             .second) {
                add_error(e.line,
                          "Conflicting types inferred for generic parameter '" +
                              raw_parameter.base_name + "' in function '" +
                              id->name + "': '" + existing->second + "' and '" +
                              inferred + "'");
              }
              return;
            }

            const auto parameter = parse_generic_type_string(
                normalize_inference_type(parameter_type, 0));
            if (parameter.type_args.empty())
              return;

            const auto argument = parse_generic_type_string(
                normalize_inference_type(argument_type, 0));
            if (parameter.base_name != argument.base_name ||
                parameter.type_args.size() != argument.type_args.size())
              return;

            for (std::size_t index = 0; index < parameter.type_args.size();
                 ++index) {
              infer_type_arguments(parameter.type_args[index],
                                   argument.type_args[index]);
            }
          };

          for (std::size_t index = 0;
               index < s->params.size() && index < arg_types.size(); ++index) {
            if (s->params[index].type_name) {
              infer_type_arguments(*s->params[index].type_name,
                                   arg_types[index].name);
            }
          }

          std::vector<std::string> inferred_type_args;
          inferred_type_args.reserve(s->generic_params.size());
          for (const auto &generic : s->generic_params) {
            const auto inferred = substitutions.find(generic.name);
            if (inferred == substitutions.end()) {
              add_error(e.line, "Could not infer generic type '" +
                                    generic.name + "' for function '" +
                                    id->name + "'");
              continue;
            }
            inferred_type_args.push_back(inferred->second);
          }

          if (inferred_type_args.size() == s->generic_params.size()) {
            validate_generic_args(s->generic_params, inferred_type_args,
                                  e.line);
            e.type_args = std::move(inferred_type_args);
          }
        }

        if (diagnostics_.size() == generic_inference_errors)
          apply_argument_array_context(*s, substitutions);

        if (s->type_name) {
          if (!substitutions.empty()) {
            std::string instantiated_ret =
                instantiate_generic_type(*s->type_name, substitutions);
            last_expr_type_ = resolve_type(instantiated_ret);
          } else {
            last_expr_type_ = resolve_type(*s->type_name);
          }
        } else {
          last_expr_type_ = unannotated_return_type(*s);
        }
      } else {
        // It's a variable or parameter with function type
        if (!e.argument_names.empty() && s->checked_callable_parameters &&
            s->checked_callable_parameters->variadic) {
          named_arguments_handled = true;
          add_error(e.line, "Named variadic callback calls are not supported; "
                            "call the declared variadic paragraph directly");
          return;
        }
        if (s->checked_callable_parameters &&
            !order_named_arguments(*s->checked_callable_parameters)) return;
        const auto signature = s->type_name
            ? parse_callable_signature(*s->type_name) : std::nullopt;
        if (signature) {
          if (signature->first.size() != e.args.size())
            add_error(e.line, "Function value '" + id->name + "' expects " +
                std::to_string(signature->first.size()) + " arguments, got " +
                std::to_string(e.args.size()));
          if (!e.type_args.empty())
            add_error(e.line, "Function values do not accept type arguments");
          std::vector<ast_param> parameters;
          for (const auto &type : signature->first) {
            ast_param parameter;
            parameter.type_name = type;
            parameters.push_back(std::move(parameter));
          }
          symbol callable(id->name, symbol_kind::function_symbol, nullptr,
              signature->second, false, visibility_kind::visibility_private,
              s->module, {}, parameters);
          apply_argument_array_context(callable, {});
          last_expr_type_ = resolve_type(signature->second);
        } else {
          // Legacy indirect NIL calls can resolve a text slot as a function
          // name. Without a callable signature there is no static target or
          // opportunity to enforce its input domain.
          if (has_preconditions_ || has_array_contracts_)
            add_error(e.line, "Calling a variable without a function type cannot prove preconditions or array types");
          last_expr_type_ = type_any;
        }
      }
    } else {
      last_expr_type_ = type_any;
    }
  } else if (e.callee &&
             e.callee->kind == ast_node_kind::member_access_expr_node) {
    // Logic for method calls: resolve return type of method.
    // This is complicated because we need to know the type of the OBJECT,
    // then lookup the method in that type's impl methods,
    // then get the return type.

    auto ma = std::static_pointer_cast<ast_member_access_expr>(e.callee);

    if (ma->object && ma->object->inferred_type) {
      std::string type_name = *ma->object->inferred_type;
      std::string method_name = ma->member_name;

      // Built-in array.push has no declaration symbol to supply a parameter
      // contract. Validate it before the heuristic member-return fallback:
      // otherwise array<f64>.push(i32) and array<text>.push(i32) silently
      // produce runtime stores with the wrong physical element type.
      const auto builtin_receiver =
          parse_generic_type_string(resolve_type(type_name).name);
      const auto builtin_arity = [&](std::size_t count) {
        if (e.args.size() != count)
          add_error(e.line, "Built-in '" + builtin_receiver.base_name + "." +
              method_name + "' expects " + std::to_string(count) +
              " arguments, got " + std::to_string(e.args.size()));
        if (!e.type_args.empty())
          add_error(e.line, "Built-in '" + builtin_receiver.base_name + "." +
              method_name + "' does not accept type arguments");
      };
      const bool builtin_array = builtin_receiver.base_name == "array";
      const bool builtin_text = builtin_receiver.base_name == "String" ||
                                builtin_receiver.base_name == "text";
      if ((builtin_array || builtin_text) &&
          (method_name == "len" || method_name == "length")) {
        builtin_arity(0);
        last_expr_type_ = type_i32;
        ma->inferred_type = last_expr_type_->name;
        e.inferred_type = last_expr_type_->name;
        return;
      }
      if (builtin_array && (method_name == "capacity" || method_name == "reserve")) {
        builtin_arity(method_name == "capacity" ? 0 : 1);
        if (method_name == "reserve" && !arg_types.empty()) {
          const auto capacity = resolve_type(arg_types.front().name).name;
          if (capacity != "i32" && capacity != "i64" && capacity != "u8")
            add_error(e.line, "Array.reserve capacity must be an integer, got '" + capacity + "'");
        }
        last_expr_type_ = method_name == "capacity" ? type_i32 : type_void;
        ma->inferred_type = last_expr_type_->name;
        e.inferred_type = last_expr_type_->name;
        return;
      }
      if (builtin_array && (method_name == "get" || method_name == "set")) {
        builtin_arity(method_name == "get" ? 1 : 2);
        if (!arg_types.empty()) {
          const auto index = resolve_type(arg_types.front().name).name;
          if (index != "i32" && index != "i64" && index != "u8" &&
              index != "any" && index != "<unknown>")
            add_error(e.line, "Array." + method_name + " index must be an integer, got '" + index + "'");
        }
        auto element = builtin_receiver.type_args.size() == 1
            ? resolve_type(builtin_receiver.type_args.front()) : type_any;
        if (method_name == "set" && e.args.size() == 2) {
          const auto actual = resolve_type(arg_types[1].name);
          const bool integer = actual.name == "i32" || actual.name == "i64" ||
                               actual.name == "u8" || actual.name == "bool";
          const bool storage_conversion = integer &&
              (element.name == "u8" || element.name == "bool");
          if (!storage_conversion &&
              !check_assignment_type(element, actual, e.args[1].get()))
            add_error(e.line, "Array.set element type mismatch. Expected '" +
                element.name + "', got '" + actual.name + "'");
        }
        last_expr_type_ = method_name == "get" ? element : type_void;
        ma->inferred_type = last_expr_type_->name;
        e.inferred_type = last_expr_type_->name;
        return;
      }
      // This runtime member has no source declaration, but its label contract
      // is public in nil.std.text and reflection's Matrix implementation.
      // Preserve that contract without pretending arbitrary heuristic members
      // have parameter names or falling back to source-order arguments.
      if ((builtin_receiver.base_name == "String" ||
           builtin_receiver.base_name == "text") && method_name == "substr") {
        if (!order_named_arguments({{"start", "length"}, false})) return;
      }
      if (builtin_receiver.base_name == "array" && method_name == "push") {
        const bool tuple_storage = builtin_receiver.type_args.size() == 1 &&
            type_contains_tuple(builtin_receiver.type_args.front());
        const auto before = diagnostics_.size();
        if (e.args.size() != 1) {
          add_error(e.line, "Array.push expects 1 argument, got " +
                                std::to_string(e.args.size()));
        } else if (builtin_receiver.type_args.size() == 1) {
          const type_info expected = resolve_type(builtin_receiver.type_args[0]);
          const type_info actual = resolve_type(arg_types.front().name);
          // Match indexed-storage conversion: integer words may canonicalize
          // into u8/bool, but f64 and text require their actual element kind.
          const auto integer_storage_value = [](const std::string &name) {
            return name == "i8" || name == "i16" || name == "i32" ||
                   name == "i64" || name == "u8" || name == "u16" ||
                   name == "u32" || name == "u64" || name == "isize" ||
                   name == "usize" || name == "bool";
          };
          const bool storage_conversion =
              (expected.name == "u8" || expected.name == "bool") &&
              integer_storage_value(actual.name);
          const bool compatible = check_assignment_type(expected, actual, e.args.front().get());
          if (!storage_conversion && !compatible) {
            add_error(e.line, "Array.push element type mismatch. Expected '" +
                                  expected.name + "', got '" + actual.name + "'");
          }
        }
        if (!e.type_args.empty())
          add_error(e.line, "Array.push does not accept method type arguments");
        if (tuple_storage && diagnostics_.size() != before)
          e.rejected_tuple_operation = "Invalid tuple array push: element schema and argument contract must match";
        last_expr_type_ = type_void;
        ma->inferred_type = type_void.name;
        e.inferred_type = type_void.name;
        return;
      }

      // Lookup impl method
      // We need access to code_generator or symbol_table method lookup.
      // symbols_ has 'lookup_impl_method'?
      // Actually, type_checker doesn't have easy access to impl methods...
      // They are stored in 'function_decls_' in codegen, or in AST
      // 'impl_decl_node'. Symbol table might NOT have them indexed by type!
      // BUT, 'impl' methods add functions to the symbol table?
      // Usually as 'type__method' or just inside the module?
      // If 'math::vector::vec3', methods are inside 'math::vector' module.
      // But with mangled names? No.
      // If 'impl vec3', methods are added to current scope.
      // Inside 'math::vector', 'sub' is a function 'math::vector::sub'? No.
      // Accessing 'vec3::new' works (static).

      // If 'sub' is defined as 'pub function sub', it's a symbol in
      // 'math::vector'. So we should lookup 'math::vector::vec3' (struct)
      // members? No, methods are separate. But they are usually named
      // 'Type::method' in symbols?

      // Try looking up 'type_name + "::" + method_name' or 'type_name + "__" +
      // method_name'. Impl visitor registers methods as
      // 'TargetType__MethodName' (double underscore).

      const symbol *s = nullptr;

      // Try looking up via type members first (robust against mangling
      // mismatch)
      auto type_parts = parse_generic_type_string(type_name);
      const symbol *type_sym = symbols_.lookup(type_parts.base_name);
      if (type_sym && type_sym->kind == symbol_kind::type_symbol) {
        auto it = type_sym->members.find(method_name);
        if (it != type_sym->members.end()) {
          s = &it->second;
          // std::cerr << "[CHECK_CALL] Found via members: " << method_name <<
          // "\n";
        }
      }

      std::string qualified_method = type_name + "::" + method_name;
      if (!s)
        s = symbols_.lookup(qualified_method);

      if (!s) {
        /* std::cerr << "[CHECK_CALL] '" << qualified_method << "' NOT FOUND.
         * Trying fallback..." << std::endl; */
        // Try with double underscore (how impl methods are often registered in
        // symbol table keys) Strip generics from type_name for mangled lookup
        auto type_parts = parse_generic_type_string(type_name);
        std::string mangled_method = type_parts.base_name + "__" + method_name;
        /* std::cerr << "[CHECK_CALL] Lookup mangled: '" << mangled_method << "'
         * BaseName='" << type_parts.base_name << "'\n"; */
        s = symbols_.lookup(mangled_method);
        /* if (s) std::cerr << "[CHECK_CALL] Found via mangled: " <<
         * mangled_method << std::endl; */
      } else {
        /* std::cerr << "[CHECK_CALL] Found method: " << qualified_method <<
         * std::endl; */
      }

      if (!s) {
        // Try resolving type alias?
        type_info t = resolve_type(type_name);
        /* std::cerr << "[CHECK_CALL] Resolved type '" << type_name << "' -> '"
         * << t.name << "'" << std::endl; */

        qualified_method = t.name + "::" + method_name;
        s = symbols_.lookup(qualified_method);

        if (!s) {
          /* std::cerr << "[CHECK_CALL] '" << qualified_method << "' NOT FOUND.
           * Trying mangled alias..." << std::endl; */
          auto type_parts = parse_generic_type_string(t.name);
          std::string mangled_method =
              type_parts.base_name + "__" + method_name;
          s = symbols_.lookup(mangled_method);
          /* if (s) std::cerr << "[CHECK_CALL] Found via mangled alias: " <<
           * mangled_method << std::endl; */
        }
      }

      if (s && s->kind == symbol_kind::function_symbol) {
        const bool has_receiver_parameter =
            !s->params.empty() && s->params.front().name == "self";
        capture_signature(e, *s, has_receiver_parameter ? 1U : 0U, signature_eligible);
        if (!order_named_arguments(callable_parameters(
                s->params, has_receiver_parameter ? 1U : 0U))) return;
        validate_call_arity(*s,
                            e.args.size() + (has_receiver_parameter ? 1U : 0U),
                            type_name + "." + method_name);
        // Found it! Resolve return type with generic substitutions.
        std::map<std::string, std::string> substitutions;

        // 1. Map type generics from the object type (for instance calls)
        auto obj_type_parts = parse_generic_type_string(type_name);
        // We need the base type symbol to know generic param names
        const symbol *base_sym = symbols_.lookup(obj_type_parts.base_name);
        if (!base_sym || !base_sym->defining_node) {
          if (auto imported = resolve_type_name_with_imports(obj_type_parts.base_name)) {
            const symbol *declared = symbols_.lookup(*imported);
            if (declared && declared->kind == symbol_kind::type_symbol &&
                declared->defining_node)
              base_sym = declared;
          }
        }
        if (!base_sym) {
          // Try resolving type alias / import
          type_info ti = resolve_type(obj_type_parts.base_name);
          if (ti != type_unknown) {
            // Lookup using fully qualified name from resolved type
            // But parse generics again just in case resolved name has them?
            // Usually resolve_type returns canonical name "core::vec"
            // Remove generics if present in canonical name?
            // resolve_type("vec") -> "core::vec".
            base_sym = symbols_.lookup(ti.name);
          }
        }

        // Legacy container placeholders can hold a source method copied
        // from its real declaration even when that module was imported only
        // transitively. Recover that declaration from the selected method's
        // owner, never by treating an unresolved T as a wildcard.
        if ((!base_sym || !base_sym->defining_node) && s->module &&
            obj_type_parts.base_name.find("::") == std::string::npos) {
          const auto *declared = symbols_.lookup(*s->module + "::" + obj_type_parts.base_name);
          if (declared && declared->kind == symbol_kind::type_symbol && declared->defining_node) {
            const auto member = declared->members.find(method_name);
            if (member != declared->members.end() &&
                member->second.defining_node == s->defining_node)
              base_sym = declared;
          }
        }

        if (base_sym && base_sym->kind == symbol_kind::type_symbol) {
          for (size_t i = 0; i < base_sym->generic_params.size() &&
                             i < obj_type_parts.type_args.size();
               ++i) {
            substitutions[base_sym->generic_params[i].name] =
                obj_type_parts.type_args[i];
          }

          // Static factory type arguments describe the receiver. An instance
          // already has concrete receiver arguments; its explicit arguments
          // belong only to the method's own generic parameters below.
          if (!e.type_args.empty() && s->generic_params.empty()) {
            if (has_receiver_parameter) {
              add_error(e.line, "Method '" + method_name + "' is not generic but type arguments were provided");
            } else {
              validate_generic_args(base_sym->generic_params, e.type_args, e.line);
              for (size_t i = 0;
                   i < base_sym->generic_params.size() && i < e.type_args.size(); ++i)
                substitutions[base_sym->generic_params[i].name] = e.type_args[i];
            }
          }
        }

        // An inherent call must meet the same impl bounds as generic
        // dispatch, even if the method body came from a trait default.
        if (const auto receiver = generic_receivers_.find(s->defining_node);
            receiver != generic_receivers_.end() && has_receiver_parameter) {
          const auto &params = receiver->second->generic_params;
          if (params.size() == obj_type_parts.type_args.size()) {
            validate_generic_args(params, obj_type_parts.type_args, e.line);
            for (size_t i = 0; i < params.size(); ++i)
              substitutions[params[i].name] = obj_type_parts.type_args[i];
          }
        }

        // Receiver parameters and method parameters are separate contracts:
        // Option<T>.map<U>(fn(T) -> U) infers U from the callback result after
        // T has been supplied by the concrete receiver.
        const auto method_inference_errors = diagnostics_.size();
        std::vector<std::pair<ast_expr *, std::string>> inferred_variant_values;
        std::vector<std::pair<ast_expr *, std::string>> inferred_variant_payloads;
        if (!s->generic_params.empty() && !e.type_args.empty()) {
          if (e.type_args.size() > s->generic_params.size())
            add_error(e.line, "Method '" + method_name + "' expects " +
                std::to_string(s->generic_params.size()) + " type arguments, got " +
                std::to_string(e.type_args.size()));
          validate_generic_args(s->generic_params, e.type_args, e.line);
          for (std::size_t index = 0;
               index < s->generic_params.size() && index < e.type_args.size(); ++index)
            substitutions[s->generic_params[index].name] = e.type_args[index];
        }
        if (!s->generic_params.empty()) {
          std::set<std::string> method_parameters;
          for (const auto &parameter : s->generic_params)
            method_parameters.insert(parameter.name);
          std::function<void(const std::string &, const std::string &)> infer_method;
          infer_method = [&](const std::string &expected_name, const std::string &actual_name) {
            if (method_parameters.count(expected_name)) {
              if (!e.type_args.empty()) return; // Explicit arguments are destinations, not inference evidence.
              if (actual_name == "any" || actual_name == "<unknown>") return;
              const auto actual = resolve_type(actual_name).name;
              const auto found = substitutions.find(expected_name);
              if (found == substitutions.end()) substitutions[expected_name] = actual;
              else if (resolve_type(found->second).name != actual)
                add_error(e.line, "Conflicting types inferred for generic parameter '" + expected_name +
                    "' in method '" + method_name + "'");
              return;
            }
            const auto expected_function = parse_callable_signature(expected_name);
            const auto actual_function = parse_callable_signature(actual_name);
            if (expected_function && actual_function &&
                expected_function->first.size() == actual_function->first.size()) {
              for (std::size_t index = 0; index < expected_function->first.size(); ++index)
                infer_method(expected_function->first[index], actual_function->first[index]);
              infer_method(expected_function->second, actual_function->second);
              return;
            }
            const auto expected = parse_generic_type_string(expected_name);
            const auto actual = parse_generic_type_string(actual_name);
            if (resolve_type(expected.base_name).name != resolve_type(actual.base_name).name ||
                expected.type_args.size() != actual.type_args.size()) return;
            for (std::size_t index = 0; index < expected.type_args.size(); ++index)
              infer_method(expected.type_args[index], actual.type_args[index]);
          };
          // A fresh enum constructor can still have an open/unknown result
          // before a destination supplies its generic arguments. Infer those
          // arguments from its payload, not from the unresolved result type.
          std::function<void(const std::string &, ast_expr &, unsigned)> infer_value;
          infer_value = [&](const std::string &expected_name, ast_expr &value, unsigned depth) {
            if (depth >= 64) return;
            infer_method(expected_name, value.inferred_type.value_or("<unknown>"));
            const ast_call_expr *constructor = nullptr;
            const ast_member_access_expr *variant_member = nullptr;
            if (value.kind == ast_node_kind::call_expr_node) {
              constructor = &static_cast<const ast_call_expr &>(value);
              if (constructor->callee && constructor->callee->kind == ast_node_kind::member_access_expr_node)
                variant_member = &static_cast<const ast_member_access_expr &>(*constructor->callee);
            } else if (value.kind == ast_node_kind::member_access_expr_node) {
              variant_member = &static_cast<const ast_member_access_expr &>(value);
            }
            if (!variant_member) return;
            const auto &member = *variant_member;
            if (!member.object || member.object->kind != ast_node_kind::identifier_expr_node) return;
            const auto &identifier = static_cast<const ast_identifier_expr &>(*member.object);
            if (const auto *binding = symbols_.lookup_non_global(identifier.name);
                binding && binding->kind != symbol_kind::type_symbol) return;
            const auto *owner = resolve_pattern_type_symbol(identifier.name);
            const auto expected = parse_generic_type_string(resolve_type(expected_name).name);
            if (!owner || !owner->defining_node || owner->name != expected.base_name ||
                owner->defining_node->kind != ast_node_kind::enum_decl_node) return;
            const auto &enumeration = static_cast<const ast_enum_decl &>(*owner->defining_node);
            if (expected.type_args.size() != enumeration.generic_params.size()) return;
            const auto variant = std::find_if(enumeration.variants.begin(), enumeration.variants.end(),
                [&](const ast_enum_variant &candidate) { return candidate.name == member.member_name; });
            if (variant == enumeration.variants.end()) return;
            std::map<std::string, std::string> payload_substitutions;
            for (std::size_t index = 0; index < expected.type_args.size(); ++index)
              payload_substitutions[enumeration.generic_params[index].name] = expected.type_args[index];
            std::vector<std::string> fields;
            if (variant->associated_type) {
              const auto payload = instantiate_generic_type(*variant->associated_type, payload_substitutions);
              fields = payload.size() >= 2 && payload.front() == '(' && payload.back() == ')'
                  ? parse_generic_type_string("tuple<" + payload.substr(1, payload.size() - 2) + ">").type_args
                  : std::vector<std::string>{payload};
            }
            const auto provided = constructor ? constructor->args.size() : 0U;
            if (fields.size() != provided) {
              add_error(value.line, "Enum variant '" + member.member_name + "' expects " +
                  std::to_string(fields.size()) + " payload arguments, got " + std::to_string(provided));
              return;
            }
            for (std::size_t index = 0; index < fields.size(); ++index) {
              if (!constructor->args[index]) return;
              infer_value(fields[index], *constructor->args[index], depth + 1);
              inferred_variant_payloads.emplace_back(constructor->args[index].get(), fields[index]);
            }
            inferred_variant_values.emplace_back(&value, expected_name);
          };
          const auto receiver_substitutions = substitutions;
          const std::size_t offset = has_receiver_parameter ? 1U : 0U;
          for (std::size_t index = 0; index < e.args.size() && index + offset < s->params.size(); ++index)
            if (s->params[index + offset].type_name && e.args[index])
              infer_value(instantiate_generic_type(*s->params[index + offset].type_name,
                                                   receiver_substitutions), *e.args[index], 0);
        }
        // Retain the method's own concrete arguments for monomorphization.
        // Receiver arguments alone cannot specialize Option<T>.map<U>:
        // otherwise its serialized callback and result still contain U.
        if (!s->generic_params.empty() && diagnostics_.size() == method_inference_errors) {
          std::vector<std::string> method_type_arguments;
          for (const auto &parameter : s->generic_params) {
            const auto found = substitutions.find(parameter.name);
            if (found == substitutions.end()) {
              add_error(e.line, "Could not infer generic type '" + parameter.name +
                  "' for method '" + method_name + "'");
              continue;
            }
            method_type_arguments.push_back(found->second);
          }
          if (method_type_arguments.size() == s->generic_params.size()) {
            validate_generic_args(s->generic_params, method_type_arguments, e.line);
            e.type_args = std::move(method_type_arguments);
          }
        }
        if (diagnostics_.size() == method_inference_errors) {
          for (const auto &[value, expected] : inferred_variant_values)
            value->inferred_type = resolve_type(instantiate_generic_type(expected, substitutions)).name;
          for (const auto &[value, expected] : inferred_variant_payloads)
            if (!check_assignment_type(resolve_type(instantiate_generic_type(expected, substitutions)),
                                       resolve_type(value->inferred_type.value_or("<unknown>")), value))
              add_error(value->line, "Enum constructor payload has incompatible type in generic method argument");
          for (std::size_t index = 0; index < e.args.size(); ++index)
            if (e.args[index] && e.args[index]->inferred_type)
              arg_types[index] = resolve_type(*e.args[index]->inferred_type);
          apply_argument_array_context(*s, substitutions,
                                       has_receiver_parameter ? 1U : 0U);
        }

        if (s->type_name) {
          std::string inst_ret =
              instantiate_generic_type(*s->type_name, substitutions);
          last_expr_type_ = resolve_type(inst_ret);
        } else {
          last_expr_type_ = unannotated_return_type(*s);
        }
      } else {
        // The member-access visitor already resolves built-in/generic
        // container signatures (for example vec<T>.get -> Option<T>).
        // Preserve that result when an out-of-module impl method is not
        // present under an unqualified symbol-table key; degrading it to
        // `any` breaks chained calls such as `values.get(0).unwrap()`.
        if (ma->inferred_type && *ma->inferred_type != "any" &&
            *ma->inferred_type != "<unknown>") {
          last_expr_type_ = resolve_type(*ma->inferred_type);
        } else {
          last_expr_type_ = type_any;
        }
      }
    } else {
      last_expr_type_ = type_any;
    }

  } else {
    last_expr_type_ = type_any;
  }
  if (last_expr_type_) {
    e.inferred_type = last_expr_type_->name;
    check_enum_constructor(e, last_expr_type_->name);
  }
}

void type_checker::visit(ast_binary_expr &e) {
  if (e.left)
    e.left->accept(*this);
  type_info left_type = last_expr_type_.value_or(type_unknown);

  if (e.right)
    e.right->accept(*this);
  type_info right_type = last_expr_type_.value_or(type_unknown);

  if (contains_projection(left_type.name) || contains_projection(right_type.name)) {
    add_error(e.line, "An operator needs a concrete associated type",
              "Declare an operation on the trait and implement it for each receiver.");
    last_expr_type_ = type_unknown;
    e.inferred_type = last_expr_type_->name;
    return;
  }

  if (left_type.name == "anything" || right_type.name == "anything") {
    const std::string message = "Extract anything with a checked cast or try_as before applying an operator";
    add_error(e.line, message);
    e.rejected_dynamic_operation = message;
    last_expr_type_ = type_unknown;
    e.inferred_type = last_expr_type_->name;
    return;
  }

  const bool left_is_pointer = left_type.name.rfind("ptr<", 0) == 0;
  const bool right_is_pointer = right_type.name.rfind("ptr<", 0) == 0;
  const bool right_is_pointer_offset =
      right_type.name == "i32" || right_type.name == "i64";
  const bool is_add_or_subtract =
      e.op == token_kind::plus || e.op == token_kind::minus;

  // Pointer arithmetic is deliberately asymmetric and element based. Keeping
  // it here (instead of in general assignment/type compatibility) prevents
  // pointer/integer assignments and unrelated pointer element types from
  // becoming implicitly interchangeable.
  if (left_is_pointer && is_add_or_subtract && right_is_pointer_offset) {
    last_expr_type_ = left_type;
    if (last_expr_type_)
      e.inferred_type = last_expr_type_->name;
    return;
  }

  if ((left_is_pointer || right_is_pointer) && is_add_or_subtract) {
    add_error(e.line,
              "Pointer arithmetic requires lhs ptr<T> and rhs i32 or i64, "
              "got '" +
                  left_type.name + "' and '" + right_type.name + "'");
    last_expr_type_ = type_unknown;
    e.inferred_type = last_expr_type_->name;
    return;
  }

  const bool is_comparison =
      e.op == token_kind::double_equal || e.op == token_kind::not_equal ||
      e.op == token_kind::less || e.op == token_kind::less_equal ||
      e.op == token_kind::greater || e.op == token_kind::greater_equal;
  const auto is_enum_operand = [&](const type_info &type) {
    const auto *symbol = resolve_pattern_type_symbol(parse_generic_type_string(type.name).base_name);
    return symbol && symbol->defining_node &&
           symbol->defining_node->kind == ast_node_kind::enum_decl_node;
  };
  if (is_comparison && (is_enum_operand(left_type) || is_enum_operand(right_type))) {
    if (diagnostic_surface_is_matrix()) {
      add_error(e.line, "Choice values do not support comparison operators",
                "Use 'consider' to match the variants and compare their payloads explicitly.");
    } else {
      add_error(e.line, "Enum values do not support comparison operators",
                "Use 'match' to match the variants and compare their payloads explicitly.");
    }
    last_expr_type_ = type_bool;
    e.inferred_type = last_expr_type_->name;
    return;
  }
  if ((left_is_pointer || right_is_pointer) && !is_comparison) {
    add_error(e.line,
              "Pointer values support only same-type comparisons or lhs "
              "ptr<T> +/- rhs i32 or i64");
    last_expr_type_ = type_unknown;
    e.inferred_type = last_expr_type_->name;
    return;
  }

  const bool arithmetic = e.op == token_kind::plus || e.op == token_kind::minus ||
      e.op == token_kind::star || e.op == token_kind::slash ||
      e.op == token_kind::percent || e.op == token_kind::mod_kw;
  const bool bitwise = e.op == token_kind::amp || e.op == token_kind::pipe ||
      e.op == token_kind::caret || e.op == token_kind::less_less ||
      e.op == token_kind::greater_greater;
  const auto integer = [](const std::string &type) {
    return type == "i32" || type == "i64" || type == "u8";
  };
  const auto numeric = [&](const std::string &type) {
    return integer(type) || type == "f32" || type == "f64";
  };
  if ((arithmetic || bitwise) &&
      (left_type.name == "bool" || right_type.name == "bool")) {
    add_error(e.line, "Boolean arithmetic is unsupported; cast explicitly to an integer");
    last_expr_type_ = type_unknown;
    e.inferred_type = last_expr_type_->name;
    return;
  }
  if (bitwise && (left_type.name == "f64" || right_type.name == "f64" ||
                  left_type.name == "f32" || right_type.name == "f32")) {
    add_error(e.line, "Bitwise and shift operands must be integers");
    last_expr_type_ = type_unknown;
    e.inferred_type = last_expr_type_->name;
    return;
  }
  if ((arithmetic || bitwise) && numeric(left_type.name) &&
      numeric(right_type.name)) {
    // Shifts retain the left operand's width. Other scalar operations use
    // symmetric promotion, never the incidental physical width of a value.
    std::string type = left_type.name;
    if (e.op != token_kind::less_less && e.op != token_kind::greater_greater) {
      type = left_type.name == "f64" || right_type.name == "f64" ? "f64" :
             left_type.name == "f32" || right_type.name == "f32" ? "f32" :
             left_type.name == "i64" || right_type.name == "i64" ? "i64" :
             left_type.name == "i32" || right_type.name == "i32" ? "i32" : "u8";
    }
    last_expr_type_ = resolve_type(type);
    e.inferred_type = type;
    return;
  }

  if (is_comparison && numeric(left_type.name) && numeric(right_type.name) &&
      (left_type.name == "f32" || right_type.name == "f32")) {
    last_expr_type_ = type_bool;
    e.inferred_type = "bool";
    return;
  }

  // Non-numeric operations retain their existing nominal compatibility rules.
  if (!are_types_compatible(left_type, right_type)) {
    add_error(e.line, "Binary operator type mismatch: '" + left_type.name +
                          "' vs '" + right_type.name + "'");
  }

  // Result type
  // Comparison -> bool
  if (e.op == token_kind::double_equal || e.op == token_kind::not_equal ||
      e.op == token_kind::less || e.op == token_kind::less_equal ||
      e.op == token_kind::greater || e.op == token_kind::greater_equal) {
    last_expr_type_ = type_bool;
  } else {
    // Arithmetic -> same as operands (simplified)
    last_expr_type_ = left_type;
  }
  if (last_expr_type_)
    e.inferred_type = last_expr_type_->name;
}

void type_checker::visit(ast_cast_expr &e) {
  e.checked_identity = false;
  e.checked_any_cast = false;
  if (e.operand)
    e.operand->accept(*this);

  const type_info source = last_expr_type_.value_or(type_unknown);
  const type_info target = resolve_type(e.target_type);
  if (source.name == "anything" || target.name == "anything") {
    const auto concrete = target.name == "anything" ? source.name : target.name;
    if (!valid_dynamic_type(concrete, true)) {
      const std::string message = "Cannot convert '" + source.name + "' to '" + target.name +
          "'; anything cannot erase ownership, borrowing, references, or an unresolved type";
      add_error(e.line, message);
      e.rejected_dynamic_operation = message;
    } else {
      e.checked_any_cast = true;
      checked_any_casts_.push_back(&e);
    }
    last_expr_type_ = target;
    e.inferred_type = target.name;
    return;
  }
  if (target.name == "bool")
    if (const auto literal = numeric_boolean_literal(e.operand.get());
        literal && *literal != 0.0 && *literal != 1.0)
      add_error(e.line, "Boolean numeric values must be exactly 0 or 1");
  const auto scalar = [](const std::string &name) {
    return name == "bool" || name == "i32" || name == "i64" ||
           name == "u8" || name == "u16" || name == "u32" ||
           name == "u64" || name == "f32" || name == "f64";
  };
  const auto unavailable_scalar = [](const std::string &name) {
    return name == "i8" || name == "i16" || name == "isize" ||
           name == "usize" || name == "char" ||
           name == "float" || name == "double";
  };
  const std::function<bool(const std::string &)> known_identity_type =
      [&](const std::string &name) {
        if (name == "any" || name == "void" || name.empty() ||
            name.front() == '<')
          return false;
        if (name.rfind("fn(", 0) == 0)
          return true; // The function expression already carries its signature.
        const auto parts = parse_generic_type_string(name);
        const symbol *type = symbols_.lookup(parts.base_name);
        if (!type || type->kind != symbol_kind::type_symbol)
          return false;
        return std::all_of(parts.type_args.begin(), parts.type_args.end(),
                           known_identity_type);
      };
  if (unavailable_scalar(target.name) || unavailable_scalar(source.name)) {
    add_error(e.line, "Unsupported scalar cast from '" + source.name +
                          "' to '" + target.name +
                          "'; supported scalar types are bool, i32, i64, u8, u16, u32, u64, f32, f64");
  } else if (source.name.rfind("fn(", 0) == 0 && scalar(target.name)) {
    add_error(e.line, "Cannot cast a function value to scalar type '" +
                          target.name + "'");
  } else if ((scalar(source.name) || source.name == "String") &&
             (scalar(target.name) || target.name == "String")) {
    // Text parsing/formatting has a checked interpreter contract. Native
    // lowering may explicitly reject it; it must never reinterpret a text
    // handle as a scalar word (or a scalar as a text handle).
    e.checked_identity = source.name == "String" && target.name == "String";
  } else if (source.name == target.name && known_identity_type(source.name)) {
    // Identity casts retain the complete canonical type, including generic
    // arguments. Do not use are_types_compatible here: that relation permits
    // numeric widening and dynamic/generic compatibility, neither of which
    // proves the identity of a pointer, array, enum, or aggregate.
    e.checked_identity = true;
  } else {
    add_error(e.line, "Cannot cast '" + source.name + "' to '" + target.name +
                          "'; non-scalar casts require the exact same type");
  }
  last_expr_type_ = target;
  e.inferred_type = target.name;
}

bool type_checker::check_reference_handle(ast_expr &reference, ast_expr &operand,
                                           const type_info &operand_type) {
  reference.checked_reference_handle = false;
  // REF_LOCAL preserves an aggregate object handle, not the address of a
  // binding. Primitive values must never be copied and then interpreted as
  // heap addresses by READ_PTR/WRITE_PTR. Binding-reference arguments use
  // their separate checked cell/lifetime ABI rather than widening this proof.
  if (operand.kind != ast_node_kind::identifier_expr_node) {
    add_error(reference.line,
              "Reference target must be a local struct or class handle; "
              "bind the aggregate to a local before using ref");
    return false;
  }
  const auto &identifier = static_cast<const ast_identifier_expr &>(operand);
  const symbol *local = symbols_.lookup_non_global(identifier.name);
  if (!local || local->kind != symbol_kind::variable_symbol ||
      identifier.resolved_global_name) {
    add_error(reference.line,
              "Reference target must be a local struct or class handle; "
              "references to globals are unavailable");
    return false;
  }
  const auto parts = parse_generic_type_string(resolve_type(operand_type.name).name);
  const symbol *nominal = symbols_.lookup_type(parts.base_name);
  if (!nominal || !nominal->defining_node ||
      (nominal->defining_node->kind != ast_node_kind::struct_decl_node &&
       nominal->defining_node->kind != ast_node_kind::class_decl_node)) {
    add_error(reference.line,
              "Reference creation requires a local struct or class handle; "
              "scalar, array, pointer, enum and nested references are unavailable");
    return false;
  }
  reference.checked_reference_handle = true;
  checked_reference_handles_.push_back(&reference);
  return true;
}

bool type_checker::check_binding_reference_argument(ast_ref_expr &argument,
                                                   const type_info &expected) {
  argument.checked_binding_reference = false;
  const auto errors_before = diagnostics_.size();
  if (!argument.operand || argument.operand->kind != ast_node_kind::identifier_expr_node) {
    add_error(argument.line, "Reference argument requires a mutable local binding, not a temporary, field or index");
    return false;
  }
  const auto &identifier = static_cast<const ast_identifier_expr &>(*argument.operand);
  const auto *local = symbols_.lookup_non_global(identifier.name);
  if (!local || local->kind != symbol_kind::variable_symbol || identifier.resolved_global_name) {
    add_error(argument.line, "Reference argument requires a mutable local binding; globals are unavailable");
    return false;
  }
  if (!local->is_mut)
    add_error(argument.line, "Cannot pass immutable binding '" + identifier.name + "' to a reference parameter");
  const auto actual = resolve_type(local->type_name.value_or("<unknown>"));
  if (actual.name != expected.name)
    add_error(argument.line, "Reference argument requires the exact type '" + expected.name +
        "', got '" + actual.name + "'; references do not perform numeric or handle conversions");
  if (diagnostics_.size() != errors_before) return false;
  argument.checked_binding_reference = true;
  checked_binding_references_.push_back(&argument);
  return true;
}

void type_checker::visit(ast_unary_expr &e) {
  if (e.operand)
    e.operand->accept(*this);

  if (last_expr_type_ && contains_projection(last_expr_type_->name) &&
      (e.op == token_kind::minus || e.op == token_kind::plus || e.op == token_kind::tilde)) {
    add_error(e.line, "An operator needs a concrete associated type");
    last_expr_type_ = type_unknown;
    e.inferred_type = last_expr_type_->name;
    return;
  }
  if (last_expr_type_ && last_expr_type_->name == "anything") {
    const std::string message = "Extract anything with a checked cast or try_as before applying an operator";
    add_error(e.line, message);
    e.rejected_dynamic_operation = message;
    last_expr_type_ = type_unknown;
    e.inferred_type = last_expr_type_->name;
    return;
  }

  if (e.op == token_kind::not_kw) {
    if (!last_expr_type_ || last_expr_type_->name != "bool")
      add_error(e.line, "Logical 'not' requires a boolean operand, got '" +
                            last_expr_type_.value_or(type_unknown).name + "'");
    last_expr_type_ = type_bool;
    e.inferred_type = type_bool.name;
    return;
  }

  if (e.op == token_kind::minus && last_expr_type_ &&
      last_expr_type_->name == "bool")
    add_error(e.line, "Boolean arithmetic is unsupported; cast explicitly to an integer");
  if (e.op == token_kind::tilde && last_expr_type_ &&
      last_expr_type_->name != "i32" && last_expr_type_->name != "i64" &&
      last_expr_type_->name != "u8")
    add_error(e.line, "Bitwise complement requires i32, i64, or u8");

  if (e.op == token_kind::star) {
    // Handle both ptr<T> and ref<T> dereference
    if (last_expr_type_ && is_ownership_type(last_expr_type_->name)) {
      last_expr_type_ = resolve_type(ownership_element_type(last_expr_type_->name));
    } else if (last_expr_type_ && last_expr_type_->name.rfind("ptr<", 0) == 0) {
      // Extract T from ptr<T>
      std::string inner =
          last_expr_type_->name.substr(4, last_expr_type_->name.length() - 5);
      last_expr_type_ = resolve_type(inner);
    } else if (last_expr_type_ && last_expr_type_->name.rfind("ref<", 0) == 0) {
      add_error(e.line,
                "Explicit reference dereference is unavailable; use aggregate "
                "reference fields or methods, not raw-pointer dereference");
      // Extract T from ref<T>
      std::string inner =
          last_expr_type_->name.substr(4, last_expr_type_->name.length() - 5);
      last_expr_type_ = resolve_type(inner);
    } else {
      add_error(e.line,
                "Cannot dereference non-pointer type '" +
                    (last_expr_type_ ? last_expr_type_->name : "unknown") +
                    "'");
      last_expr_type_ = type_unknown;
    }
  } else if (e.op == token_kind::ref_kw) {
    // Only nominal aggregate handles have an executable reference contract.
    if (last_expr_type_) {
      check_reference_handle(e, *e.operand, *last_expr_type_);
      last_expr_type_ = {"ref<" + last_expr_type_->name + ">", true};
    } else {
      last_expr_type_ = type_unknown;
    }
  } else if (e.op == token_kind::amp) {
    // Handle address-of operator: &x -> ptr<T>
    if (last_expr_type_) {
      last_expr_type_ = {"ptr<" + last_expr_type_->name + ">", true};
    } else {
      last_expr_type_ = type_unknown;
    }
  }
  if (last_expr_type_)
    e.inferred_type = last_expr_type_->name;
}

void type_checker::visit(ast_assignment_expr &e) {
  // Resolve the destination before visiting the RHS. Besides checking the
  // lvalue, this provides concrete context for values such as an empty array
  // assigned to an array<T> local or a generic struct field.
  std::optional<type_info> target_type;
  bool storage_conversion = false;
  std::string assignment_kind;

  // Indexed and dereferenced storage intentionally canonicalizes integer words
  // to the destination representation (notably modulo-256 u8 and 0/1 bool).
  // Keep that explicit storage conversion narrow: pointer/handle and unrelated
  // aggregate values must still be rejected before NIL lowering.
  const auto storage_types_compatible = [&](const type_info &target_type,
                                            const type_info &value_type) {
    if (are_types_compatible(target_type, value_type))
      return true;

    const std::string target = resolve_type(target_type.name).name;
    const std::string value = resolve_type(value_type.name).name;
    const auto is_integer_storage_value = [](const std::string &name) {
      return name == "i8" || name == "i16" || name == "i32" || name == "i64" ||
             name == "u8" || name == "u16" || name == "u32" || name == "u64" ||
             name == "isize" || name == "usize" || name == "bool";
    };
    return (target == "u8" || target == "bool") &&
           is_integer_storage_value(value);
  };

  if (e.target) {
    // Special handling for identifier target to check existence/mutability.
    if (e.target->kind == ast_node_kind::unary_expr_node) {
      auto ue = std::static_pointer_cast<ast_unary_expr>(e.target);
      if (ue->op == token_kind::star) {
        // Dereference assignment: *ptr = val or *ref = val
        ue->operand->accept(*this);
        bool is_ptr_or_ref =
            last_expr_type_ && (last_expr_type_->name.rfind("ptr<", 0) == 0 ||
                                last_expr_type_->name.rfind("ref<", 0) == 0 ||
                                is_ownership_type(last_expr_type_->name));
        if (!is_ptr_or_ref) {
          add_error(e.line, "Invalid assignment target: expected "
                            "pointer/reference dereference");
        }
        // Check compatibility with the pointee type. Raw pointers share the
        // VM's integer representation, so omitting this check would allow a
        // ptr<S> value to be silently truncated into ptr<i32>/ptr<u8> storage.
        if (is_ptr_or_ref) {
          if (last_expr_type_->name.rfind("ref<", 0) == 0)
            add_error(e.line,
                      "Explicit reference dereference assignment is unavailable; "
                      "mutate aggregate reference fields instead");
          std::string inner = is_ownership_type(last_expr_type_->name)
              ? ownership_element_type(last_expr_type_->name)
              : last_expr_type_->name.substr(4, last_expr_type_->name.length() - 5);
          target_type = resolve_type(inner);
          storage_conversion = true;
          assignment_kind = "dereference ";
        }
      } else {
        add_error(e.line, "Invalid assignment target");
      }
    } else if (e.target->kind == ast_node_kind::identifier_expr_node) {
      auto id = std::static_pointer_cast<ast_identifier_expr>(e.target);
      id->resolved_global_name.reset();
      const symbol *s = symbols_.lookup_non_global(id->name);
      if (!s) {
        if (const auto global = resolve_source_global(id->name, e.line)) {
          id->resolved_global_name = *global;
          s = symbols_.lookup(*global);
        } else {
          s = symbols_.lookup(id->name);
        }
      }
      // Also try module-qualified lookup for global variables (let*)
      if (!s && current_module_) {
        s = symbols_.lookup(*current_module_ + "::" + id->name);
      }
      // Try global lookup via resolve_imported_symbol
      if (!s) {
        if (auto imported_name = resolve_imported_symbol(id->name)) {
          s = symbols_.lookup(*imported_name);
        }
      }
      if (!s) {
        add_error(e.line,
                  "Assignment to undefined variable '" + id->name + "'");
      } else {
        // Ensure the symbol is a variable and then ensure mutability when
        // writing to it. Non-variable assignments are invalid here.
        if (s->kind != symbol_kind::variable_symbol) {
          add_error(e.line,
                    "Cannot assign to non-variable symbol '" + id->name + "'");
        } else {
          semantic_reference_to(*id, id->name, *s);
          if (!is_symbol_visible(s, current_module_.value_or("")))
            add_error(e.line, "Symbol '" + id->name + "' is private to module '" +
                              s->module.value_or("<unknown>") + "'");
          // If the symbol exists and is a variable, check mutability
          if (!s->is_mut) {
            add_error(e.line,
                      "Assignment to immutable variable '" + id->name + "'");
          }

          // If the variable has a declared type, verify assignment
          // compatibility
          if (s->type_name) {
            target_type = id->resolved_global_name
                ? resolve_global_type(*s) : resolve_type(*s->type_name);
            id->inferred_type = target_type->name;
          }
        }
      }
    } else if (e.target->kind == ast_node_kind::index_expr_node) {
      // The index visitor resolves array<T>/ptr<T> to T. Check the value here;
      // the visitor itself cannot see the assignment RHS.
      e.target->accept(*this);
      target_type = last_expr_type_.value_or(type_unknown);
      storage_conversion = true;
      assignment_kind = "indexed ";
    } else if (e.target->kind == ast_node_kind::member_access_expr_node) {
      auto &member = static_cast<ast_member_access_expr &>(*e.target);
      member.object->accept(*this);
      const type_info receiver = last_expr_type_.value_or(type_unknown);
      bool type_receiver = false;
      if (member.object->kind == ast_node_kind::identifier_expr_node) {
        const auto &id = static_cast<const ast_identifier_expr &>(*member.object);
        const symbol *receiver_symbol = symbols_.lookup(id.name);
        if (!receiver_symbol && current_module_)
          receiver_symbol = symbols_.lookup(*current_module_ + "::" + id.name);
        if (!receiver_symbol) {
          if (auto imported = resolve_imported_symbol(id.name))
            receiver_symbol = symbols_.lookup(*imported);
        }
        type_receiver = receiver_symbol &&
                        receiver_symbol->kind == symbol_kind::type_symbol;
      }

      // A member read may resolve to a method, an enum constructor or a
      // synthetic property (array.len). None of these is assignable storage.
      // Look up declared fields directly, applying the receiver's generic
      // arguments before checking the RHS. Handle/ref receivers keep the
      // language's existing shared mutable field semantics.
      std::function<std::optional<type_info>(type_info, unsigned)> field_type;
      field_type = [&](type_info object_type,
                       unsigned depth) -> std::optional<type_info> {
        if (depth > 64)
          return std::nullopt;
        object_type = resolve_type(object_type.name);
        auto parts = parse_generic_type_string(object_type.name);
        if (parts.base_name == "tuple") {
          e.rejected_tuple_operation = "Tuple elements are immutable; construct a new tuple to replace a value";
          add_error(e.line, *e.rejected_tuple_operation);
          return std::nullopt;
        }
        if ((parts.base_name == "ptr" || parts.base_name == "ref") &&
            parts.type_args.size() == 1)
          return field_type(resolve_type(parts.type_args[0]), depth + 1);
        if (parts.base_name == "Self" && current_class_name_)
          return field_type(resolve_type(*current_class_name_), depth + 1);

        const symbol *type_symbol =
            symbols_.lookup(resolve_type(parts.base_name).name);
        if (!type_symbol || type_symbol->kind != symbol_kind::type_symbol ||
            !type_symbol->defining_node)
          return std::nullopt;

        const std::vector<ast_struct_field> *fields = nullptr;
        const std::vector<ast_generic_param> *parameters = nullptr;
        const ast_class_decl *class_decl = nullptr;
        if (type_symbol->defining_node->kind == ast_node_kind::struct_decl_node) {
          const auto &decl = static_cast<const ast_struct_decl &>(
              *type_symbol->defining_node);
          fields = &decl.fields;
          parameters = &decl.generic_params;
        } else if (type_symbol->defining_node->kind ==
                   ast_node_kind::class_decl_node) {
          class_decl = &static_cast<const ast_class_decl &>(
              *type_symbol->defining_node);
          fields = &class_decl->fields;
          parameters = &class_decl->generic_params;
        } else {
          return std::nullopt;
        }

        std::map<std::string, std::string> substitutions;
        for (size_t i = 0;
             i < parameters->size() && i < parts.type_args.size(); ++i)
          substitutions[(*parameters)[i].name] = parts.type_args[i];
        for (const auto &field : *fields) {
          if (field.name == member.member_name)
            return resolve_type(
                instantiate_generic_type(field.type_name, substitutions));
        }
        if (class_decl) {
          for (const auto &base : class_decl->base_classes) {
            auto inherited = field_type(
                resolve_type(instantiate_generic_type(base, substitutions)),
                depth + 1);
            if (inherited)
              return inherited;
          }
        }
        return std::nullopt;
      };
      if (!type_receiver)
        target_type = field_type(receiver, 0);
      if (!target_type)
        add_error(e.line, "Invalid assignment target: type '" + receiver.name +
                              "' has no assignable field '" +
                              member.member_name + "'");
      assignment_kind = "field ";
    } else {
      e.target->accept(*this);
      add_error(e.line, "Invalid assignment target");
    }
  } else {
    add_error(e.line, "Invalid assignment target");
  }

  if (target_type) {
    e.target->inferred_type = target_type->name;
    if (e.value && target_type->name != "anything")
      e.value->inferred_type = target_type->name;
  }
  last_expr_type_ = type_unknown;
  if (e.value)
    e.value->accept(*this);
  const type_info val_type = last_expr_type_.value_or(type_unknown);
  if (target_type && target_type->name == "bool")
    if (const auto literal = numeric_boolean_literal(e.value.get());
        literal && *literal != 0.0 && *literal != 1.0)
      add_error(e.line, "Boolean numeric values must be exactly 0 or 1");
  if (target_type &&
      !(storage_conversion && !type_contains_tuple(target_type->name) &&
                              !type_contains_tuple(val_type.name) &&
                              resolve_class_symbol(target_type->name) == nullptr &&
                              resolve_class_symbol(val_type.name) == nullptr &&
                              target_type->name != "f32" && val_type.name != "f32" &&
                              target_type->name != "anything" && val_type.name != "anything"
                           ? storage_types_compatible(*target_type, val_type)
                           : check_assignment_type(*target_type, val_type, e.value.get()))) {
    add_error(e.line, "Type mismatch in " + assignment_kind +
                          "assignment. Expected '" + target_type->name +
                          "', got '" + val_type.name + "'");
  }
  last_expr_type_ = val_type;
}

void type_checker::visit(ast_identifier_expr &e) {
  capture_completion(e);
  e.resolved_global_name.reset();
  e.resolved_function_name.reset();
  e.checked_callable_parameters.reset();
  const auto *fault_binding = symbols_.lookup_non_global(e.name);
  if (fault_binding && fault_binding->defining_node &&
      fault_binding->defining_node->kind == ast_node_kind::fault_handler_node &&
      !static_cast<const ast_fault_handler *>(fault_binding->defining_node)->fault_type) {
    add_error(e.line, "Opaque catch-all fault token may only be ignored or used as the whole expression of raise");
    last_expr_type_ = type_unknown;
    e.inferred_type.reset();
    return;
  }
  if (!symbols_.lookup_non_global(e.name)) {
    if (const auto global = resolve_source_global(e.name, e.line)) {
      const symbol *variable = symbols_.lookup(*global);
      if (global->empty() || !variable) {
        // Preserve a failed global resolution as well as successful identity:
        // --no-typecheck must not reinterpret an ambiguous import as a function.
        e.resolved_global_name = *global;
        if (!global->empty())
          add_error(e.line, "Global '" + *global + "' is used before its declaration");
        last_expr_type_ = type_unknown;
        return;
      }
      if (!variable->type_name) {
        add_error(e.line, "Global '" + *global +
                  "' needs an explicit type before its initializer has been checked");
        last_expr_type_ = type_unknown;
        return;
      }
      if (!is_symbol_visible(variable, current_module_.value_or(""))) {
        add_error(e.line, "Symbol '" + e.name + "' is private to module '" +
                          variable->module.value_or("<unknown>") + "'");
        last_expr_type_ = type_unknown;
        return;
      }
      e.resolved_global_name = *global;
      last_expr_type_ = resolve_global_type(*variable);
      e.inferred_type = last_expr_type_->name;
      semantic_reference_to(e, e.name, *variable);
      return;
    }
  }
  const auto value_type = [&](const symbol &value,
                              const std::map<std::string, std::string> &substitutions) {
    e.checked_callable_parameters = value.checked_callable_parameters;
    const auto specialized = [&](const std::string &type) {
      return resolve_type(instantiate_generic_type(type, substitutions)).name;
    };
    if (value.kind == symbol_kind::function_symbol &&
        (!value.defining_node ||
         value.defining_node->kind == ast_node_kind::function_decl_node)) {
      if (value.defining_node && is_symbol_visible(&value, current_module_.value_or(""))) {
        const auto found = function_declaration_names_.find(
            static_cast<const ast_function_decl *>(value.defining_node));
        if (found != function_declaration_names_.end())
          e.resolved_function_name = found->second;
      }
      const bool direct = direct_call_ && direct_call_->callee.get() == &e;
      if (value.defining_node && !direct &&
          !static_cast<const ast_function_decl *>(value.defining_node)->preconditions.empty())
        add_error(e.line, "Functions with preconditions must be called directly");
      if (!direct && std::any_of(value.params.begin(), value.params.end(),
            [](const ast_param &parameter) { return parameter.is_ref; }))
        add_error(e.line, "Functions with reference parameters must be called directly; reference-parameter function values are unavailable");
      e.checked_callable_parameters = callable_parameters(value.params);
      // Function references are structural values even when found through a
      // type alias or a copied module-member symbol. Their return type alone
      // is never the type of the reference itself.
      std::string signature = "fn(";
      for (std::size_t index = 0; index < value.params.size(); ++index) {
        if (index != 0)
          signature += ", ";
        signature += specialized(value.params[index].type_name.value_or("any"));
      }
      signature += ") -> " + specialized(value.type_name.value_or("void"));
      return type_info{signature, true};
    }
    return resolve_type(instantiate_generic_type(value.type_name.value_or("any"),
                                                 substitutions));
  };
  // std::cerr << "[type_checker] visit(identifier) name='" << e.name << "'" <<
  // std::endl;
  // 1. Try local lookup first
  const symbol *s = symbols_.lookup(e.name);

  // Unqualified aliases (notably enum variants) are retained for convenient
  // same-module spelling, but they must not leak into unrelated modules. A
  // matching imported symbol is resolved below through that module's import
  // map. Lexical symbols have no owning module and remain highest priority.
  if (s && current_module_ && s->module && *s->module != *current_module_) {
    s = nullptr;
  }

  // 1b. Try current module qualified lookup (if not found locally)
  if (!s && current_module_) {
    std::string qualified = *current_module_ + "::" + e.name;
    s = symbols_.lookup(qualified);
  }

  // 2. Try imported symbols
  if (!s) {
    if (auto imported_name = resolve_imported_declaration(e.name, symbol_kind::function_symbol, e.line)) {
      if (imported_name->empty()) {
        e.resolved_function_name = *imported_name;
        last_expr_type_ = type_unknown;
        e.inferred_type.reset();
        return;
      }
      s = symbols_.lookup(*imported_name);
    }
  }

  // 3. Try qualified name resolution
  if (!s && e.name.find("::") != std::string::npos) {
    s = resolve_qualified_name(e.name);
  }

  if (!s && e.name.find("::") != std::string::npos) {
    /* std::cerr << "[type_checker] Checking static dispatch for " << e.name <<
     * std::endl; */
    auto last_sep = e.name.rfind("::");
    std::string type_part = e.name.substr(0, last_sep);
    std::string method_part = e.name.substr(last_sep + 2);

    // Try to resolve the prefix as a type
    // We use resolve_type to get the canonical type name (e.g. core::vec)
    // But resolve_type might return "unknown" if not found.
    // We need to be careful not to emit errors during this speculative check.
    // Actually resolve_type emits errors/logs.
    // Let's try lookup of the type symbol first.

    // Short import aliases for common modules used by Gehenna
    // These allow "console::writeln" to resolve to "io::console::writeln" etc.
    static const std::unordered_map<std::string, std::string>
        short_module_aliases = {
            {"console", "io::console"},
            {"mimic", "mimic"},
            {"engine_vulkan", "engine_vulkan"},
            {"engine_window", "engine_window"},
            {"engine_native", "engine_native"},
            {"math", "math"},
            {"voxel", "voxel"},
            {"agent", "agent"},
        };

    // Expand short alias if present
    std::string expanded_type_part = type_part;
    auto alias_it = short_module_aliases.find(type_part);
    if (alias_it != short_module_aliases.end()) {
      expanded_type_part = alias_it->second;
    }

    const symbol *type_sym = symbols_.lookup(expanded_type_part);
    if (type_sym) {
      /* std::cerr << "[type_checker] Found type symbol for " << type_part << "
       * members=" << type_sym->members.size() << std::endl; */
      // For simple module types (no generics), try member lookup immediately
      auto it = type_sym->members.find(method_part);
      if (it != type_sym->members.end()) {
        /* std::cerr << "[type_checker] Found static member " << method_part <<
         * " in " << type_part << std::endl; */
        s = &it->second;
        // Set return type and do visibility check
        last_expr_type_ = value_type(*s, {});
        std::string current = current_module_.value_or("");
        if (!is_symbol_visible(s, current)) {
          add_error(e.line, "Symbol '" + e.name + "' is private to module '" +
                                s->module.value_or("<unknown>") + "'");
        }
        e.inferred_type = last_expr_type_->name;
        /* std::cerr << "[type_checker] visit(identifier) DONE name='" << e.name
         * << "'" << std::endl; */
        return; // Early exit - found the member
      } else if (type_part.find("engine_vulkan") != std::string::npos &&
                 ny::is_debug_enabled()) {
        // Debug dump first 10 member names
        std::cerr << "[type_checker] Member lookup FAILED for '" << method_part
                  << "' in " << type_part << ". Members:" << std::endl;
        int count = 0;
        for (const auto &m : type_sym->members) {
          if (count++ < 10)
            std::cerr << "  - " << m.first << std::endl;
        }
      }
    } else {
      /* std::cerr << "[type_checker] Type symbol NOT FOUND for " << type_part
       * << std::endl; */
    }
    if (!type_sym && current_module_) {
      type_sym = symbols_.lookup(*current_module_ + "::" + type_part);
    }

    if (!type_sym && type_part.find("engine_math") != std::string::npos &&
        ny::is_debug_enabled()) {
      std::cerr << "[type_checker] Debug dump for " << type_part << ":"
                << std::endl;
      symbols_.dump(std::cerr);
    }
    // Also try imported
    if (!type_sym) {
      if (auto imported = resolve_imported_symbol(type_part)) {
        type_sym = symbols_.lookup(*imported);
      }
    }

    std::string canonical_type_name = type_part;
    auto resolved_name = resolve_type_name_with_imports(type_part);
    if (resolved_name) {
      canonical_type_name = *resolved_name;
    } else if (current_module_) {
      std::string q = *current_module_ + "::" + type_part;
      if (symbols_.lookup(q))
        canonical_type_name = q;
    }

    // Explicitly resolve aliases (peel layers)
    // Aliases are type_symbols that have a 'type_name' set (pointing to target)
    // Structs/Enums have 'type_name' as null.
    for (int i = 0; i < 20; ++i) {
      const symbol *s_alias = symbols_.lookup(canonical_type_name);
      if (s_alias && s_alias->kind == symbol_kind::type_symbol &&
          s_alias->type_name.has_value()) {
        // It's an alias, resolve the target fully
        type_info ti = resolve_type(*s_alias->type_name);
        canonical_type_name = ti.name;
      } else {
        break;
      }
    }

    // Parse generics from the canonical type name (e.g. "HashMap<Point, i32>")
    auto parts = parse_generic_type_string(canonical_type_name);

    // Use the base type symbol to look up the method in its members map
    // This avoids issues with mangled names containing generic parameters (e.g.
    // "Box<T>__new")
    const symbol *base_type_sym = symbols_.lookup(parts.base_name);

    if (base_type_sym) {
      /* std::cerr << "[type_checker] Checking members of " << parts.base_name
       * << " (count=" << base_type_sym->members.size() << ")" << std::endl; */
      auto it = base_type_sym->members.find(method_part);
      if (it != base_type_sym->members.end()) {
        /* std::cerr << "[type_checker] Found static member " << method_part <<
         * " in " << parts.base_name << std::endl; */

        // Found the method symbol in the type's members
        s = &it->second;
        // std::cerr << "[visit(identifier)] Found '" << method_part << "' in
        // members of '" << parts.base_name << "'\n";
      } else {
        /* std::cerr << "[visit(identifier)] '" << method_part << "' NOT FOUND
         * in members of '" << parts.base_name << "'\n"; */
        // Dump members
        /* for(auto& m : base_type_sym->members) std::cerr << "  - " << m.first
         * << "\n"; */
      }
    } else {
      /* std::cerr << "[visit(identifier)] Base type '" << parts.base_name << "'
       * NOT FOUND for '" << e.name << "'\n"; */
    }

    // Fallback to mangled lookup if not found in members (legacy support)
    if (!s) {
      std::string mangled = parts.base_name + "__" + method_part;
      s = symbols_.lookup(mangled);
    }

    // If found, we must specialize the symbol's type with the generic args
    if (s) {
      // Create a temporary symbol copy to hold the specialized return type?
      // Or just set last_expr_type_ directly?
      // Since we return 's', visit end will inspect s->type_name.
      // We need to intercept that.
      // But we can't modify 's' in the symbol table permanently.

      // Strategy: Let 's' be valid so we pass visibility checks.
      // Then manualy resolve typ, applying substitutions.

      // 1. Build substitution map
      std::map<std::string, std::string> substitutions;
      const symbol *base_type_sym = symbols_.lookup(parts.base_name);
      if (base_type_sym && !parts.type_args.empty()) {
        // We need the generic params of the struct/impl.
        // This is tricky if symbols_ doesn't expose them cleanly.
        // But ast_struct_decl does.
        if (base_type_sym->defining_node &&
            base_type_sym->defining_node->kind ==
                ast_node_kind::struct_decl_node) {
          const auto &sd = static_cast<const ast_struct_decl &>(
              *base_type_sym->defining_node);
          for (size_t i = 0;
               i < sd.generic_params.size() && i < parts.type_args.size();
               ++i) {
            substitutions[sd.generic_params[i].name] = parts.type_args[i];
          }
        }
      }

      // 2. Resolve type and set last_expr_type_
      last_expr_type_ = value_type(*s, substitutions);

      // Check visibility
      std::string current = current_module_.value_or("");
      if (!is_symbol_visible(s, current)) {
        add_error(e.line, "Symbol '" + e.name + "' is private to module '" +
                              s->module.value_or("<unknown>") + "'");
      }

      e.inferred_type = last_expr_type_->name;
      return; // Early exit because we handled it manually
    }

    // If not found, try Type::Member (for enum variants)
    if (!s) {
      std::string variant_fqn = canonical_type_name + "::" + method_part;
      s = symbols_.lookup(variant_fqn);
    }
  }

  if (!s) {
    // A bare variant leaf is the single most common way to reach here: every
    // other language in the family spells construction 'Ok(v)', and NIL does
    // not. Saying only "undefined" sends the reader looking for a missing
    // import or an unregistered function, and the real answer -- that the
    // variant is always written through its owner -- is nowhere in the
    // message. Name the owner and the spelling.
    add_error(e.line, "Undefined identifier '" + e.name + "'",
              variant_leaf_hint(e.name));
    last_expr_type_ = type_unknown;
  } else {
    // Check visibility
    std::string current = current_module_.value_or("");
    if (!is_symbol_visible(s, current)) {
      add_error(e.line, "Symbol '" + e.name + "' is private to module '" +
                            s->module.value_or("<unknown>") + "'");
    }

    last_expr_type_ = value_type(*s, {});
    e.inferred_type = last_expr_type_->name;
    semantic_reference_to(e, e.name, *s);
  }
  // std::cerr << "[type_checker] visit(identifier) DONE name='" << e.name <<
  // "'" << std::endl;
}

void type_checker::visit(ast_string_literal &e) {
  last_expr_type_ = type_string;
  e.inferred_type = last_expr_type_->name;
}

void type_checker::visit(ast_number_literal &e) {
  if (is_floating_literal_spelling(e.value)) {
    last_expr_type_ = type_f64;
  } else {
    integer_literal_info integer;
    if (const auto *message = parse_integer_literal(e.value, integer)) {
      add_error(e.line, message);
      last_expr_type_ = type_unknown;
    } else {
      last_expr_type_ = integer.inferred_type() == std::string_view("i64")
          ? type_i64 : type_i32;
    }
  }
  e.inferred_type = last_expr_type_->name;
}

void type_checker::visit(ast_char_literal &e) {
  last_expr_type_ = resolve_type("u8");
  e.inferred_type = last_expr_type_->name;
}

void type_checker::visit(ast_match_expr &e) {
  const auto tuple_errors_before = diagnostics_.size();
  // 1. Evaluate target expression
  if (e.target)
    e.target->accept(*this);

  type_info target_type = last_expr_type_.value_or(type_unknown);

  // Helper to convert expression to pattern (since ast_match_expr uses exprs)
  const auto constructor_name = [](const ast_expr &expression) -> std::string {
    if (expression.kind == ast_node_kind::identifier_expr_node)
      return static_cast<const ast_identifier_expr &>(expression).name;
    if (expression.kind == ast_node_kind::member_access_expr_node) {
      const auto &member = static_cast<const ast_member_access_expr &>(expression);
      if (member.object && member.object->kind == ast_node_kind::identifier_expr_node)
        return static_cast<const ast_identifier_expr &>(*member.object).name +
               "::" + member.member_name;
    }
    return {};
  };
  const auto has_enum_owner = [&](const std::string &name) {
    const auto separator = name.rfind("::");
    if (separator == std::string::npos) return false;
    const auto owner = name.substr(0, separator);
    const symbol *type = resolve_pattern_type_symbol(owner);
    return type && type->defining_node &&
           type->defining_node->kind == ast_node_kind::enum_decl_node;
  };
  std::function<ast_pattern(const ast_expr_ptr &)> expr_to_pattern;
  expr_to_pattern = [&](const ast_expr_ptr &expr) -> ast_pattern {
    ast_pattern p;
    if (!expr)
      return p;

    if (expr->kind == ast_node_kind::struct_literal_expr_node &&
        static_cast<const ast_struct_literal_expr &>(*expr).tuple_literal) {
      p.kind = ast_pattern_kind::constructor_pattern;
      for (const auto &field : static_cast<const ast_struct_literal_expr &>(*expr).fields) {
        const auto &child = field.second;
        const bool nested = child && child->kind == ast_node_kind::struct_literal_expr_node &&
                            static_cast<const ast_struct_literal_expr &>(*child).tuple_literal;
        const bool signed_number = child && child->kind == ast_node_kind::unary_expr_node &&
            static_cast<const ast_unary_expr &>(*child).op == token_kind::minus &&
            static_cast<const ast_unary_expr &>(*child).operand &&
            static_cast<const ast_unary_expr &>(*child).operand->kind == ast_node_kind::number_literal_node;
        if (!child || (!nested && !signed_number &&
            child->kind != ast_node_kind::identifier_expr_node &&
            child->kind != ast_node_kind::number_literal_node &&
            child->kind != ast_node_kind::string_literal_node &&
            child->kind != ast_node_kind::boolean_literal_node &&
            child->kind != ast_node_kind::char_literal_node))
          add_error(e.line, "Tuple patterns support bindings, wildcards, scalar literals, and nested tuples");
        p.subpatterns.push_back(expr_to_pattern(child));
      }
      return p;
    }
    if (expr->kind == ast_node_kind::unary_expr_node) {
      const auto &unary = static_cast<const ast_unary_expr &>(*expr);
      if (unary.op == token_kind::minus && unary.operand &&
          unary.operand->kind == ast_node_kind::number_literal_node) {
        p.kind = ast_pattern_kind::literal_pattern;
        p.literal_kind = ast_node_kind::number_literal_node;
        p.literal_value = "-" + static_cast<const ast_number_literal &>(*unary.operand).value;
        return p;
      }
    }
    if (expr->kind == ast_node_kind::number_literal_node) {
      p.kind = ast_pattern_kind::literal_pattern;
      p.literal_value = static_cast<ast_number_literal *>(expr.get())->value;
    } else if (expr->kind == ast_node_kind::string_literal_node) {
      p.kind = ast_pattern_kind::literal_pattern;
      p.literal_kind = expr->kind;
      p.literal_value = static_cast<ast_string_literal *>(expr.get())->value;
    } else if (expr->kind == ast_node_kind::boolean_literal_node) {
      p.kind = ast_pattern_kind::literal_pattern;
      p.literal_kind = expr->kind;
      p.literal_value = static_cast<ast_boolean_literal *>(expr.get())->value
                            ? "true" : "false";
    } else if (expr->kind == ast_node_kind::char_literal_node) {
      p.kind = ast_pattern_kind::literal_pattern;
      p.literal_kind = expr->kind;
      p.literal_value = static_cast<ast_char_literal *>(expr.get())->value;
    } else if (expr->kind == ast_node_kind::identifier_expr_node) {
      auto name = static_cast<ast_identifier_expr *>(expr.get())->name;
      if (name == "_")
        p.kind = ast_pattern_kind::wildcard_pattern;
      else {
        p.kind = has_enum_owner(name)
                     ? ast_pattern_kind::constructor_pattern
                     : ast_pattern_kind::variable_pattern;
        p.name = name;
      }
    } else if (expr->kind == ast_node_kind::member_access_expr_node) {
      p.name = constructor_name(*expr);
      if (has_enum_owner(p.name))
        p.kind = ast_pattern_kind::constructor_pattern;
    } else if (expr->kind == ast_node_kind::call_expr_node) {
      // Constructor pattern: some(v)
      auto call = static_cast<ast_call_expr *>(expr.get());
      if (call->callee && has_enum_owner(p.name = constructor_name(*call->callee))) {
        p.kind = ast_pattern_kind::constructor_pattern;
        for (const auto &arg : call->args) {
          p.subpatterns.push_back(expr_to_pattern(arg));
        }
      }
    }
    return p;
  };

  // 2. Check cases
  std::optional<type_info> common_result_type;

  for (const auto &c : e.cases) {
    // Convert expr pattern to ast_pattern
    ast_pattern pattern = expr_to_pattern(c.pattern);

    const bool wildcard = c.pattern &&
        c.pattern->kind == ast_node_kind::identifier_expr_node &&
        static_cast<const ast_identifier_expr &>(*c.pattern).name == "_";
    const bool enum_pattern = pattern.kind == ast_pattern_kind::constructor_pattern;
    const bool value_pattern = !wildcard && !enum_pattern;
    if (!value_pattern && c.pattern)
      assignment_patterns_[c.pattern.get()] = pattern;
    std::optional<type_info> pattern_type;
    if (value_pattern && c.pattern) {
      // Non-enum expression patterns compare against ordinary values. They
      // must resolve fields, calls, and globals normally, not create bindings
      // that hide undefined identifiers from editor analysis.
      last_expr_type_.reset();
      c.pattern->accept(*this);
      pattern_type = last_expr_type_;
    } else {
      pattern_type = infer_type_from_pattern(pattern);
    }

    // Check compatibility with target
    if (pattern_type.has_value() && target_type.name != "<unknown>" &&
        !(pattern.kind == ast_pattern_kind::constructor_pattern && pattern.name.empty())) {
      if (!are_types_compatible(*pattern_type, target_type)) {
        add_error(e.line, "Pattern type '" + pattern_type->name +
                              "' incompatible with match target type '" +
                              target_type.name + "'");
      }
    }

    // Enter scope for pattern bindings
    symbols_.enter_scope();

    type_info binding_type =
        target_type.name != "<unknown>"
            ? target_type
            : (pattern_type.has_value() ? *pattern_type : type_any);

    if (!value_pattern)
      bind_pattern_to_type(pattern, binding_type, e.line);
    if (pattern.kind == ast_pattern_kind::constructor_pattern && c.pattern) {
      ast_expr *constructor = c.pattern.get();
      if (constructor->kind == ast_node_kind::call_expr_node)
        constructor = static_cast<ast_call_expr *>(constructor)->callee.get();
      if (constructor && constructor->kind == ast_node_kind::identifier_expr_node)
        static_cast<ast_identifier_expr *>(constructor)->name = pattern.name;
      else if (constructor && constructor->kind == ast_node_kind::member_access_expr_node) {
        auto &member = *static_cast<ast_member_access_expr *>(constructor);
        const auto separator = pattern.name.rfind("::");
        if (separator != std::string::npos && member.object &&
            member.object->kind == ast_node_kind::identifier_expr_node) {
          static_cast<ast_identifier_expr &>(*member.object).name = pattern.name.substr(0, separator);
          member.member_name = pattern.name.substr(separator + 2);
        }
      }
    }

    // Check guard
    if (c.guard) {
      c.guard->accept(*this);
      if (!last_expr_type_.has_value() ||
          last_expr_type_->name != type_bool.name) {
        add_error(e.line, "Match guard expression must be boolean");
      }
    }

    // Check body
    if (c.body) {
      c.body->accept(*this);
      type_info body_type = last_expr_type_.value_or(type_unknown);

      if (!common_result_type.has_value()) {
        common_result_type = body_type;
      } else {
        const auto promoted = promoted_scalar_join(common_result_type->name,
                                                    body_type.name);
        if (promoted) {
          common_result_type = resolve_type(*promoted);
        } else if ((common_result_type->name == "bool") != (body_type.name == "bool") ||
                   !are_types_compatible(*common_result_type, body_type)) {
          add_error(e.line, "Match case types must be consistent. Expected '" +
                                common_result_type->name + "', found '" +
                                body_type.name + "'");
        }
      }
    }

    symbols_.leave_scope();
  }
  last_expr_type_ = common_result_type.value_or(type_unknown);
  e.inferred_type = last_expr_type_->name;
  if (e.target && parse_generic_type_string(target_type.name).base_name == "tuple" &&
      diagnostics_.size() != tuple_errors_before)
    e.target->rejected_tuple_operation = "Invalid tuple pattern or tuple match body";

}

// A markup literal checks its holes, not its tags: the parser already proved
// the document is balanced. What is decided here is whether each hole is
// escaped or spliced, which is the one thing the author must not have to get
// right by hand.
void type_checker::visit(ast_markup_expr &e) {
  e.checked_markup = false;
  const auto errors_before = diagnostics_.size();
  static const std::string document_type = "nil::std::markup::document";
  const auto scalar = [](const std::string &type) {
    return type == "i32" || type == "i64" || type == "u8" || type == "bool" ||
           type == "f64" || type == "text" || type == "String";
  };
  if (!symbols_.lookup_type(document_type))
    add_error(e.line, "A markup block produces a nil.std.markup document; add 'read nil.std.markup'");
  // Ny names an imported type by its short spelling, so comparing the
  // resolved name alone would both miss 'document' there and splice a
  // program's own unrelated struct of that name. Compare declarations.
  const auto is_document = [&](const std::string &name) {
    if (name == document_type) return true;
    const auto *expected = symbols_.lookup_type(document_type);
    if (!expected) return false;
    if (const auto *actual = symbols_.lookup_type(name))
      // One declaration can be registered under both spellings, so compare the
      // AST node that declared it rather than the symbol entry.
      return expected->defining_node && expected->defining_node == actual->defining_node;
    // Ny records an imported type by the spelling the author wrote, and that
    // short name has no entry of its own. Accept it only as the document
    // type's own leaf name, and only while no other visible type claims it --
    // splicing the wrong type would be markup injected unescaped.
    const std::string leaf = "::" + name;
    return name.find("::") == std::string::npos &&
           document_type.size() > leaf.size() &&
           document_type.compare(document_type.size() - leaf.size(),
                                 leaf.size(), leaf) == 0;
  };
  std::size_t rows = 0;
  for (auto &item : e.items) {
    using item_kind = ast_markup_item::item_kind;
    switch (item.kind) {
    case item_kind::literal:
    case item_kind::else_arm:
    case item_kind::end_when:
      break;
    case item_kind::hole: {
      if (!item.expr) break;
      item.expr->accept(*this);
      const auto type = resolve_type(last_expr_type_.value_or(type_unknown).name).name;
      if (is_document(type)) {
        // Already escaped markup composes as nodes, never as escaped text --
        // but only where markup belongs. A document in an attribute would be
        // markup injected into someone else's quotes.
        if (item.escape == "attribute" || item.escape == "url" ||
            item.escape == "url_component")
          add_error(item.line, "A document can only be interpolated into element content, not into an attribute value;"
                    " render it first if its text is what you meant");
        item.splice = true;
      } else if (item.escape == "raw") {
        // 'text' is the Matrix spelling of the checker's 'String'.
        if (type != "text" && type != "String")
          add_error(item.line, "'{raw ...}' requires text or a document, got '" + type + "'");
      } else if (!scalar(type)) {
        add_error(item.line, "A markup hole requires text, a scalar or a document, got '" +
                  type + "'; call an explicit formatter for other types");
      }
      break;
    }
    case item_kind::when_begin:
    case item_kind::else_when: {
      if (!item.expr) break;
      item.expr->accept(*this);
      if (resolve_type(last_expr_type_.value_or(type_unknown).name).name != "bool")
        add_error(item.line, "A markup '{when ...}' condition must be boolean");
      break;
    }
    case item_kind::repeat_begin: {
      if (!item.expr) break;
      item.expr->accept(*this);
      const auto source = parse_generic_type_string(
          resolve_type(last_expr_type_.value_or(type_unknown).name).name);
      if (source.base_name != "array" || source.type_args.size() != 1) {
        add_error(item.line, "A markup '{repeat for each ...}' requires an array");
        item.element_type = "<unknown>";
      } else {
        item.element_type = source.type_args.front();
      }
      symbols_.enter_scope();
      ++rows;
      symbol binding(item.binding, symbol_kind::variable_symbol, nullptr,
                     item.element_type, false, false, std::nullopt);
      symbols_.insert_symbol(binding);
      break;
    }
    case item_kind::end_repeat:
      if (rows) { symbols_.leave_scope(); --rows; }
      break;
    }
  }
  while (rows--) symbols_.leave_scope();
  e.inferred_type = document_type;
  last_expr_type_ = type_info{document_type, false};
  e.checked_markup = diagnostics_.size() == errors_before;
}

void type_checker::visit(ast_query_expr &e) {
  e.checked_query = false;
  const auto errors_before = diagnostics_.size();
  const auto scalar = [](const std::string &type) {
    return type == "i32" || type == "i64" || type == "u8" ||
           type == "bool" || type == "f64" || type == "text" || type == "String";
  };
  std::function<bool(const std::string &, unsigned)> supported_element;
  supported_element = [&](const std::string &type, unsigned depth) {
    if (scalar(type)) return true;
    if (depth > 32) return false;
    const auto tuple = parse_generic_type_string(type);
    return tuple.base_name == "tuple" && !tuple.type_args.empty() &&
        std::all_of(tuple.type_args.begin(), tuple.type_args.end(),
                    [&](const auto &field) { return supported_element(field, depth + 1); });
  };
  if (e.source) e.source->accept(*this);
  const auto source_type = last_expr_type_.value_or(type_unknown);
  const auto source = parse_generic_type_string(resolve_type(source_type.name).name);
  if (source.base_name != "array" || source.type_args.size() != 1 ||
      !supported_element(source.type_args.front(), 0)) {
    add_error(e.line, "Collect query requires an array of scalars, text, or supported tuples; got '" + source_type.name + "'");
    e.element_type = "<unknown>";
  } else {
    e.element_type = source.type_args.front();
  }
  for (const auto &bound : {e.skip, e.take}) {
    if (!bound) continue;
    bound->accept(*this);
    const auto type = last_expr_type_.value_or(type_unknown).name;
    if (type != "i32" && type != "i64" && type != "u8")
      add_error(bound->line, "Query skip/take requires an integer count, got '" + type + "'");
  }
  symbols_.enter_scope();
  e.binding.type_name = e.element_type;
  symbol binding(e.binding.name, symbol_kind::variable_symbol, nullptr,
                 e.element_type, false, false, std::nullopt);
  binding.semantic_id = semantic_declaration(e.binding.name, "variable", e.element_type,
                                            diagnostic_source_file_, e.binding.name_span);
  if (binding.semantic_id) semantics_.symbols[*binding.semantic_id].lexical_local = true;
  symbols_.insert_symbol(binding);
  if (e.predicate) {
    e.predicate->accept(*this);
    if (last_expr_type_.value_or(type_unknown).name != "bool")
      add_error(e.predicate->line, "Query where expression must be boolean");
  }
  if (e.order_key) {
    e.order_key->accept(*this);
    e.key_type = resolve_type(last_expr_type_.value_or(type_unknown).name).name;
    if (!scalar(e.key_type))
      add_error(e.order_key->line, "Query order key must be a scalar or text, got '" + e.key_type + "'");
  }
  if (e.projection) e.projection->accept(*this);
  e.result_element_type = resolve_type(last_expr_type_.value_or(type_unknown).name).name;
  if (!e.projection || !supported_element(e.result_element_type, 0))
    add_error(e.line, "Query projection requires a scalar, text, or supported tuple, got '" + e.result_element_type + "'");
  symbols_.leave_scope();
  e.inferred_type = "array<" + e.result_element_type + ">";
  last_expr_type_ = type_info{*e.inferred_type, false};
  e.checked_query = diagnostics_.size() == errors_before;
}

void type_checker::visit(ast_array_literal_expr &e) {
  if (e.inferred_type) {
    const auto context_type = resolve_type(*e.inferred_type);
    const auto context = parse_generic_type_string(context_type.name);
    if (context.base_name == "array" && context.type_args.size() == 1 &&
        (type_contains_tuple(context.type_args.front()) || context.type_args.front() == "anything" ||
         context.type_args.front() == "bool" ||
         context.type_args.front() == "f32" || context.type_args.front() == "f64" ||
         resolve_class_symbol(context.type_args.front()) != nullptr ||
         parse_generic_type_string(context.type_args.front()).base_name == "array")) {
      const auto expected = resolve_type(context.type_args.front());
      for (auto &element : e.elements) {
        if (element->kind == ast_node_kind::array_literal_expr_node &&
            parse_generic_type_string(expected.name).base_name == "array")
          element->inferred_type = expected.name;
        element->accept(*this);
        const auto actual = last_expr_type_.value_or(type_unknown);
        if (!check_assignment_type(expected, actual, element.get())) {
          const std::string message = "Array element type mismatch. Expected '" +
              expected.name + "', got '" + actual.name + "'";
          add_error(e.line, message);
          e.rejected_tuple_operation = message;
        }
      }
      last_expr_type_ = context_type;
      e.inferred_type = context_type.name;
      return;
    }
  }
  if (e.elements.empty()) {
    if (e.inferred_type) {
      const auto context = parse_generic_type_string(*e.inferred_type);
      if (context.base_name == "array" && context.type_args.size() == 1 &&
          context.type_args[0] != "any" &&
          context.type_args[0] != "<unknown>") {
        last_expr_type_ = type_info{*e.inferred_type, false};
        return;
      }
    }
    last_expr_type_ = type_info{"array<any>", false};
    e.inferred_type = last_expr_type_->name;
    return;
  }

  std::optional<type_info> elem_type;
  std::vector<type_info> element_types;
  for (auto &el : e.elements) {
    el->accept(*this);
    type_info t = last_expr_type_.value_or(type_unknown);
    element_types.push_back(t);
    if (!elem_type.has_value()) {
      elem_type = t;
    } else {
      // Scalar i32/i64 compatibility must not make an array's width depend
      // on element order. Existing array values remain invariant; this join
      // applies only while constructing a new literal.
      if ((elem_type->name == "i32" && t.name == "i64") ||
          (elem_type->name == "i64" && t.name == "i32"))
        elem_type = type_i64;
    }
  }
  // Recheck every element against the final width: a previously compatible
  // bool/i32 pair does not make bool compatible with a later i64 element.
  for (const auto &type : element_types) {
    // An untyped element must not acquire i64 storage from a sibling.
    const bool wildcard = has_array_contracts_ && elem_type->name == "i64" &&
                          (type.name == "any" || type.name == "<unknown>");
    if (wildcard || !are_types_compatible(*elem_type, type)) {
      const std::string message = "Array element type mismatch. Expected '" +
          elem_type->name + "', got '" + type.name + "'";
      add_error(e.line, message);
      if (type_contains_tuple(elem_type->name) || type_contains_tuple(type.name))
        e.rejected_tuple_operation = message;
    }
  }

  // Construct array type string: array<T>
  std::string type_name = "array<" + elem_type->name + ">";
  last_expr_type_ = type_info{type_name, false};
  e.inferred_type = type_name;
}

void type_checker::visit(ast_index_expr &e) {
  e.object->accept(*this);
  type_info obj_type = last_expr_type_.value_or(type_unknown);

  e.index->accept(*this);
  type_info idx_type = last_expr_type_.value_or(type_unknown);

  if (idx_type.name != "i32" && idx_type.name != "i64" &&
      idx_type.name != "u32" && idx_type.name != "u64" &&
      idx_type.name != "usize" && idx_type.name != "isize" &&
      idx_type.name != "<unknown>") {
    add_error(e.line, "Array index must be an integer type, got '" +
                          idx_type.name + "'");
  }

  // Infer element type from obj_type
  // Assuming obj_type is "array<T>" or "vec<T>" or "slice<T>" (possibly
  // module-qualified)
  auto parts = parse_generic_type_string(obj_type.name);
  // Strip module prefix from base_name (e.g., "core::vec" -> "vec")
  std::string bare_base = parts.base_name;
  {
    auto last_colon = bare_base.rfind("::");
    if (last_colon != std::string::npos) {
      bare_base = bare_base.substr(last_colon + 2);
    }
  }
  if (bare_base == "array" || bare_base == "vec" || bare_base == "slice" ||
      bare_base == "vector" || bare_base == "ptr" || bare_base == "owned" ||
      bare_base == "borrow" || bare_base == "borrow_mut") {
    if (!parts.type_args.empty()) {
      last_expr_type_ =
          type_info{parts.type_args[0], is_primitive_name(parts.type_args[0])};
    } else {
      last_expr_type_ = type_any;
    }
  } else if (obj_type.name == "<unknown>" || obj_type.name == "any") {
    // Module-level vars may be typed 'any' if initializer type was not tracked.
    // Allow indexing and propagate unknown element type.
    last_expr_type_ = type_unknown;
  } else {
    if (parts.base_name == "tuple")
      e.rejected_tuple_operation = "Tuple positions require a static .0-style member; tuples cannot be indexed";
    add_error(e.line, "Type '" + obj_type.name + "' cannot be indexed");
    last_expr_type_ = type_unknown;
  }
  // Lowering and chained member calls inspect the expression's type, not the
  // checker's transient result. Preserve the element type for text operators,
  // indexed receivers, and concrete generic substitutions at those boundaries.
  e.inferred_type = last_expr_type_->name;
}

void type_checker::visit(ast_struct_decl &p) {
  if (p.name == "anything" || p.name == "boolean" || p.name == "flag") {
    add_error(p.line, "Type name '" + p.name + "' is reserved for a built-in type");
    return;
  }
  if (p.name == "tuple") {
    add_error(p.line, "Type name 'tuple' is reserved for structural tuples");
    return;
  }
  diagnostic_source_scope source_scope(diagnostic_source_file_, p.source_file);
  // Register struct as a type; preserve visibility flag from AST
  std::string struct_name = p.name;
  if (current_module_) {
    struct_name = *current_module_ + "::" + p.name;
  }
  // Check if the struct was pre-registered in the first pass. Its defining
  // node is installed during pre-registration so out-of-order field access is
  // available. A different defining node is a true duplicate include.
  symbol *existing_sym = symbols_.lookup_mut(struct_name);
  if (existing_sym) {
    if (existing_sym->defining_node != nullptr &&
        existing_sym->defining_node != &p) {
      // Already registered by another declaration — true multi-include, skip.
      return;
    }
    existing_sym->defining_node = &p;
  } else {
    /* std::cerr << "[visit(struct_decl)] Registering struct '" << struct_name
     * << "' with defining_node=yes\n"; */
    if (!symbols_.insert_symbol_with_context(
            struct_name, symbol_kind::type_symbol, &p, std::nullopt, false,
            p.get_visibility(), current_module_, p.generic_params)) {
      return;
    }
  }

  // Validate field types
  symbols_.enter_scope();
  // Register generic parameters and validate bounds
  for (const auto &gen_param : p.generic_params) {
    symbols_.insert_symbol_with_context(
        gen_param.name, symbol_kind::type_symbol, nullptr, std::nullopt, false,
        visibility_kind::visibility_private, std::nullopt, {}, {},
        gen_param.bounds);
    if (auto *parameter = symbols_.lookup_mut(gen_param.name))
      parameter->is_generic_parameter = true;

    // Validate that traits in bounds exist
    for (const auto &bound : gen_param.bounds) {
      if (!find_trait(bound)) {
        add_error(p.line, "Unknown trait '" + bound + "' in generic bound");
      }
    }
  }

  for (auto &field : p.fields) {
    // Resolve type to handle imports and generic parameters
    type_info t = resolve_type(field.type_name);
    field.type_name = t.name;

    // Check if the base type exists (e.g. check 'vec' in 'vec<T>')
    auto parts = parse_generic_type_string(t.name);
    // resolve_type already checked an open projection against its bounds.
    // The projected item is not itself a top-level type declaration.
    if (parts.type_args.empty() && contains_projection(t.name))
      continue;
    const symbol *field_type_sym = symbols_.lookup(parts.base_name);

    if (!field_type_sym) {
      // Fallback 1: Check if the fully resolved type exists (e.g.
      // 'core::option::option<text>') This handles cases where resolve_type
      // instantiated a concrete generic type.
      field_type_sym = symbols_.lookup(t.name);
    }

    if (!field_type_sym) {
      // Fallback 2: If base name is qualified (e.g. 'core::option::option'),
      // try looking up the unqualified alias (e.g. 'option') and verify it
      // resolves to the same type.
      size_t last_sep = parts.base_name.rfind("::");
      if (last_sep != std::string::npos) {
        std::string unqualified = parts.base_name.substr(last_sep + 2);
        const symbol *alias_sym = symbols_.lookup(unqualified);
        if (alias_sym) {
          // Verify canonical name matches
          std::string canonical = symbols_.canonicalize_type_name(unqualified);
          if (canonical == parts.base_name) {
            field_type_sym = alias_sym;
          }
        }
      }
    }

    if (!field_type_sym || field_type_sym->kind != symbol_kind::type_symbol) {
      if (parts.base_name == "any" || parts.base_name == "<unknown>" ||
          is_primitive_name(parts.base_name) ||
          is_primitive_name(field.type_name)) {
        // Ignore internal types and primitives for now
        continue;
      }

      // Allow function pointer types (structural, not in symbol table)
      if (t.name.rfind("fn(", 0) == 0) {
        continue;
      }

      // Fallback 3: If this is a generic type (has type args), check if the
      // base type exists and is a generic struct/enum. If so, the type will be
      // instantiated when needed. Check the ORIGINAL field type name (before
      // resolution) to handle instantiated structs.
      auto orig_parts = parse_generic_type_string(field.type_name);
      if (!orig_parts.type_args.empty()) {
        const symbol *base_sym = symbols_.lookup(orig_parts.base_name);
        if (base_sym && base_sym->kind == symbol_kind::type_symbol) {
          // Base type exists, this is a valid generic instantiation
          continue;
        }
      }

      // Fallback 4: a plain lookup misses the standard library, whose enums
      // are declared fully qualified ('nil::std::core::Result') while the
      // field says 'Result'. Match patterns already resolve that through
      // resolve_pattern_type_symbol, which consults the import table, the
      // enclosing namespaces and the core built-ins. A field position is no
      // different, and disagreeing with the pattern position meant a record
      // could not hold the Result a paragraph had just returned.
      for (const auto &candidate : {orig_parts.base_name, parts.base_name}) {
        if (candidate.empty()) continue;
        const symbol *resolved = resolve_pattern_type_symbol(candidate);
        if (resolved && resolved->kind == symbol_kind::type_symbol) {
          field_type_sym = resolved;
          break;
        }
      }
      if (field_type_sym) continue;

      /* std::cerr << "[debug] Struct '" << p.name << "' field '" << field.name
                << "' type '" << field.type_name << "' at line " << field.line
         << std::endl; */
      // Say why, not just what. Reading this as "the import is not working"
      // is the natural misreading, and it has cost real time: the usual cause
      // is simply that the file declaring the type was not given to the
      // compiler alongside this one.
      const auto field_base = parse_generic_type_string(field.type_name).base_name;
      const auto field_read = enum_owner_read_hint(field_base);
      add_error(field.line,
                "Unknown type '" + field.type_name +
                    "' in struct field. Nothing in scope declares it; if it "
                    "is declared elsewhere, that file must also be given to "
                    "the compiler.",
                field_read.empty()
                    ? std::string("declare the type, or add its file to the "
                                  "compiler's inputs")
                    : "'" + field_base + "' is a standard-library type; bring "
                      "it into scope with '" + field_read + "'");
    }
  }
  symbols_.leave_scope();
}

void type_checker::visit(ast_enum_decl &p) {
  diagnostic_source_scope source_scope(diagnostic_source_file_, p.source_file);
  if (p.name == "anything" || p.name == "boolean" || p.name == "flag") {
    add_error(p.line, "Type name '" + p.name + "' is reserved by the language");
    return;
  }
  // Register enum as a type; preserve visibility from AST
  std::string name = p.name;
  if (current_module_) {
    name = *current_module_ + "::" + name;
  }

  // Pre-registration retains this node for forward references; still validate
  // it here. Only a different declaration is an already-registered include.
  symbol *existing_enum_sym = symbols_.lookup_mut(name);
  if (existing_enum_sym) {
    if (existing_enum_sym->defining_node != nullptr &&
        existing_enum_sym->defining_node != &p) {
      return;
    }
    existing_enum_sym->defining_node = &p;
  } else {
    /* std::cerr << "[type_checker] visit(enum): registering '" << name <<
     * "'\n"; */
    if (!symbols_.insert_symbol_with_context(
            name, symbol_kind::type_symbol, &p, std::nullopt, false,
            p.get_visibility(), current_module_, p.generic_params)) {
      return;
    }
  }

  // Register each variant as a callable symbol (EnumName::VariantName)
  // This allows lookups like Option::Some to resolve correctly.
  for (const auto &variant : p.variants) {
    // Remember the leaf so a bare 'Ok' can be answered with the owner that
    // actually declares it, for any enum, not a hardcoded pair.
    variant_owners_[variant.name].insert(p.name);
    variant_owners_[lowered_identifier(variant.name)].insert(p.name);
    std::string variant_fqn = name + "::" + variant.name;
    // Variants with associated types act like constructors (function symbols)
    // Unit variants (no associated type) act like constant values
    symbol_kind vkind = variant.associated_type.has_value()
                            ? symbol_kind::function_symbol
                            : symbol_kind::variable_symbol;
    // The "return type" of a variant constructor is the enum type itself
    symbols_.insert_symbol_with_context(
        variant_fqn, vkind, nullptr,
        std::optional<std::string>(name), // type is the enum (qualified)
        false, p.get_visibility(), current_module_);

    // Also register an unqualified alias (just "variant_name") so that code
    // can write `some(x)` / `none` instead of `option::some(x)` /
    // `option::none`. The alias is only inserted if no symbol with that simple
    // name exists yet, so local variables can shadow it as expected.
    symbols_.insert_symbol_with_context(variant.name, vkind, nullptr,
                                        std::optional<std::string>(name), false,
                                        p.get_visibility(), current_module_);
  }

  // Validate variant associated types
  symbols_.enter_scope();
  // Register generic parameters
  for (const auto &gen_param : p.generic_params) {
    symbols_.insert_symbol_with_context(
        gen_param.name, symbol_kind::type_symbol, nullptr, std::nullopt, false,
        visibility_kind::visibility_private, std::nullopt, {}, {},
        gen_param.bounds);
    if (auto *parameter = symbols_.lookup_mut(gen_param.name))
      parameter->is_generic_parameter = true;
  }
  for (const auto &gen_param : p.generic_params)
    for (const auto &bound : gen_param.bounds)
      if (!find_trait(bound))
        add_error(p.line, "Unknown trait '" + bound + "' in generic bound");

  for (auto &variant : p.variants) {
    if (variant.associated_type.has_value()) {
      variant.associated_type = resolve_type(*variant.associated_type).name;
      const std::string &assoc_type = *variant.associated_type;

      // Check if this is a tuple-like type "(T1, T2, ...)"
      if (!assoc_type.empty() && assoc_type[0] == '(') {
        // Tuple type — structural, always accept
      } else if (assoc_type.size() >= 3 && assoc_type.substr(0, 3) == "fn(") {
        // Function type (fn(...) -> T) — structural, always accept
      } else {
        // Generic associated payloads such as Tuple<T, U> are represented by
        // their base declaration plus type arguments; there is no separate
        // symbol for every open generic spelling.
        const auto assoc_parts = parse_generic_type_string(assoc_type);
        const std::string &lookup_name =
            assoc_parts.type_args.empty() ? assoc_type : assoc_parts.base_name;
        const symbol *assoc_type_sym = symbols_.lookup(lookup_name);
        if (!assoc_type_sym ||
            assoc_type_sym->kind != symbol_kind::type_symbol) {
          add_error(variant.line, "Unknown associated type '" + assoc_type +
                                      "' in enum variant '" + variant.name +
                                      "'");
        }
      }
    }
  }
  symbols_.leave_scope();
}

// Trait conformance deliberately does not use are_types_compatible: numeric
// coercions and `any` compatibility at calls cannot alter a declared contract.
std::string type_checker::normalize_trait_type(
    const std::string &name,
    const std::map<std::string, std::string> &substitutions, unsigned depth,
    const ast_type_alias_decl *public_alias) {
  if (depth > 64)
    return "<invalid-trait-type>";
  auto substituted = substitutions.find(name);
  if (substituted != substitutions.end())
    return substituted->second;
  if (const auto slot = scoped_items_.find(name); slot != scoped_items_.end())
    return slot->second;
  // Resolve the owner before looking in the current scope. A surrounding
  // function's T need not be the T bound by an alias such as Output<T>.
  const auto separator = name.find("::");
  if (separator != std::string::npos && name.find('<') == std::string::npos &&
      substitutions.count(name.substr(0, separator)))
    return instantiate_generic_type(name, substitutions);
  if (!name.empty() && name.front() == '*')
    return "ptr<" + normalize_trait_type(name.substr(1), substitutions, depth + 1, public_alias) + ">";
  // Function-valued parameters are structural too, including generic types
  // nested in their argument and result positions.
  if (name.rfind("fn(", 0) == 0) {
    int nesting = 1;
    size_t close = 3;
    for (; close < name.size() && nesting; ++close) {
      if (name[close] == '(') ++nesting;
      else if (name[close] == ')') --nesting;
    }
    if (nesting)
      return "<invalid-trait-type>";
    const auto parameters = parse_generic_type_string(
        "tuple<" + name.substr(3, close - 4) + ">");
    std::string result = "fn(";
    for (size_t i = 0; i < parameters.type_args.size(); ++i) {
      if (i) result += ", ";
      result += normalize_trait_type(parameters.type_args[i], substitutions, depth + 1, public_alias);
    }
    result += ") -> ";
    const auto arrow = name.find("->", close);
    std::string return_type = arrow == std::string::npos ? "void" : name.substr(arrow + 2);
    return_type.erase(0, return_type.find_first_not_of(" \t"));
    return result + normalize_trait_type(return_type, substitutions, depth + 1, public_alias);
  }
  const auto parts = parse_generic_type_string(name);
  const auto qualified_base = resolve_type_name_with_imports(parts.base_name);
  const symbol *base_symbol = symbols_.lookup(qualified_base.value_or(parts.base_name));
  if (base_symbol && base_symbol->defining_node &&
      base_symbol->defining_node->kind == ast_node_kind::type_alias_decl_node) {
    const auto &alias = static_cast<const ast_type_alias_decl &>(*base_symbol->defining_node);
    if (!is_symbol_visible(base_symbol, current_module_.value_or(""))) {
      add_error(alias.line, "Type alias '" + base_symbol->name + "' is private to module '" +
          base_symbol->module.value_or("") + "'");
      return "<error>";
    }
    if (alias.generic_params.size() != parts.type_args.size()) {
      add_error(alias.line, "Type alias '" + alias.name + "' expects " +
          std::to_string(alias.generic_params.size()) + " type argument(s), got " +
          std::to_string(parts.type_args.size()));
      return "<error>";
    }
    {
      std::map<std::string, std::string> alias_substitutions;
      std::vector<std::string> arguments;
      for (size_t i = 0; i < parts.type_args.size(); ++i) {
        arguments.push_back(normalize_trait_type(parts.type_args[i], substitutions, depth + 1, public_alias));
        alias_substitutions[alias.generic_params[i].name] = arguments.back();
      }
      // Guard declaration recursion, not just textual depth. An alias such as
      // Expand<T> = Expand<tuple<T, T>> otherwise grows exponentially before a
      // depth limit can stop it. Normalize supplied arguments first so valid
      // nested applications like Identity<Identity<i32>> remain supported.
      if (!expanding_type_aliases_.insert(&alias).second)
        return "<invalid-trait-type>";
      struct alias_expansion_guard {
        std::set<const ast_type_alias_decl *> &active;
        const ast_type_alias_decl *alias;
        ~alias_expansion_guard() { active.erase(alias); }
      } expansion_guard{expanding_type_aliases_, &alias};
      const auto caller_module = current_module_;
      current_module_ = base_symbol->module;
      if (std::any_of(alias.generic_params.begin(), alias.generic_params.end(),
                      [](const auto &param) { return !param.bounds.empty(); })) {
        if (trait_registry_ready_)
          validate_generic_args(alias.generic_params, arguments, alias.line);
        else
          pending_alias_requirements_.push_back(
              {&alias, arguments, current_module_, signature_parameters_});
      }
      std::string result = normalize_trait_type(alias.target_type, alias_substitutions, depth + 1, public_alias);
      current_module_ = caller_module;
      return result;
    }
  }
  // Transparent aliases expose their expanded type, including the element
  // types of nested containers and the arguments and results of callbacks.
  if (public_alias && base_symbol && base_symbol->defining_node &&
      base_symbol->kind == symbol_kind::type_symbol &&
      base_symbol->visibility != visibility_kind::visibility_public) {
    const auto kind = base_symbol->defining_node->kind;
    if (kind == ast_node_kind::struct_decl_node || kind == ast_node_kind::class_decl_node ||
        kind == ast_node_kind::enum_decl_node || kind == ast_node_kind::trait_decl_node) {
      add_error(public_alias->line, "Public type alias '" + public_alias->name +
          "' exposes private type '" + base_symbol->name + "'");
      return "<error>";
    }
  }
  const std::string base = resolve_type(parts.base_name).name;
  if (parts.type_args.empty())
    return base;
  std::string result = base + "<";
  for (size_t i = 0; i < parts.type_args.size(); ++i) {
    if (i) result += ", ";
    result += normalize_trait_type(parts.type_args[i], substitutions, depth + 1, public_alias);
  }
  return result + ">";
}

const symbol *type_checker::find_trait(const std::string &name) {
  const auto parts = parse_generic_type_string(normalize_trait_type(name));
  const symbol *candidate = symbols_.lookup(parts.base_name);
  if (!candidate || candidate->kind != symbol_kind::type_symbol ||
      !candidate->defining_node ||
      candidate->defining_node->kind != ast_node_kind::trait_decl_node)
    return nullptr;
  const auto &trait = static_cast<const ast_trait_decl &>(*candidate->defining_node);
  return trait.generic_params.size() == parts.type_args.size() ? candidate : nullptr;
}

void type_checker::prepare_trait_members(ast_program &program) {
  current_module_.reset();
  for (const auto &decl : program.declarations) {
    if (!decl) continue;
    if (decl->kind == ast_node_kind::module_decl_node)
      current_module_ = module_context(static_cast<ast_module_decl &>(*decl).name);
    if (decl->kind != ast_node_kind::impl_decl_node) continue;
    diagnostic_source_scope scope(diagnostic_source_file_, decl->source_file);
    prepare_trait_impl(static_cast<ast_impl_decl &>(*decl));
  }
  current_module_.reset();
}

void type_checker::register_trait_implementation(ast_impl_decl &p) {
  if (!p.trait_name)
    return;
  const auto initial_errors = diagnostics_.size();
  const auto impl_module = current_module_;
  symbols_.enter_scope();
  std::map<std::string, std::string> impl_substitutions;
  for (const auto &parameter : p.generic_params) {
    if (!impl_substitutions.emplace(parameter.name, parameter.name).second)
      add_error(p.line, "Duplicate impl generic parameter '" + parameter.name + "'");
    symbols_.insert_symbol_with_context(parameter.name, symbol_kind::type_symbol,
        nullptr, std::nullopt, false, visibility_kind::visibility_private,
        std::nullopt, {}, {}, parameter.bounds);
  }
  const std::string target = normalize_trait_type(p.target_type, impl_substitutions);
  const std::string trait_name = normalize_trait_type(*p.trait_name, impl_substitutions);
  const symbol *trait_symbol = find_trait(trait_name);
  const auto target_parts = parse_generic_type_string(target);
  const symbol *target_symbol = symbols_.lookup(target_parts.base_name);
  if (!target_symbol || target_symbol->kind != symbol_kind::type_symbol) {
    add_error(p.line, "Unknown target type '" + p.target_type + "' in impl block");
  } else {
    size_t target_arity = target_symbol->generic_params.size();
    if (!target_symbol->defining_node &&
        (target_parts.base_name == "array" || target_parts.base_name == "vec" ||
         target_parts.base_name == "slice" || target_parts.base_name == "ptr" ||
         target_parts.base_name == "ref"))
      target_arity = 1;
    if (target_parts.base_name != "tuple" && target_arity != target_parts.type_args.size())
      add_error(p.line, "Invalid generic argument count for impl target '" + p.target_type + "'");
    if (target_symbol->defining_node &&
        target_symbol->defining_node->kind == ast_node_kind::trait_decl_node)
      add_error(p.line, "A trait declaration cannot be an impl target; use a concrete type");
  }
  if (!trait_symbol) {
    add_error(p.line, "Unknown trait or invalid trait arguments '" + *p.trait_name +
                          "' in impl block; expected a trait declaration");
    symbols_.leave_scope();
    return;
  }
  const auto &trait = static_cast<const ast_trait_decl &>(*trait_symbol->defining_node);
  const auto trait_module = trait_symbol->module;
  const auto trait_parts = parse_generic_type_string(trait_name);
  std::map<std::string, std::string> trait_substitutions{{"Self", target}};
  impl_substitutions["Self"] = target;
  for (size_t i = 0; i < trait.generic_params.size(); ++i)
    trait_substitutions[trait.generic_params[i].name] = trait_parts.type_args[i];

  for (const auto &slot : p.associated_types) {
    if (!slot.type_name) continue;
    trait_substitutions[slot.name] = trait_substitutions["Self::" + slot.name] = *slot.type_name;
    impl_substitutions[slot.name] = impl_substitutions["Self::" + slot.name] = *slot.type_name;
  }

  std::map<std::string, const ast_function_decl *> methods;
  for (const auto &method : p.methods) {
    if (!methods.emplace(method->name, method.get()).second)
      add_error(method->line, "Duplicate impl method '" + method->name + "'");
  }
  for (const auto &required : trait.methods) {
    auto found = methods.find(required->name);
    if (found == methods.end()) {
      add_error(p.line, "Impl of trait '" + trait_name + "' is missing required method '" +
                            required->name + "'");
      continue;
    }
    const auto &actual = *found->second;
    const std::string prefix = "Trait method '" + required->name + "' ";
    if (actual.params.size() != required->params.size()) {
      add_error(actual.line, prefix + "has incompatible parameter count");
      continue;
    }
    if (actual.generic_params.size() != required->generic_params.size()) {
      add_error(actual.line, prefix + "has incompatible generic parameter count");
      continue;
    }
    auto expected_types = trait_substitutions;
    auto actual_types = impl_substitutions;
    for (size_t i = 0; i < actual.generic_params.size(); ++i) {
      const std::string identity = "$trait_method_parameter_" + std::to_string(i);
      expected_types[required->generic_params[i].name] = identity;
      actual_types[actual.generic_params[i].name] = identity;
    }
    auto normalize = [&](const std::string &type, bool expected) {
      current_module_ = expected ? trait_module : impl_module;
      std::string result = normalize_trait_type(type, expected ? expected_types : actual_types);
      current_module_ = impl_module;
      return result;
    };
    for (size_t i = 0; i < actual.params.size(); ++i) {
      const auto &expected = required->params[i];
      const auto &provided = actual.params[i];
      const std::string expected_type = normalize(expected.type_name.value_or(
          expected.name == "self" ? "Self" : "<missing>"), true);
      const std::string actual_type = normalize(provided.type_name.value_or(
          provided.name == "self" ? "Self" : "<missing>"), false);
      if (expected_type != actual_type || expected.is_mut != provided.is_mut ||
          expected.is_variadic != provided.is_variadic ||
          (expected.name == "self") != (provided.name == "self"))
        add_error(actual.line, prefix + "has incompatible parameter " + std::to_string(i + 1) +
                                  "; expected '" + expected_type + "' with matching receiver and mutability");
    }
    const std::string expected_return = normalize(required->return_type.value_or("void"), true);
    const std::string actual_return = normalize(actual.return_type.value_or("void"), false);
    if (expected_return != actual_return)
      add_error(actual.line, prefix + "has incompatible return type; expected '" +
                                expected_return + "', got '" + actual_return + "'");
    for (size_t i = 0; i < actual.generic_params.size(); ++i) {
      std::set<std::string> expected_bounds, actual_bounds;
      for (const auto &bound : required->generic_params[i].bounds)
        expected_bounds.insert(normalize(bound, true));
      for (const auto &bound : actual.generic_params[i].bounds)
        actual_bounds.insert(normalize(bound, false));
      if (expected_bounds != actual_bounds)
        add_error(actual.line, prefix + "has incompatible generic bounds");
    }
  }
  trait_implementation implementation{trait_name, target, {}, {}, impl_module, p.line};
  for (const auto &slot : p.associated_types)
    if (slot.type_name) collect_binding_bounds(implementation, *slot.type_name);
  current_module_ = trait_module;
  for (size_t i = 0; i < trait.generic_params.size(); ++i)
    for (const auto &bound : trait.generic_params[i].bounds)
      implementation.required_bounds.emplace_back(
          trait_parts.type_args[i], normalize_trait_type(bound, trait_substitutions));
  current_module_ = impl_module;
  for (const auto &parameter : p.generic_params) {
    auto &bounds = implementation.generic_bounds[parameter.name];
    for (const auto &bound : parameter.bounds) {
      if (!find_trait(bound))
        add_error(p.line, "Unknown trait '" + bound + "' in impl generic bound");
      bounds.push_back(normalize_trait_type(bound, impl_substitutions));
    }
  }
  for (const auto &existing : trait_impls_)
    if (existing.trait_name == trait_name && existing.target_type == target)
      add_error(p.line, "Duplicate trait implementation for '" + target + "'");
  if (diagnostics_.size() == initial_errors) {
    trait_impls_.push_back(std::move(implementation));
    for (const auto &required : trait.methods) {
      const auto *method = methods.at(required->name);
      const auto access = method->get_visibility() == visibility_kind::visibility_private
          ? trait_symbol->visibility : method->get_visibility();
      trait_method_visibility_[method] = access;
      const auto update = [&](symbol *binding) {
        if (binding && binding->defining_node == method) {
          binding->visibility = access;
          binding->is_pub = access == visibility_kind::visibility_public;
        }
      };
      // All predeclared entry points must agree with the checked contract.
      // Do not promote additional helpers merely because they share an impl.
      update(symbols_.lookup_mut(target_parts.base_name + "__" + method->name));
      const auto written = parse_generic_type_string(p.target_type).base_name + "__" + method->name;
      update(symbols_.lookup_mut(impl_module ? *impl_module + "::" + written : written));
      if (symbol *owner = symbols_.lookup_mut(target_parts.base_name)) {
        const auto found = owner->members.find(method->name);
        if (found != owner->members.end()) update(&found->second);
      }
    }
  }
  symbols_.leave_scope();
}

void type_checker::visit(ast_trait_decl &p) {
  diagnostic_source_scope source_scope(diagnostic_source_file_, p.source_file);
  // Register trait as a type symbol
  std::string name = p.name;
  if (current_module_) {
    name = *current_module_ + "::" + name;
  }

  if (!visited_traits_.insert(&p).second) {
    return;
  }

  // IMPORTANT: Pass &p as defining node
  if (!symbols_.lookup(name) && !symbols_.insert_symbol_with_context(
          name, symbol_kind::type_symbol, &p, std::nullopt, false,
          p.get_visibility(), current_module_, p.generic_params)) {
    return;
  }

  // Enter scope for generic params and methods
  symbols_.enter_scope();
  for (const auto &gen_param : p.generic_params) {
    symbols_.insert_symbol_with_context(
        gen_param.name, symbol_kind::type_symbol, nullptr, std::nullopt, false,
        visibility_kind::visibility_private, std::nullopt, {}, {},
        gen_param.bounds);
    if (auto *parameter = symbols_.lookup_mut(gen_param.name))
      parameter->is_generic_parameter = true;
    for (const auto &bound : gen_param.bounds)
      if (!find_trait(bound))
        add_error(p.line, "Unknown trait '" + bound + "' in generic bound");
  }

  // Check the original body once against the abstract contract, even when
  // every implementation overrides it. An implementation's private helpers
  // and fields are never requirements of the trait.
  std::string bound = name;
  if (!p.generic_params.empty()) {
    bound += "<";
    for (size_t i = 0; i < p.generic_params.size(); ++i) {
      if (i) bound += ", ";
      bound += p.generic_params[i].name;
    }
    bound += ">";
  }
  symbols_.insert_symbol_with_context("Self", symbol_kind::type_symbol, nullptr, std::nullopt,
      false, visibility_kind::visibility_private, std::nullopt, {}, {}, {bound});
  for (const auto &slot : p.associated_types) {
    if (is_primitive_name(slot.name) || slot.name == "void" || slot.name == "text" ||
        slot.name == "array" || slot.name == "tuple" || slot.name == "ptr" || slot.name == "ref")
      add_error(slot.line, "Associated type '" + slot.name + "' conflicts with a built-in type");
    if (slot.name == "Self" || std::any_of(p.generic_params.begin(), p.generic_params.end(),
          [&](const auto &gp) { return gp.name == slot.name; }))
      add_error(slot.line, "Associated type '" + slot.name + "' conflicts with a type parameter");
    if (scoped_items_.count(slot.name))
      add_error(slot.line, "Duplicate associated type '" + slot.name + "'");
    const auto qualified = "Self::" + slot.name;
    scoped_items_[slot.name] = scoped_items_[qualified] = qualified;
    symbols_.insert_symbol_with_context(qualified, symbol_kind::type_symbol, nullptr,
        std::nullopt, false, visibility_kind::visibility_private, std::nullopt);
  }

  // Trait methods are contracts, not free functions. Keep their validation
  // inside the trait's generic/Self scope and do not register global names.
  const auto old_class = current_class_name_;
  current_class_name_ = "Self";
  std::set<std::string> method_names;
  std::function<bool(const std::string &)> known_type = [&](const std::string &raw) {
    const std::string type = normalize_trait_type(raw);
    if (type == "void") return true;
    if (type.rfind("fn(", 0) == 0) {
      int depth = 1;
      size_t close = 3;
      for (; close < type.size() && depth; ++close) {
        if (type[close] == '(') ++depth;
        else if (type[close] == ')') --depth;
      }
      if (depth) return false;
      const auto args = parse_generic_type_string("tuple<" + type.substr(3, close - 4) + ">");
      for (const auto &arg : args.type_args)
        if (!known_type(arg)) return false;
      return known_type(type.substr(close + 4));
    }
    const auto parts = parse_generic_type_string(type);
    const symbol *type_symbol = symbols_.lookup(parts.base_name);
    if (!type_symbol || type_symbol->kind != symbol_kind::type_symbol)
      return false;
    if (type_symbol->defining_node &&
        type_symbol->generic_params.size() != parts.type_args.size())
      return false;
    for (const auto &arg : parts.type_args)
      if (!known_type(arg)) return false;
    return true;
  };
  for (auto &method : p.methods) {
    if (!method_names.insert(method->name).second)
      add_error(method->line, "Duplicate trait method '" + method->name + "'");
    if (method->body && method->return_type.value_or("void") != "void" &&
        switch_body_can_fall_through(method->body.get()))
      add_error(method->line, "Default trait method '" + method->name +
                "' can reach the end without returning a value");
    symbols_.enter_scope();
    for (const auto &parameter : method->generic_params)
      if (scoped_items_.count(parameter.name))
        add_error(method->line, "Method parameter shadows associated type '" + parameter.name + "'");
    for (const auto &parameter : method->generic_params)
      symbols_.insert_symbol_with_context(parameter.name, symbol_kind::type_symbol,
          nullptr, std::nullopt, false, visibility_kind::visibility_private,
          std::nullopt, {}, {}, parameter.bounds);
    for (const auto &parameter : method->params)
      if (!known_type(parameter.type_name.value_or("Self")))
        add_error(method->line, "Unknown type in trait method parameter '" + parameter.name + "'");
    if (!known_type(method->return_type.value_or("void")))
      add_error(method->line, "Unknown type in trait method return type");
    symbols_.leave_scope();
    method->accept(*this);
  }
  current_class_name_ = old_class;
  scoped_items_.clear();

  symbols_.leave_scope();
}

void type_checker::visit(ast_impl_decl &p) {
  diagnostic_source_scope source_scope(diagnostic_source_file_, p.source_file);
  // Guard against double-visitation of the same impl block
  if (visited_impls_.count(&p)) {
    /* std::cerr << "[visit_impl] SKIP (already visited) Target='" <<
     * p.target_type << "'\n"; */
    return;
  }
  visited_impls_.insert(&p);

  // Preserve the enclosing state for completeness if impl declarations ever
  // become nestable, then expose this impl's generic contracts to its methods.
  auto previous_impl_generic_bounds = active_impl_generic_bounds_;
  active_impl_generic_bounds_.clear();
  for (const auto &gen_param : p.generic_params)
    active_impl_generic_bounds_[gen_param.name] = gen_param.bounds;

  // Enter scope for generic params
  symbols_.enter_scope();
  for (const auto &gen_param : p.generic_params) {
    symbols_.insert_symbol_with_context(
        gen_param.name, symbol_kind::type_symbol, nullptr, std::nullopt, false,
        visibility_kind::visibility_private, std::nullopt, {}, {},
        gen_param.bounds);
    if (auto *parameter = symbols_.lookup_mut(gen_param.name))
      parameter->is_generic_parameter = true;
    if (!p.trait_name)
      for (const auto &bound : gen_param.bounds)
        if (!find_trait(bound))
          add_error(p.line, "Unknown trait '" + bound + "' in impl generic bound");
  }

  // Resolve target type
  type_info target = resolve_type(p.target_type);
  p.checked_type_owner = parse_generic_type_string(target.name).base_name;
  if (target.name == "unknown") {
    add_error(p.line,
              "Unknown target type '" + p.target_type + "' in impl block");
  }

  // Set current type context for Self resolution
  auto old_class_name = current_class_name_;
  current_class_name_ = target.name;
  /* std::cerr << "[visit_impl] Target='" << p.target_type << "' Resolved='" <<
   * target.name << "' ClassName='" << (current_class_name_ ?
   * *current_class_name_ : "null") << "'\n"; */

  // Register Self as a type alias pointing to the target type
  // This allows resolve_type("Self") to expand to the actual type
  symbols_.insert_symbol_with_context(
      "Self", symbol_kind::type_symbol, nullptr,
      std::optional<std::string>(
          target.name), // type_name = the actual target type
      false, visibility_kind::visibility_private, std::nullopt);

  for (const auto &slot : p.associated_types)
    if (slot.type_name) scoped_items_[slot.name] = scoped_items_["Self::" + slot.name] = *slot.type_name;

  // Visit methods and register them with mangled names
  for (auto &method : p.methods) {
    const auto trait_access = trait_method_visibility_.find(method.get());
    const auto access = trait_access == trait_method_visibility_.end()
        ? method->get_visibility() : trait_access->second;
    // Free names in the body belong to the trait's lexical module. The
    // receiver and the emitted method symbol still belong to the impl.
    const auto module = current_module_;
    if (method->default_origin) current_module_ = module_context(*method->default_origin);
    method->accept(*this);
    current_module_ = module;
    // Register method as TypeName__methodName for global lookup if needed
    // Use resolved target name (qualified) but strip generics
    auto type_parts = parse_generic_type_string(target.name);
    std::string mangled_name = type_parts.base_name + "__" + method->name;
    /* std::cerr << "[visit_impl] Registering mangled: '" << mangled_name << "'
     * TargetName='" << target.name << "' BaseName='" << type_parts.base_name <<
     * "'\n"; */
    symbols_.insert_symbol_with_context(
        mangled_name, symbol_kind::function_symbol, method.get(),
        method->return_type, false, access,
        current_module_, method->generic_params, method->params);

    // Register method in the Type's member map for dot-operator resolution
    // We must handle generic types (e.g. "Box<T>" -> "Box") to find the base
    // symbol
    auto parts = parse_generic_type_string(target.name);
    symbol *type_sym = symbols_.lookup_mut(
        parts.base_name); // Lookup the resolved base type symbol
    if (!type_sym && current_module_) {
      // Fallback: try looking up in current module (e.g. impl vec -> core::vec)
      type_sym = symbols_.lookup_mut(*current_module_ + "::" + parts.base_name);
    }
    if (!type_sym) {
      // Fallback: try resolving via imports
      auto imported = resolve_type_name_with_imports(parts.base_name);
      if (imported) {
        type_sym = symbols_.lookup_mut(*imported);
      }
    }
    if (type_sym && type_sym->kind == symbol_kind::type_symbol) {
      symbol method_sym(method->name, symbol_kind::function_symbol,
                        method.get(), method->return_type, false,
                        access, current_module_,
                        method->generic_params, method->params);
      type_sym->members[method->name] = method_sym;
      /* std::cerr << "[visit_impl] Registered member '" << method->name << "'
       * on type '" << parts.base_name << "'\n"; */
    } else {
      /* std::cerr << "[visit_impl] FAILED to register member '" << method->name
       * << "' - Type '" << parts.base_name << "' not found/invalid\n"; */
    }
  }
  current_class_name_ = old_class_name;

  symbols_.leave_scope();
  scoped_items_.clear();
  active_impl_generic_bounds_ = std::move(previous_impl_generic_bounds);
}

#ifdef UNIT_TEST_TYPECHECKER
// Lightweight internal unit-tests for the type checker mutability rules.
// These are guarded so they only compile into a test executable that defines
// UNIT_TEST_TYPECHECKER.
static int run_typechecker_unit_tests() {
  int failures = 0;

  // Test 1 - Immutable variable assignment should produce an error
  {
    auto program = std::make_shared<ast_program>();
    auto fn = std::static_pointer_cast<ast_decl>(make_function_decl("test1"));
    auto fn_decl = std::static_pointer_cast<ast_function_decl>(fn);
    // Build function body: let x: i32 = 0; x = 1;
    auto block = std::make_shared<ast_block_stmt>(1);

    // let x: i32 = 0;
    auto let_x_decl = std::static_pointer_cast<ast_decl>(
        make_variable_decl("x", make_number_literal("0", 1),
                           std::optional<std::string>("i32"), false, 1));
    block->statements.push_back(std::make_shared<ast_decl_stmt>(let_x_decl, 1));

    // x = 1;
    auto assign = std::make_shared<ast_assignment_expr>(
        make_identifier_expr("x", 2), make_number_literal("1", 2), 2);
    block->statements.push_back(std::make_shared<ast_expr_stmt>(assign, 2));

    fn_decl->body = block;
    program->declarations.push_back(fn);

    type_checker tc;
    bool ok = tc.check(*program);
    auto diags = tc.get_diagnostics();
    bool found_mut_err = false;
    for (auto &d : diags) {
      if (d.message.find("immutable variable") != std::string::npos) {
        found_mut_err = true;
        break;
      }
    }
    if (!found_mut_err) {
      std::cerr << "FAIL: immutable assignment not detected\n";
      ++failures;
    } else {
      std::cerr << "PASS: immutable assignment detected\n";
    }
  }

  // Test 2 - Mutable variable assignment should be allowed
  {
    auto program = std::make_shared<ast_program>();
    auto fn = std::static_pointer_cast<ast_decl>(make_function_decl("test2"));
    auto fn_decl = std::static_pointer_cast<ast_function_decl>(fn);
    // Build function body: let mut x: i32 = 0; x = 1;
    auto block = std::make_shared<ast_block_stmt>(1);

    // let mut x: i32 = 0;
    auto let_x_decl = std::static_pointer_cast<ast_decl>(
        make_variable_decl("x", make_number_literal("0", 1),
                           std::optional<std::string>("i32"), true, 1));
    block->statements.push_back(std::make_shared<ast_decl_stmt>(let_x_decl, 1));

    // x = 1;
    auto assign = std::make_shared<ast_assignment_expr>(
        make_identifier_expr("x", 2), make_number_literal("1", 2), 2);
    block->statements.push_back(std::make_shared<ast_expr_stmt>(assign, 2));

    fn_decl->body = block;
    program->declarations.push_back(fn);

    type_checker tc;
    bool ok = tc.check(*program);
    auto diags = tc.get_diagnostics();
    if (!diags.empty()) {
      std::cerr
          << "FAIL: assignment to mutable variable produced diagnostics\n";
      for (auto &d : diags)
        std::cerr << "  diag: line " << d.line << ": " << d.message << "\n";
      ++failures;
    } else {
      std::cerr << "PASS: assignment to mutable variable allowed\n";
    }
  }

  return failures;
}
#endif // UNIT_TEST_TYPECHECKER

void type_checker::visit(ast_try_expr &e) {
  if (e.inner)
    e.inner->accept(*this);

  type_info inner_type = last_expr_type_.value_or(type_unknown);

  // Parse generic type to check if it's Option or Result
  auto parts = parse_generic_type_string(inner_type.name);

  if (parts.base_name == "option" || parts.base_name == "Option") {
    if (parts.type_args.size() == 1) {
      // option<T> -> T
      last_expr_type_ =
          type_info{parts.type_args[0], is_primitive_name(parts.type_args[0])};
    } else {
      add_error(e.line, "Invalid Option type: expected 1 generic argument");
      last_expr_type_ = type_unknown;
    }
  } else if (parts.base_name == "result" || parts.base_name == "Result") {
    if (parts.type_args.size() == 2) {
      // result<T, E> -> T
      last_expr_type_ =
          type_info{parts.type_args[0], is_primitive_name(parts.type_args[0])};
    } else {
      add_error(e.line, "Invalid Result type: expected 2 generic arguments");
      last_expr_type_ = type_unknown;
    }
  } else {
    add_error(
        e.line,
        "The '?' operator can only be used on Option or Result types, not '" +
            inner_type.name + "'");
    last_expr_type_ = type_unknown;
  }
}

const symbol *type_checker::lookup_imported(const std::string &name) const {
  auto fq = resolve_imported_symbol(name);
  if (!fq.has_value())
    return nullptr;
  return symbols_.lookup(*fq);
}

bool type_checker::check_trait_bound(const std::string &type_name,
                                     const std::string &trait_name) const {
  // Bounds and implementation declarations can use different spellings for
  // the same imported types. Resolve both in the active module/import context
  // before comparing them against the canonical implementation registry.
  auto &checker = *const_cast<type_checker *>(this);
  const std::string resolved_type = checker.normalize_trait_type(type_name);
  const std::string resolved_trait = checker.normalize_trait_type(trait_name);
  if (!checker.find_trait(resolved_trait))
    return false;
  // A symbolic parameter carries a real contract even before specialization.
  if (const auto *parameter = symbols_.lookup(resolved_type)) {
    for (const auto &bound : parameter->bounds)
      if (checker.normalize_trait_type(bound) == resolved_trait)
        return true;
  }
  const auto key = std::make_pair(resolved_type, resolved_trait);
  if (!checking_trait_bounds_.insert(key).second)
    return false;
  struct bound_guard {
    std::set<std::pair<std::string, std::string>> &active;
    std::pair<std::string, std::string> key;
    ~bound_guard() { active.erase(key); }
  } guard{checking_trait_bounds_, key};

  for (const auto &implementation : trait_impls_) {
    std::map<std::string, std::string> substitutions;
    std::function<bool(const std::string &, const std::string &)> match =
        [&](const std::string &pattern, const std::string &concrete) {
      if (implementation.generic_bounds.count(pattern)) {
        auto [found, inserted] = substitutions.emplace(pattern, concrete);
        return inserted || found->second == concrete;
      }
      const auto pattern_parts = checker.parse_generic_type_string(pattern);
      const auto concrete_parts = checker.parse_generic_type_string(concrete);
      if (pattern_parts.base_name != concrete_parts.base_name ||
          pattern_parts.type_args.size() != concrete_parts.type_args.size())
        return false;
      for (size_t i = 0; i < pattern_parts.type_args.size(); ++i)
        if (!match(pattern_parts.type_args[i], concrete_parts.type_args[i]))
          return false;
      return true;
    };
    if (!match(implementation.target_type, resolved_type) ||
        !match(implementation.trait_name, resolved_trait))
      continue;
    bool valid = true;
    for (const auto &parameter : implementation.generic_bounds) {
      const auto argument = substitutions.find(parameter.first);
      if (argument == substitutions.end()) {
        valid = false;
        break;
      }
      for (const auto &bound : parameter.second) {
        const auto concrete_bound = checker.normalize_trait_type(bound, substitutions);
        if (!check_trait_bound(argument->second, concrete_bound)) {
          valid = false;
          break;
        }
      }
      if (!valid) break;
    }
    if (valid) return true;
  }
  return false;
}

std::string type_checker::instantiate_generic_type(
    const std::string &generic_type_name,
    const std::map<std::string, std::string> &substitutions) {
  // std::cerr << "[instantiate_generic_type] '" << generic_type_name << "'" <<
  // std::endl; Recursion guard for type string instantiation
  static thread_local int recursion_depth = 0;
  if (recursion_depth > 100) {
    std::cerr << "instantiate_generic_type recursion depth exceeded! "
              << generic_type_name << std::endl;
    return generic_type_name;
  }
  recursion_depth++;
  struct DepthGuard {
    ~DepthGuard() { recursion_depth--; }
  } depth_guard;

  if (substitutions.count(generic_type_name)) {
    // std::cerr << "[instantiate] Substituting '" << generic_type_name << "' ->
    // '" << substitutions.at(generic_type_name) << "'\n";
  }

  // A function signature is structural, not a generic base whose first
  // '<' happens to occur in one of its parameters. Recurse through both sides
  // so fn(T) -> T and nested callbacks retain concrete call contracts.
  if (const auto function = parse_callable_signature(generic_type_name)) {
    std::string result = "fn(";
    for (std::size_t index = 0; index < function->first.size(); ++index) {
      if (index) result += ", ";
      result += instantiate_generic_type(function->first[index], substitutions);
    }
    return result + ") -> " + instantiate_generic_type(function->second, substitutions);
  }

  // Several enum payload fields are a structural list, not a generic name.
  // Substitute each field without dropping a nested tuple's surrounding list.
  if (generic_type_name.size() >= 2 && generic_type_name.front() == '(' &&
      generic_type_name.back() == ')') {
    const auto fields = parse_generic_type_string(
        "tuple<" + generic_type_name.substr(1, generic_type_name.size() - 2) + ">");
    std::string result = "(";
    for (std::size_t index = 0; index < fields.type_args.size(); ++index) {
      if (index) result += ", ";
      result += instantiate_generic_type(fields.type_args[index], substitutions);
    }
    return result + ")";
  }

  auto parts = parse_generic_type_string(generic_type_name);

  if (parts.type_args.empty()) {
    auto it = substitutions.find(parts.base_name);
    if (it != substitutions.end()) {
      return it->second;
    }
    const auto split = parts.base_name.find("::");
    if (split != std::string::npos) {
      const auto receiver = substitutions.find(parts.base_name.substr(0, split));
      if (receiver != substitutions.end()) {
        const auto concrete = parse_generic_type_string(receiver->second);
        const auto owner = resolve_type_name_with_imports(concrete.base_name).value_or(concrete.base_name);
        const auto owners = associated_owners_.find(owner);
        const auto item = parts.base_name.substr(split + 2);
        if (owners != associated_owners_.end()) {
          for (const auto *impl : owners->second) {
            if (impl->generic_params.size() != concrete.type_args.size()) continue;
            for (const auto &slot : impl->associated_types) {
              if (slot.name != item || !slot.type_name) continue;
              std::map<std::string, std::string> bindings;
              for (size_t i = 0; i < concrete.type_args.size(); ++i)
                bindings[impl->generic_params[i].name] = concrete.type_args[i];
              return instantiate_generic_type(*slot.type_name, bindings);
            }
          }
        }
        return receiver->second + "::" + item;
      }
    }
    return generic_type_name;
  }

  std::string result = parts.base_name + "<";
  for (size_t i = 0; i < parts.type_args.size(); ++i) {
    if (i > 0)
      result += ", ";
    result += instantiate_generic_type(parts.type_args[i], substitutions);
  }
  result += ">";
  return result;
}

bool type_checker::validate_generic_args(
    const std::vector<ast_generic_param> &params,
    const std::vector<std::string> &type_args, int line) {
  // Validate that each type argument satisfies the bounds on the corresponding
  // generic parameter.
  bool all_valid = true;

  size_t count = std::min(params.size(), type_args.size());
  std::map<std::string, std::string> substitutions;
  for (size_t i = 0; i < count; ++i)
    substitutions[params[i].name] = normalize_trait_type(type_args[i]);
  for (size_t i = 0; i < count; ++i) {
    const auto &param = params[i];
    const std::string &type_arg = type_args[i];

    // Check each bound on this parameter
    for (const auto &bound : param.bounds) {
      const auto concrete_bound = normalize_trait_type(bound, substitutions);
      if (!check_trait_bound(type_arg, concrete_bound)) {
        add_error(line, "Type '" + type_arg + "' does not implement trait '" +
                            bound + "' required by generic parameter '" +
                            param.name + "'");
        all_valid = false;
      }
    }
  }

  // Check for missing type arguments
  if (type_args.size() < params.size()) {
    add_error(line, "Not enough type arguments provided. Expected " +
                        std::to_string(params.size()) + ", got " +
                        std::to_string(type_args.size()));
    all_valid = false;
  }

  return all_valid;
}

// ----------------------------------------------------------------------------
// Module System Helpers
// ----------------------------------------------------------------------------

bool type_checker::is_symbol_visible(const symbol *sym,
                                     const std::string &from_module) const {
  if (!sym)
    return false;

  // Public symbols are always visible
  if (sym->visibility == visibility_kind::visibility_public)
    return true;

  // Check if symbol has a module context
  if (!sym->module.has_value()) {
    // Symbols without module are visible if in same scope (handled by lookup)
    // or if we treat them as global/prelude.
    // For now, assume visible if found.
    return true;
  }

  const std::string &sym_mod = *sym->module;

  // Private: only visible in same module
  if (sym->visibility == visibility_kind::visibility_private) {
    return sym_mod == from_module;
  }

  // Pub(crate): visible anywhere in same crate (project)
  // For MVP, we assume single crate, so equivalent to public
  if (sym->visibility == visibility_kind::visibility_crate) {
    return true;
  }

  // Pub(super): visible in parent module
  if (sym->visibility == visibility_kind::visibility_super) {
    // Check if from_module is a child of sym_mod's parent
    // Simple check: is from_module starts with parent of sym_mod?
    auto last_sep = sym_mod.rfind("::");
    std::string parent =
        (last_sep == std::string::npos) ? "" : sym_mod.substr(0, last_sep);

    if (parent.empty())
      return true; // Root parent
    return from_module.find(parent) == 0;
  }

  return false;
}

std::string type_checker::export_target(const std::string &path) const {
  const auto binding = reexports_.find(path);
  return binding == reexports_.end() ? path : binding->second;
}

std::string type_checker::expand_module_alias(const std::string &requested_path) const {
  // Namespace aliases belong to their declaring module. The parser's symbol
  // table is separate from this checker, so expand the exact predeclared alias
  // map here as we already do for module globals and fault identities.
  std::string qualified_path = requested_path;
  const auto aliases = global_namespace_aliases_.find(current_module_.value_or(""));
  if (aliases != global_namespace_aliases_.end()) {
    std::set<std::string> expanded;
    for (;;) {
      const auto split = qualified_path.find("::");
      if (split == std::string::npos) break;
      const auto prefix = qualified_path.substr(0, split);
      const auto alias = aliases->second.find(prefix);
      if (alias == aliases->second.end()) break;
      if (!expanded.insert(prefix).second || expanded.size() > 64) return {};
      qualified_path = alias->second + qualified_path.substr(split);
    }
  }
  return export_target(qualified_path);
}

const symbol *
type_checker::resolve_qualified_name(const std::string &requested_path) const {
  const auto qualified_path = expand_module_alias(requested_path);
  if (qualified_path.empty()) return nullptr;
  // Split path: std::io::println -> ["std", "io", "println"]
  std::vector<std::string> parts;
  size_t start = 0;
  size_t end = qualified_path.find("::");
  while (end != std::string::npos) {
    parts.push_back(qualified_path.substr(start, end - start));
    start = end + 2;
    end = qualified_path.find("::", start);
  }
  parts.push_back(qualified_path.substr(start));

  if (parts.empty())
    return nullptr;

  // For MVP, we don't have a full module tree structure in memory.
  // We rely primarily on the type-checker symbol table for fully qualified
  // symbol names (module::symbol).

  // Strategy 1: Try full path lookup directly.
  const symbol *sym = symbols_.lookup(qualified_path);
  if (sym) {
    // Check visibility
    std::string current = current_module_.value_or("");
    if (is_symbol_visible(sym, current)) {
      return sym;
    }

    // Temporary workaround: treat module symbols as visible when imported from
    // other modules
    if (!current.empty() && sym->module.has_value() &&
        sym->module.value() != current) {
      return sym; // Allow access to imported module symbols
    }

    // Additional workaround: for nyus_simple specifically, always allow access
    if (sym->module.has_value() && sym->module.value() == "nyus_simple") {
      return sym;
    }
  }

  // Strategy 2: Attempt alias expansion on prefix segments.
  // We attempt to find a registered namespace alias among prefix segments and,
  // if found, expand it and attempt to resolve the resulting candidate.
  // Example:
  //  alias -> "long::nested::path"
  //  alias::Type -> long::nested::path::Type
  std::string current = current_module_.value_or("");
  for (size_t prefixLen = 1; prefixLen < parts.size(); ++prefixLen) {
    // Build prefix string composed of the first `prefixLen` segments.
    std::string prefix;
    for (size_t i = 0; i < prefixLen; ++i) {
      if (i)
        prefix += "::";
      prefix += parts[i];
    }

    // Try to resolve the prefix as a symbol which might be a namespace alias.
    const symbol *prefixSym = symbols_.lookup(prefix);
    if (!prefixSym)
      continue;

    // If it's a type-like symbol (alias) with a recorded target module path,
    // attempt to replace the prefix with the alias's `type_name` and re-run a
    // lookup.
    if (prefixSym->kind == symbol_kind::type_symbol && prefixSym->type_name) {
      std::string alias_target = *prefixSym->type_name;

      // Compose rest path after the prefix
      std::string rest;
      for (size_t i = prefixLen; i < parts.size(); ++i) {
        if (!rest.empty())
          rest += "::";
        rest += parts[i];
      }

      std::string candidate = alias_target;
      if (!rest.empty())
        candidate += "::" + rest;

      // Try direct lookup for the candidate
      const symbol *resolved = symbols_.lookup(candidate);
      if (resolved && is_symbol_visible(resolved, current)) {
        return resolved;
      }

      // Additional attempt: sometimes a symbol may be registered as
      // `alias_target::LastSegment` (module::name) - try that as well by
      // attempting candidate built from alias target + last segment only.
      if (!rest.empty()) {
        size_t lastSep = rest.rfind("::");
        std::string lastSeg =
            (lastSep == std::string::npos) ? rest : rest.substr(lastSep + 2);
        std::string candidate2 = alias_target + "::" + lastSeg;
        const symbol *resolved2 = symbols_.lookup(candidate2);
        if (resolved2 && is_symbol_visible(resolved2, current)) {
          return resolved2;
        }
      }
    }
  }

  return nullptr;
}

type_info type_checker::resolve_global_type(const symbol &variable) {
  const auto caller_module = current_module_;
  current_module_ = variable.module;
  const auto result = resolve_type(normalize_trait_type(
      variable.type_name.value_or("any")));
  current_module_ = caller_module;
  return result;
}

std::optional<std::string>
type_checker::resolve_source_global(const std::string &name, int line) {
  const std::string module = current_module_.value_or("");
  const std::string local = module.empty() ? name : module + "::" + name;
  if (global_declarations_.count(local)) return local;
  if (global_declarations_.count(name)) return name;
  if (name.find("::") != std::string::npos) {
    const auto candidate = expand_module_alias(name);
    if (global_declarations_.count(candidate)) return candidate;
    if (const auto *symbol = resolve_qualified_name(name);
        symbol && global_declarations_.count(symbol->name))
      return symbol->name;
  }
  std::set<std::string> candidates;
  for (const auto *import : global_imports_[module]) {
    if (!import->names.empty() &&
        std::find(import->names.begin(), import->names.end(), name) == import->names.end())
      continue;
    const bool named = !import->names.empty();
    const auto candidate = export_target(
        import->module_path.empty() ? name : import->module_path + "::" + name);
    const auto declaration = global_declarations_.find(candidate);
    if (declaration == global_declarations_.end()) continue;
    // A whole-module import does not introduce another module's private
    // storage into the caller's namespace. Let identifier resolution bind the
    // caller's own function; explicit private access diagnostics and the
    // ambiguity checks for exported globals are unaffected.
    if (!named &&
        declaration->second->get_visibility() == visibility_kind::visibility_private) {
      const auto *own = symbols_.lookup(local);
      if (own && own->kind == symbol_kind::function_symbol &&
          own->module == current_module_)
        continue;
    }
    candidates.insert(candidate);
  }
  if (candidates.size() > 1) {
    add_error(line, "Ambiguous imported global '" + name + "'; qualify its module explicitly");
    return std::string{};
  }
  return candidates.empty() ? std::nullopt : std::optional<std::string>(*candidates.begin());
}

std::optional<std::string>
type_checker::resolve_imported_declaration(const std::string &name, symbol_kind kind,
                                           std::optional<int> line) {
  const auto module = current_module_.value_or("");
  const auto scope = global_imports_.find(module);
  if (name.find("::") != std::string::npos || scope == global_imports_.end())
    return resolve_imported_symbol(name);

  // The general import map retains only one entry per spelling. Inspect the
  // original edges so competing selectors survive, and compare the targets
  // so two paths through the same façade count only once.
  std::set<std::string> candidates;
  bool selected = false;
  for (const auto *edge : scope->second) {
    if (!edge->names.empty()) {
      if (std::find(edge->names.begin(), edge->names.end(), name) == edge->names.end())
        continue;
      if (!selected) candidates.clear();
      selected = true;
    } else if (selected) continue;
    const auto path = export_target(edge->module_path + "::" + name);
    const auto *binding = symbols_.lookup(path);
    if (!binding || binding->kind != kind || !binding->defining_node ||
        !is_symbol_visible(binding, module)) continue;
    const auto node = binding->defining_node->kind;
    if (node == ast_node_kind::function_decl_node || node == ast_node_kind::struct_decl_node ||
        node == ast_node_kind::class_decl_node || node == ast_node_kind::type_alias_decl_node)
      candidates.insert(path);
  }
  // Preserve the ordinary fallback for private names and other declarations.
  if (candidates.empty()) return resolve_imported_symbol(name);
  if (candidates.size() == 1) return *candidates.begin();
  if (line) {
    std::string choices;
    for (const auto &candidate : candidates) {
      if (!choices.empty()) choices += ", ";
      choices += "'" + candidate + "'";
    }
    const std::string subject = kind == symbol_kind::function_symbol ? "function" : "type";
    add_error(*line, "Ambiguous imported " + subject + " '" + name + "' matches " + choices,
              "Qualify the " + subject + " with its module or select it from just one import");
    // Even diagnostic recovery must never emit an arbitrary call target.
    requires_feature_check_ = true;
  }
  return std::string{};
}

std::optional<std::string>
type_checker::resolve_imported_symbol(const std::string &name) const {
  if (name.find("::") != std::string::npos) {
    const auto expanded = expand_module_alias(name);
    if (expanded != name && symbols_.lookup(expanded)) return expanded;
    return std::nullopt;
  }
  const auto it = imports_.find(current_module_.value_or("<global>"));
  if (it == imports_.end()) return std::nullopt;
  const auto &bindings = it->second;
  const auto named = bindings.find(name);
  if (named != bindings.end() && !named->second.target_path.empty() &&
      named->second.target_path != "*")
    return export_target(named->second.target_path);
  for (const auto &[path, entry] : bindings) {
    if (!entry.target_path.empty() && entry.target_path != "*") continue;
    const auto candidate = export_target(path + "::" + name);
    if (symbols_.lookup(candidate)) return candidate;
  }
  return std::nullopt;
}

void type_checker::visit(ast_allocate_expr &e) {
  // Check size is numeric
  e.size->accept(*this);
  type_info size_type = last_expr_type_.value_or(type_unknown);

  bool is_numeric = (size_type.name == "i32" || size_type.name == "i64" ||
                     size_type.name == "u32" || size_type.name == "u64" ||
                     size_type.name == "usize");

  if (!is_numeric) {
    add_error(e.line,
              "Allocate size must be numeric, got '" + size_type.name + "'");
  }

  // Resolve target type T
  type_info target_type = resolve_type(e.type_name);
  if (target_type.name == "unknown") {
    add_error(e.line, "Unknown type '" + e.type_name + "' in allocate");
  }

  if (type_requires_dynamic_initialization(target_type.name)) {
    const std::string message = "Allocate cannot create uninitialized '" + target_type.name +
        "' storage containing anything; construct initialized values in an array instead";
    add_error(e.line, message);
    e.rejected_dynamic_operation = message;
  }

  // Result type is ptr<T>
  std::string ptr_type = "ptr<" + target_type.name + ">";
  last_expr_type_ = resolve_type(ptr_type);
  e.type_name = target_type.name;
  e.inferred_type = last_expr_type_->name;
}

void type_checker::visit(ast_deallocate_stmt &s) {
  s.ptr->accept(*this);
  type_info ptr_type = last_expr_type_.value_or(type_unknown);

  // Check if it's a pointer type
  if (ptr_type.name.find("ptr<") != 0) {
    add_error(s.line,
              "Deallocate expects a pointer, got '" + ptr_type.name + "'");
  }
}

std::optional<std::string>
type_checker::resolve_fault_struct(const std::string &name, int line) {
  // Check the source spelling before expanding type aliases. Checking only
  // the canonical target would let another module name a private alias of a
  // public record. Namespace aliases are lexical prefixes, not nominal types.
  std::function<std::optional<std::string>(const std::string &)> checked_spelling =
      [&](const std::string &spelling) -> std::optional<std::string> {
    const auto written = parse_generic_type_string(spelling);
    std::string base = written.base_name;
    std::set<std::string> prefixes;
    const auto aliases = global_namespace_aliases_.find(current_module_.value_or(""));
    if (aliases != global_namespace_aliases_.end()) {
      while (base.find("::") != std::string::npos) {
        const auto split = base.find("::");
        const auto alias = aliases->second.find(base.substr(0, split));
        if (alias == aliases->second.end()) break;
        if (!prefixes.insert(base.substr(0, split)).second) {
          add_error(line, "Cyclic namespace alias in fault type '" + spelling + "'");
          return std::nullopt;
        }
        base = alias->second + base.substr(split);
      }
    }
    const auto resolved_name = resolve_type_name_with_imports(base).value_or(base);
    const symbol *source_type = symbols_.lookup(resolved_name);
    if (source_type && !is_symbol_visible(source_type, current_module_.value_or(""))) {
      add_error(line, "Fault type spelling '" + spelling + "' is private to its defining module");
      return std::nullopt;
    }
    std::string resolved = resolved_name;
    if (!written.type_args.empty()) {
      resolved += "<";
      for (std::size_t index = 0; index < written.type_args.size(); ++index) {
        const auto argument = checked_spelling(written.type_args[index]);
        if (!argument) return std::nullopt;
        if (index) resolved += ", ";
        resolved += *argument;
      }
      resolved += ">";
    }
    return resolved;
  };
  const auto spelling = checked_spelling(name);
  if (!spelling) return std::nullopt;
  const auto canonical = resolve_type(*spelling).name;
  const auto parts = parse_generic_type_string(canonical);
  const symbol *declared = symbols_.lookup(parts.base_name);
  if (!declared || declared->kind != symbol_kind::type_symbol ||
      !declared->defining_node ||
      declared->defining_node->kind != ast_node_kind::struct_decl_node) {
    add_error(line, "Fault payload must have a concrete struct type, got '" + canonical + "'");
    return std::nullopt;
  }
  const auto &structure = static_cast<const ast_struct_decl &>(*declared->defining_node);
  if (structure.generic_params.size() != parts.type_args.size()) {
    add_error(line, "Fault payload requires exact concrete generic arguments for '" + canonical + "'");
    return std::nullopt;
  }
  std::function<bool(const std::string &)> valid_argument = [&](const std::string &argument) {
    const auto inner = parse_generic_type_string(argument);
    if (inner.base_name == "any" || inner.base_name == "void" ||
        inner.base_name.empty() || inner.base_name.front() == '<' ||
        !symbols_.lookup(inner.base_name))
      return false;
    return std::all_of(inner.type_args.begin(), inner.type_args.end(), valid_argument);
  };
  if (!std::all_of(parts.type_args.begin(), parts.type_args.end(), valid_argument)) {
    add_error(line, "Fault payload requires resolved concrete generic arguments for '" + canonical + "'");
    return std::nullopt;
  }
  if (!is_symbol_visible(declared, current_module_.value_or(""))) {
    add_error(line, "Fault type '" + canonical + "' is private to its defining module");
    return std::nullopt;
  }
  return canonical;
}

void type_checker::visit(ast_attempt_stmt &s) {
  s.fault_checked = false;
  checked_attempts_.push_back(&s);
  const auto before = diagnostics_.size();
  if (s.body) {
    symbols_.enter_scope();
    s.body->accept(*this);
    symbols_.leave_scope();
  }

  bool exhaustive = false;
  for (auto &handler : s.handlers) {
    if (handler) {
      if (exhaustive)
        add_error(handler->line, "Unreachable fault handler after an unguarded catch-all");
      handler->accept(*this);
      exhaustive = exhaustive || (!handler->fault_type && !handler->guard);
    }
  }

  // Type-check the recover block if present
  if (s.recover) {
    symbols_.enter_scope();
    s.recover->accept(*this);
    symbols_.leave_scope();
  }
  s.fault_checked = diagnostics_.size() == before;
}

void type_checker::visit(ast_fault_handler &h) {
  h.fault_checked = false;
  h.checked_fault_type.reset();
  checked_fault_handlers_.push_back(&h);
  const auto before = diagnostics_.size();
  if (h.fault_type)
    h.checked_fault_type = resolve_fault_struct(*h.fault_type, h.line);

  // Enter a new scope for the handler body and bind the fault variable
  symbols_.enter_scope();

  // Register the fault variable in the handler's scope
  const std::string fault_var_type = h.fault_type
      ? h.checked_fault_type.value_or("<unknown>") : "<opaque-fault-token>";
  if (!symbols_.insert_symbol_with_context(
          h.variable, symbol_kind::variable_symbol, &h,
          std::optional<std::string>(fault_var_type), false,
          visibility_kind::visibility_private, current_module_)) {
    add_error(h.line, "Variable '" + h.variable + "' already declared");
  }

  // Type-check the guard condition if present
  if (h.guard) {
    last_expr_type_.reset();
    h.guard->accept(*this);
    if (!last_expr_type_ || last_expr_type_->name != "bool") {
      add_error(h.line, "Fault handler guard condition must be boolean, got '" +
                            last_expr_type_.value_or(type_unknown).name + "'");
    }
  }

  // Type-check the handler body
  if (h.body) {
    h.body->accept(*this);
  }

  symbols_.leave_scope();
  h.fault_checked = diagnostics_.size() == before;
}

void type_checker::visit(ast_raise_stmt &s) {
  s.fault_checked = false;
  s.checked_fault_type.reset();
  s.checked_rethrow_handler = nullptr;
  checked_raises_.push_back(&s);
  const auto before = diagnostics_.size();
  if (!s.fault_expr) {
    add_error(s.line, "Raise statement missing fault expression");
    return;
  }
  if (s.fault_expr->kind == ast_node_kind::identifier_expr_node) {
    const auto &identifier = static_cast<const ast_identifier_expr &>(*s.fault_expr);
    const symbol *binding = symbols_.lookup_non_global(identifier.name);
    if (binding && binding->defining_node &&
        binding->defining_node->kind == ast_node_kind::fault_handler_node) {
      const auto *handler = static_cast<const ast_fault_handler *>(binding->defining_node);
      if (!handler->fault_type) {
        s.checked_rethrow_handler = handler;
        s.fault_checked = true;
        return;
      }
    }
  }
  last_expr_type_.reset();
  s.fault_expr->accept(*this);
  s.checked_fault_type = resolve_fault_struct(last_expr_type_.value_or(type_unknown).name, s.line);
  s.fault_checked = diagnostics_.size() == before && s.checked_fault_type.has_value();
}

void type_checker::visit(ast_assert_expr &e) {
  const auto before = diagnostics_.size();
  e.checked_assertion = false;
  checked_tests_.push_back(&e.checked_assertion);
  if (e.method == "yes") e.method = "true";
  if (e.method == "no") e.method = "false";
  const bool boolean = e.method == "true" || e.method == "false";
  const bool equality = e.method == "equal" || e.method == "not_equal";
  const bool ordered = e.method == "greater_than" || e.method == "greater_or_equal" ||
      e.method == "less_than" || e.method == "less_or_equal";
  const std::size_t arity = boolean ? 1 : 2;
  if (!boolean && !equality && !ordered)
    add_error(e.line, "Unsupported assertion method assert." + e.method +
        "; use true, false, equal, not_equal, or an ordered scalar comparison");
  if (e.args.size() < arity || e.args.size() > arity + 1)
    add_error(e.line, "assert." + e.method + " requires " + std::to_string(arity) +
        " argument(s) and at most one optional text message");
  std::vector<std::string> types;
  for (auto &argument : e.args) {
    if (argument) argument->accept(*this);
    const auto type = last_expr_type_.value_or(type_unknown).name;
    types.push_back(type);
    if (argument) argument->inferred_type = type;
  }
  const auto numeric = [](const std::string &t) {
    return t == "i32" || t == "i64" || t == "u8" || t == "f32" || t == "f64";
  };
  const auto text = [](const std::string &t) { return t == "String" || t == "text"; };
  if (boolean && !types.empty() && types[0] != "bool")
    add_error(e.line, "assert." + e.method + " requires a boolean condition, got '" + types[0] + "'");
  if ((equality || ordered) && types.size() >= 2) {
    const bool numbers = numeric(types[0]) && numeric(types[1]);
    const bool equal_supported = equality && ((text(types[0]) && text(types[1])) ||
        (types[0] == "bool" && types[1] == "bool"));
    if (!numbers && !equal_supported)
      add_error(e.line, "assert." + e.method + " requires comparable scalar" +
          std::string(equality ? " or text" : "") + " operands, got '" + types[0] + "' and '" + types[1] + "'");
  }
  if (types.size() == arity + 1 && !text(types.back()))
    add_error(e.line, "Assertion message must be text, got '" + types.back() + "'");
  last_expr_type_ = type_void;
  e.inferred_type = "void";
  e.ast_expr::inferred_type = "void";
  e.checked_assertion = diagnostics_.size() == before;
}

void type_checker::visit(ast_hotreload_expr &e) {
  // Valid hotreload methods (from intrinsic specification)
  static const std::map<std::string, std::pair<int, std::string>>
      valid_methods = {
          // Method name -> (arg count, return type)
          {"enable", {0, "void"}},
          {"disable", {0, "void"}},
          {"is_enabled", {0, "bool"}},
          {"version", {0, "i32"}},
          {"point", {0, "i32"}},
          {"run", {0, "i32"}},
          {"check_now", {0, "void"}},
          {"before_reload", {1, "void"}}, // fn() -> ()
          {"after_reload", {1, "void"}},  // fn(i32) -> ()
          {"on_error", {1, "void"}},      // fn(text) -> ()
          {"last_reload_time", {0, "i64"}},
          {"watched_files", {0, "vec<text>"}},
          {"watch_file", {1, "void"}},          // text
          {"unwatch_file", {1, "void"}},        // text
          {"set_debounce_ms", {1, "void"}},     // i32
          {"set_watch_recursive", {1, "void"}}, // bool
      };

  // Validate method name
  if (valid_methods.find(e.method) == valid_methods.end()) {
    add_error(e.line, "Unknown hotreload method: hotreload." + e.method);
    last_expr_type_ = type_void;
    return;
  }

  auto &method_info = valid_methods.at(e.method);
  int expected_args = method_info.first;
  std::string return_type = method_info.second;

  // Validate argument count
  if (e.args.size() != static_cast<size_t>(expected_args)) {
    add_error(e.line, "hotreload." + e.method + " expects " +
                          std::to_string(expected_args) + " argument(s), got " +
                          std::to_string(e.args.size()));
    last_expr_type_ = type_void;
    return;
  }

  // Type check arguments based on method
  if (e.method == "watch_file" || e.method == "unwatch_file") {
    // Expect text/String argument
    if (!e.args.empty()) {
      e.args[0]->accept(*this);
      if (last_expr_type_ && last_expr_type_->name != "String" &&
          last_expr_type_->name != "text" && last_expr_type_->name != "any") {
        add_error(e.line, "hotreload." + e.method +
                              " expects text/String argument, got '" +
                              last_expr_type_->name + "'");
      }
    }
  } else if (e.method == "set_debounce_ms") {
    // Expect i32 argument
    if (!e.args.empty()) {
      e.args[0]->accept(*this);
      if (last_expr_type_ && last_expr_type_->name != "i32" &&
          last_expr_type_->name != "any") {
        add_error(e.line,
                  "hotreload.set_debounce_ms expects i32 argument, got '" +
                      last_expr_type_->name + "'");
      }
    }
  } else if (e.method == "set_watch_recursive") {
    // Expect bool argument
    if (!e.args.empty()) {
      e.args[0]->accept(*this);
      if (last_expr_type_ && last_expr_type_->name != "bool" &&
          last_expr_type_->name != "any") {
        add_error(e.line,
                  "hotreload.set_watch_recursive expects bool argument, got '" +
                      last_expr_type_->name + "'");
      }
    }
  } else if (e.method == "before_reload" || e.method == "after_reload" ||
             e.method == "on_error") {
    // Expect function/lambda argument
    if (!e.args.empty()) {
      e.args[0]->accept(*this);
      // TODO: Validate function signature matches expected callback type
    }
  }

  // Set return type
  if (return_type == "void") {
    last_expr_type_ = type_void;
  } else if (return_type == "bool") {
    last_expr_type_ = type_bool;
  } else if (return_type == "i32") {
    last_expr_type_ = type_i32;
  } else if (return_type == "i64") {
    last_expr_type_ = resolve_type("i64");
  } else if (return_type == "vec<text>") {
    last_expr_type_ = resolve_type("vec<text>");
  } else {
    last_expr_type_ = type_void;
  }

  e.inferred_type = return_type;
}

void type_checker::visit(ast_if_expr &e) {
  // Conditions and both value arms are checked, even when the condition is a
  // constant. A dead arm cannot silently turn an unrelated value into zero.
  if (e.condition) {
    e.condition->accept(*this);
    if (!last_expr_type_ || last_expr_type_->name != "bool")
      add_error(e.line, "If expression condition must be boolean");
  }

  // Type-check then-branch and capture its type
  std::optional<type_info> then_type;
  if (e.then_expr) {
    e.then_expr->accept(*this);
    then_type = last_expr_type_;
  }

  // Type-check else-branch and capture its type
  std::optional<type_info> else_type;
  if (e.else_expr) {
    e.else_expr->accept(*this);
    else_type = last_expr_type_;
  }

  if (!then_type || !else_type) {
    add_error(e.line, "If expression requires then and else value branches");
    last_expr_type_ = type_unknown;
  } else if (then_type->name == "void" || else_type->name == "void") {
    add_error(e.line, "If expression branches must produce values");
    last_expr_type_ = type_unknown;
  } else if (const auto promoted = promoted_scalar_join(then_type->name,
                                                        else_type->name)) {
    last_expr_type_ = resolve_type(*promoted);
  } else if ((then_type->name == "bool") != (else_type->name == "bool") ||
             !are_types_compatible(*then_type, *else_type)) {
    add_error(e.line, "If expression branch types must be consistent: '" +
                          then_type->name + "' vs '" + else_type->name + "'");
    last_expr_type_ = type_unknown;
  } else {
    last_expr_type_ = then_type;
  }

  if (last_expr_type_)
    e.inferred_type = last_expr_type_->name;
}

void type_checker::visit(ast_ref_expr &e) {
  // Visit operand to get its type
  e.operand->accept(*this);
  type_info operand_type = last_expr_type_.value_or(type_unknown);
  check_reference_handle(e, *e.operand, operand_type);

  // The ref expression has type ref<T>
  std::string ref_type_name = "ref<" + operand_type.name + ">";
  last_expr_type_ = resolve_type(ref_type_name);
  e.inferred_type = last_expr_type_->name;
}

void type_checker::visit(ast_lambda_expr &e) {
  struct inline_scope { bool &value; bool saved; ~inline_scope() { value = saved; } } inline_guard{inline_test_, inline_test_};
  inline_test_ = false;
  struct control_scope {
    std::vector<control_context> &contexts;
    std::vector<control_context> saved;
    bool &in_loop;
    bool saved_loop;
    ~control_scope() { contexts = std::move(saved); in_loop = saved_loop; }
  } controls{control_contexts_, std::move(control_contexts_), in_loop_, in_loop_};
  control_contexts_.clear();
  in_loop_ = false;

  for (auto &parameter : e.params) {
    parameter.checked_binding_reference = false;
    if (parameter.is_ref)
      add_error(parameter.line, "Reference parameters are unavailable on anonymous functions");
  }
  e.checked_callable_parameters = callable_parameters(e.params);
  // Build function type: fn(T1, T2, ...) -> R
  std::string fn_type = "fn(";
  for (size_t i = 0; i < e.params.size(); ++i) {
    if (i > 0)
      fn_type += ", ";
    fn_type += e.params[i].type_name.value_or("any");
  }
  fn_type += ") -> " + e.return_type.value_or("void");

  // Enter lambda scope, check body
  symbols_.enter_scope();
  for (const auto &p : e.params) {
    if (symbols_.insert_symbol_with_context(
        p.name, symbol_kind::variable_symbol, nullptr, p.type_name, p.is_mut,
        visibility_kind::visibility_private, std::nullopt)) {
      if (auto *binding = symbols_.lookup_mut(p.name))
        binding->semantic_id = semantic_declaration(p.name, "parameter",
            p.type_name.value_or(""), diagnostic_source_file_, p.name_span);
    }
  }

  // Save current return type and set for lambda
  auto old_return_type = current_function_return_type_;
  current_function_return_type_ = resolve_type(e.return_type.value_or("void"));

  if (e.body) {
    e.body->accept(*this);
  }

  // Restore original return type
  current_function_return_type_ = old_return_type;

  symbols_.leave_scope();

  last_expr_type_ = type_info{fn_type, true};
}

void type_checker::record_scalar_text_call(
    const ast_call_expr &call, const symbol &callee,
    const std::map<std::string, std::string> &substitutions) {
  if (!callee.defining_node ||
      callee.defining_node->kind != ast_node_kind::function_decl_node) return;
  scalar_text_call edge;
  edge.caller = scalar_text_function_;
  edge.callee = static_cast<const ast_function_decl *>(callee.defining_node);
  edge.line = call.line;
  edge.source_file = diagnostic_source_file_;
  for (const auto &[name, argument] : substitutions) {
    const auto type = resolve_type(argument).name;
    edge.substitutions[name] = type;
    const auto *parameter = symbols_.lookup(type);
    if (parameter && parameter->is_generic_parameter) edge.open_types.insert(type);
  }
  scalar_text_calls_.push_back(std::move(edge));
}

void type_checker::validate_scalar_text_calls() {
  // Only actual open type parameters propagate. A composite such as array<T>
  // is already outside the scalar contract for every specialization.
  std::map<const ast_function_decl *, std::vector<const scalar_text_call *>> callers;
  for (const auto &edge : scalar_text_calls_) callers[edge.callee].push_back(&edge);
  std::vector<std::pair<const ast_function_decl *, std::string>> pending;
  for (const auto &[function, parameters] : scalar_text_requirements_)
    for (const auto &parameter : parameters) pending.emplace_back(function, parameter);
  for (std::size_t index = 0; index < pending.size(); ++index) {
    const auto [function, parameter] = pending[index];
    for (const auto *edge : callers[function]) {
      if (!edge->caller) continue;
      const auto argument = edge->substitutions.find(parameter);
      if (argument != edge->substitutions.end() && edge->open_types.count(argument->second) &&
          scalar_text_requirements_[edge->caller].insert(argument->second).second)
        pending.emplace_back(edge->caller, argument->second);
    }
  }
  std::set<std::tuple<std::string, int, const ast_function_decl *, std::string>> reported;
  for (const auto &edge : scalar_text_calls_) {
    const auto required = scalar_text_requirements_.find(edge.callee);
    if (required == scalar_text_requirements_.end()) continue;
    for (const auto &parameter : required->second) {
      const auto argument = edge.substitutions.find(parameter);
      const std::string type = argument == edge.substitutions.end()
          ? "<unresolved>" : argument->second;
      if (supports_scalar_text(type) || (edge.caller && edge.open_types.count(type))) continue;
      if (!reported.emplace(edge.source_file, edge.line, edge.callee, parameter).second) continue;
      diagnostic_source_scope source_scope(diagnostic_source_file_, edge.source_file);
      add_error(edge.line, "Function '" + edge.callee->name +
          "' interpolates generic type '" + parameter + "', but this call supplies '" +
          type + "'; expected text, bool, i32, i64, u8, f32 or f64; call an explicit formatter for other types");
    }
  }
}

void type_checker::visit(ast_interpolated_string_expr &e) {
  for (const auto &part : e.parts) {
    if (!part.is_literal && part.expression) {
      part.expression->accept(*this);
      const auto type = last_expr_type_ ? resolve_type(last_expr_type_->name).name : "unknown";
      part.expression->inferred_type = type;
      const auto *symbol = symbols_.lookup(type);
      // Generic bodies are emitted with concrete substitutions. Codegen
      // checks this same scalar contract again for every specialization.
      if (symbol && symbol->is_generic_parameter && scalar_text_function_)
        scalar_text_requirements_[scalar_text_function_].insert(type);
      if (!supports_scalar_text(type) && !(symbol && symbol->is_generic_parameter))
        add_error(part.expression->line,
            "Cannot interpolate value of type '" + type +
            "'; expected text, bool, i32, i64, u8, f32 or f64; "
            "call an explicit formatter for other types");
    }
  }
  last_expr_type_ = type_string;
  e.inferred_type = type_string.name;
}

void type_checker::visit(ast_boolean_literal &e) {
  last_expr_type_ = type_bool;
  e.inferred_type = "bool";
}

bool type_checker::instantiate_generic_node(
    const std::string &base_node_name, const std::string &instantiated_name,
    const std::vector<std::string> &type_args) {
  // std::cerr << "[instantiate] CHECK " << instantiated_name << " args=" <<
  // type_args.size() << "\n";
  if (symbols_.lookup(instantiated_name))
    return false;

  // A composite argument can still contain a scoped parameter. Materializing
  // Wrapper<Pair<TKey, TValue>> while those parameters are open queues a
  // supposedly concrete declaration whose fields are checked after their
  // scope has ended. Keep the template until every nested argument is closed.
  std::function<bool(const std::string &)> contains_open_parameter =
      [&](const std::string &type) {
    const symbol *local = symbols_.lookup_non_global(type);
    if (local && local->kind == symbol_kind::type_symbol &&
        !local->defining_node && !local->type_name)
      return true;
    const auto parts = parse_generic_type_string(type);
    for (const auto &argument : parts.type_args)
      if (contains_open_parameter(argument))
        return true;
    return false;
  };
  // Skip instantiation if any type arg is an unresolved generic parameter
  for (const auto &arg : type_args) {
    if (contains_open_parameter(arg))
      return false;
    const symbol *arg_sym = symbols_.lookup(arg);
    if (arg_sym && arg_sym->kind == symbol_kind::type_symbol &&
        !arg_sym->defining_node) {
      return false;
    }
    // Also check for common generic parameter patterns (single uppercase
    // letters)
    if (arg.size() == 1 && std::isupper(arg[0])) {
      return false;
    }
  }

  /* std::cerr << "[instantiate] START " << instantiated_name << " base=" <<
   * base_node_name << std::endl; */

  auto *base_sym = symbols_.lookup(base_node_name);

  if (!base_sym || !base_sym->defining_node ||
      base_sym->kind != symbol_kind::type_symbol) {
    /* std::cerr << "[instantiate] FAIL: Base symbol not found or invalid: " <<
     * base_node_name << "\n"; */
    return false;
  }

  // Debug helper
  static thread_local std::vector<std::string> instantiation_stack;
  if (instantiation_stack.size() > 50) {
    std::cerr << "Instantiation Recursion Exceeded! Stack:\n";
    for (const auto &s : instantiation_stack)
      std::cerr << " " << s << "\n";
    std::cerr << " Current: " << instantiated_name << std::endl;
    return false;
  }

  // Push instantiated_name to stack for cycle detection
  instantiation_stack.push_back(instantiated_name);
  struct Guard {
    ~Guard() { instantiation_stack.pop_back(); }
  } guard_inst;

  // Build unqualified AST name
  std::string unqualified_name = instantiated_name;

  // Scan backwards for last '::' ensuring valid bracket nesting (ignore ::
  // inside <...>)
  int depth = 0;
  size_t last_sep = std::string::npos;
  if (!instantiated_name.empty()) {
    for (size_t i = instantiated_name.size(); i > 0; --i) {
      char c = instantiated_name[i - 1];
      if (c == '>')
        depth++;
      else if (c == '<')
        depth--;
      else if (c == ':' && i > 1 && instantiated_name[i - 2] == ':' &&
               depth == 0) {
        last_sep = i - 2;
        break;
      }
    }
  }

  if (last_sep != std::string::npos) {
    unqualified_name = unqualified_name.substr(last_sep + 2);
  }

  // Create a stable generated identifier (replace < > : , and spaces).
  for (char &c : unqualified_name) {
    if (c == '<' || c == '>' || c == ',' || c == ' ' || c == ':') {
      c = '_';
    }
  }

  // Handle Structs
  if (auto *base_decl =
          dynamic_cast<ast_struct_decl *>(base_sym->defining_node)) {
    if (base_decl->generic_params.size() != type_args.size())
      return false;

    std::map<std::string, std::string> substitutions;
    for (size_t i = 0; i < base_decl->generic_params.size(); ++i) {
      substitutions[base_decl->generic_params[i].name] = type_args[i];
    }

    /* std::cerr << "[instantiate] Creating struct " << unqualified_name << "
     * (registered as " << instantiated_name << ") from " << base_node_name <<
     * std::endl; */

    auto new_decl = std::make_shared<ast_struct_decl>(
        unqualified_name, std::vector<ast_struct_field>{},
        std::vector<ast_generic_param>{}, base_decl->is_public(),
        base_decl->line);
    new_decl->concrete_generic_type = instantiated_name;
    new_decl->visibility = base_decl->visibility; // Ensure visibility matches

    ast_struct_decl *decl_ptr = new_decl.get();

    bool inserted = symbols_.insert_symbol_with_context(
        instantiated_name, symbol_kind::type_symbol, decl_ptr,
        instantiated_name, false, base_decl->get_visibility(), current_module_);
    if (!inserted) {
      // std::cerr << "CRITICAL: Failed to register instantiated struct '" <<
      // instantiated_name << "'\n";
    }

    // Now process fields
    for (const auto &field : base_decl->fields) {
      std::string new_type =
          instantiate_generic_type(field.type_name, substitutions);
      new_decl->fields.push_back({field.name, new_type, field.line});
    }

    new_declarations_.push_back(new_decl);
    return true;
  }
  // Handle Enums
  else if (auto *base_enum =
               dynamic_cast<ast_enum_decl *>(base_sym->defining_node)) {
    if (base_enum->generic_params.size() != type_args.size())
      return false;

    std::map<std::string, std::string> substitutions;
    for (size_t i = 0; i < base_enum->generic_params.size(); ++i) {
      substitutions[base_enum->generic_params[i].name] = type_args[i];
    }

    /* std::cerr << "[instantiate] Creating enum " << unqualified_name << "
     * (registered as " << instantiated_name << ") from " << base_node_name <<
     * std::endl; */

    auto new_decl = std::make_shared<ast_enum_decl>(
        unqualified_name, std::vector<ast_enum_variant>{},
        std::vector<ast_generic_param>{}, base_enum->is_public(),
        base_enum->line);
    new_decl->visibility = base_enum->visibility;

    ast_enum_decl *decl_ptr = new_decl.get();

    bool inserted = symbols_.insert_symbol_with_context(
        instantiated_name, symbol_kind::type_symbol, decl_ptr,
        instantiated_name, false, base_enum->get_visibility(), current_module_);
    if (!inserted) {
      // std::cerr << "CRITICAL: Failed to register instantiated enum '" <<
      // instantiated_name << "'\n";
    }

    // Now process variants
    for (const auto &variant : base_enum->variants) {
      std::optional<std::string> new_type_name;
      if (variant.associated_type) {
        new_type_name =
            instantiate_generic_type(*variant.associated_type, substitutions);
      }
      new_decl->variants.push_back({variant.name, new_type_name, variant.line});
    }

    new_declarations_.push_back(new_decl);
    return true;
  }
  // Handle Traits
  else if (auto *base_trait =
               dynamic_cast<ast_trait_decl *>(base_sym->defining_node)) {
    if (base_trait->generic_params.size() != type_args.size())
      return false;

    std::map<std::string, std::string> substitutions;
    for (size_t i = 0; i < base_trait->generic_params.size(); ++i) {
      substitutions[base_trait->generic_params[i].name] = type_args[i];
    }

    /* std::cerr << "[instantiate] Creating trait " << unqualified_name << "
     * (registered as " << instantiated_name << ") from " << base_node_name <<
     * std::endl; */

    auto new_decl = std::make_shared<ast_trait_decl>(
        unqualified_name, std::vector<ast_generic_param>{},
        std::vector<std::shared_ptr<ast_function_decl>>{},
        base_trait->is_public(), base_trait->line);
    new_decl->visibility = base_trait->visibility;

    ast_trait_decl *decl_ptr = new_decl.get();

    bool inserted = symbols_.insert_symbol_with_context(
        instantiated_name, symbol_kind::type_symbol, decl_ptr,
        instantiated_name, false, base_trait->get_visibility(),
        current_module_);
    if (!inserted) {
      // std::cerr << "CRITICAL: Failed to register instantiated trait '" <<
      // instantiated_name << "'\n";
    }

    // Process methods
    for (const auto &method : base_trait->methods) {
      auto method_substitutions = substitutions;
      auto method_generic_params = method->generic_params;
      for (const auto &parameter : method_generic_params)
        method_substitutions.erase(parameter.name);
      for (auto &parameter : method_generic_params)
        for (auto &bound : parameter.bounds)
          bound = instantiate_generic_type(bound, method_substitutions);
      std::optional<std::string> ret_type;
      if (method->return_type) {
        ret_type =
            instantiate_generic_type(*method->return_type, method_substitutions);
      }

      std::vector<ast_param> new_params;
      for (const auto &param : method->params) {
        std::optional<std::string> p_type;
        if (param.type_name) {
          p_type = instantiate_generic_type(*param.type_name, method_substitutions);
        }
        new_params.emplace_back(param.name, p_type, param.is_mut, param.line,
                                param.default_value);
      }

      // Clone function decl (signature)
      auto new_method = std::make_shared<ast_function_decl>(
          method->name, new_params, ret_type,
          nullptr, // Body is null for trait signatures (usually) - generic
                   // traits won't have default impls instantiated yet heavily
          std::move(method_generic_params),
          method->is_public(), method->line, method->annotations,
          method->is_virtual, method->is_abstract, method->is_override);
      new_decl->methods.push_back(new_method);
    }

    new_declarations_.push_back(new_decl);
    return true;
  } else {
    /* std::cerr << "[instantiate] FAIL: Base node is neither struct nor enum
     * nor trait. Kind=" << (int)base_sym->defining_node->kind << "\n"; */
    return false;
  }
}

} // namespace ny

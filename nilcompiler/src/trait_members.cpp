/*
 * Copyright (C) 2008 - 2026 Execute Software.  All rights reserved.
 * SPDX-License-Identifier: MIT
 * See the LICENSE file in the project root for license terms.
 */
#include "type_checker.hpp"
#include "trait_default.hpp"
#include <algorithm>

namespace ny {

bool type_checker::valid_associated_binding(const std::string &type) {
  const auto parts = parse_generic_type_string(type);
  if (parts.base_name == "void" || parts.base_name == "Self") return false;
  const auto *owner = symbols_.lookup(parts.base_name);
  if (!owner || owner->kind != symbol_kind::type_symbol) return false;
  if (owner->defining_node && owner->defining_node->kind == ast_node_kind::trait_decl_node)
    return false;
  if (parts.base_name == "tuple") {
    if (parts.type_args.empty()) return false;
  } else {
    const bool container = !owner->defining_node &&
        (parts.base_name == "array" || parts.base_name == "vec" || parts.base_name == "slice" ||
         parts.base_name == "ptr" || parts.base_name == "ref");
    if (parts.type_args.size() != (container ? 1 : owner->generic_params.size())) return false;
  }
  for (const auto &arg : parts.type_args)
    if (!valid_associated_binding(arg)) return false;
  return true;
}

// Defer these obligations alongside ordinary trait arguments. A satisfying
// implementation may appear later in the same file or in another module.
void type_checker::collect_binding_bounds(trait_implementation &impl, const std::string &type) {
  const auto parts = parse_generic_type_string(type);
  if (parts.type_args.empty()) return;
  const auto *owner = symbols_.lookup(parts.base_name);
  if (owner && owner->defining_node && owner->generic_params.size() == parts.type_args.size()) {
    std::map<std::string, std::string> args;
    for (size_t i = 0; i < parts.type_args.size(); ++i)
      args[owner->generic_params[i].name] = parts.type_args[i];
    const auto caller = current_module_;
    current_module_ = owner->module;
    for (size_t i = 0; i < parts.type_args.size(); ++i)
      for (const auto &bound : owner->generic_params[i].bounds)
        impl.required_bounds.emplace_back(parts.type_args[i], normalize_trait_type(bound, args));
    current_module_ = caller;
  }
  for (const auto &arg : parts.type_args) collect_binding_bounds(impl, arg);
}

// Called after predeclaration and before any callable signature is copied into
// the receiver's member table. Default methods are ordinary static methods
// from this point on. In particular, calls inside them see explicit overrides.
void type_checker::prepare_trait_impl(ast_impl_decl &impl) {
  impl.checked_type_owner.clear();
  if (!impl.trait_name) {
    if (!impl.associated_types.empty())
      add_error(impl.associated_types.front().line, "Associated types require a named trait implementation");
    return;
  }
  std::map<std::string, std::string> parameters;
  for (const auto &param : impl.generic_params) parameters[param.name] = param.name;
  const auto contract = normalize_trait_type(*impl.trait_name, parameters);
  const auto *binding = find_trait(contract);
  if (!binding) return; // register_trait_implementation diagnoses the unknown trait.
  const auto &trait = static_cast<const ast_trait_decl &>(*binding->defining_node);
  if (trait.associated_types.empty() && impl.associated_types.empty() &&
      std::none_of(trait.methods.begin(), trait.methods.end(),
                   [](const auto &method) { return method->body != nullptr; })) return;

  const auto target = normalize_trait_type(impl.target_type, parameters);
  const auto target_parts = parse_generic_type_string(target);
  const auto arguments = parse_generic_type_string(contract).type_args;
  std::map<std::string, std::string> substitutions{{"Self", target}};
  for (size_t i = 0; i < trait.generic_params.size(); ++i)
    substitutions[trait.generic_params[i].name] = arguments[i];

  std::set<std::string> required, supplied;
  for (const auto &item : trait.associated_types) required.insert(item.name);
  symbols_.enter_scope();
  for (const auto &param : impl.generic_params)
    symbols_.insert_symbol_with_context(param.name, symbol_kind::type_symbol, nullptr,
        std::nullopt, false, visibility_kind::visibility_private, std::nullopt, {}, {}, param.bounds);
  parameters["Self"] = target;
  for (auto &item : impl.associated_types) {
    if (parameters.count(item.name))
      add_error(item.line, "Associated type '" + item.name + "' conflicts with an impl parameter");
    if (!required.count(item.name)) {
      add_error(item.line, "Unknown associated type '" + item.name + "' in trait '" + contract + "'");
      continue;
    }
    if (!supplied.insert(item.name).second) {
      add_error(item.line, "Duplicate associated type binding '" + item.name + "'");
      continue;
    }
    const auto type = normalize_trait_type(item.type_name.value_or(""), parameters);
    if (!valid_associated_binding(type)) {
      add_error(item.line, "Unknown or invalid binding '" + type + "' for associated type '" + item.name + "'");
      continue;
    }
    item.type_name = type;
    substitutions[item.name] = substitutions["Self::" + item.name] = type;
  }
  symbols_.leave_scope();
  for (const auto &name : required)
    if (!supplied.count(name))
      add_error(impl.line, "Impl of trait '" + contract + "' is missing associated type '" + name + "'");

  // Runtime dispatch uses one method namespace per nominal receiver. Projected
  // types must likewise have exactly one definition for a receiver and name.
  if (!required.empty()) {
    bool positional = target_parts.type_args.size() == impl.generic_params.size();
    for (size_t i = 0; positional && i < target_parts.type_args.size(); ++i)
      positional = target_parts.type_args[i] == impl.generic_params[i].name;
    if (!positional) {
      add_error(impl.line, "Associated types require the receiver's generic parameters in declaration order");
      return;
    }
    impl.checked_type_owner = target_parts.base_name;
    auto &owners = associated_owners_[impl.checked_type_owner];
    for (const auto *owner : owners)
      for (const auto &other : owner->associated_types)
        if (required.count(other.name))
          add_error(impl.line, "Ambiguous associated type '" + other.name + "' for '" + target + "'");
    owners.push_back(&impl);
  }

  std::set<std::string> explicit_names;
  for (const auto &method : impl.methods) explicit_names.insert(method->name);
  if (features_.trait_defaults) {
    for (const auto &method : trait.methods) {
      if (!method->body || explicit_names.count(method->name)) continue;
      auto copy = instantiate_trait_default(*method, substitutions);
      copy->default_origin = binding->module.value_or("");
      if (copy->source_file.empty()) copy->source_file = trait.source_file;
      impl.methods.push_back(std::move(copy));
    }
  }
}

bool type_checker::contains_projection(const std::string &name) const {
  for (size_t pos = name.find("::"); pos != std::string::npos;
       pos = name.find("::", pos + 2)) {
    const auto start = name.find_last_of(" <,()[]*&", pos);
    const auto owner = name.substr(start + 1, pos - (start + 1));
    if (owner == "Self" && !scoped_items_.empty()) return true;
    const auto *symbol = symbols_.lookup(owner);
    if (symbol && symbol->is_generic_parameter) return true;
  }
  return false;
}

std::optional<std::string> type_checker::associated_projection(const std::string &name) {
  const auto split = name.rfind("::");
  if (split == std::string::npos || name.find('<') != std::string::npos) return std::nullopt;
  const auto prefix = name.substr(0, split);
  const auto item = name.substr(split + 2);
  const auto *param = symbols_.lookup(prefix);
  if (param && param->kind == symbol_kind::type_symbol && param->is_generic_parameter) {
    requires_feature_check_ = true;
    if (!features_.associated_types) {
      add_error(scalar_text_function_ ? scalar_text_function_->line : 0,
                "Associated types are disabled by --no-associated-types");
      return name;
    }
    std::set<std::string> providers;
    for (const auto &bound : param->bounds) {
      const auto *owner = find_trait(bound);
      if (!owner) continue;
      const auto &trait = static_cast<const ast_trait_decl &>(*owner->defining_node);
      for (const auto &slot : trait.associated_types)
        if (slot.name == item) providers.insert(normalize_trait_type(bound));
    }
    if (providers.size() != 1) {
      add_error(scalar_text_function_ ? scalar_text_function_->line : 0,
          (providers.empty() ? "Unknown associated type '" : "Ambiguous associated type '") + name +
          "' across generic trait bounds");
    }
    return name;
  }
  if (associated_owners_.empty()) return std::nullopt;
  const auto receiver = resolve_type_name_with_imports(prefix).value_or(prefix);
  const auto found = associated_owners_.find(receiver);
  if (found == associated_owners_.end()) return std::nullopt;
  for (const auto *impl : found->second)
    for (const auto &slot : impl->associated_types)
      if (slot.name == item && slot.type_name && impl->generic_params.empty()) return *slot.type_name;
  add_error(scalar_text_function_ ? scalar_text_function_->line : 0,
            "Unknown associated type or incomplete receiver '" + name + "'");
  return name;
}

} // namespace ny

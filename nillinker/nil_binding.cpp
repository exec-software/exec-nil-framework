/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#include "builtin_call.hpp"
#include "nil_contract.hpp"
#include "nil_import.hpp"
#include "nil_loader.hpp"
#include "nillinker.hpp"
#include "secure_file_io.hpp"

#include <algorithm>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string_view>

namespace ny {
namespace {

constexpr std::size_t max_bytes = 256ULL * 1024 * 1024;

std::unique_ptr<nil_module> parse(const std::string &data) {
  const bool binary = data.compare(0, 4, "NIL\0", 4) == 0;
  if (!binary && data.find('\0') != std::string::npos)
    throw std::runtime_error("invalid binary NIL magic");
  if (binary && data.size() > 4 &&
      data[4] == legacy_executable_binary_nil_version)
    throw std::runtime_error("NIL v1 lacks binding metadata");
  std::istringstream stream(data, std::ios::in | std::ios::binary);
  auto module =
      binary ? parseBinaryNilModule(stream) : parseTextNilModule(stream);
  if (module->module_name.empty() || module->functions.empty())
    throw std::runtime_error("expected a named NIL module with functions");
  return module;
}

bool imported(const nil_function &fn) {
  return has_nil_import(fn.annotations);
}

// Both SDK readers verify the serialized 'name: type' form. A parameter's
// local name belongs to its own body and is not part of the calling convention.
std::string_view parameter_type(std::string_view param) {
  param.remove_prefix(param.find(':') + 1);
  param = param.substr(param.find_first_not_of(" \t\r\n"));
  return param.substr(0, param.find_last_not_of(" \t\r\n") + 1);
}

bool matches(const nil_function &a, const nil_function &b) {
  return a.return_type == b.return_type &&
         std::equal(a.params.begin(), a.params.end(), b.params.begin(),
                    b.params.end(), [](const auto &lhs, const auto &rhs) {
                      return parameter_type(lhs) == parameter_type(rhs);
                    });
}

// A bound module can target either runtime. Accept the union of their legacy
// CALL adapters, using the same contracts as the VM and native lowering.
void check_builtin(const std::string &name, std::size_t count,
                   const std::string &caller) {
  if (builtin_writes_line(name) || builtin_writes_text(name))
    return;
  const auto vm = builtin_call_arity(name);
  const auto native = native_builtin_arity(name);
  if (!vm && !native)
    throw std::runtime_error("unresolved NIL call '" + name + "' in '" +
                             caller + "'");
  if (!(vm && count >= vm->minimum && count <= vm->maximum) &&
      !(native && count == *native))
    throw std::runtime_error("wrong CALL arity for builtin '" + name +
                             "' in '" + caller + "'");
}

// All references must already use their final NIL symbols. Binding never
// guesses a module prefix, rewrites an instruction, or overrides a definition.
void check_functions(const std::vector<std::unique_ptr<nil_module>> &modules) {
  std::map<std::string, const nil_function *> definitions;
  std::vector<const nil_function *> imports;
  for (const auto &module : modules) {
    std::set<std::string> names;
    for (const auto &fn : module->functions) {
      if (!names.insert(fn.name).second)
        throw std::runtime_error("duplicate NIL symbol '" + fn.name + "'");
      if (fn.return_type.empty())
        throw std::runtime_error("missing return type for '" + fn.name + "'");
      if (imported(fn)) {
        if (!fn.body.empty() || fn.is_inline || fn.is_test ||
            !bare_nil_import(fn.annotations))
          throw std::runtime_error(
              "expected a bare @nil_import signature for '" + fn.name + "'");
        imports.push_back(&fn);
      } else {
        if (fn.body.empty())
          throw std::runtime_error("empty NIL definition '" + fn.name + "'");
        if (!definitions.emplace(fn.name, &fn).second)
          throw std::runtime_error("duplicate NIL definition '" + fn.name +
                                   "'");
      }
    }
  }
  for (const auto *decl : imports) {
    const auto where = definitions.find(decl->name);
    if (where == definitions.end())
      throw std::runtime_error(unresolved_nil_import(decl->name));
    if (!matches(*decl, *where->second))
      throw std::runtime_error("NIL signature mismatch for '" + decl->name +
                               "'");
  }
  if (!definitions.count("main") || !definitions.at("main")->params.empty())
    throw std::runtime_error("expected one NIL main with no parameters");

  for (const auto &module : modules) {
    std::set<std::string> local;
    for (const auto &fn : module->functions)
      local.insert(fn.name);
    for (const auto &fn : module->functions) {
      // CALL can also name a local holding a function value. Its actual
      // destination depends on runtime control flow. PUSH_FN_PTR, by
      // contrast, always names a concrete function.
      std::set<std::string_view> slots;
      for (const auto &op : fn.body)
        if (op.opname == "STORE_LOCAL")
          slots.insert(op.args.front());
      for (const auto &op : fn.body) {
        if (op.opname != "CALL" && op.opname != "PUSH_FN_PTR")
          continue;
        const auto &name = op.args.front();
        const auto target = definitions.find(name);
        if (target == definitions.end()) {
          if (op.opname == "PUSH_FN_PTR")
            throw std::runtime_error("unresolved NIL function pointer '" +
                                     name + "'");
          if (!slots.count(name))
            check_builtin(name, std::stoull(op.args.at(1)), fn.name);
          continue;
        }
        if (!local.count(name))
          throw std::runtime_error("missing @nil_import for '" + name +
                                   "' in '" + fn.name + "'");
        if (op.opname == "CALL" &&
            std::stoull(op.args.at(1)) != target->second->params.size())
          throw std::runtime_error("wrong CALL arity for '" + name + "' in '" +
                                   fn.name + "'");
      }
    }
  }
}

// The VM has one label table, including function entries. Branches still
// belong to the function containing the instruction. Constants are shared.
void check_references(const nil_module &module,
                      const std::set<std::string> &constants) {
  std::set<std::string_view> symbols;
  for (const auto &fn : module.functions)
    symbols.insert(fn.name);
  for (const auto &fn : module.functions) {
    std::set<std::string_view> labels;
    for (const auto &op : fn.body) {
      if (op.opname != "LABEL")
        continue;
      const auto &name = op.args.front();
      if (!symbols.insert(name).second)
        throw std::runtime_error("duplicate NIL label '" + name + "'");
      labels.insert(name);
    }
    for (const auto &op : fn.body) {
      if (op.opname == "JMP" || op.opname == "JMP_IF" ||
          op.opname == "JMP_IF_NOT") {
        if (!labels.count(op.args.front()))
          throw std::runtime_error("unresolved NIL label '" + op.args.front() +
                                   "' in '" + fn.name + "'");
      } else if (op.opname == "PUSH_CONST_STR" || op.opname == "INLINE_ASM") {
        const auto &name = op.args[op.opname == "INLINE_ASM" ? 1 : 0];
        if (!constants.count(name))
          throw std::runtime_error("unresolved NIL constant '" + name +
                                   "' in '" + fn.name + "'");
      }
    }
  }
}

} // namespace

void bind_nil_modules(const std::vector<std::filesystem::path> &inputs,
                      const std::filesystem::path &output, bool binary) {
  std::vector<std::unique_ptr<nil_module>> modules;
  std::size_t remaining = max_bytes;
  for (const auto &path : inputs) {
    if (std::filesystem::exists(output) &&
        std::filesystem::equivalent(path, output))
      throw std::runtime_error("refusing to replace a NIL input");
    const auto data = detail::read_regular_file_bounded(path, remaining);
    if (!data.ok)
      throw std::runtime_error("cannot read NIL input '" + path.u8string() +
                               "': " + data.error);
    remaining -= data.bytes.size();
    modules.push_back(parse(std::string(data.bytes.begin(), data.bytes.end())));
  }
  check_functions(modules);

  // The first module owns schemas and registries. Other units supply
  // functions and uniquely named string constants, with no hidden renaming.
  nil_module result;
  std::set<std::string> constants;
  for (auto &module : modules) {
    for (auto &fn : module->functions)
      if (!imported(fn))
        result.functions.push_back(std::move(fn));
    for (auto &constant : module->string_constants) {
      if (!constants.insert(constant.first).second)
        throw std::runtime_error("duplicate NIL constant '" + constant.first +
                                 "'");
      result.string_constants.push_back(std::move(constant));
    }
    if (module == modules.front()) {
      result.module_name = std::move(module->module_name);
      result.structs = std::move(module->structs);
      result.enums = std::move(module->enums);
      result.classes = std::move(module->classes);
      result.tests = std::move(module->tests);
      result.test_cases = std::move(module->test_cases);
    } else if (!module->structs.empty() || !module->enums.empty() ||
               !module->classes.empty() || !module->tests.empty() ||
               !module->test_cases.empty()) {
      throw std::runtime_error(
          "only the first NIL input may define schemas or test registries");
    }
  }

  check_references(result, constants);
  std::ostringstream out(std::ios::out | std::ios::binary);
  out.exceptions(std::ios::badbit | std::ios::failbit);
  nil_writer writer(out);
  if (binary)
    writer.emit_binary_module(result);
  else
    writer.emit_text_module(result);
  const auto bytes = out.str();
  if (bytes.size() > max_bytes)
    throw std::runtime_error("bound NIL exceeds the 256 MiB limit");
  // Reapply the SDK's module-wide contracts after combining all functions.
  parse(bytes);
  auto published =
      detail::write_file_atomic(output, {bytes.begin(), bytes.end()}, true);
  if (!published.ok)
    throw std::runtime_error("cannot publish NIL output: " + published.error);
}

} // namespace ny

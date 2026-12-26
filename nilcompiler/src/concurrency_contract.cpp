#include "concurrency_contract.hpp"
#include "codegen.hpp"
#include "vm.hpp"

#include <algorithm>
#include <cctype>
#include <optional>
#include <stdexcept>
#include <string_view>
#include <unordered_map>

namespace ny {
namespace {
[[noreturn]] void invalid(const std::string &message) {
  throw std::runtime_error("NIL parallel contract: " + message);
}
std::string parameter_type(const std::string &parameter) {
  const auto colon = parameter.find(':');
  if (colon == std::string::npos) return {};
  const auto begin = parameter.find_first_not_of(" \t", colon + 1);
  if (begin == std::string::npos) return {};
  const auto end = parameter.find_last_not_of(" \t");
  return parameter.substr(begin, end - begin + 1);
}
// An allowlist is intentional: adding a language opcode cannot accidentally
// grant a worker access to process state, handles, pointers, FFI or I/O.
const std::unordered_set<std::string> pure_operations = {
    "PUSH_CONST", "POP", "LOAD_LOCAL", "STORE_LOCAL", "CALL", "RET",
    "NOP", "LABEL", "JMP", "JMP_IF", "JMP_IF_NOT", "CMP_EQ", "CMP_NE",
    "CMP_LT", "CMP_LE", "CMP_GT", "CMP_GE", "NOT", "ADD", "SUB", "MUL",
    "DIV", "MOD", "NEG", "BIT_AND", "BIT_OR", "BIT_XOR", "SHL", "SHR",
    "CAST", "MATH_SIN", "MATH_COS", "MATH_TAN", "MATH_ASIN", "MATH_ACOS",
    "MATH_ATAN", "MATH_ATAN2", "MATH_SQRT", "MATH_POW", "MATH_EXP",
    "MATH_LOG", "MATH_LOG10", "MATH_ABS", "MATH_FLOOR", "MATH_CEIL",
    "MATH_ROUND", "MATH_TRUNC", "MATH_CBRT", "MATH_MIN", "MATH_MAX"};
std::string flat_operation(Opcode operation) {
#define NY_PURE_OPCODE(name) case Opcode::name: return #name
  switch (operation) {
    NY_PURE_OPCODE(PUSH_CONST); NY_PURE_OPCODE(POP);
    NY_PURE_OPCODE(LOAD_LOCAL); NY_PURE_OPCODE(STORE_LOCAL);
    NY_PURE_OPCODE(CALL); NY_PURE_OPCODE(RET); NY_PURE_OPCODE(NOP);
    NY_PURE_OPCODE(LABEL); NY_PURE_OPCODE(JMP); NY_PURE_OPCODE(JMP_IF);
    NY_PURE_OPCODE(JMP_IF_NOT); NY_PURE_OPCODE(CMP_EQ); NY_PURE_OPCODE(CMP_NE);
    NY_PURE_OPCODE(CMP_LT); NY_PURE_OPCODE(CMP_LE); NY_PURE_OPCODE(CMP_GT);
    NY_PURE_OPCODE(CMP_GE); NY_PURE_OPCODE(NOT); NY_PURE_OPCODE(ADD);
    NY_PURE_OPCODE(SUB); NY_PURE_OPCODE(MUL); NY_PURE_OPCODE(DIV);
    NY_PURE_OPCODE(MOD); NY_PURE_OPCODE(NEG); NY_PURE_OPCODE(BIT_AND);
    NY_PURE_OPCODE(BIT_OR); NY_PURE_OPCODE(BIT_XOR); NY_PURE_OPCODE(SHL);
    NY_PURE_OPCODE(SHR); NY_PURE_OPCODE(CAST); NY_PURE_OPCODE(MATH_SIN);
    NY_PURE_OPCODE(MATH_COS); NY_PURE_OPCODE(MATH_TAN); NY_PURE_OPCODE(MATH_ASIN);
    NY_PURE_OPCODE(MATH_ACOS); NY_PURE_OPCODE(MATH_ATAN); NY_PURE_OPCODE(MATH_ATAN2);
    NY_PURE_OPCODE(MATH_SQRT); NY_PURE_OPCODE(MATH_POW); NY_PURE_OPCODE(MATH_EXP);
    NY_PURE_OPCODE(MATH_LOG); NY_PURE_OPCODE(MATH_LOG10); NY_PURE_OPCODE(MATH_ABS);
    NY_PURE_OPCODE(MATH_FLOOR); NY_PURE_OPCODE(MATH_CEIL); NY_PURE_OPCODE(MATH_ROUND);
    NY_PURE_OPCODE(MATH_TRUNC); NY_PURE_OPCODE(MATH_CBRT); NY_PURE_OPCODE(MATH_MIN);
    NY_PURE_OPCODE(MATH_MAX); NY_PURE_OPCODE(PARALLEL_MAP);
    default: return "forbidden opcode " + std::to_string(static_cast<int>(operation));
  }
#undef NY_PURE_OPCODE
}

enum class graph_limit { worker, none, output };

[[noreturn]] void invalid_effect(const std::string &name, const std::string &reason) {
  throw std::runtime_error("NIL effect contract in '" + name + "': " + reason);
}

std::string_view trim(std::string_view value) {
  while (!value.empty() && std::isspace(static_cast<unsigned char>(value.front())))
    value.remove_prefix(1);
  while (!value.empty() && std::isspace(static_cast<unsigned char>(value.back())))
    value.remove_suffix(1);
  return value;
}

// Match the reserved annotation, but leave unrelated custom names such as
// @effects_log and @effects::audit alone.
bool effect_annotation(std::string_view raw) {
  const auto text = trim(raw);
  constexpr std::string_view prefix = "@effects";
  if (text.substr(0, prefix.size()) != prefix) return false;
  const auto suffix = text.substr(prefix.size());
  return suffix.empty() ||
         (!std::isalnum(static_cast<unsigned char>(suffix.front())) &&
          suffix.front() != '_' && suffix.substr(0, 2) != "::");
}

bool has_effect_annotation(const std::vector<std::string> &annotations) {
  return std::any_of(annotations.begin(), annotations.end(), effect_annotation);
}

std::optional<graph_limit> declared_limit(const nil_function &function) {
  std::optional<graph_limit> result;
  for (const auto &raw : function.annotations) {
    if (!effect_annotation(raw)) continue;
    if (result) invalid_effect(function.name, "duplicate @effects annotation");
    auto text = trim(trim(raw).substr(std::string_view("@effects").size()));
    if (text.size() < 2 || text.front() != '(' || text.back() != ')')
      invalid_effect(function.name, "expected @effects(none) or @effects(output)");
    text = trim(text.substr(1, text.size() - 2));
    if (text == "none") result = graph_limit::none;
    else if (text == "output") result = graph_limit::output;
    else invalid_effect(function.name, "expected @effects(none) or @effects(output)");
  }
  return result;
}

// LOAD_LOCAL falls back to module storage in the interpreter. A name is local
// only when every path to the load has stored it in the current frame. Keep
// facts at jump destinations and intersect them as predecessors arrive.
void validate_effect_flow(const nil_function &function) {
  const auto &body = function.body;
  std::unordered_map<std::string, std::size_t> labels;
  for (std::size_t i = 0; i < body.size(); ++i) {
    const auto &op = body[i];
    if (op.opname == "LABEL" || op.opname == "JMP" || op.opname == "JMP_IF" ||
        op.opname == "JMP_IF_NOT" || op.opname == "STORE_LOCAL" || op.opname == "LOAD_LOCAL") {
      if (op.args.size() != 1 || op.args[0].empty())
        invalid_effect(function.name, "missing or invalid " + op.opname + " operand");
      if (op.opname == "LABEL" && !labels.emplace(op.args[0], i).second)
        invalid_effect(function.name, "duplicate label '" + op.args[0] + "'");
    }
  }
  using locals = std::unordered_set<std::string>;
  std::unordered_map<std::size_t, locals> incoming;
  incoming.emplace(0, locals{});
  std::vector<std::size_t> pending{0};
  const auto enqueue = [&](std::size_t pc, const locals &live) {
    const auto [it, fresh] = incoming.try_emplace(pc, live);
    auto &previous = it->second;
    const auto size = previous.size();
    if (!fresh) {
      for (auto name = previous.begin(); name != previous.end();) {
        if (live.count(*name)) ++name;
        else name = previous.erase(name);
      }
    }
    if (fresh || size != previous.size()) pending.push_back(pc);
  };
  while (!pending.empty()) {
    const auto start = pending.back();
    pending.pop_back();
    auto live = incoming.at(start);
    for (auto pc = start;; ++pc) {
      if (pc == body.size()) invalid_effect(function.name, "function falls through without RET");
      const auto &op = body[pc];
      if (op.opname == "RET") break;
      if (op.opname == "LABEL" && pc != start) {
        enqueue(pc, live);
        break;
      }
      if (op.opname == "STORE_LOCAL") live.insert(op.args[0]);
      if (op.opname == "LOAD_LOCAL" && !live.count(op.args[0]))
        invalid_effect(function.name, "local '" + op.args[0] + "' may resolve to a global");
      if (op.opname == "JMP" || op.opname == "JMP_IF" || op.opname == "JMP_IF_NOT") {
        const auto target = labels.find(op.args[0]);
        if (target == labels.end()) invalid_effect(function.name, "jump leaves the function");
        enqueue(target->second, live);
        if (op.opname == "JMP") break;
      }
    }
  }
}

using definitions = std::unordered_map<std::string, const nil_function *>;
using names = std::unordered_set<std::string>;

// Traverse each limit independently. A helper reached from an output root
// must still pass the stricter check when also reached from a no-effect root.
// Only the worker closure is returned to LLVM for worker-specific lowering.
names check_closure(const definitions &functions, const names &output_roots,
                    const names &roots, graph_limit limit) {
  names seen = roots;
  std::vector<std::string> pending(roots.begin(), roots.end());
  for (std::size_t index = 0; index < pending.size(); ++index) {
    const auto &function = *functions.at(pending[index]);
    const auto fail = [&](const std::string &reason) {
      if (limit == graph_limit::worker)
        invalid("worker '" + function.name + "' " + reason);
      invalid_effect(function.name, reason);
    };
    if (limit != graph_limit::output && output_roots.count(function.name))
      fail("declares @effects(output) under a no-output limit");
    if (!function.generic_params.empty() ||
        (function.return_type != "void" && !is_parallel_scalar(function.return_type)))
      fail("requires a concrete scalar/void return signature");
    for (const auto &parameter : function.params)
      if (!is_parallel_scalar(parameter_type(parameter)))
        fail("parameters must be copied scalars");
    for (const auto &annotation : function.annotations) {
      const auto dispatch = trim(annotation);
      if (dispatch.rfind("@intrinsic", 0) == 0 ||
          dispatch.rfind("@interop", 0) == 0 || dispatch.rfind("@extern", 0) == 0)
        fail("cannot use intrinsic or external declarations");
    }
    bool calls_println = false;
    bool stores_println = false;
    for (const auto &instruction : function.body) {
      if (!pure_operations.count(instruction.opname))
        fail("contains non-isolated operation '" + instruction.opname + "'");
      if (instruction.opname == "CAST" &&
          (instruction.args.size() != 1 || !is_parallel_scalar(instruction.args[0])))
        fail("casts must remain scalar");
      if (instruction.opname == "STORE_LOCAL" && !instruction.args.empty() &&
          instruction.args[0] == "println") stores_println = true;
      if (instruction.opname != "CALL") continue;
      if (instruction.args.size() != 2 || instruction.args[0].empty())
        fail("calls require exact direct arity");
      const auto &name = instruction.args[0];
      const auto callee = functions.find(name);
      if (callee == functions.end()) {
        if (limit != graph_limit::output || name != "println" || instruction.args[1] != "1")
          fail("cannot call unresolved or builtin function '" + name + "'");
        calls_println = true;
        continue;
      }
      if (instruction.args[1] != std::to_string(callee->second->params.size()))
        fail("helper call arity mismatch");
      if (seen.insert(name).second) pending.push_back(name);
    }
    // An exact declared target wins. Otherwise a callback in a local slot
    // takes precedence over the interpreter's console builtin.
    if (calls_println && stores_println)
      fail("a local named 'println' could redirect console output");
    if (limit != graph_limit::worker) validate_effect_flow(function);
  }
  return seen;
}
} // namespace

bool is_parallel_scalar(const std::string &type) {
  return type == "i32" || type == "i64" || type == "u8" ||
         type == "bool" || type == "f64";
}

std::unordered_set<std::string>
collect_nil_parallel_workers(const nil_module &module) {
  bool relevant = false;
  for (const auto &function : module.functions) {
    relevant |= has_effect_annotation(function.annotations);
    for (const auto &instruction : function.body)
      relevant |= instruction.opname == "PARALLEL_MAP";
  }
  if (!relevant) return {};
  definitions functions;
  names workers, no_effects, output;
  for (const auto &function : module.functions) {
    if (!functions.emplace(function.name, &function).second)
      invalid("duplicate function '" + function.name + "'");
    if (const auto limit = declared_limit(function))
      (*limit == graph_limit::none ? no_effects : output).insert(function.name);
  }
  for (const auto &function : module.functions) {
    for (const auto &instruction : function.body) {
      if (instruction.opname != "PARALLEL_MAP") continue;
      if (instruction.args.size() != 3 || instruction.args[0].empty() ||
          !is_parallel_scalar(instruction.args[1]) ||
          !is_parallel_scalar(instruction.args[2]))
        invalid("PARALLEL_MAP requires worker, input scalar and output scalar");
      const auto found = functions.find(instruction.args[0]);
      if (found == functions.end()) invalid("undefined worker '" + instruction.args[0] + "'");
      const auto &worker = *found->second;
      if (worker.params.size() != 1 || !worker.generic_params.empty() ||
          parameter_type(worker.params[0]) != instruction.args[1] ||
          worker.return_type != instruction.args[2])
        invalid("worker signature does not match PARALLEL_MAP scalar metadata");
      workers.insert(worker.name);
    }
  }
  check_closure(functions, output, no_effects, graph_limit::none);
  check_closure(functions, output, output, graph_limit::output);
  return check_closure(functions, output, workers, graph_limit::worker);
}

void validate_nil_parallel_contract(const nil_module &module) {
  (void)collect_nil_parallel_workers(module);
}

void validate_nil_parallel_contract(const std::vector<Instruction> &program) {
  if (std::none_of(program.begin(), program.end(), [](const auto &instruction) {
        return instruction.op == Opcode::PARALLEL_MAP ||
               has_effect_annotation(instruction.function_annotations);
      })) return;
  nil_module module;
  nil_function *function = nullptr;
  for (const auto &instruction : program) {
    if (!instruction.is_function_entry && has_effect_annotation(instruction.function_annotations))
      invalid_effect("<program>", "@effects must appear on a function entry");
    if (instruction.is_function_entry) {
      if (instruction.op != Opcode::LABEL || instruction.args.size() != 1 ||
          instruction.is_function_end)
        invalid("invalid function boundary");
      module.functions.push_back({});
      function = &module.functions.back();
      function->name = instruction.args[0];
      function->return_type = instruction.function_return_type;
      function->annotations = instruction.function_annotations;
      if (instruction.function_parameter_types.size() != instruction.function_param_count)
        invalid("parallel programs require typed function parameters");
      for (std::size_t index = 0; index < instruction.function_param_count; ++index)
        function->params.push_back("arg" + std::to_string(index) + ":" + instruction.function_parameter_types[index]);
    } else if (instruction.is_function_end) {
      if (instruction.op != Opcode::LABEL) invalid("invalid end of function");
      function = nullptr;
    } else if (function) {
      function->body.push_back({flat_operation(instruction.op), instruction.args, instruction.line});
    } else if (instruction.op == Opcode::PARALLEL_MAP) {
      invalid("PARALLEL_MAP outside a declared function");
    }
  }
  validate_nil_parallel_contract(module);
}
} // namespace ny

#ifndef NIL_INTERPRETER_NOTEBOOK_SESSION_HPP
#define NIL_INTERPRETER_NOTEBOOK_SESSION_HPP

#include "nil_loader.hpp"
#include <memory>
#include <sstream>
#include <stdexcept>
#include <unordered_map>

namespace ny {

// A kernel compiles all accepted sources plus one new cell. Only the suffix
// after the last accepted marker executes. This is deliberately separate from
// debugger checkpoint restore, which only accepts the original program.
class NotebookSession {
  static constexpr auto marker = "notebook__nil_notebook_barrier";
  static constexpr std::size_t max_cells = 128;
  using Layouts = std::unordered_map<std::string, std::vector<std::string>>;

  struct Accepted {
    std::shared_ptr<const VM::CheckpointState> bindings;
    std::vector<Instruction> prefix;
    std::vector<Instruction> initializers;
    std::unordered_map<std::string, Value> constants;
    Layouts layouts;
    std::size_t cells = 0;
  };
  std::unique_ptr<Accepted> accepted_;

  // A new cell can instantiate new generic types. Every previously available
  // type must still have its original field, variant and dispatch layout.
  static Layouts layouts(const VM &vm) {
    Layouts result;
    // Scalar-only imports may lack class metadata. Their signatures still
    // determine the types inferred for retained bindings.
    for (const auto &[name, fn] : vm.functions_) {
      auto &sig = result["function:" + name];
      sig = {fn.return_type, std::to_string(fn.param_count)};
      sig.insert(sig.end(), fn.parameter_types.begin(), fn.parameter_types.end());
    }
    const auto *module = vm.class_metadata_.get();
    if (!module) return result;
    for (const auto &s : module->structs) {
      auto &fields = result["struct:" + s.name];
      for (const auto &field : s.fields) {
        fields.push_back(field.first);
        fields.push_back(field.second);
      }
    }
    for (const auto &e : module->enums) {
      auto &variants = result["enum:" + e.name];
      for (const auto &v : e.variants) {
        variants.push_back(v.name);
        variants.push_back(v.associated_type);
      }
    }
    for (const auto &c : module->classes) {
      auto &record = result["class:" + c.name];
      record = {std::to_string(c.is_abstract), std::to_string(c.bases.size())};
      record.insert(record.end(), c.bases.begin(), c.bases.end());
      for (const auto &m : c.methods) {
        record.insert(record.end(), {m.name, m.implementation, m.receiver_type,
          m.return_type, std::to_string(m.is_virtual), std::to_string(m.is_abstract),
          std::to_string(m.parameter_types.size())});
        record.insert(record.end(), m.parameter_types.begin(), m.parameter_types.end());
      }
    }
    return result;
  }

  static bool unchanged(const Accepted &old, const Accepted &next,
                        const std::vector<Instruction> &before,
                        const std::vector<Instruction> &after) {
    for (std::size_t i = 0; i < before.size(); ++i) {
      const auto &a = before[i];
      const auto &b = after[i];
      if (a.op != b.op) return false;
      if (a.op == Opcode::PUSH_CONST_STR) {
        // The compiler may renumber constants as new literals are added.
        if (std::get<std::string>(old.constants.at(a.args.at(0))) !=
            std::get<std::string>(next.constants.at(b.args.at(0)))) return false;
      } else if (a.args != b.args) return false;
    }
    return true;
  }

  static bool compatible(const Accepted &old, const Accepted &next) {
    for (const auto &[name, layout] : old.layouts) {
      auto found = next.layouts.find(name);
      if (found == next.layouts.end() || found->second != layout) return false;
    }
    return old.prefix.size() < next.prefix.size() &&
           old.initializers.size() == next.initializers.size() &&
           unchanged(old, next, old.initializers, next.initializers) &&
           unchanged(old, next, old.prefix, next.prefix);
  }

public:
  void run(const std::string &module, const std::vector<std::string> &args,
           std::istream &input, std::ostream &output) {
    auto next = std::make_unique<Accepted>();
    std::istringstream source(module);
    auto program = parseProgram(source, next->constants);
    VM vm;
    vm.setStrictBounds(true);
    vm.setMemoryMode(MemoryMode::SAFE_GC);
    vm.setProcessExitTrapping(true);
    vm.memory_profile_allowed_ = false;
    vm.setInputStream(input);
    vm.setOutputStream(output);
    vm.setArgs(args);
    vm.loadProgram(program, next->constants);
    vm.resetExecution("main");
    const auto &main = vm.functions_.at("main");
    if (main.return_type != "i32" || !vm.hasFunction(marker))
      throw std::runtime_error("Expected a compiled notebook main and cell marker");

    std::size_t stop = 0;
    for (std::size_t i = main.entry_pc; i < main.end_pc; ++i) {
      const auto &ins = program[i];
      if (ins.op == Opcode::CALL && ins.args.size() == 2 &&
          ins.args[0] == marker && ins.args[1] == "0") {
        stop = i;
        ++next->cells;
      }
    }
    if (next->cells > max_cells || next->cells != (accepted_ ? accepted_->cells + 1 : 1))
      throw std::runtime_error("Expected exactly one new notebook cell boundary");
    next->prefix.assign(program.begin() + main.entry_pc, program.begin() + stop + 1);
    next->layouts = layouts(vm);
    if (vm.hasFunction("__globals_init__")) {
      const auto &init = vm.functions_.at("__globals_init__");
      next->initializers.assign(program.begin() + init.entry_pc, program.begin() + init.end_pc);
    }
    if (accepted_) {
      if (!compatible(*accepted_, *next))
        throw std::runtime_error("The compiled notebook prefix or type layout changed. "
                                 "Use %nil_reset before running the revised code.");
      vm.loadNotebookBindings(*accepted_->bindings);
      vm.pc_ = main.entry_pc + accepted_->prefix.size();
    }

    // Do not follow a backward branch into an earlier cell. A recursive main
    // must never be mistaken for a completed top-level notebook cell.
    const auto start = vm.pc_;
    vm.setControlCallback([start](VM &current) {
      if (current.getCallDepth() == 1 && current.getPC() < start)
        throw std::runtime_error("Notebook control flow entered an earlier cell");
    });
    vm.setBreakpoint(stop);
    vm.setDebugState(VM::DebugState::RUNNING);
    vm.execute(false);
    if (vm.getPC() != stop || vm.getRequestedExitCode()) {
      const auto status = vm.getRequestedExitCode().value_or(
          static_cast<int>(vm.getProgramExitCode()));
      throw std::runtime_error("nilinterpreter exited with status " + std::to_string(status) +
                               " before the cell boundary. Use --fresh for early returns.");
    }
    next->bindings = vm.saveNotebookBindings();
    accepted_.swap(next);
  }
};

} // namespace ny
#endif

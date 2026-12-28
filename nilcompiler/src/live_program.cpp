// A live revision changes executable code at an owner-thread boundary. The
// current VM owns the data, resources and frames throughout the transaction.
#include "vm.hpp"
#include "codegen.hpp"
#include "builtin_call.hpp"
#include "numeric_literal.hpp"

#include "nil_contract.hpp"

#include <charconv>
#include <cmath>
#include <map>
#include <set>
#include <string_view>
#include <limits>
#include <stdexcept>
#include <tuple>

namespace ny {
namespace {
// A declaration may move without changing a live instance. Match by its
// qualified type identity and keep all old layouts and dispatch tables.
// The VM can also resolve unqualified suffixes. Do not let a new definition
// make an old short name ambiguous.
std::string_view short_schema_name(std::string_view name) {
  // Inner qualifications in Box<world::Point> belong to its arguments.
  const auto pos = name.substr(0, name.find('<')).rfind("::");
  return pos == name.npos ? name : name.substr(pos + 2);
}

template<class Definitions, class Same>
bool extends_schemas(const Definitions &old, const Definitions &next,
                     const std::set<std::string_view> &reserved, Same same) {
  using Definition = typename Definitions::value_type;
  // Specializations may occur once per importing module. Keep multiplicity
  // as well as identity: the storage resolver treats duplicates as ambiguous.
  struct Group { const Definition *definition; size_t count; };
  std::map<std::string_view, Group> previous;
  for (const auto &type : old) {
    auto [it, inserted] = previous.emplace(type.name, Group{&type, 0});
    if (!inserted && !same(*it->second.definition, type)) return false;
    ++it->second.count;
  }
  std::map<std::string_view, const Definition *> added;
  for (const auto &type : next) {
    const auto it = previous.find(type.name);
    if (it == previous.end()) {
      if (reserved.count(short_schema_name(type.name))) return false;
      const auto [pos, inserted] = added.emplace(type.name, &type);
      if (!inserted && !same(*pos->second, type)) return false;
    } else {
      if (!it->second.count || !same(*it->second.definition, type)) return false;
      --it->second.count;
    }
  }
  for (const auto &pair : previous) if (pair.second.count) return false;
  return true;
}

bool compatible_schemas(const nil_module &a, const nil_module &b) {
  // Storage validation resolves enums and records in the same namespace.
  std::set<std::string_view> reserved;
  for (const auto &s : a.structs) reserved.insert(short_schema_name(s.name));
  for (const auto &e : a.enums) reserved.insert(short_schema_name(e.name));
  if (!extends_schemas(a.structs, b.structs, reserved, [](const auto &x, const auto &y) {
        return x.fields == y.fields && x.annotations == y.annotations;
      })) return false;
  if (!extends_schemas(a.enums, b.enums, reserved, [](const auto &x, const auto &y) {
        if (x.variants.size() != y.variants.size() || x.annotations != y.annotations)
          return false;
        for (size_t j = 0; j < x.variants.size(); ++j)
          if (x.variants[j].name != y.variants[j].name ||
              x.variants[j].associated_type != y.variants[j].associated_type)
            return false;
        return true;
      })) return false;
  if (a.classes.size() != b.classes.size()) return false;
  for (size_t i = 0; i < a.classes.size(); ++i) {
    const auto &x = a.classes[i], &y = b.classes[i];
    if (x.name != y.name || x.bases != y.bases || x.is_abstract != y.is_abstract ||
        x.annotations != y.annotations || x.methods.size() != y.methods.size())
      return false;
    for (size_t j = 0; j < x.methods.size(); ++j) {
      const auto &p = x.methods[j], &q = y.methods[j];
      if (std::tie(p.name, p.implementation, p.receiver_type, p.parameter_types,
                   p.return_type, p.is_virtual, p.is_abstract) !=
          std::tie(q.name, q.implementation, q.receiver_type, q.parameter_types,
                   q.return_type, q.is_virtual, q.is_abstract))
        return false;
    }
  }
  return true;
}

bool same_bindings(const Instruction &a, const Instruction &b) {
  if (a.debug_locals.size() != b.debug_locals.size()) return false;
  for (size_t i = 0; i < a.debug_locals.size(); ++i) {
    const auto &x = a.debug_locals[i], &y = b.debug_locals[i];
    if (std::tie(x.name, x.storage, x.type, x.scope_depth) !=
        std::tie(y.name, y.storage, y.type, y.scope_depth))
      return false;
  }
  return true;
}
} // namespace

std::optional<VM::LiveSequence> VM::liveArray(const ArrayHandle &handle) const {
  if (!live_generation_) return std::nullopt;
  const auto it = heap_.find(handle.address);
  if (it == heap_.end()) return std::nullopt;
  const auto &block = it->second;
  if (block.type_name != "array" || !block.byte_data.empty() ||
      block.element_count != block.data.size())
    return std::nullopt;
  return LiveSequence{block.element_type, block.data, block.byte_data};
}

std::optional<VM::LiveSequence> VM::liveOwned(const DebugLocalBinding &binding) const {
  if (!live_generation_ || call_stack_.empty() || binding.type.rfind("owned<", 0) != 0)
    return std::nullopt;
  const auto &locals = call_stack_.back().locals;
  const auto item = locals.find(binding.storage);
  if (item == locals.end()) return std::nullopt;
  const auto *word = std::get_if<std::int64_t>(&item->second);
  if (!word) return std::nullopt;
  // OWN_BIND ties a named slot to one exact allocation. Neither an integer
  // with the same bits, nor a moved owner, nor a borrow grants this access.
  size_t budget = 1024; // lexical debug scope limit
  for (auto scope = owned_scopes_.rbegin(); scope != owned_scopes_.rend() && budget;
       ++scope, --budget) {
    if (scope->frame_depth != call_stack_.size()) break;
    const auto slot = scope->slots.find(binding.storage);
    if (slot == scope->slots.end()) continue;
    if (slot->second != *word) return std::nullopt;
    const auto it = heap_.find(slot->second);
    if (it == heap_.end()) return std::nullopt;
    const auto &block = it->second;
    const auto &type = block.type_name;
    if ((type != "i32" && type != "i64" && type != "u8") ||
        binding.type != "owned<" + type + ">")
      return std::nullopt;
    // OWN_ALLOC zero-initializes its whole vector. Never expose capacity,
    // raw host buffers or other allocations through these views.
    if (type == "u8" ? !block.data.empty() || block.byte_data.size() != block.element_count
                     : !block.byte_data.empty() || block.data.size() != block.element_count)
      return std::nullopt;
    return LiveSequence{type, block.data, block.byte_data};
  }
  return std::nullopt;
}

bool VM::liveMainReturned() const {
  return call_stack_.size() == 1 && call_stack_.front().returned &&
         call_stack_.front().fn_name == "main" && !requested_exit_code_;
}

size_t VM::liveMainStart() const {
  // Both reruns and edits after normal return skip the one-time initializer.
  const auto &entry = functions_.at("main");
  size_t start = entry.entry_pc + 1;
  if (functions_.count("__globals_init__")) {
    if (start >= entry.end_pc || program_[start].op != Opcode::CALL ||
        program_[start].args != std::vector<std::string>{"__globals_init__", "0"})
      throw std::runtime_error("cannot identify one-time global initializer");
    ++start;
  }
  if (start >= entry.end_pc) throw std::runtime_error("empty live entry");
  return start;
}

void VM::resetLiveMain() {
  stack_.clear();
  call_stack_.front().locals.clear();
  call_stack_.front().returned = false;
  debug_state_ = DebugState::RUNNING;
}

void VM::rerunLiveProgram(std::optional<std::vector<std::string>> args,
                          std::vector<LiveUpdate> updates) {
  if (!live_generation_ || call_stack_.empty() || pending_fault_ || requested_exit_code_)
    throw std::runtime_error("no resumable live session");
  if (live_run_ == std::numeric_limits<std::int32_t>::max())
    throw std::runtime_error("live run counter exhausted");
  // Stage all values before moving the PC or touching locals, argv or globals.
  // Exact scalar alternatives let us commit with non-allocating swaps only.
  std::vector<std::string> names;
  for (const auto &update : updates) names.push_back(update.name);
  auto fields = liveFields(names);
  std::vector<Value *> destinations;
  for (size_t i = 0; i < updates.size(); ++i) {
    auto &[name, value] = updates[i];
    const auto &field = fields[i];
    if (!field.writable)
      throw LiveStateError("global_immutable", name, "cannot write immutable slot");
    const auto &type = field.type;
    auto mismatch = [&] {
      throw LiveStateError("global_type_mismatch", name, "expected " + type + " for");
    };
    if (type == "text") {
      if (!std::holds_alternative<std::string>(value)) mismatch();
    } else if (type == "bool") {
      const auto flag = std::get_if<bool>(&value);
      if (!flag) mismatch();
      value = std::int64_t(*flag);
    } else if (type == "f64") {
      const auto real = std::get_if<double>(&value);
      if (!real || !std::isfinite(*real)) mismatch();
    } else {
      const auto word = std::get_if<std::int64_t>(&value);
      if (!word) mismatch();
      if ((type == "u8" && (*word < 0 || *word > 255)) ||
          (type == "i32" && (*word < INT32_MIN || *word > INT32_MAX)))
        throw LiveStateError("global_out_of_range", name, "value does not fit " + type + " for");
    }
    destinations.push_back(&globals_.at(name));
  }
  if (liveMainReturned()) {
    pc_ = liveMainStart();
    resetLiveMain();
  } else {
    // At an explicit point leave the suspended call and all its frames intact.
    if (pc_ >= program_.size() || program_[pc_].op != Opcode::CALL ||
        program_[pc_].args != std::vector<std::string>{"__nil_live_point", "0"})
      throw std::runtime_error("rerun requires a live wait");
  }
  for (size_t i = 0; i < destinations.size(); ++i) {
    auto &dest = *destinations[i];
    auto &value = updates[i].value;
    if (auto *text = std::get_if<std::string>(&dest))
      text->swap(std::get<std::string>(value));
    else if (auto *real = std::get_if<double>(&dest))
      *real = std::get<double>(value);
    else
      std::get<std::int64_t>(dest) = std::get<std::int64_t>(value);
  }
  if (args) args_.swap(*args);
  ++live_run_;
}

namespace {
struct LiveSlot {
  std::string type;
  bool writable;
  size_t start = 0, store = 0;
};

using Layout = std::map<std::string, LiveSlot>;

// Layout strings are emitted only in checked debug images. Read the name
// by byte length, since module names contain colons and types can contain
// commas. A missing or ambiguous descriptor cannot authorize storage.
Layout read_layout(const std::vector<Instruction> &program, size_t entry, size_t end) {
  constexpr std::string_view slot = "@nil_live_slot(", var = "@nil_live_var(";
  auto invalid = [] {
    throw VM::LiveStateError("global_layout_invalid", "", "invalid or incomplete debug layout");
  };
  const auto &header = program.at(entry);
  if (header.function_annotations.empty() || header.function_param_count ||
      header.function_return_type != "void") invalid();
  Layout slots;
  for (std::string_view spec : header.function_annotations) {
    const bool writable = spec.substr(0, var.size()) == var;
    const auto prefix = writable ? var : slot;
    if (spec.substr(0, prefix.size()) != prefix || spec.back() != ')') invalid();
    spec.remove_prefix(prefix.size());
    spec.remove_suffix(1);
    const auto colon = spec.find(':');
    if (colon == spec.npos || !colon || spec.front() == '0') invalid();
    size_t length = 0;
    const auto token = std::from_chars(spec.data(), spec.data() + colon, length);
    if (token.ec != std::errc{} || token.ptr != spec.data() + colon) invalid();
    spec.remove_prefix(colon + 1);
    if (!length || length >= spec.size() || spec[length] != ',') invalid();
    const auto name = spec.substr(0, length), type = spec.substr(length + 1);
    if (type.empty() || type == "?" || !valid_debug_utf8(std::string(name)) ||
        !slots.emplace(name, LiveSlot{std::string(type), writable}).second) invalid();
  }

  // The compiler concatenates each initializer and its final store in
  // declaration order. Existing initializers may contain arbitrary code.
  size_t start = entry + 1;
  for (size_t pc = start; pc < end; ++pc) {
    const auto &ins = program[pc];
    if (ins.op != Opcode::STORE_GLOBAL) continue;
    auto it = slots.find(ins.args.at(0));
    if (it == slots.end() || it->second.store) invalid();
    auto &slot = it->second;
    if (is_typed_global_storage_type(slot.type)
        ? (ins.args.size() != 2 || ins.args[1] != slot.type)
        : ins.args.size() != 1) invalid();
    slot.start = start;
    slot.store = pc;
    start = pc + 1;
  }
  return slots;
}
} // namespace

std::vector<VM::LiveField> VM::liveFields(const std::vector<std::string> &names) const {
  if (names.empty()) return {};
  if (!live_generation_ || names.size() > 64)
    throw std::runtime_error("invalid live state request");
  const auto fn = functions_.find("__globals_init__");
  const auto layout = fn == functions_.end() ? Layout{} :
      read_layout(program_, fn->second.entry_pc, fn->second.end_pc);
  std::set<std::string_view> seen;
  std::vector<LiveField> fields;
  for (const auto &name : names) {
    if (!seen.insert(name).second)
      throw LiveStateError("global_duplicate", name, "duplicate slot");
    const auto spec = layout.find(name);
    if (spec == layout.end()) throw LiveStateError("global_unknown", name, "unknown slot");
    const auto &type = spec->second.type;
    const auto it = globals_.find(name);
    if (it == globals_.end())
      throw LiveStateError("global_uninitialized", name, "no value for");
    const auto &v = it->second;
    const bool valid = type == "text" ? std::holds_alternative<std::string>(v) :
        type == "f64" ? std::holds_alternative<double>(v) :
        (type == "i32" || type == "i64" || type == "u8" || type == "bool") &&
            std::holds_alternative<std::int64_t>(v);
    if (!valid) throw LiveStateError("global_unavailable", name, "no scalar storage for");
    fields.push_back({type, spec->second.writable, &v});
  }
  return fields;
}

VM::LiveMigration VM::stageLiveGlobals(VM &staged) const {
  auto layout = [](const VM &vm) {
    auto fn = vm.functions_.find("__globals_init__");
    if (fn == vm.functions_.end()) return Layout{};
    return read_layout(vm.program_, fn->second.entry_pc, fn->second.end_pc);
  };
  const auto old = layout(*this), next = layout(staged);
  LiveMigration result;
  result.preserved = old.size();
  for (const auto &[name, slot] : old) {
    auto it = next.find(name);
    if (it == next.end())
      throw LiveStateError("global_removed", name, "cannot remove live slot");
    if (it->second.type != slot.type)
      throw LiveStateError("global_type_changed", name,
                           "cannot change " + slot.type + " to " + it->second.type + " for");
    if (it->second.writable != slot.writable)
      throw LiveStateError("global_mutability_changed", name, "cannot change mutability for");
    if (bool(it->second.store) != bool(slot.store))
      throw LiveStateError("global_initialization_changed", name, "initializer presence changed for");
  }
  if (old.size() == next.size()) return result;

  // Never replay __globals_init__. Validate the complete slice before
  // using the staged VM's own numeric conversions and storage checks.
  // No calls, references, branches, memory operations or external effects
  // are reachable here, even on a candidate that fails a later check.
  size_t text_budget = 16 * 1024 * 1024;
  for (const auto &[name, slot] : next) {
    if (old.count(name)) continue;
    if (globals_.count(name))
      throw LiveStateError("global_collision", name, "slot collides with host storage");
    auto unsupported = [&] {
      throw LiveStateError("global_initializer_unsupported", name,
                           "expected a scalar literal for new slot");
    };
    if (!slot.store || slot.store <= slot.start || slot.store - slot.start > 5 ||
        !is_typed_global_storage_type(slot.type) || slot.type == "anything") unsupported();
    const auto &first = staged.program_[slot.start];
    if (first.op == Opcode::PUSH_CONST_STR && slot.type == "text") {
      const auto value = staged.constants_.find(first.args.at(0));
      if (value == staged.constants_.end() ||
          !std::holds_alternative<std::string>(value->second)) unsupported();
      const auto size = std::get<std::string>(value->second).size();
      if (size > text_budget)
        throw LiveStateError("global_text_limit", name, "new text exceeds 16 MiB per edit at");
      text_budget -= size;
    } else if (first.op != Opcode::PUSH_CONST || slot.type == "text") {
      unsupported();
    }
    for (size_t pc = slot.start + 1; pc < slot.store; ++pc) {
      const auto &ins = staged.program_[pc];
      if (ins.op == Opcode::NEG && pc == slot.start + 1 && slot.type != "text") continue;
      if (ins.op != Opcode::CAST || ins.args.at(0) != slot.type) unsupported();
    }
    try {
      for (size_t pc = slot.start; pc <= slot.store; ++pc)
        staged.executeInstruction(staged.program_[pc]);
    } catch (const std::bad_alloc &) {
      throw;
    } catch (const std::exception &) {
      throw LiveStateError("global_initializer_invalid", name, "invalid literal for new slot");
    }
    result.added.emplace_back(name, slot.type);
  }
  // Preserve the original handles and shared record identities. Copy the
  // bindings before publication so failure to allocate cannot partially
  // install an edit. Only the running VM owns its heap and other resources.
  staged.globals_.insert(globals_.begin(), globals_.end());
  return result;
}

VM::LiveMigration VM::replaceLiveProgram(const std::vector<Instruction> &program,
                            const std::unordered_map<std::string, Value> &constants) {
  const bool finished = liveMainReturned();
  if (!live_generation_ || call_stack_.empty() || (!finished && pc_ >= program_.size()))
    throw std::runtime_error("no active live session");
  if (live_generation_ == std::numeric_limits<std::int32_t>::max() ||
      checkpoint_generation_ == std::numeric_limits<std::uint64_t>::max())
    throw std::runtime_error("live generation exhausted");
  if (pending_fault_)
    throw std::runtime_error("cannot replace a program during fault dispatch");
  if (!breakpoints_.empty())
    throw std::runtime_error("cannot migrate raw PC breakpoints");

  // Use exactly the loader's normal validation and registry construction.
  // Never call loadProgram on the running VM: it would close live resources.
  VM staged;
  staged.loadProgram(program, constants);
  const nil_module empty;
  if (!compatible_schemas(class_metadata_ ? *class_metadata_ : empty,
                          staged.class_metadata_ ? *staged.class_metadata_ : empty))
    throw std::runtime_error("reload changes record, enum or class layout");
  for (const auto &frame : call_stack_)
    if (frame.fn_name == "__globals_init__")
      throw LiveStateError("global_initialization_active", "", "initialization still in progress");
  auto migration = stageLiveGlobals(staged);
  for (const auto &entry : functions_) {
    const auto next = staged.functions_.find(entry.first);
    if (next == staged.functions_.end())
      throw std::runtime_error("reload removes function " + entry.first);
    const auto &old = entry.second, &now = next->second;
    if (old.param_count != now.param_count || old.parameter_types != now.parameter_types ||
        old.return_type != now.return_type ||
        (entry.first != "__globals_init__" &&
         program_[old.entry_pc].function_annotations != program[now.entry_pc].function_annotations))
      throw std::runtime_error("reload changes signature of " + entry.first);
  }
  for (const auto &entry : staged.functions_)
    if (live_builtin(entry.first))
      throw std::runtime_error("reserved live function name");

  // A suspended PC is a continuation, not a line number. Require the same
  // instruction prefix and lexical storage up to every suspended call.
  // Code after the continuation and inactive bodies may change length.
  // Generated labels and constant table keys can move between compilations.
  std::vector<size_t> resume;
  if (finished) resume.push_back(staged.liveMainStart());
  for (size_t i = 0; !finished && i < call_stack_.size(); ++i) {
    const auto &frame = call_stack_[i];
    const auto &old = functions_.at(frame.fn_name);
    const auto &now = staged.functions_.at(frame.fn_name);
    const auto stop = i + 1 < call_stack_.size() ? call_stack_[i + 1].return_pc : pc_;
    auto incompatible = [&] {
      throw std::runtime_error("reload changes active continuation in " + frame.fn_name);
    };
    // Adding the first global inserts one compiler-generated call in
    // main's prologue. The new slots are already staged, so rebase the
    // continuation and its branch targets relative to the body proper.
    const auto from = frame.fn_name == "main" ? liveMainStart() : old.entry_pc;
    const auto to = frame.fn_name == "main" ? staged.liveMainStart() : now.entry_pc;
    if (stop < from || stop >= old.end_pc || stop - from >= now.end_pc - to)
      incompatible();
    const auto target = to + (stop - from);
    for (size_t n = 0; n <= stop - from; ++n) {
      const auto &a = program_[from + n], &b = program[to + n];
      if (a.op != b.op || a.args.size() != b.args.size()) incompatible();
      if (a.op == Opcode::LABEL || a.op == Opcode::PUSH_CONST_STR) continue;
      if (a.op == Opcode::PUSH_CONST &&
          is_floating_literal_spelling(a.args.at(0)) == is_floating_literal_spelling(b.args.at(0)))
        continue;
      if (a.op == Opcode::JMP || a.op == Opcode::JMP_IF || a.op == Opcode::JMP_IF_NOT) {
        const auto x = labels_.at(a.args.at(0)), y = staged.labels_.at(b.args.at(0));
        if (x < from || y < to || x >= old.end_pc || y >= now.end_pc ||
            ((x <= stop || y <= target) && x - from != y - to))
          incompatible();
      } else if (a.args != b.args) {
        incompatible();
      }
    }
    if (!same_bindings(program_[stop], program[target])) incompatible();
    resume.push_back(target);
  }

  // Rebase active dispatch targets with their owning frames. Payloads,
  // saved handlers, operand-stack floors and owned scopes stay in place.
  std::vector<size_t> dispatch;
  for (const auto &region : fault_regions_) {
    const auto &frame = call_stack_.at(region.frame_depth - 1);
    const auto &next = staged.functions_.at(frame.fn_name);
    const auto &label = program_.at(region.dispatch_pc).args.at(0);
    const auto target = staged.labels_.find(label);
    if (target == staged.labels_.end() || target->second <= next.entry_pc ||
        target->second >= next.end_pc)
      throw std::runtime_error("reload changes live fault dispatch in " + frame.fn_name);
    dispatch.push_back(target->second);
  }

  // All allocations and lookups that might fail precede publication.
  for (size_t i = 0; i < dispatch.size(); ++i)
    fault_regions_[i].dispatch_pc = dispatch[i];
  for (size_t i = 0; i < call_stack_.size(); ++i) {
    auto &frame = call_stack_[i];
    const auto &now = staged.functions_.at(frame.fn_name);
    frame.entry_pc = now.entry_pc;
    frame.end_pc = now.end_pc;
    frame.return_pc = i ? resume[i - 1] : program.size();
  }
  if (finished) resetLiveMain();
  pc_ = resume.back();
  if (!migration.added.empty()) globals_.swap(staged.globals_);
  program_.swap(staged.program_);
  functions_.swap(staged.functions_);
  constants_.swap(staged.constants_);
  labels_.swap(staged.labels_);
  class_metadata_.swap(staged.class_metadata_);
  ++checkpoint_generation_;
  ++live_generation_;
  live_run_ = 1;
  return migration;
}
} // namespace ny

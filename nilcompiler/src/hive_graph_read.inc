// Included in namespace hive after the common bounded node reader. A graph is
// a source representation. NIL still decides types, overloads, ownership,
// and backend behavior. Every computed value is evaluated exactly once.
struct binary_reader::graph_reader {
  using id_t = std::uint32_t;
  using expr = ny::ast_expr_ptr;
  struct binding {
    std::string symbol;
    bool cell;
  };
  binary_reader &r;
  std::unordered_set<id_t> defined;
  std::unordered_map<id_t, binding> live;
  std::unordered_set<std::string> parameters;
  unsigned choice_depth = 0;
  ny::ast_fault_handler *active_handler = nullptr;

  graph_reader(binary_reader &reader, const std::vector<ny::ast_param> &args)
      : r(reader) {
    id_t next = 0;
    for (const auto &arg : args) {
      if (arg.name.rfind("__hvb_", 0) == 0)
        r.error(r.pos_, "graph parameter uses reserved __hvb_ prefix");
      parameters.insert(arg.name);
      defined.insert(++next);
      live.emplace(next, binding{arg.name, arg.is_ref || arg.is_mut});
    }
  }

  std::uint64_t natural(unsigned bits = 32) {
    const auto start = r.pos_;
    std::uint64_t result = 0;
    for (unsigned shift = 0; shift < bits; shift += 7) {
      const auto b = r.read_byte();
      if ((bits - shift < 7 && (b & 127u) >= (1u << (bits - shift))) ||
          (shift && !b))
        r.error(start, "overflowing or noncanonical graph integer");
      result |= std::uint64_t(b & 127u) << shift;
      if (!(b & 128u))
        return result;
    }
    r.error(start, "graph integer exceeds its wire width");
  }

  // Region entry inherits the incoming effect. Sibling regions cannot see
  // each other's locals. The parent control node becomes the outgoing effect.
  std::shared_ptr<ny::ast_block_stmt>
  region(id_t effect, bool in_loop, bool needs_yield = false,
         ny::ast_fault_handler *handler = nullptr) {
    node scope(r, opcode::g_region);
    auto body = std::make_shared<ny::ast_block_stmt>(scope.line);
    auto *outer_handler = active_handler;
    if (handler) {
      if (!r.at(opcode::g_handler))
        r.error(r.pos_, "graph handler requires an initial binding");
      active_handler = handler;
    }
    instructions(*body, effect, in_loop, needs_yield);
    active_handler = outer_handler;
    scope.close();
    return body;
  }

  void instructions(ny::ast_block_stmt &block, id_t effect, bool in_loop,
                    bool needs_yield = false) {
    std::vector<id_t> locals;
    bool terminated = false, raised = false;
    auto &out = block.statements;
    while (!r.at_end() && !r.at(opcode::close)) {
      if (raised)
        r.error(r.pos_, "instruction after graph raise");
      if (terminated)
        r.error(r.pos_, needs_yield ? "instruction after graph yield"
                                    : "instruction after graph return");
      node n(r);
      const id_t id = natural();
      if (!id || !defined.insert(id).second)
        r.error(n.start, "zero or duplicate graph ID " + std::to_string(id));
      const auto line = n.line;
      const auto incoming = effect;
      if (r.tracing_)
        r.nodes_[n.index].id = id;
      auto sequence = [&]() {
        const id_t predecessor = natural();
        if (predecessor != incoming)
          r.error(n.start, "node " + std::to_string(id) + " expects effect " +
                               std::to_string(incoming) + ", got " +
                               std::to_string(predecessor));
        if (r.tracing_)
          r.nodes_[n.index].effect = predecessor;
        effect = id;
      };
      enum class role { value, cell, argument };
      auto operand = [&](role mode = role::value,
                         bool optional = false) -> expr {
        const auto offset = r.pos_;
        const id_t key = natural();
        if (optional && !key)
          return nullptr;
        auto it = live.find(key);
        if (it == live.end())
          r.error(n.start, "node " + std::to_string(id) +
                               " refers to unavailable value " +
                               std::to_string(key));
        if (r.tracing_) {
          r.nodes_[n.index].inputs.push_back(key);
          r.nodes_[n.index].input_offsets.push_back(offset);
        }
        const auto &slot = it->second;
        auto use = std::make_shared<ny::ast_identifier_expr>(slot.symbol, line);
        if (mode == role::argument && slot.cell)
          return std::make_shared<ny::ast_ref_expr>(use, line);
        if (mode != role::argument && slot.cell != (mode == role::cell))
          r.error(n.start,
                  "node " + std::to_string(id) +
                      (slot.cell
                           ? " requires an explicit read of a mutable cell"
                           : " requires a mutable cell"));
        return use;
      };
      auto discard = [&](expr value) {
        out.push_back(
            std::make_shared<ny::ast_expr_stmt>(std::move(value), line));
      };
      auto assign = [&](expr target) {
        auto value = operand();
        discard(std::make_shared<ny::ast_assignment_expr>(target, value, line));
      };
      expr result;
      std::optional<std::string> declared_type;
      bool cell = false;
      switch (n.op) {
      case opcode::g_int: {
        const auto bits = natural(64);
        const auto half = static_cast<std::int64_t>(bits >> 1);
        const auto number = bits & 1 ? -1 - half : half;
        result = std::make_shared<ny::ast_number_literal>(
            std::to_string(number), line);
        break;
      }
      case opcode::g_real: {
        static_assert(sizeof(double) == 8 &&
                      std::numeric_limits<double>::is_iec559);
        std::uint64_t bits = 0;
        for (unsigned shift = 0; shift < 64; shift += 8)
          bits |= std::uint64_t(r.read_byte()) << shift;
        double scalar;
        std::memcpy(&scalar, &bits, sizeof(bits));
        if (!std::isfinite(scalar))
          r.error(n.start, "expected finite graph float");
        std::ostringstream s;
        s.imbue(std::locale::classic());
        s << std::scientific
          << std::setprecision(std::numeric_limits<double>::max_digits10)
          << scalar;
        result = std::make_shared<ny::ast_number_literal>(s.str(), line);
        break;
      }
      case opcode::g_bool: {
        auto b = r.read_byte();
        if (b > 1)
          r.error(n.start, "invalid graph boolean");
        result = std::make_shared<ny::ast_boolean_literal>(b != 0, line);
        break;
      }
      case opcode::g_text:
        result = std::make_shared<ny::ast_string_literal>(
            r.read_bytes(natural()), line);
        break;
      case opcode::g_binary:
      case opcode::g_unary: {
        const auto op = static_cast<ny::token_kind>(r.read_byte());
        const bool unary = n.op == opcode::g_unary;
        if (!valid_operator(op, unary) ||
            (unary &&
             (op == ny::token_kind::star || op == ny::token_kind::amp)))
          r.error(n.start, "invalid graph operator; use explicit memory "
                           "operations for indirection");
        // Both operands of a graph instruction are already-evaluated bindings,
        // so these cannot short-circuit the way the identically spelled tree
        // operators do. Reject the misleading name rather than silently
        // evaluating a guarded operand. g_select is the strict form.
        if (!unary && (op == ny::token_kind::amp_amp ||
                       op == ny::token_kind::pipe_pipe))
          r.error(n.start,
                  std::string("graph '") +
                      (op == ny::token_kind::amp_amp ? "&&" : "||") +
                      "' cannot short-circuit because both operands are "
                      "already-evaluated bindings; use g_select for a strict "
                      "boolean or g_choose to guard evaluation");
        auto left = operand();
        if (unary)
          result = std::make_shared<ny::ast_unary_expr>(op, left, line);
        else
          result =
              std::make_shared<ny::ast_binary_expr>(left, op, operand(), line);
        break;
      }
      case opcode::g_cast: {
        auto value = operand();
        result = std::make_shared<ny::ast_cast_expr>(value, r.type(), line);
        break;
      }
#include "hive_graph_values.inc"
      case opcode::g_select: {
        auto test = operand();
        auto yes = operand();
        result = std::make_shared<ny::ast_if_expr>(test, yes, operand(), line);
        break;
      }
      case opcode::g_call:
      case opcode::g_invoke:
      case opcode::g_method:
      case opcode::g_do_method: {
        sequence();
        expr callee;
        if (n.op == opcode::g_method || n.op == opcode::g_do_method) {
          auto receiver = operand();
          callee = std::make_shared<ny::ast_member_access_expr>(receiver,
                                                                r.name(), line);
        } else {
          auto name = r.name();
          if (name.rfind("__hvb_", 0) == 0)
            r.error(n.start, "reserved graph identifier");
          callee = std::make_shared<ny::ast_identifier_expr>(name, line);
        }
        const auto count = natural();
        if (count > 4096)
          r.error(n.start, "graph call exceeds 4096 arguments");
        std::vector<expr> args;
        for (std::size_t i = 0; i < count; ++i)
          args.push_back(operand(role::argument));
        auto call = std::make_shared<ny::ast_call_expr>(
            callee, std::move(args), std::vector<std::string>{}, line);
        if (n.op == opcode::g_call || n.op == opcode::g_method)
          result = call;
        else
          discard(call);
        break;
      }
      case opcode::g_live: {
        sequence();
        const auto query = r.read_byte();
        static constexpr const char *methods[] = {"point", "version", "is_enabled", "run"};
        if (query >= std::size(methods))
          r.error(n.start, "unknown graph live query");
        result = std::make_shared<ny::ast_hotreload_expr>(
            methods[query],
            std::vector<expr>{}, line);
        break;
      }
      case opcode::g_assert:
        sequence();
        discard(std::make_shared<ny::ast_assert_expr>(
            "true", std::vector<expr>{operand()}, line));
        break;
      case opcode::g_print:
        sequence();
        out.push_back(std::make_shared<ny::ast_println_stmt>(
            std::vector<expr>{operand()}, line));
        break;
      case opcode::g_ret:
        if (choice_depth)
          r.error(n.start, "graph return inside a choice arm");
        sequence();
        out.push_back(std::make_shared<ny::ast_return_stmt>(
            operand(role::value, true), line));
        terminated = true;
        break;
      case opcode::g_cell:
        sequence();
        cell = true;
        result = operand();
        break;
      case opcode::g_read:
        sequence();
        result = operand(role::cell);
        break;
      case opcode::g_store:
        sequence();
        assign(operand(role::cell));
        break;
      case opcode::g_get_global:
      case opcode::g_set_global: {
        sequence();
        // Never normalize aliases or permit qualification. Graph temporaries
        // use __hvb_* and ordinary enclosing blocks can capture other locals.
        auto name = r.type();
        if (name.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
                != std::string::npos || (name[0] >= '0' && name[0] <= '9') ||
            name.rfind("__hvb_", 0) == 0)
          r.error(n.start, "invalid graph global name");
        if (r.tree_blocks_ || parameters.count(name))
          r.error(n.start, "graph global cannot be shadowed by local bindings");
        const bool write = n.op == opcode::g_set_global;
        r.graph_globals_.push_back({n.start, name, write});
        auto target = std::make_shared<ny::ast_identifier_expr>(std::move(name), line);
        if (write)
          assign(target);
        else
          result = target;
        break;
      }
      case opcode::g_scope:
        sequence();
        out.push_back(region(incoming, in_loop));
        break;
      case opcode::g_owned:
      case opcode::g_move: {
        sequence();
        const bool create = n.op == opcode::g_owned;
        std::vector<std::string> types;
        if (create)
          types.push_back(r.type());
        auto target = std::make_shared<ny::ast_identifier_expr>(
            create ? "owned" : "owned_move", line);
        result = std::make_shared<ny::ast_call_expr>(
            target, std::vector<expr>{operand()}, std::move(types), line);
        break;
      }
      case opcode::g_alloc: {
        sequence();
        auto t = r.type();
        result = std::make_shared<ny::ast_allocate_expr>(std::move(t),
                                                         operand(), line);
        break;
      }
      case opcode::g_free:
        sequence();
        out.push_back(
            std::make_shared<ny::ast_deallocate_stmt>(operand(), line));
        break;
      case opcode::g_load:
      case opcode::g_write:
      case opcode::g_field:
      case opcode::g_set_field: {
        sequence();
        auto target = operand();
        expr location;
        if (n.op == opcode::g_load || n.op == opcode::g_write)
          location =
              std::make_shared<ny::ast_index_expr>(target, operand(), line);
        else
          location = std::make_shared<ny::ast_member_access_expr>(
              target, r.name(), line);
        if (n.op == opcode::g_load || n.op == opcode::g_field)
          result = location;
        else
          assign(location);
        break;
      }
#include "hive_choose_read.inc"
#include "hive_faults_read.inc"
      case opcode::g_branch: {
        sequence();
        auto condition = operand();
        auto yes = region(incoming, in_loop);
        auto no = region(incoming, in_loop);
        out.push_back(
            std::make_shared<ny::ast_if_stmt>(condition, yes, no, line));
        break;
      }
      case opcode::g_loop:
        sequence();
        out.push_back(
            std::make_shared<ny::ast_loop_stmt>(region(incoming, true), line));
        break;
      case opcode::g_break_if: {
        sequence();
        if (!in_loop)
          r.error(n.start, "graph break outside loop");
        auto stop = std::make_shared<ny::ast_block_stmt>(line);
        auto exit = std::make_shared<ny::ast_break_stmt>(line);
        exit->target = ny::break_target_kind::loop;
        stop->statements.push_back(exit);
        out.push_back(
            std::make_shared<ny::ast_if_stmt>(operand(), stop, nullptr, line));
        break;
      }
      default:
        n.fail("graph instruction");
      }
      if (result) {
        const auto symbol = "__hvb_" + std::to_string(id);
        auto decl = std::make_shared<ny::ast_variable_decl>(
            symbol, result, declared_type,
            cell || n.op == opcode::g_owned || n.op == opcode::g_move,
            false, line);
        out.push_back(std::make_shared<ny::ast_decl_stmt>(decl, line));
        live.emplace(id, binding{symbol, cell});
        locals.push_back(id);
      }
    }
    if (needs_yield && !terminated)
      r.error(r.pos_, "choice arm requires a final graph yield");
    for (auto id : locals)
      live.erase(id);
  }
};

// Check the complete declaration stream so source order cannot accidentally
// bind an access to an imported variable or a callable of the same name.
void binary_reader::validate_graph_globals(const ny::ast_program &program) {
  using variables = std::unordered_map<std::string, const ny::ast_variable_decl *>;
  std::unordered_map<std::string, variables> modules;
  auto *scope = &modules[""];
  const auto &decls = program.declarations;
  std::vector<const variables *> scopes;
  for (const auto &decl : decls) {
    if (const auto *module = dynamic_cast<const ny::ast_module_decl *>(decl.get()))
      scope = &modules[module->name];
    if (const auto *var = dynamic_cast<const ny::ast_variable_decl *>(decl.get())) {
      auto slot = scope->emplace(var->name, var);
      if (!slot.second) slot.first->second = nullptr;
    }
    scopes.push_back(scope);
  }
  std::size_t index = 0;
  for (const auto &use : graph_globals_) {
    while (index + 1 < decls.size() &&
           static_cast<std::size_t>(decls[index + 1]->line - 1) <= use.offset)
      ++index;
    const auto found = scopes[index]->find(use.name);
    if (found == scopes[index]->end() || !found->second)
      error(use.offset, "expected one same-module global named " + use.name);
    if (use.write && !found->second->is_mut)
      error(use.offset, "cannot write immutable graph global " + use.name);
  }
}

std::shared_ptr<ny::ast_block_stmt>
binary_reader::decode_function_body(const std::vector<ny::ast_param> &args) {
  if (!at(opcode::graph))
    return decode_block();
  node envelope(*this);
  if (read_byte() != 1)
    error(envelope.start, "unsupported graph version");
  auto block = std::make_shared<graph_block>(envelope.line);
  graph_reader(*this, args).instructions(*block, 0, false);
  envelope.close();
  block->wire = source_.substr(envelope.start, pos_ - envelope.start);
  return block;
}

#include "proof_check.hpp"

#ifdef NIL_HAS_Z3
#include "numeric_literal.hpp"
#include <algorithm>
#include <chrono>
#include <map>
#include <z3++.h>
#endif

namespace ny {
#ifdef NIL_HAS_Z3
namespace {
using bindings = std::map<std::string, z3::expr>;
using clock_type = std::chrono::steady_clock;

struct ast_order {
  bool operator()(const z3::expr &a, const z3::expr &b) const { return a.id() < b.id(); }
};

// Capture the exact input to each solver check, independently of Z3's
// pretty-printer and simplifier. Retain expressions as keys so the context
// cannot recycle their IDs while later obligations are being recorded.
class proof_writer {
  proof_record &record;
  proof_subject subject;
  std::map<z3::expr, unsigned, ast_order> indices;
  std::size_t edges = 0;

  [[noreturn]] void reject(const std::string &reason) const {
    throw proof_diagnostic{subject.line, "proof record " + reason};
  }

  unsigned append(const z3::expr &term, proof_node node) {
    if (record.node_count + subject.nodes.size() >= 65536 ||
        record.edge_count + edges + node.args.size() > 262144)
      reject("exceeds the term budget");
    edges += node.args.size();
    const auto id = static_cast<unsigned>(subject.nodes.size());
    subject.nodes.push_back(std::move(node));
    indices.emplace(term, id);
    return id;
  }

  proof_node encode(const z3::expr &term) {
    std::string number;
    if (term.is_int() && term.is_numeral(number)) {
      if (number.front() != '-') return {"int", number, {}};
      // SMT-LIB represents negative integers with unary minus.
      number.erase(0, 1);
      const auto magnitude = term.ctx().int_val(number.c_str());
      const auto it = indices.find(magnitude);
      const auto id = it == indices.end() ? append(magnitude, {"int", number, {}}) : it->second;
      return {"-", "", {id}};
    }
    if (term.is_true() || term.is_false())
      return {"bool", term.is_true() ? "true" : "false", {}};

    proof_node node;
    switch (term.decl().decl_kind()) {
    case Z3_OP_UNINTERPRETED: {
      if (!term.is_const() || term.decl().name().kind() != Z3_STRING_SYMBOL)
        reject("cannot represent this symbol");
      node.value = term.decl().name().str();
      if (term.is_int()) node.op = "var";
      else if (term.is_bool()) node.op = "flag";
      else if (term.is_array() && term.get_sort().array_domain().is_int() &&
               term.get_sort().array_range().is_int()) node.op = "array";
      else reject("cannot represent this sort");
      return node;
    }
    case Z3_OP_EQ:
    case Z3_OP_IFF: node.op = "="; break;
    case Z3_OP_DISTINCT: node.op = "distinct"; break;
    case Z3_OP_ITE: node.op = "ite"; break;
    case Z3_OP_AND: node.op = "and"; break;
    case Z3_OP_OR: node.op = "or"; break;
    case Z3_OP_NOT: node.op = "not"; break;
    case Z3_OP_IMPLIES: node.op = "=>"; break;
    case Z3_OP_LE: node.op = "<="; break;
    case Z3_OP_GE: node.op = ">="; break;
    case Z3_OP_LT: node.op = "<"; break;
    case Z3_OP_GT: node.op = ">"; break;
    case Z3_OP_ADD: node.op = "+"; break;
    case Z3_OP_SUB:
    case Z3_OP_UMINUS: node.op = "-"; break;
    case Z3_OP_MUL: node.op = "*"; break;
    case Z3_OP_IDIV: node.op = "div"; break;
    case Z3_OP_MOD: node.op = "mod"; break;
    case Z3_OP_SELECT: node.op = "select"; break;
    default: reject("cannot represent this operator");
    }
    for (unsigned i = 0; i < term.num_args(); ++i)
      node.args.push_back(indices.at(term.arg(i)));
    return node;
  }

  unsigned intern(const z3::expr &root) {
    // A long sequence of shallow statements can produce a deep conjunction.
    // Walk it iteratively and preserve operand order, including shared terms.
    std::vector<std::pair<z3::expr, unsigned>> pending{{root, 0}};
    while (!pending.empty()) {
      auto &[term, next] = pending.back();
      if (indices.count(term)) {
        pending.pop_back();
        continue;
      }
      if (!term.is_app()) reject("cannot represent this term");
      if (next < term.num_args()) {
        auto child = term.arg(next++);
        if (!indices.count(child)) pending.emplace_back(child, 0);
        continue;
      }
      append(term, encode(term));
      pending.pop_back();
    }
    return indices.at(root);
  }

public:
  proof_writer(proof_record &output, const ast_function_decl &fn,
               const ast_call_expr *call, const proof_calls &calls)
      : record(output) {
    subject.line = call ? call->line : fn.line;
    if (record.subjects.size() >= 256) reject("exceeds 256 subjects");
    subject.declaration = &fn;
    subject.owner = call ? calls.at(call).owner : &fn;
    subject.source_file = call ? calls.at(call).source_file : fn.source_file;
    subject.kind = call ? "call" : "function";
    subject.name = fn.name;
    subject.result = fn.return_type.value_or("");
    for (const auto &param : fn.params)
      subject.parameters.push_back(param.type_name.value_or(""));
  }

  void query(const z3::expr &formula, int line, const char *kind, bool expect_sat) {
    if (record.query_count + subject.queries.size() >= 4096) reject("exceeds 4096 queries");
    subject.queries.push_back({kind, expect_sat ? "sat" : "unsat", line, intern(formula)});
  }

  void contract(const z3::expr &types, const z3::expr &requirements,
                const z3::expr &guarantees, const z3::expr &coverage) {
    subject.types = intern(types);
    subject.requires_id = intern(requirements);
    subject.ensures = intern(guarantees);
    subject.coverage = intern(coverage);
  }

  void finish() {
    if (record.solver_version.empty()) {
      unsigned major, minor, build, revision;
      Z3_get_version(&major, &minor, &build, &revision);
      record.solver_version = std::to_string(major) + "." + std::to_string(minor) + "." +
                              std::to_string(build) + "." + std::to_string(revision);
    }
    record.node_count += subject.nodes.size();
    record.query_count += subject.queries.size();
    record.edge_count += edges;
    record.subjects.push_back(std::move(subject));
  }
};

// Execute a typed body symbolically. A loop is checked by induction at an
// arbitrary head satisfying its invariants, independently of the trip count.
class property_checker {
  const ast_function_decl &fn;
  proof_calls &calls;
  std::vector<const ast_function_decl *> stack;
  bool needs_total_safety = false;
  z3::context ctx;
  std::optional<proof_writer> writer;
  std::optional<int> call_site;
  bindings inputs;
  std::map<z3::expr, z3::expr, ast_order> lengths;
  std::vector<std::pair<std::string, z3::expr>> counters;
  unsigned serial = 0;
  z3::expr domain = ctx.bool_val(true);
  struct hazard {
    z3::expr condition;
    int line;
    std::string reason;
  };
  std::vector<hazard> hazards;
  std::vector<hazard> undefined_terms;
  clock_type::time_point deadline = clock_type::now() + std::chrono::seconds(5);
  unsigned nodes = 0;

  [[noreturn]] static void fail(int line, std::string message) {
    throw proof_diagnostic{line, std::move(message)};
  }

  void count(int line, unsigned depth) {
    if (++nodes > 4096 || depth > 128)
      fail(line, "property exceeds the proof checker's expression budget");
  }

  static bool integer(const std::string &type) { return type == "i32" || type == "i64"; }

  z3::expr range(const z3::expr &value, const std::string &type, int line) {
    if (!integer(type) || !value.is_int())
      fail(line, "expected a signed integer");
    const auto low = type == "i32" ? ctx.int_val(INT32_MIN) : ctx.int_val(INT64_MIN);
    const auto high = type == "i32" ? ctx.int_val(INT32_MAX) : ctx.int_val(INT64_MAX);
    return low <= value && value <= high;
  }

  z3::expr symbol(const std::string &type, int line, const std::string &id) {
    if (type == "bool")
      return ctx.bool_const(id.c_str());
    if (integer(type))
      return ctx.int_const(id.c_str());
    fail(line, "a property needs explicit i32, i64 or bool types");
  }

  static z3::expr boolean(const z3::expr &value, int line) {
    if (!value.is_bool())
      fail(line, "expected a boolean condition in a property");
    return value;
  }

  // Arithmetic in a claim denotes mathematical integers. Executable code
  // uses NIL widths: require agreement with the mathematical result *before*
  // using it downstream, even when a later operation would undo a wrap.
  z3::expr bounded(const z3::expr &value, const std::string &type, const z3::expr &path, int line) {
    if (type == "bool")
      return boolean(value, line);
    auto fits = range(value, type, line);
    hazards.push_back({path && !fits, line, type + " overflow or narrowing"});
    return value;
  }

  z3::expr new_array(const z3::expr &size) {
    const auto id = "array" + std::to_string(serial++);
    auto data = ctx.constant(id.c_str(), ctx.array_sort(ctx.int_sort(), ctx.int_sort()));
    lengths.emplace(data, size);
    needs_total_safety = true;
    return data;
  }

  z3::expr array_value(const ast_expr_ptr &node, const bindings &names, int line) {
    if (node && node->kind == ast_node_kind::identifier_expr_node) {
      const auto &id = static_cast<const ast_identifier_expr &>(*node);
      auto it = names.find(id.name);
      if (it != names.end() && it->second.is_array() && !id.resolved_global_name &&
          !id.resolved_function_name && id.inferred_type == "array<i64>")
        return it->second;
    }
    fail(line, "a checked read needs a read-only array<i64> parameter");
  }

  z3::expr array_argument(const ast_expr_ptr &node, const bindings &names,
                          const z3::expr &path, int line, unsigned depth) {
    if (!node || node->kind != ast_node_kind::array_literal_expr_node)
      return array_value(node, names, line);
    const auto &elements = static_cast<const ast_array_literal_expr &>(*node).elements;
    count(line, depth);
    auto data = new_array(ctx.int_val(static_cast<uint64_t>(elements.size())));
    for (std::size_t i = 0; i < elements.size(); ++i) {
      auto value = expression(elements[i], names, path, false, depth + 1);
      bounded(value, "i64", path, line);
      // A rejected element must not make the input domain inconsistent
      // and thereby hide the original arithmetic failure.
      auto stored = z3::ite(range(value, "i64", line), value, ctx.int_val(0));
      domain = domain && z3::select(data, ctx.int_val(static_cast<uint64_t>(i))) == stored;
    }
    return data;
  }

  z3::expr expression(const ast_expr_ptr &node, const bindings &names, const z3::expr &path,
                      bool claim, unsigned depth = 0) {
    if (!node)
      fail(fn.line, "missing expression");
    const int line = node->line;
    count(line, depth);
    const auto sub = [&](const ast_expr_ptr &e) {
      return expression(e, names, path, claim, depth + 1);
    };
    const auto arithmetic = [&](const z3::expr &value) {
      return claim ? value : bounded(value, node->inferred_type.value_or(""), path, line);
    };
    switch (node->kind) {
    case ast_node_kind::index_expr_node: {
      const auto &read = static_cast<const ast_index_expr &>(*node);
      auto data = array_value(read.object, names, line);
      auto index = sub(read.index);
      if (!index.is_int()) fail(line, "a checked array index must be an integer");
      auto size = lengths.at(data);
      auto &errors = claim ? undefined_terms : hazards;
      errors.push_back({path && (index < 0 || index >= size), line, "array index out of bounds"});
      auto item = z3::select(data, index);
      // Reads from the same parameter and index denote the same signed
      // value. No statement in the fragment may change an array.
      domain = domain && range(item, "i64", line);
      return item;
    }
    case ast_node_kind::member_access_expr_node:
    case ast_node_kind::call_expr_node: {
      const auto *call = node->kind == ast_node_kind::call_expr_node
          ? static_cast<const ast_call_expr *>(node.get()) : nullptr;
      const auto &receiver = call ? call->callee : node;
      if (receiver && receiver->kind == ast_node_kind::member_access_expr_node) {
        const auto &member = static_cast<const ast_member_access_expr &>(*receiver);
        if (member.member_name != "len" || member.resolved_module_function ||
            (call && (!call->args.empty() || !call->type_args.empty())))
          fail(line, "only array length is supported in a proof");
        return lengths.at(array_value(member.object, names, line));
      }
      if (claim || !call) fail(line, "a proof expression cannot call a function");
      return invoke(*call, names, path, depth + 1);
    }
    case ast_node_kind::identifier_expr_node: {
      const auto &id = static_cast<const ast_identifier_expr &>(*node);
      if (stack.empty() && !claim)
        fail(line, "a precondition on a runtime argument needs a checked caller");
      const auto found = names.find(id.name);
      if (found == names.end() || id.resolved_global_name || id.resolved_function_name)
        fail(line, "unknown or nonlocal name '" + id.name + "' in property check");
      if (found->second.is_array())
        fail(line, "a checked array supports only length, indexed reads and direct forwarding");
      return found->second;
    }
    case ast_node_kind::boolean_literal_node:
      return ctx.bool_val(static_cast<const ast_boolean_literal &>(*node).value);
    case ast_node_kind::number_literal_node: {
      const auto &literal = static_cast<const ast_number_literal &>(*node);
      integer_literal_info parsed;
      if (parse_integer_literal(literal.value, parsed) || parsed.hexadecimal)
        fail(line, "properties support decimal integer literals only");
      auto value = ctx.int_val(parsed.magnitude);
      return parsed.negative ? -value : value;
    }
    case ast_node_kind::unary_expr_node: {
      const auto &unary = static_cast<const ast_unary_expr &>(*node);
      auto operand = sub(unary.operand);
      if (unary.op == token_kind::not_kw)
        return !boolean(operand, line);
      if (unary.op == token_kind::minus && operand.is_int())
        return arithmetic(-operand);
      fail(line, "unsupported unary operation in property check");
    }
    case ast_node_kind::binary_expr_node: {
      const auto &binary = static_cast<const ast_binary_expr &>(*node);
      auto left = sub(binary.left);
      if (binary.op == token_kind::amp_amp || binary.op == token_kind::pipe_pipe) {
        boolean(left, line);
        const bool conjunction = binary.op == token_kind::amp_amp;
        auto right_path = path && (conjunction ? left : !left);
        auto right = boolean(expression(binary.right, names, right_path, claim, depth + 1), line);
        return conjunction ? left && right : left || right;
      }
      auto right = sub(binary.right);
      if (left.is_int() != right.is_int())
        fail(line, "a property cannot mix integer and boolean operands");
      if (binary.op == token_kind::double_equal)
        return left == right;
      if (binary.op == token_kind::not_equal)
        return left != right;
      if (!left.is_int())
        fail(line, "expected integer operands in property check");
      switch (binary.op) {
      case token_kind::plus:
        return arithmetic(left + right);
      case token_kind::minus:
        return arithmetic(left - right);
      case token_kind::star:
        return arithmetic(left * right);
      case token_kind::slash:
      case token_kind::percent:
      case token_kind::mod_kw: {
        // Z3 integer division is Euclidean. NIL truncates toward zero, so
        // divide magnitudes and reapply the sign. Both / and % reject an
        // unrepresentable quotient, including signed minimum divided by -1.
        auto &errors = claim ? undefined_terms : hazards;
        errors.push_back({path && right == 0, line, "division by zero"});
        const auto magnitude = z3::ite(left < 0, -left, left) / z3::ite(right < 0, -right, right);
        const auto quotient = z3::ite((left < 0) != (right < 0), -magnitude, magnitude);
        if (!claim)
          bounded(quotient, node->inferred_type.value_or(""), path && right != 0, line);
        return binary.op == token_kind::slash ? quotient : left - quotient * right;
      }
      case token_kind::less:
        return left < right;
      case token_kind::less_equal:
        return left <= right;
      case token_kind::greater:
        return left > right;
      case token_kind::greater_equal:
        return left >= right;
      default:
        fail(line, "unsupported binary operation in property check");
      }
    }
    default:
      fail(line,
           "unsupported expression in property check, use pure integer or boolean expressions");
    }
  }

  // Instantiate exact checked bodies at their call sites. A symbolic value is
  // an expression in the caller's inputs, never an unconstrained return symbol
  // or an assumption derived from a guarded guarantee.
  z3::expr invoke(const ast_call_expr &call, const bindings &names,
                  const z3::expr &path, unsigned depth) {
    count(call.line, depth);
    auto edge = calls.find(&call);
    if (edge == calls.end() || !call.type_args.empty())
      fail(call.line, "a proof needs a direct call to a function with a contract");
    const auto &target = *edge->second.target;
    validate(target);
    if (call.args.size() != target.params.size())
      fail(call.line, "wrong number of arguments in a checked call");
    bindings arguments;
    for (std::size_t i = 0; i < call.args.size(); ++i) {
      const auto &param = target.params[i];
      if (*param.type_name == "array<i64>") {
        arguments.emplace(param.name, array_argument(call.args[i], names, path, call.line, depth + 1));
        continue;
      }
      auto value = expression(call.args[i], names, path, false, depth + 1);
      arguments.emplace(param.name, bounded(value, *param.type_name, path, call.line));
    }
    // Evaluate arguments first. Two nested uses of the same helper are not
    // recursion unless that helper is already executing on the active path.
    if (std::find(stack.begin(), stack.end(), &target) != stack.end())
      fail(call.line, "recursive call cycle through '" + target.name + "' needs a termination proof");
    if (stack.size() >= 32)
      fail(call.line, "proof exceeds the checked call depth limit");
    // A closed call can have another call in its arguments before its
    // own frame exists. Only the root invocation binds the witness inputs.
    if (depth == 0) inputs = arguments;
    auto admitted = path;
    if (!target.preconditions.empty()) needs_total_safety = true;
    for (const auto &condition : target.preconditions) {
      auto required = boolean(expression(condition.predicate, arguments, admitted, true),
                              condition.line);
      hazards.push_back({admitted && !required, call.line,
          "precondition of '" + target.name + "' (line " + std::to_string(condition.line) + ")"});
      admitted = admitted && required;
    }
    // The target is verified separately over its whole input domain, including
    // definedness of each requirement. At this call, check the actual path.
    edge->second.discharged = true;
    // A nested loop checks safety partway through evaluation. Diagnose
    // pending argument failures in the caller, before changing frames.
    if (!target.invariant_lines.empty() && !hazards.empty())
      check_safety(errors(), call.line, "call");
    const auto first = hazards.size();
    try {
      // Expanded body queries belong to the outermost call in this
      // subject's source, even when a helper comes from another file.
      const auto previous = call_site;
      if (!call_site) call_site = call.line;
      auto value = body(target, std::move(arguments), admitted);
      call_site = previous;
      // Diagnostics in this query are mapped against the caller's source.
      // Preserve the inner line as context, never as a caller byte offset.
      for (auto i = first; i < hazards.size(); ++i) {
        auto &h = hazards[i];
        h.reason += " inside '" + target.name + "' (line " + std::to_string(h.line) + ")";
        h.line = call.line;
      }
      return value;
    } catch (const proof_diagnostic &error) {
      fail(call.line, "while checking '" + target.name + "' (line " +
                      std::to_string(error.line) + "), " + error.message);
    }
  }

  struct loop_state {
    std::map<std::string, std::string> variables;
    bool in_loop = false;
  };

  z3::expr body(const ast_function_decl &target, bindings locals, const z3::expr &path) {
    stack.push_back(&target);
    auto result = *target.return_type == "bool" ? ctx.bool_val(false) : ctx.int_val(0);
    loop_state state;
    auto fallthrough = execute(target.body, locals, path, result, state);
    hazards.push_back({fallthrough, target.line, "reachable end without a return in '" +
                                                    target.name + "'"});
    stack.pop_back();
    return result;
  }

  // A fixed-width integer moving strictly in one direction on every
  // back edge is a finite ranking function. Its direction comes from the
  // leading comparison, including loops written with the limit on the left.
  static std::pair<std::string, bool> ranking(const ast_while_stmt &loop, const loop_state &state) {
    auto comparison = loop.condition;
    while (comparison && comparison->kind == ast_node_kind::binary_expr_node) {
      const auto &test = static_cast<const ast_binary_expr &>(*comparison);
      if (test.op == token_kind::amp_amp) {
        comparison = test.left;
        continue;
      }
      const bool up = test.op == token_kind::less || test.op == token_kind::less_equal;
      if (!up && test.op != token_kind::greater && test.op != token_kind::greater_equal) break;
      for (const auto *side : {test.left.get(), test.right.get()}) {
        if (!side || side->kind != ast_node_kind::identifier_expr_node) continue;
        const auto &id = static_cast<const ast_identifier_expr &>(*side);
        if (state.variables.count(id.name)) return {id.name, side == test.left.get() ? up : !up};
      }
      break;
    }
    fail(loop.line, "loop progress requires a comparison with a mutable integer counter");
  }

  z3::expr loop_facts(const ast_while_stmt &loop, const bindings &values, z3::expr path,
                      const char *phase) {
    for (const auto &clause : loop.invariants) {
      auto fact = boolean(expression(clause.predicate, values, path, true), clause.line);
      if (phase)
        hazards.push_back({path && !fact, clause.line, std::string("loop invariant ") + phase});
      path = path && fact;
    }
    return path;
  }

  z3::expr prove_loop(ast_while_stmt &loop, bindings &names, const z3::expr &path,
                      z3::expr &result, loop_state &state, unsigned depth) {
    if (loop.invariants.empty()) fail(loop.line, "a checked while loop needs an invariant");
    if (depth != 1 || state.in_loop)
      fail(loop.line, "checked loops must be top-level statements in a function");
    if (loop.invariants.size() > 32) fail(loop.line, "a loop supports at most 32 invariants");
    const auto [counter, increasing] = ranking(loop, state);
    needs_total_safety = true;
    loop_facts(loop, names, path, "entry failed");
    check_undefined(loop.line);
    check_safety(errors(), loop.line, "loop-entry");

    // Forget all loop-carried values, including accumulators. The induction
    // step may use only their machine ranges and the written invariants.
    auto head = names;
    auto reachable = path;
    for (const auto &[name, type] : state.variables) {
      auto value = symbol(type, loop.line, "head" + std::to_string(serial++));
      head.at(name) = value;
      counters.emplace_back(stack.back()->name + "@" + std::to_string(loop.line) + "." + name, value);
      reachable = reachable && range(value, type, loop.line);
    }
    auto admitted = loop_facts(loop, head, reachable, nullptr);
    auto condition = boolean(expression(loop.condition, head, admitted, false), loop.line);
    auto next = head;
    state.in_loop = true;
    auto back = execute(loop.body, next, admitted && condition, result, state, depth + 1);
    state.in_loop = false;
    loop_facts(loop, next, back, "preservation failed");
    const auto &before = head.at(counter), &after = next.at(counter);
    hazards.push_back({back && !(increasing ? after > before : after < before),
                       loop.line, "loop progress not established for '" + counter + "'"});
    // Check the full induction step BEFORE retaining only terminal heads.
    // Otherwise a fault in a continuing iteration could disappear. A finite
    // ranking and preservation prove there is a terminal head for each entry.
    check_undefined(loop.line);
    check_safety(errors(), loop.line, "loop-step");
    domain = domain && z3::implies(path, admitted && !back);
    for (const auto &[name, type] : state.variables) names.at(name) = head.at(name);
    loop.checked_invariants = true;
    // An early return already contributed to result. Only the false guard
    // proceeds to statements after this loop.
    return admitted && !condition;
  }

  z3::expr execute(const ast_stmt_ptr &node, bindings &names, z3::expr path, z3::expr &result,
                   loop_state &state, unsigned depth = 0) {
    if (!node)
      fail(fn.line, "property needs a function body");
    const int line = node->line;
    count(line, depth);
    switch (node->kind) {
    case ast_node_kind::block_stmt_node: {
      bindings local = names;
      for (const auto &stmt : static_cast<const ast_block_stmt &>(*node).statements)
        path = execute(stmt, local, path, result, state, depth + 1);
      for (auto &[name, value] : names)
        if (state.variables.count(name)) value = local.at(name);
      return path;
    }
    case ast_node_kind::decl_stmt_node: {
      const auto &decl = static_cast<const ast_decl_stmt &>(*node).declaration;
      if (!decl || decl->kind != ast_node_kind::variable_decl_node)
        fail(line, "unsupported declaration in property check");
      const auto &var = static_cast<const ast_variable_decl &>(*decl);
      if (!var.initializer || !var.tuple_bindings.empty() || names.count(var.name))
        fail(line, "properties require initialized locals without shadowing");
      if (var.is_mut) {
        if (depth != 1 || stack.back()->invariant_lines.empty() ||
            !integer(var.type_name.value_or("")))
          fail(line, "properties require immutable locals except top-level integer state for loops with invariants");
        state.variables.emplace(var.name, *var.type_name);
      }
      auto value = expression(var.initializer, names, path, false);
      names.emplace(var.name, bounded(value, var.type_name.value_or(""), path, line));
      return path;
    }
    case ast_node_kind::while_stmt_node:
      return prove_loop(static_cast<ast_while_stmt &>(*node), names, path, result, state, depth);
    case ast_node_kind::expr_stmt_node: {
      const auto &stmt = static_cast<const ast_expr_stmt &>(*node);
      if (!state.in_loop || !stmt.expression ||
          stmt.expression->kind != ast_node_kind::assignment_expr_node)
        fail(line, "unsupported statement in property check, expected a loop update");
      const auto &update = static_cast<const ast_assignment_expr &>(*stmt.expression);
      if (!update.target || update.target->kind != ast_node_kind::identifier_expr_node)
        fail(line, "a checked loop may only update scalar locals, arrays are read-only");
      const auto &id = static_cast<const ast_identifier_expr &>(*update.target);
      const auto it = state.variables.find(id.name);
      if (it == state.variables.end() || id.resolved_global_name || id.resolved_function_name)
        fail(line, "a checked loop may only assign its mutable integer locals");
      auto value = expression(update.value, names, path, false);
      names.at(id.name) = bounded(value, it->second, path, line);
      return path;
    }
    case ast_node_kind::if_stmt_node: {
      const auto &branch = static_cast<const ast_if_stmt &>(*node);
      auto cond = boolean(expression(branch.condition, names, path, false), line);
      auto yes = names, no = names;
      auto first = execute(branch.then_branch, yes, path && cond, result, state, depth + 1);
      auto second = path && !cond;
      if (branch.else_branch)
        second = execute(branch.else_branch, no, second, result, state, depth + 1);
      for (const auto &[name, type] : state.variables)
        names.at(name) = z3::ite(cond, yes.at(name), no.at(name));
      return first || second;
    }
    case ast_node_kind::return_stmt_node: {
      auto value =
          expression(static_cast<const ast_return_stmt &>(*node).value, names, path, false);
      bounded(value, *stack.back()->return_type, path, line);
      result = z3::ite(path, value, result);
      return ctx.bool_val(false);
    }
    default:
      fail(line,
           "unsupported statement in property check, use immutable locals, branches and returns");
    }
  }

  // Never treat a timeout or an inconclusive solver result as a proof.
  std::optional<z3::model> witness(const z3::expr &formula, int line,
                                   const char *kind, bool expect_sat) {
    const auto query = domain && formula;
    if (writer) writer->query(query, call_site.value_or(line), kind, expect_sat);
    auto remaining =
        std::chrono::duration_cast<std::chrono::milliseconds>(deadline - clock_type::now());
    if (remaining.count() <= 0)
      fail(line, "proof time budget exhausted");
    // Keep integer bounds in the SMT solver. Some default tactic pipelines
    // exhaust the budget searching for a single boundary integer.
    z3::solver solver(ctx, z3::solver::simple{});
    solver.set("timeout", static_cast<unsigned>(std::min<int64_t>(remaining.count(), 1500)));
    solver.set("rlimit", 2000000u);
    solver.add(query);
    auto status = solver.check();
    if (status == z3::unsat)
      return std::nullopt;
    if (status == z3::sat)
      return solver.get_model();
    fail(line, "proof inconclusive (" + solver.reason_unknown() + ")");
  }

  static std::string show(const z3::model &model, const z3::expr &term) {
    auto value = model.eval(term, true);
    std::string number;
    return value.is_numeral(number) ? number : value.to_string();
  }

  static void validate(const ast_function_decl &target) {
    if (!target.body || !target.return_type || target.is_abstract || target.is_virtual ||
        target.is_override || !target.generic_params.empty() ||
        std::any_of(target.annotations.begin(), target.annotations.end(),
                    [](const auto &a) { return a.has_name("intrinsic") || a.has_name("interop"); }))
      fail(target.line, "only concrete free functions with a source body can have properties");
    if (target.proof_clauses.size() + target.preconditions.size() > 32 || target.params.size() > 64)
      fail(target.line, "a proof supports at most 32 clauses and 64 parameters");
    if (*target.return_type != "bool" && !integer(*target.return_type))
      fail(target.line, "a property needs explicit i32, i64 or bool types");
    for (const auto &p : target.params) {
      if (!p.type_name || p.is_mut || p.is_ref || p.is_variadic || p.default_value)
        fail(p.line, "properties require immutable, typed, by-value parameters without defaults");
      if (*p.type_name != "bool" && !integer(*p.type_name) && *p.type_name != "array<i64>")
        fail(p.line, "a property needs explicit i32, i64, bool or read-only array<i64> inputs");
    }
  }

  std::string example(const z3::model &model) const {
    std::string text = "counterexample";
    for (const auto &p : fn.params) {
      const auto bound = inputs.find(p.name);
      if (bound == inputs.end()) continue; // Still evaluating a closed argument.
      const auto &value = bound->second;
      if (value.is_array())
        text += " " + p.name + ".len=" + show(model, lengths.at(value));
      else
        text += " " + p.name + "=" + show(model, value);
    }
    for (const auto &[name, term] : counters)
      text += " " + name + "=" + show(model, term);
    return text;
  }

  void check_undefined(int line) {
    for (const auto &h : undefined_terms)
      if (auto model = witness(h.condition, line, "definedness", false))
        fail(h.line, h.reason + " in a proof expression, " + example(*model));
    undefined_terms.clear();
  }

  z3::expr errors() {
    auto unsafe = ctx.bool_val(false);
    for (const auto &h : hazards) unsafe = unsafe || h.condition;
    return unsafe;
  }

  void check_safety(const z3::expr &violation, int line, const char *kind,
                    const std::string &detail = {},
                    const z3::expr *result = nullptr) {
    auto model = witness(violation, line, kind, false);
    if (!model) return;
    for (const auto &h : undefined_terms)
      if (model->eval(h.condition, true).is_true())
        fail(line, h.reason + " in a proof expression, " + example(*model));
    for (const auto &h : hazards)
      if (model->eval(h.condition, true).is_true())
        fail(h.line, h.reason + " at line " + std::to_string(h.line) + ", " + example(*model));
    fail(line, example(*model) + (result ? " " + detail + "=" + show(*model, *result) : ""));
  }

  // Translate the external relation only after verification has succeeded.
  // Start again from parameter types, never a particular implementation's
  // return value, reachability constraints, loop exits or literal arrays.
  // In claim mode only indexed reads extend the domain (element ranges).
  void record_contract(const z3::expr &input_types, bool total) {
    domain = input_types;
    nodes = 0;
    undefined_terms.clear();
    const auto start = ctx.bool_val(true);
    const auto result = symbol(*fn.return_type, fn.line, "result");
    if (result.is_int()) domain = domain && range(result, *fn.return_type, fn.line);

    auto requirements = start;
    for (const auto &condition : fn.preconditions) {
      auto fact = boolean(expression(condition.predicate, inputs, requirements, true), condition.line);
      requirements = requirements && fact;
    }
    for (const auto &h : undefined_terms) requirements = requirements && !h.condition;
    undefined_terms.clear();

    auto guarantees = start;
    auto coverage = ctx.bool_val(total);
    for (const auto &clause : fn.proof_clauses) {
      auto guard = clause.guard
                       ? boolean(expression(clause.guard, inputs, start, true), clause.line)
                       : start;
      auto scope = inputs;
      scope.emplace(clause.binder, result);
      auto fact = boolean(expression(clause.predicate, scope, guard, true), clause.line);
      guarantees = guarantees && z3::implies(guard, fact);
      if (!total) coverage = coverage || guard;
    }
    // Solver arrays and integer division are total. Exclude arbitrary
    // results that would make an evaluated predicate undefined in NIL.
    for (const auto &h : undefined_terms) guarantees = guarantees && !h.condition;
    writer->contract(domain, requirements, guarantees, coverage);
  }

public:
  property_checker(const ast_function_decl &function, proof_calls &edges,
                   proof_record *record, const ast_call_expr *call)
      : fn(function), calls(edges) {
    if (record) {
      writer.emplace(*record, fn, call, calls);
      if (call) call_site = call->line;
    }
  }

  void verify_closed(const ast_call_expr &call) {
    invoke(call, {}, ctx.bool_val(true), 0);
    check_undefined(call.line);
    check_safety(errors(), call.line, "call");
    if (writer) writer->finish();
  }

  void verify() {
    validate(fn);
    for (const auto &p : fn.params) {
      auto id = "arg" + std::to_string(inputs.size());
      if (*p.type_name == "array<i64>") {
        // LEN returns a full i64 word in both runtimes. Do not assume an
        // i32-sized allocation just because a length expression infers i32.
        auto size = ctx.int_const((id + "_length").c_str());
        domain = domain && size >= 0 && size <= ctx.int_val(INT64_MAX);
        if (!inputs.emplace(p.name, new_array(size)).second)
          fail(p.line, "duplicate parameter name");
        continue;
      }
      auto value = symbol(*p.type_name, p.line, id);
      if (!inputs.emplace(p.name, value).second)
        fail(p.line, "duplicate parameter name");
      if (value.is_int()) domain = domain && range(value, *p.type_name, p.line);
    }

    const auto start = ctx.bool_val(true);
    const auto input_types = domain;
    // Requirements form an ordered conjunction. A later requirement may
    // rely on earlier ones but cannot exclude an undefined term in itself.
    for (const auto &condition : fn.preconditions) {
      auto required = boolean(expression(condition.predicate, inputs, start, true), condition.line);
      check_undefined(condition.line);
      domain = domain && required;
      if (!witness(start, condition.line, "requirement", true))
        fail(condition.line, "unsatisfiable preconditions, no input satisfies this contract");
    }

    auto result = body(fn, inputs, start);
    check_undefined(fn.line);
    auto unsafe = errors();
    // A guarded guarantee never excuses a bad call. For partial functions
    // and their checked callers prove safety throughout the admitted domain,
    // including the computations deciding which calls are reachable.
    const bool total = needs_total_safety || !fn.preconditions.empty();
    if (total) check_safety(unsafe, fn.line, "safety");

    for (const auto &clause : fn.proof_clauses) {
      undefined_terms.clear();
      auto guard = clause.guard
                       ? boolean(expression(clause.guard, inputs, start, true), clause.line)
                       : start;
      if (clause.guard && !witness(guard, clause.line, "guard", true))
        fail(clause.line, "unsatisfiable guard, no input satisfies this property domain");
      auto scope = inputs;
      if (!scope.emplace(clause.binder, result).second)
        fail(clause.line, "property result name conflicts with a parameter");
      auto predicate =
          boolean(expression(clause.predicate, scope, guard, true), clause.line);
      auto violation = guard && (unsafe || !predicate);
      for (const auto &h : undefined_terms) violation = violation || h.condition;
      check_safety(violation, clause.line, "property", clause.binder, &result);
    }
    if (writer) {
      record_contract(input_types, total);
      writer->finish();
    }
  }
};
} // namespace
#endif

namespace {
std::optional<proof_diagnostic> verify_contract(const ast_function_decl &fn, proof_calls &calls,
                                               const ast_call_expr *call, proof_record *record) {
#ifdef NIL_HAS_Z3
  try {
    property_checker checker(fn, calls, record, call);
    if (call) checker.verify_closed(*call);
    else checker.verify();
    return std::nullopt;
  } catch (const proof_diagnostic &diagnostic) {
    return diagnostic;
  } catch (const z3::exception &error) {
    return proof_diagnostic{fn.line, "solver error: " + std::string(error.msg())};
  }
#else
  return proof_diagnostic{fn.line, "compile-time proof checking unavailable, rebuild nilcompiler "
                                   "with NIL_ENABLE_PROOFS=ON and Z3"};
#endif
}
} // namespace

std::optional<proof_diagnostic> check_properties(const ast_function_decl &fn, proof_calls &calls,
                                                 proof_record *record) {
  return verify_contract(fn, calls, nullptr, record);
}

std::optional<proof_diagnostic> check_closed_call(const ast_call_expr &call, proof_calls &calls,
                                                 proof_record *record) {
  return verify_contract(*calls.at(&call).target, calls, &call, record);
}
} // namespace ny

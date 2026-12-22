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

// Symbolically execute an acyclic, immutable body once. Each branch contributes
// a path to a return, a possible arithmetic error, or the remaining fallthrough.
// There is no state merge: bindings introduced in a branch are local to it.
class property_checker {
  const ast_function_decl &fn;
  proof_calls &calls;
  std::vector<const ast_function_decl *> stack;
  bool has_call_duty = false;
  z3::context ctx;
  bindings inputs;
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
    case ast_node_kind::call_expr_node:
      if (claim)
        fail(line, "a proof expression cannot call a function");
      return invoke(static_cast<const ast_call_expr &>(*node), names, path, depth + 1);
    case ast_node_kind::identifier_expr_node: {
      const auto &id = static_cast<const ast_identifier_expr &>(*node);
      if (stack.empty() && !claim)
        fail(line, "a precondition on a runtime argument needs a checked caller");
      const auto found = names.find(id.name);
      if (found == names.end() || id.resolved_global_name || id.resolved_function_name)
        fail(line, "unknown or nonlocal name '" + id.name + "' in property check");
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
      auto value = expression(call.args[i], names, path, false, depth + 1);
      arguments.emplace(param.name, bounded(value, *param.type_name, path, call.line));
    }
    // Evaluate arguments first. Two nested uses of the same helper are not
    // recursion unless that helper is already executing on the active path.
    if (std::find(stack.begin(), stack.end(), &target) != stack.end())
      fail(call.line, "recursive call cycle through '" + target.name + "' needs a termination proof");
    if (stack.size() >= 32)
      fail(call.line, "proof exceeds the checked call depth limit");
    if (stack.empty()) inputs = arguments;
    auto admitted = path;
    if (!target.preconditions.empty()) has_call_duty = true;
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
    const auto first = hazards.size();
    try {
      auto value = body(target, std::move(arguments), admitted);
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

  z3::expr body(const ast_function_decl &target, bindings locals, const z3::expr &path) {
    stack.push_back(&target);
    auto result = *target.return_type == "bool" ? ctx.bool_val(false) : ctx.int_val(0);
    auto fallthrough = execute(target.body, locals, path, result);
    hazards.push_back({fallthrough, target.line, "reachable end without a return in '" +
                                                    target.name + "'"});
    stack.pop_back();
    return result;
  }

  z3::expr execute(const ast_stmt_ptr &node, bindings &names, z3::expr path, z3::expr &result,
                   unsigned depth = 0) {
    if (!node)
      fail(fn.line, "property needs a function body");
    const int line = node->line;
    count(line, depth);
    switch (node->kind) {
    case ast_node_kind::block_stmt_node: {
      bindings local = names;
      for (const auto &stmt : static_cast<const ast_block_stmt &>(*node).statements)
        path = execute(stmt, local, path, result, depth + 1);
      return path;
    }
    case ast_node_kind::decl_stmt_node: {
      const auto &decl = static_cast<const ast_decl_stmt &>(*node).declaration;
      if (!decl || decl->kind != ast_node_kind::variable_decl_node)
        fail(line, "unsupported declaration in property check");
      const auto &var = static_cast<const ast_variable_decl &>(*decl);
      if (var.is_mut || !var.initializer || !var.tuple_bindings.empty() || names.count(var.name))
        fail(line, "properties require initialized, immutable locals without shadowing");
      auto value = expression(var.initializer, names, path, false);
      names.emplace(var.name, bounded(value, var.type_name.value_or(""), path, line));
      return path;
    }
    case ast_node_kind::if_stmt_node: {
      const auto &branch = static_cast<const ast_if_stmt &>(*node);
      auto cond = boolean(expression(branch.condition, names, path, false), line);
      auto yes = names, no = names;
      auto first = execute(branch.then_branch, yes, path && cond, result, depth + 1);
      auto second = path && !cond;
      if (branch.else_branch)
        second = execute(branch.else_branch, no, second, result, depth + 1);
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
  std::optional<z3::model> witness(const z3::expr &formula, int line) {
    auto remaining =
        std::chrono::duration_cast<std::chrono::milliseconds>(deadline - clock_type::now());
    if (remaining.count() <= 0)
      fail(line, "proof time budget exhausted");
    // Keep integer bounds in the SMT solver. Some default tactic pipelines
    // exhaust the budget searching for a single boundary integer.
    z3::solver solver(ctx, z3::solver::simple{});
    solver.set("timeout", static_cast<unsigned>(std::min<int64_t>(remaining.count(), 1500)));
    solver.set("rlimit", 2000000u);
    solver.add(domain && formula);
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
      if (*p.type_name != "bool" && !integer(*p.type_name))
        fail(p.line, "a property needs explicit i32, i64 or bool types");
    }
  }

  std::string example(const z3::model &model) const {
    std::string text = "counterexample";
    for (const auto &p : fn.params)
      text += " " + p.name + "=" + show(model, inputs.at(p.name));
    return text;
  }

  void check_undefined(int line) {
    for (const auto &h : undefined_terms)
      if (auto model = witness(h.condition, line))
        fail(line, h.reason + " in a proof expression, " + example(*model));
    undefined_terms.clear();
  }

  z3::expr errors() {
    auto unsafe = ctx.bool_val(false);
    for (const auto &h : hazards) unsafe = unsafe || h.condition;
    return unsafe;
  }

  void check_safety(const z3::expr &violation, int line, const std::string &detail = {},
                    const z3::expr *result = nullptr) {
    auto model = witness(violation, line);
    if (!model) return;
    for (const auto &h : undefined_terms)
      if (model->eval(h.condition, true).is_true())
        fail(line, h.reason + " in a proof expression, " + example(*model));
    for (const auto &h : hazards)
      if (model->eval(h.condition, true).is_true())
        fail(h.line, h.reason + " at line " + std::to_string(h.line) + ", " + example(*model));
    fail(line, example(*model) + (result ? " " + detail + "=" + show(*model, *result) : ""));
  }

public:
  property_checker(const ast_function_decl &function, proof_calls &edges)
      : fn(function), calls(edges) {}

  void verify_closed(const ast_call_expr &call) {
    invoke(call, {}, ctx.bool_val(true), 0);
    check_undefined(call.line);
    check_safety(errors(), call.line);
  }

  void verify() {
    validate(fn);
    for (const auto &p : fn.params) {
      auto value = symbol(*p.type_name, p.line, "arg" + std::to_string(inputs.size()));
      if (!inputs.emplace(p.name, value).second)
        fail(p.line, "duplicate parameter name");
      if (value.is_int()) domain = domain && range(value, *p.type_name, p.line);
    }

    const auto start = ctx.bool_val(true);
    // Requirements form an ordered conjunction. A later requirement may
    // rely on earlier ones but cannot exclude an undefined term in itself.
    for (const auto &condition : fn.preconditions) {
      auto required = boolean(expression(condition.predicate, inputs, start, true), condition.line);
      check_undefined(condition.line);
      domain = domain && required;
      if (!witness(start, condition.line))
        fail(condition.line, "unsatisfiable preconditions, no input satisfies this contract");
    }

    auto result = body(fn, inputs, start);
    check_undefined(fn.line);
    auto unsafe = errors();
    // A guarded guarantee never excuses a bad call. For partial functions
    // and their checked callers prove safety throughout the admitted domain,
    // including the computations deciding which calls are reachable.
    if (has_call_duty || !fn.preconditions.empty())
      check_safety(unsafe, fn.line);

    for (const auto &clause : fn.proof_clauses) {
      undefined_terms.clear();
      auto guard = clause.guard
                       ? boolean(expression(clause.guard, inputs, start, true), clause.line)
                       : start;
      if (clause.guard && !witness(guard, clause.line))
        fail(clause.line, "unsatisfiable guard, no input satisfies this property domain");
      auto scope = inputs;
      if (!scope.emplace(clause.binder, result).second)
        fail(clause.line, "property result name conflicts with a parameter");
      auto predicate =
          boolean(expression(clause.predicate, scope, guard, true), clause.line);
      auto violation = guard && (unsafe || !predicate);
      for (const auto &h : undefined_terms) violation = violation || h.condition;
      check_safety(violation, clause.line, clause.binder, &result);
    }
  }
};
} // namespace
#endif

namespace {
std::optional<proof_diagnostic> verify_contract(const ast_function_decl &fn, proof_calls &calls,
                                               const ast_call_expr *call) {
#ifdef NIL_HAS_Z3
  try {
    property_checker checker(fn, calls);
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

std::optional<proof_diagnostic> check_properties(const ast_function_decl &fn, proof_calls &calls) {
  return verify_contract(fn, calls, nullptr);
}

std::optional<proof_diagnostic> check_closed_call(const ast_call_expr &call, proof_calls &calls) {
  return verify_contract(*calls.at(&call).target, calls, &call);
}
} // namespace ny

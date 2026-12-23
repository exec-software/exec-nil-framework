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
  z3::context ctx;
  bindings inputs;
  z3::expr domain = ctx.bool_val(true);
  z3::expr returned = ctx.bool_val(false);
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
    case ast_node_kind::identifier_expr_node: {
      const auto &id = static_cast<const ast_identifier_expr &>(*node);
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

  z3::expr execute(const ast_stmt_ptr &node, bindings &names, z3::expr path, const z3::expr &result,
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
      bounded(value, *fn.return_type, path, line);
      returned = returned || (path && result == value);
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
    z3::solver solver(ctx);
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

public:
  explicit property_checker(const ast_function_decl &function) : fn(function) {}

  void verify() {
    if (!fn.body || !fn.return_type || fn.is_abstract || fn.is_virtual || fn.is_override ||
        !fn.generic_params.empty() ||
        std::any_of(fn.annotations.begin(), fn.annotations.end(),
                    [](const auto &a) { return a.has_name("intrinsic") || a.has_name("interop"); }))
      fail(fn.line, "only concrete free functions with a source body can have properties");
    if (fn.proof_clauses.size() > 32 || fn.params.size() > 64)
      fail(fn.line, "a proof supports at most 32 properties and 64 parameters");
    for (const auto &p : fn.params) {
      if (!p.type_name || p.is_mut || p.is_ref || p.is_variadic || p.default_value)
        fail(p.line, "properties require immutable, typed, by-value parameters without defaults");
      auto value = symbol(*p.type_name, p.line, "arg" + std::to_string(inputs.size()));
      if (!inputs.emplace(p.name, value).second)
        fail(p.line, "duplicate parameter name");
      if (value.is_int())
        domain = domain && range(value, *p.type_name, p.line);
    }

    const auto result = symbol(*fn.return_type, fn.line, "return");
    auto locals = inputs;
    const auto start = ctx.bool_val(true);
    auto fallthrough = execute(fn.body, locals, start, result);
    hazards.push_back({fallthrough, fn.line, "reachable end without a return"});
    auto unsafe = ctx.bool_val(false);
    for (const auto &h : hazards)
      unsafe = unsafe || h.condition;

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
      // The guard must be defined on every input. The predicate need only
      // be defined on the actual return values inside its guarded domain.
      auto predicate =
          boolean(expression(clause.predicate, scope, guard && returned, true), clause.line);
      auto violation = guard && (unsafe || (returned && !predicate));
      for (const auto &h : undefined_terms)
        violation = violation || h.condition;
      auto model = witness(violation, clause.line);
      if (!model)
        continue;
      std::string example = "counterexample";
      for (const auto &p : fn.params)
        example += " " + p.name + "=" + show(*model, inputs.at(p.name));
      for (const auto &h : undefined_terms) {
        if (model->eval(h.condition, true).is_true())
          fail(clause.line, h.reason + " in a proof expression, " + example);
      }
      for (const auto &h : hazards) {
        if (model->eval(h.condition, true).is_true())
          fail(clause.line, h.reason + " at line " + std::to_string(h.line) + ", " + example);
      }
      fail(clause.line, example + " " + clause.binder + "=" + show(*model, result));
    }
  }
};
} // namespace
#endif

std::optional<proof_diagnostic> check_properties(const ast_function_decl &fn) {
#ifdef NIL_HAS_Z3
  try {
    property_checker(fn).verify();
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
} // namespace ny

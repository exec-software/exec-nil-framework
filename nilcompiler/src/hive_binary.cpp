#include "hive_binary.hpp"
#include "../../common/strict_json.hpp"
#include "numeric_literal.hpp"
#include "markup_structure.hpp"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <iomanip>
#include <limits>
#include <locale>
#include <sstream>
#include <unordered_map>
#include <unordered_set>
#include <utility>

namespace hive {
namespace {
struct decode_failure {};
std::string hex_byte(std::uint8_t value) {
  const char *digits = "0123456789abcdef";
  return std::string("0x") + digits[value >> 4] + digits[value & 15];
}
} // namespace

const char *opcode_name(opcode op) {
  switch (op) {
#define HVB(name, id)                                                          \
  case opcode::name:                                                           \
    return #name;
#include "hive_opcodes.def"
#undef HVB
  }
  return "unknown";
}

// The original wire operator IDs match the shared token IDs. Pin the values
// here so a change to the Ny lexer cannot silently change an existing program.
bool valid_operator(ny::token_kind op, bool unary) {
  using k = ny::token_kind;
  static_assert(
      static_cast<int>(k::double_dot) == 11 &&
          static_cast<int>(k::plus) == 13 && static_cast<int>(k::minus) == 14 &&
          static_cast<int>(k::star) == 15 && static_cast<int>(k::slash) == 16 &&
          static_cast<int>(k::percent) == 17 &&
          static_cast<int>(k::double_equal) == 19 &&
          static_cast<int>(k::not_equal) == 20 &&
          static_cast<int>(k::less) == 21 &&
          static_cast<int>(k::greater) == 22 &&
          static_cast<int>(k::less_equal) == 23 &&
          static_cast<int>(k::greater_equal) == 24 &&
          static_cast<int>(k::less_less) == 25 &&
          static_cast<int>(k::greater_greater) == 26 &&
          static_cast<int>(k::amp) == 27 &&
          static_cast<int>(k::amp_amp) == 28 &&
          static_cast<int>(k::pipe) == 29 &&
          static_cast<int>(k::pipe_pipe) == 30 &&
          static_cast<int>(k::mod_kw) == 84 &&
          static_cast<int>(k::caret) == 85 &&
          static_cast<int>(k::tilde) == 86 && static_cast<int>(k::not_kw) == 87,
      "Update the HVB operator mapping before changing token IDs");
  if (unary)
    return op == k::minus || op == k::star || op == k::amp || op == k::tilde ||
           op == k::not_kw;
  return op == k::double_dot || (op >= k::plus && op <= k::percent) ||
         (op >= k::double_equal && op <= k::pipe_pipe) || op == k::mod_kw ||
         op == k::caret;
}

binary_reader::binary_reader(std::string source, std::string filename)
    : source_(std::move(source)), filename_(std::move(filename)) {}

[[noreturn]] void binary_reader::error(std::size_t offset,
                                       const std::string &message) {
  diagnostics_.push_back({static_cast<int>(offset + 1),
                          "byte " + std::to_string(offset) + ": " + message,
                          std::nullopt});
  throw decode_failure{};
}

bool binary_reader::at(opcode op) const {
  return !at_end() && static_cast<std::uint8_t>(source_[pos_]) ==
                          static_cast<std::uint8_t>(op);
}

bool binary_reader::take(flag f) {
  if (at_end() ||
      static_cast<std::uint8_t>(source_[pos_]) != static_cast<std::uint8_t>(f))
    return false;
  ++pos_;
  return true;
}

void binary_reader::expect(opcode op) {
  if (!at(op))
    error(pos_, std::string("expected ") + opcode_name(op) +
                    (at_end() ? " at end of stream"
                              : ", found " + hex_byte(source_[pos_])));
  ++pos_;
}

std::uint8_t binary_reader::read_byte() {
  if (at_end())
    error(pos_, "unexpected end of stream");
  return static_cast<std::uint8_t>(source_[pos_++]);
}

// All node entry points pass through this guard, including implicit recursion
// through function bodies, parameters, handlers and chained conditionals.
struct binary_reader::node {
  binary_reader &r;
  const std::size_t start, index;
  const opcode op;
  const int line;

  explicit node(binary_reader &reader)
      : r(reader), start(r.pos_), index(r.nodes_.size()),
        op(static_cast<opcode>(r.read_byte())),
        line(static_cast<int>(start + 1)) {
    if (r.depth_ >= 128)
      r.error(start, "node nesting exceeds 128");
    if (++r.node_count_ > 500000)
      r.error(start, "node count exceeds 500000");
    if (r.tracing_)
      r.nodes_.push_back({start, start, r.depth_, op});
    ++r.depth_;
  }
  node(binary_reader &r, opcode expected) : node(r) {
    if (op != expected)
      fail(opcode_name(expected));
  }
  [[noreturn]] void fail(const char *expected) const {
    r.error(start, std::string("expected ") + expected + ", found " +
                       hex_byte(static_cast<std::uint8_t>(op)) + " (" +
                       opcode_name(op) + ")");
  }
  void close() const {
    if (!r.at(opcode::close))
      r.error(r.pos_,
              std::string("expected close after ") + opcode_name(op) +
                  " opened at byte " + std::to_string(start) +
                  (r.at_end() ? " (end of stream)"
                              : ", found " + hex_byte(r.source_[r.pos_])));
    ++r.pos_;
  }
  ~node() {
    --r.depth_;
    if (r.tracing_)
      r.nodes_[index].end = r.pos_;
  }
};

#include "hive_graph_read.inc"
#include "hive_objects_read.inc"
#include "hive_systems_read.inc"
#include "hive_patterns_read.inc"
#include "hive_values_read.inc"

std::string binary_reader::read_bytes(std::size_t length) {
  if (length > source_.size() - pos_)
    error(pos_, "field extends past end of stream");
  auto result = source_.substr(pos_, length);
  pos_ += length;
  return result;
}

bool binary_reader::at_string() const {
  return at(opcode::str) || at(opcode::long_str);
}

std::string binary_reader::read_string() {
  if (at(opcode::long_str)) {
    ++pos_;
    std::uint32_t length = 0;
    for (unsigned shift = 0; shift < 32; shift += 8)
      length |= std::uint32_t(read_byte()) << shift;
    return read_bytes(length);
  }
  expect(opcode::str);
  return read_bytes(read_byte());
}

std::string binary_reader::type(bool allow_empty) {
  const auto start = pos_;
  auto value = read_string();
  if ((!allow_empty && value.empty()) ||
      std::any_of(value.begin(), value.end(),
                  [](unsigned char c) { return c < 32; }))
    error(start, "empty name or control byte in name/type");
  try {
    nil::detail::valid_utf8(value);
  } catch (const std::runtime_error &) {
    error(start, "invalid UTF-8 in name/type");
  }
  return value;
}

std::string binary_reader::name() {
  auto value = type();
  std::replace(value.begin(), value.end(), '-', '_');
  return value;
}

std::string binary_reader::path() {
  const auto start = pos_;
  const auto value = name();
  std::string result;
  bool segment = false;
  for (std::size_t i = 0; i < value.size(); ++i) {
    const unsigned char c = value[i];
    if (c == '.' || (c == ':' && i + 1 < value.size() && value[i + 1] == ':')) {
      if (!segment)
        error(start, "empty module path component");
      if (c == ':')
        ++i;
      result += "::";
      segment = false;
    } else {
      if (c < 128 && c != '_' && !(c >= 'a' && c <= 'z') &&
          !(c >= 'A' && c <= 'Z') && !(c >= '0' && c <= '9'))
        error(start, "invalid module path component");
      result += c;
      segment = true;
    }
  }
  if (!segment)
    error(start, "empty module path component");
  return result;
}

std::optional<std::string> binary_reader::optional_type() {
  if (at_string())
    return type();
  return std::nullopt;
}

std::vector<std::string> binary_reader::type_args() {
  std::vector<std::string> result;
  while (take(flag::type_arg))
    result.push_back(type());
  return result;
}

std::vector<ny::ast_generic_param> binary_reader::generics() {
  std::vector<ny::ast_generic_param> result;
  while (at(opcode::generic_param)) {
    node n(*this);
    ny::ast_generic_param item{name(), {}};
    while (at_string())
      item.bounds.push_back(type());
    n.close();
    result.push_back(std::move(item));
  }
  return result;
}

std::vector<ny::ast_param> binary_reader::params() {
  std::vector<ny::ast_param> result;
  while (at(opcode::param)) {
    node n(*this);
    ny::ast_param p;
    p.line = n.line;
    p.name = name();
    p.type_name = optional_type();
    p.is_mut = take(flag::mut);
    p.is_variadic = take(flag::variadic);
    p.is_ref = take(flag::ref);
    if (!at(opcode::close))
      p.default_value = decode_expr();
    n.close();
    result.push_back(std::move(p));
  }
  return result;
}

std::shared_ptr<ny::ast_program> binary_reader::decode() {
  pos_ = depth_ = node_count_ = tree_blocks_ = 0;
  diagnostics_.clear();
  nodes_.clear();
  graph_globals_.clear();
  auto program = std::make_shared<ny::ast_program>(1);
  program->filename = filename_;
  try {
    if (source_.empty())
      error(0, "empty Hivemind stream");
    if (source_.size() > std::numeric_limits<int>::max())
      error(0, "source is too large");
    while (!at_end())
      program->declarations.push_back(decode_decl());
    if (!graph_globals_.empty()) validate_graph_globals(*program);
  } catch (const decode_failure &) {
    // Never allow a partially decoded program to reach the checker or writer.
    nodes_.clear();
    return nullptr;
  }
  return program;
}

ny::ast_decl_ptr binary_reader::decode_decl() {
  if (at(opcode::test_block))
    return decode_test();
  if (at(opcode::decorated_decl)) {
    node wrapper(*this);
    std::vector<ny::ast_annotation> attributes;
    while (at(opcode::annotation)) {
      node item(*this);
      auto label = name();
      const auto parsed = ny::parse_annotation_arguments("scope::" + label);
      if (!parsed.error.empty() || parsed.arguments.size() != 1 ||
          parsed.arguments.front().kind != "symbol" ||
          parsed.arguments.front().value != "scope::" + label ||
          label == "nil_binding_cell" || label == "nil_import")
        error(item.start, "invalid or reserved annotation name");
      ny::ast_annotation attribute(label, std::nullopt, item.line);
      const auto has_args = read_byte();
      if (has_args > 1)
        error(item.start, "invalid annotation argument marker");
      std::vector<ny::annotation_argument> args;
      while (has_args && at_string()) {
        auto key = type(true);
        auto kind = type();
        auto value = read_string();
        args.push_back({key.empty() ? std::nullopt : std::make_optional(key),
                        std::move(kind), std::move(value)});
      }
      if (has_args) {
        try {
          attribute.args = ny::serialize_annotation_arguments(args);
        } catch (const std::invalid_argument &e) {
          error(item.start, e.what());
        }
      }
      attribute.typed_arguments = std::move(args);
      attributes.push_back(std::move(attribute));
      item.close();
    }
    if (attributes.empty() || at(opcode::decorated_decl) || at(opcode::nil_import))
      error(wrapper.start, "expected annotations and one ordinary declaration");
    auto result = decode_decl();
    result->annotations = std::move(attributes);
    wrapper.close();
    return result;
  }
  node n(*this);
  const bool pub = take(flag::public_);
  ny::ast_decl_ptr decl;
  switch (n.op) {
  case opcode::module_decl:
    decl = std::make_shared<ny::ast_module_decl>(path(), pub, n.line);
    break;
  case opcode::nil_import: {
    auto id = name();
    auto args = params();
    for (const auto &arg : args)
      if (!arg.type_name || arg.default_value || arg.is_variadic || arg.is_mut)
        error(arg.line - 1, "NIL imports require fixed, typed parameters");
    auto fn = std::make_shared<ny::ast_function_decl>(
        std::move(id), std::move(args), optional_type(), nullptr,
        std::vector<ny::ast_generic_param>{}, pub, n.line);
    fn->annotations.emplace_back("nil_import", std::nullopt, n.line);
    fn->source_file = filename_;
    decl = std::move(fn);
    break;
  }
  case opcode::function_decl:
  case opcode::class_decl:
  case opcode::trait_decl:
  case opcode::impl_decl:
    decl = decode_object(n, pub);
    break;
  case opcode::tuple_decl:
    decl = decode_system_decl(n, pub);
    break;
  case opcode::variable_decl: {
    auto id = name();
    auto t = optional_type();
    bool mut = take(flag::mut);
    bool constant = take(flag::constant);
    if (mut && constant)
      error(n.start, "a constant cannot be mutable");
    auto init = at(opcode::close) ? nullptr : decode_expr();
    auto var =
        std::make_shared<ny::ast_variable_decl>(id, init, t, mut, pub, n.line);
    var->is_const = constant;
    decl = var;
    break;
  }
  case opcode::import_decl: {
    auto module = path();
    std::vector<std::string> names;
    while (at_string())
      names.push_back(name());
    const bool glob = take(flag::glob);
    decl = std::make_shared<ny::ast_import_decl>(
        std::move(module), std::move(names), glob, n.line,
        pub ? ny::visibility_kind::visibility_public
            : ny::visibility_kind::visibility_private);
    break;
  }
  case opcode::namespace_alias: {
    auto alias = name();
    auto a = std::make_shared<ny::ast_namespace_alias_decl>(alias, path(), pub,
                                                            n.line);
    a->imports_target = true;
    decl = a;
    break;
  }
  case opcode::struct_decl: {
    auto id = name();
    auto gp = generics();
    std::vector<ny::ast_struct_field> fields;
    while (at_string()) {
      const int line = static_cast<int>(pos_ + 1);
      fields.push_back({name(), type(), line, {}});
    }
    decl = std::make_shared<ny::ast_struct_decl>(
        std::move(id), std::move(fields), std::move(gp), pub, n.line);
    break;
  }
  case opcode::enum_decl: {
    auto id = name();
    auto gp = generics();
    std::vector<ny::ast_enum_variant> variants;
    while (at_string()) {
      const int line = static_cast<int>(pos_ + 1);
      auto variant = name();
      auto payload = type(true);
      variants.push_back({std::move(variant),
                          payload.empty()
                              ? std::nullopt
                              : std::make_optional(std::move(payload)),
                          line});
    }
    decl = std::make_shared<ny::ast_enum_decl>(
        std::move(id), std::move(variants), std::move(gp), pub, n.line);
    break;
  }
  case opcode::type_alias_decl: {
    auto id = name();
    auto gp = generics();
    decl = std::make_shared<ny::ast_type_alias_decl>(id, type(), std::move(gp),
                                                     pub, n.line);
    break;
  }
  default:
    n.fail("declaration opcode");
  }
  n.close();
  decl->source_file = filename_;
  return decl;
}

std::shared_ptr<ny::ast_test_block> binary_reader::decode_test() {
  node n(*this, opcode::test_block);
  auto description = type();
  const auto kind = read_byte();
  if (kind > 3)
    error(pos_ - 1, "invalid test kind");
  auto body = decode_function_body({});
  n.close();
  auto test = std::make_shared<ny::ast_test_block>(
      std::move(description), body, static_cast<ny::test_type>(kind), n.line);
  test->source_file = filename_;
  return test;
}

std::shared_ptr<ny::ast_block_stmt> binary_reader::decode_block() {
  node n(*this, opcode::block);
  auto body = std::make_shared<ny::ast_block_stmt>(n.line);
  ++tree_blocks_;
  while (!at_end() && !at(opcode::close))
    body->statements.push_back(decode_stmt());
  --tree_blocks_;
  n.close();
  return body;
}

ny::ast_stmt_ptr binary_reader::decode_stmt() {
  if (at(opcode::block))
    return decode_block();
  const int line = static_cast<int>(pos_ + 1);
  // Accept the initial compact encodings. The writer emits explicit wrappers.
  if (at(opcode::variable_decl) || at(opcode::function_decl) ||
      at(opcode::tuple_decl))
    return std::make_shared<ny::ast_decl_stmt>(decode_decl(), line);
  if (at(opcode::assignment))
    return std::make_shared<ny::ast_expr_stmt>(decode_expr(), line);
  node n(*this);
  ny::ast_stmt_ptr stmt;
  switch (n.op) {
  case opcode::asm_stmt:
  case opcode::for_tuple:
    stmt = decode_system_stmt(n);
    break;
  case opcode::match_stmt:
  case opcode::switch_stmt:
  case opcode::break_target:
    stmt = decode_pattern_stmt(n);
    break;
  case opcode::return_:
    stmt = std::make_shared<ny::ast_return_stmt>(
        at(opcode::close) ? nullptr : decode_expr(), line);
    break;
  case opcode::println:
    stmt = std::make_shared<ny::ast_println_stmt>(expressions(), line);
    break;
  case opcode::expr_stmt:
    stmt = std::make_shared<ny::ast_expr_stmt>(decode_expr(), line);
    break;
  case opcode::decl_stmt:
    stmt = std::make_shared<ny::ast_decl_stmt>(decode_decl(), line);
    break;
  case opcode::if_stmt: {
    auto condition = decode_expr();
    auto yes = decode_block();
    ny::ast_stmt_ptr no;
    if (at(opcode::if_stmt) || at(opcode::block))
      no = decode_stmt();
    stmt = std::make_shared<ny::ast_if_stmt>(condition, yes, no, line);
    break;
  }
  case opcode::while_stmt: {
    auto condition = decode_expr();
    stmt =
        std::make_shared<ny::ast_while_stmt>(condition, decode_block(), line);
    break;
  }
  case opcode::for_in: {
    ny::ast_param var(name(), std::nullopt, false, line, std::nullopt);
    auto iterable = decode_expr();
    stmt = std::make_shared<ny::ast_for_in_stmt>(
        std::vector<ny::ast_param>{std::move(var)}, iterable, decode_block(), line);
    break;
  }
  case opcode::loop:
    stmt = std::make_shared<ny::ast_loop_stmt>(decode_block(), line);
    break;
  case opcode::break_: {
    auto brk = std::make_shared<ny::ast_break_stmt>(line);
    brk->target = ny::break_target_kind::loop;
    stmt = brk;
    break;
  }
  case opcode::continue_:
    stmt = std::make_shared<ny::ast_continue_stmt>(line);
    break;
  case opcode::raise_stmt:
    stmt = std::make_shared<ny::ast_raise_stmt>(
        at(opcode::close) ? nullptr : decode_expr(), line);
    break;
  case opcode::attempt_stmt: {
    auto body = decode_block();
    std::vector<std::shared_ptr<ny::ast_fault_handler>> handlers;
    // A handler and the optional cleanup used to share the block tag. That
    // made recovery ambiguous if its first statement was e.g. a return.
    while (at(opcode::handler)) {
      node h(*this);
      auto filter = type(true);
      auto var = name();
      auto guard = at(opcode::block) ? nullptr : decode_expr();
      auto handler_body = decode_block();
      h.close();
      handlers.push_back(std::make_shared<ny::ast_fault_handler>(
          filter.empty() ? std::nullopt : std::make_optional(std::move(filter)),
          std::move(var), guard, handler_body, h.line));
    }
    auto cleanup = at(opcode::block) ? decode_block() : nullptr;
    stmt = std::make_shared<ny::ast_attempt_stmt>(body, std::move(handlers),
                                                  cleanup, line);
    break;
  }
  case opcode::inline_test_stmt:
    stmt = std::make_shared<ny::ast_inline_test_stmt>(decode_test(), line);
    break;
  case opcode::deallocate_stmt:
    stmt = std::make_shared<ny::ast_deallocate_stmt>(decode_expr(), line);
    break;
  default:
    n.fail("statement opcode");
  }
  n.close();
  return stmt;
}

std::vector<ny::ast_expr_ptr> binary_reader::expressions() {
  std::vector<ny::ast_expr_ptr> args;
  while (!at_end() && !at(opcode::close))
    args.push_back(decode_expr());
  return args;
}

ny::ast_expr_ptr binary_reader::decode_expr() {
  node n(*this);
  ny::ast_expr_ptr expr;
  // Leaves are self-delimiting. Only composites have a closing byte.
  switch (n.op) {
  case opcode::identifier:
    return std::make_shared<ny::ast_identifier_expr>(name(), n.line);
  case opcode::string_lit:
    return std::make_shared<ny::ast_string_literal>(read_string(), n.line);
  case opcode::char_lit: {
    auto ch = read_string();
    if (ch.size() != 1)
      error(n.start, "expected one character byte");
    return std::make_shared<ny::ast_char_literal>(std::move(ch), n.line);
  }
  case opcode::number_lit: {
    expect(opcode::num);
    auto value = read_bytes(read_byte());
    double fp;
    ny::integer_literal_info integer;
    const char *issue = ny::is_floating_literal_spelling(value)
                            ? ny::parse_floating_literal(value, fp)
                            : ny::parse_integer_literal(value, integer);
    if (issue)
      error(n.start, issue);
    return std::make_shared<ny::ast_number_literal>(std::move(value), n.line);
  }
  case opcode::byte_lit:
    expect(opcode::byte_);
    return std::make_shared<ny::ast_number_literal>(std::to_string(read_byte()),
                                                    n.line);
  case opcode::boolean_lit: {
    expect(opcode::byte_);
    const auto b = read_byte();
    if (b > 1)
      error(pos_ - 1, "boolean value must be 0 or 1");
    return std::make_shared<ny::ast_boolean_literal>(b != 0, n.line);
  }
  case opcode::named_call:
  case opcode::query:
  case opcode::markup:
  case opcode::interpolation:
  case opcode::hotreload:
    expr = decode_value(n);
    break;
  case opcode::tuple_lit:
    expr = decode_system_expr(n);
    break;
  case opcode::match_expr:
  case opcode::switch_expr:
    expr = decode_pattern_expr(n);
    break;
  case opcode::call: {
    auto callee = decode_expr();
    auto types = type_args();
    expr = std::make_shared<ny::ast_call_expr>(callee, expressions(),
                                               std::move(types), n.line);
    break;
  }
  case opcode::assignment: {
    auto target = decode_expr();
    expr = std::make_shared<ny::ast_assignment_expr>(target, decode_expr(),
                                                     n.line);
    break;
  }
  case opcode::binary:
  case opcode::unary: {
    const auto raw = read_byte();
    const auto op = static_cast<ny::token_kind>(raw);
    const bool unary = n.op == opcode::unary;
    if (!valid_operator(op, unary))
      error(pos_ - 1, std::string("invalid ") + opcode_name(n.op) +
                          " operator " + hex_byte(raw));
    auto left = decode_expr();
    if (unary)
      expr = std::make_shared<ny::ast_unary_expr>(op, left, n.line);
    else
      expr = std::make_shared<ny::ast_binary_expr>(left, op, decode_expr(),
                                                   n.line);
    break;
  }
  case opcode::member_access: {
    auto object = decode_expr();
    expr = std::make_shared<ny::ast_member_access_expr>(object, name(), n.line);
    break;
  }
  case opcode::cast: {
    auto operand = decode_expr();
    expr = std::make_shared<ny::ast_cast_expr>(operand, type(), n.line);
    break;
  }
  case opcode::array_lit:
    expr = std::make_shared<ny::ast_array_literal_expr>(expressions(), n.line);
    break;
  case opcode::struct_lit: {
    auto t = type();
    auto args = type_args();
    std::vector<std::pair<std::string, ny::ast_expr_ptr>> fields;
    while (at_string()) {
      auto field = name();
      fields.emplace_back(std::move(field), decode_expr());
    }
    expr = std::make_shared<ny::ast_struct_literal_expr>(
        std::move(t), std::move(fields), std::move(args), n.line);
    break;
  }
  case opcode::if_expr: {
    auto cond = decode_expr();
    auto yes = decode_expr();
    expr = std::make_shared<ny::ast_if_expr>(cond, yes, decode_expr(), n.line);
    break;
  }
  case opcode::index_expr: {
    auto object = decode_expr();
    expr = std::make_shared<ny::ast_index_expr>(object, decode_expr(), n.line);
    break;
  }
  case opcode::lambda: {
    auto args = params();
    auto ret = optional_type();
    expr = std::make_shared<ny::ast_lambda_expr>(
        std::move(args), std::move(ret), decode_block(), n.line);
    break;
  }
  case opcode::try_expr:
    expr = std::make_shared<ny::ast_try_expr>(decode_expr(), n.line);
    break;
  case opcode::assert_expr: {
    auto method = name();
    expr = std::make_shared<ny::ast_assert_expr>(std::move(method),
                                                 expressions(), n.line);
    break;
  }
  case opcode::ref_expr:
    expr = std::make_shared<ny::ast_ref_expr>(decode_expr(), n.line);
    break;
  case opcode::allocate_expr: {
    auto t = type();
    expr = std::make_shared<ny::ast_allocate_expr>(std::move(t), decode_expr(),
                                                   n.line);
    break;
  }
  default:
    n.fail("expression opcode");
  }
  n.close();
  return expr;
}
} // namespace hive

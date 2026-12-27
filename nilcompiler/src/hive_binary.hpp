#ifndef NY_COMPILER_HIVEMIND_BINARY_HPP
#define NY_COMPILER_HIVEMIND_BINARY_HPP

#include "ast.hpp"
#include "parser.hpp"

#include <cstddef>
#include <cstdint>
#include <optional>
#include <string>
#include <vector>

namespace hive {

// A source unit is a stream of declarations. The opcode list is shared with
// the inspector and machine authoring tools. See hive/README.md.
enum class opcode : std::uint8_t {
#define HVB(name, id) name = id,
#include "hive_opcodes.def"
#undef HVB
};

enum class flag : std::uint8_t {
  mut = 0xf0,
  variadic,
  constant,
  glob,
  public_,
  type_arg,
  ref,
  virtual_,
  abstract_,
  override_
};

const char *opcode_name(opcode op);
bool valid_operator(ny::token_kind op, bool unary);

struct node_span {
  std::size_t offset, end, depth;
  opcode op;
  std::uint32_t id = 0;
  std::optional<std::uint32_t> effect;
  std::vector<std::uint32_t> inputs;
  std::vector<std::size_t> input_offsets; // data edges only, in wire order
};

// A graph retains its validated wire representation for lossless export.
// Its lowered statements are a derived view consumed by the NIL compiler.
struct graph_block final : ny::ast_block_stmt {
  explicit graph_block(int line) : ny::ast_block_stmt(line) {}
  std::string wire;
};

// Read bytes directly into the common NIL AST. No text lexer or preprocessor.
// For diagnostics and debug metadata, synthetic line N denotes byte N - 1.
class binary_reader {
public:
  explicit binary_reader(std::string source, std::string filename = {});
  std::shared_ptr<ny::ast_program> decode();
  const std::vector<ny::diagnostic> &diagnostics() const {
    return diagnostics_;
  }
  bool has_errors() const { return !diagnostics_.empty(); }
  void enable_trace() { tracing_ = true; }
  const std::vector<node_span> &nodes() const { return nodes_; }

private:
  struct node;
  struct graph_reader;
  struct global_use {
    std::size_t offset;
    std::string name;
    bool write;
  };
  std::vector<global_use> graph_globals_;
  void validate_graph_globals(const ny::ast_program &program);
  ny::ast_expr_ptr decode_value(const node &n);
  ny::ast_expr_ptr decode_system_expr(const node &n);
  ny::ast_stmt_ptr decode_system_stmt(const node &n);
  ny::ast_decl_ptr decode_system_decl(const node &n, bool pub);
  std::vector<ny::ast_switch_arm> decode_switch_arms();
  ny::ast_expr_ptr decode_pattern_expr(const node &n);
  ny::ast_stmt_ptr decode_pattern_stmt(const node &n);
  ny::ast_decl_ptr decode_object(const node &n, bool pub);
  std::shared_ptr<ny::ast_block_stmt>
  decode_function_body(const std::vector<ny::ast_param> &args);
  std::string source_, filename_;
  std::vector<ny::diagnostic> diagnostics_;
  std::vector<node_span> nodes_;
  std::size_t pos_ = 0, depth_ = 0, node_count_ = 0, tree_blocks_ = 0;
  bool tracing_ = false;

  [[noreturn]] void error(std::size_t offset, const std::string &message);
  bool at_end() const { return pos_ == source_.size(); }
  bool at(opcode op) const;
  bool take(flag f);
  void expect(opcode op);
  std::uint8_t read_byte();
  bool at_string() const;
  std::string read_string();
  std::string read_bytes(std::size_t length);
  std::string name();
  std::string path();
  std::string type(bool allow_empty = false);
  std::optional<std::string> optional_type();
  std::vector<std::string> type_args();
  std::vector<ny::ast_generic_param> generics();
  std::vector<ny::ast_param> params();
  std::vector<ny::ast_expr_ptr> expressions();
  ny::ast_decl_ptr decode_decl();
  std::shared_ptr<ny::ast_test_block> decode_test();
  std::shared_ptr<ny::ast_block_stmt> decode_block();
  ny::ast_stmt_ptr decode_stmt();
  ny::ast_expr_ptr decode_expr();
};

} // namespace hive
#endif

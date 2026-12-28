#ifndef NY_COMPILER_HIVEMIND_CODEC_HPP
#define NY_COMPILER_HIVEMIND_CODEC_HPP

#include "hive_binary.hpp"

#include <cstdint>
#include <string>
#include <vector>

namespace hive {

// Serialize a source AST to canonical .hvb. Compiler analysis metadata (source
// locations, inferred types, checker proofs) is deliberately not serialized.
// Unrepresentable source constructs throw std::invalid_argument.
class binary_writer {
public:
  std::string encode(const ny::ast_program &program);

private:
  std::string out_;

  void put(std::uint8_t b) { out_.push_back(static_cast<char>(b)); }
  void put(opcode op) { put(static_cast<std::uint8_t>(op)); }
  void put(flag value) { put(static_cast<std::uint8_t>(value)); }
  void put_string(const std::string &s);
  void put_number(const std::string &s);

  void encode_value(const ny::ast_expr &e);
  void encode_system_expr(const ny::ast_expr &e);
  void encode_system_stmt(const ny::ast_stmt &s);
  void encode_system_decl(const ny::ast_decl &d);
  void encode_switch_arms(const std::vector<ny::ast_switch_arm> &arms);
  void encode_pattern_expr(const ny::ast_expr &e);
  void encode_pattern_stmt(const ny::ast_stmt &s);
  void encode_object(const ny::ast_decl &d);
  void encode_decl(const ny::ast_decl_ptr &declaration);
  void encode_generics(const std::vector<ny::ast_generic_param> &params);
  void encode_type_args(const std::vector<std::string> &args);
  void encode_param(const ny::ast_param &parameter);
  void encode_stmt(const ny::ast_stmt_ptr &statement);
  void encode_body(const ny::ast_stmt_ptr &body);
  void encode_expr(const ny::ast_expr_ptr &expression);
};

} // namespace hive

#endif // NY_COMPILER_HIVEMIND_CODEC_HPP

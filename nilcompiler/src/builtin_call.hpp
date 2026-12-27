#ifndef NIL_COMPILER_BUILTIN_CALL_HPP
#define NIL_COMPILER_BUILTIN_CALL_HPP

#include <cstddef>
#include <optional>
#include <string>

namespace ny {

inline bool live_builtin(const std::string &name) {
  return name == "__nil_live_point" || name == "__nil_live_version" ||
         name == "__nil_live_is_enabled" || name == "__nil_live_run";
}

// These are fallback CALL adapters. Declared functions and callable locals
// take precedence. A bound NIL module may target either execution backend.
inline bool builtin_writes_line(const std::string &name) {
  return name == "println" || name == "core__print" || name == "console__writeln";
}

inline bool builtin_writes_text(const std::string &name) {
  return name == "console__write" || name == "console__sys_write";
}

// VM output adapters accept a variable number of arguments. All other
// builtins use the existing runtime's arity ranges.
struct BuiltinCallArity {
  std::size_t minimum;
  std::size_t maximum;
};

inline std::optional<BuiltinCallArity>
builtin_call_arity(const std::string &name) {
  if (live_builtin(name)) return BuiltinCallArity{0, 0};
  if (name == "panic" || name == "ny__lang__core__panic") {
    return BuiltinCallArity{1, 1};
  }
  if (name == "core__to_string" || name == "core__to_string_i64" ||
      name == "core__to_string_f64" ||
      name == "f64_to_str" ||
      name.find("__f64_to_str") != std::string::npos ||
      name.find("vm__get_address") != std::string::npos ||
      name == "String__len" || name == "String__length" ||
      name == "String__to_uppercase" || name == "String__to_upper" ||
      name == "String__to_lowercase" || name == "String__to_lower" ||
      name == "String__trim" || name == "array__len" ||
      name == "array__length" || name == "array__capacity" ||
      name == "__ritual_len" ||
      name == "__ritual_iter" || name == "__ritual_next" ||
      name == "__ritual_is_done" || name == "__ritual_value") {
    return BuiltinCallArity{1, 1};
  }
  if (name == "String__contains" || name == "String__starts_with" ||
      name == "String__ends_with" || name == "array__push" ||
      name == "array__get" || name == "array__reserve" ||
      name == "__ritual_index" ||
      name == "__ritual_tuple_get") {
    return BuiltinCallArity{2, 2};
  }
  if (name == "String__find" || name == "String__substring") {
    return BuiltinCallArity{2, 3};
  }
  if (name == "String__substr" || name == "String__replace" ||
      name == "array__set") {
    return BuiltinCallArity{3, 3};
  }
  return std::nullopt;
}

inline std::optional<std::size_t>
native_builtin_arity(const std::string &name) {
  if (live_builtin(name)) return 0;
  if (name == "println" || name == "alloc" || name == "free" ||
      name == "read_i32" || name == "panic" || name == "ny__lang__core__panic" ||
      name == "array__len" || name == "array__length" ||
      name == "array__capacity" ||
      name == "String__len" || name == "String__length") {
    return 1;
  }
  if (name == "write_i32" || name == "array__push" || name == "array__get" ||
      name == "array__reserve")
    return 2;
  if (name == "array__set" || name == "String__substr")
    return 3;
  return std::nullopt;
}

} // namespace ny
#endif

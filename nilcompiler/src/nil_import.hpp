#ifndef NIL_COMPILER_NIL_IMPORT_HPP
#define NIL_COMPILER_NIL_IMPORT_HPP

#include "annotation_arguments.hpp"

#include <algorithm>
#include <string>
#include <vector>

namespace ny {

// This marker is allowed in relocatable NIL. Only the binder may resolve it.
// Loading a declaration as a function would let void imports silently succeed.
inline bool has_nil_import(const std::vector<std::string> &annotations) {
  return std::any_of(annotations.begin(), annotations.end(), [](const auto &a) {
    return annotation_name_matches(a, "nil_import");
  });
}

// Recognize malformed imports in execution guards, but only resolve the
// unadorned marker. An argument list is invalid even when it is empty.
inline bool bare_nil_import(const std::vector<std::string> &annotations) {
  return annotations.size() == 1 && annotations.front() == "@nil_import";
}

inline std::string unresolved_nil_import(const std::string &name) {
  return "unresolved @nil_import '" + name +
         "'; bind an implementation with nillinker --bind-nil";
}

} // namespace ny
#endif

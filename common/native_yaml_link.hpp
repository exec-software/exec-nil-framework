#ifndef NIL_COMMON_NATIVE_YAML_LINK_HPP
#define NIL_COMMON_NATIVE_YAML_LINK_HPP

#if defined(NIL_NATIVE_YAML_LIBRARY)
#include <filesystem>
#include <optional>
#include <system_error>

namespace nil::detail {
inline std::optional<std::filesystem::path>
find_native_yaml_library(const std::filesystem::path &runtime_archive) {
  const auto configured = std::filesystem::u8path(NIL_NATIVE_YAML_LIBRARY);
  // A relocated SDK can carry the selected dependency beside its runtime
  // archive if the original configure-time location is no longer available.
  const auto alongside = runtime_archive.parent_path() / configured.filename();
  for (const auto &candidate : {configured, alongside}) {
    std::error_code error;
    if (std::filesystem::is_regular_file(candidate, error) && !error)
      return candidate;
  }
  return std::nullopt;
}
} // namespace nil::detail
#endif

#endif // NIL_COMMON_NATIVE_YAML_LINK_HPP

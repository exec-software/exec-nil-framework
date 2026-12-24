#ifndef NIL_KEYRING_SUPPORT_HPP
#define NIL_KEYRING_SUPPORT_HPP

#include <cstdint>
#include <memory>
#include <string>
#include <string_view>

namespace ny::keyring_support {

inline constexpr std::size_t maximum_operations_per_vm = 16;

enum class Action { available, lookup, store, remove };
struct Operation;

struct Started {
  std::shared_ptr<Operation> operation;
  std::string error;
};

struct Reply {
  const char *status = "pending";
  std::string secret;
  const char *complaint = "";
  bool complete = false;
};

std::int64_t next_ticket() noexcept;
Started begin(Action action, std::string_view application, std::string_view account,
              std::string_view secret);
Reply poll(Operation &operation);
void cancel(Operation &operation) noexcept;

} // namespace ny::keyring_support

#endif

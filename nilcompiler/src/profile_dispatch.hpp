#pragma once
#include "vm.hpp"

namespace ny {
// Count attempted VM calls at the caller. Dedicated intrinsics and a
// PARALLEL_MAP worker launch are separate instructions, not call dispatches.
constexpr bool isProfileCall(Opcode op) noexcept {
  return op == Opcode::CALL || op == Opcode::CALL_METHOD || op == Opcode::INTEROP_CALL;
}
} // namespace ny

/* Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT */
#include "display_runtime.hpp"
#include <limits>
#include <thread>
#ifdef __linux__
#include <dlfcn.h>
#endif

namespace ny::display {
namespace {
Result failure(const std::string &message) { return {0, "display: " + message}; }
using Handle = std::int64_t;
using Field = std::int32_t;
} // namespace

struct Context::Provider {
  std::thread::id owner = std::this_thread::get_id();
  std::string path;
  Handle session = 0;
#ifdef __linux__
  void *module = nullptr;
  std::array<void *, std::size(operations)> functions{};
  bool layers_supported = true;
  const char *(*last_error)() = nullptr;
  int (*close_session)(Handle) = nullptr;

  ~Provider() {
    if (!module || owner != std::this_thread::get_id()) return;
    if (session && close_session) close_session(session);
    dlclose(module);
  }

  Result load(const std::string &absolute_path) {
    path = absolute_path;
    module = dlopen(path.c_str(), RTLD_NOW | RTLD_LOCAL);
    if (!module) {
      const char *reason = dlerror();
      return failure(reason ? "cannot load provider: " + std::string(reason) : "cannot load provider");
    }
    const auto version = reinterpret_cast<int (*)(Field *)>(dlsym(module, "nd_abi_version"));
    Field abi = 0;
    if (!version || version(&abi) != 0 || abi != 1) return failure("incompatible provider ABI");
    last_error = reinterpret_cast<decltype(last_error)>(dlsym(module, "nd_last_error"));
    if (!last_error) return failure("missing provider symbol nd_last_error");
    for (const auto &op : operations) {
      const auto symbol = "nd_" + std::string(op.name);
      void *address = dlsym(module, symbol.c_str());
      // A saved layer is useful only if the same provider can begin a frame
      // from it. Keep the base ABI usable even with a partial extension.
      if (!address && op.layer_extension) {
        layers_supported = false;
        continue;
      }
      if (!address) return failure("missing provider symbol " + symbol);
      functions[&op - operations] = address;
      if (op.name == "close_session") close_session = reinterpret_cast<decltype(close_session)>(address);
    }
    return {};
  }

  // The dispatch sites below pass exact provider types (including out
  // parameters). Never pass a VM word in place of a 32-bit provider field.
  template <typename... Args>
  int call(const Operation *op, Args... args) {
    auto fn = reinterpret_cast<int (*)(Args...)>(functions[op - operations]);
    return fn(args...);
  }

  Result checked(int status, Handle value = 0) const {
    if (status == 0) return {value, {}};
    const char *detail = last_error();
    return failure("status " + std::to_string(status) + ": " +
                   (detail && *detail ? detail : "provider failed"));
  }
#endif
};

Context::Context() = default;
Context::~Context() = default;
void Context::clear() noexcept { provider_.reset(); }

Result Context::invoke(std::string_view name, const Arguments &args, const std::string &text) {
#ifdef __linux__
  const auto *op = lookup(name);
  if (!op) return failure("unknown operation");
  if (text.find('\0') != std::string::npos) return failure("embedded NUL in text");
  if (provider_ && provider_->owner != std::this_thread::get_id())
    return failure("display belongs to another thread");

  if (name == "open_session") {
    if (text.empty() || text.front() != '/') return failure("an absolute provider path is required");
    if (!provider_) {
      auto candidate = std::make_unique<Provider>();
      auto loaded = candidate->load(text);
      if (!loaded.error.empty()) return loaded;
      provider_ = std::move(candidate);
    }
    auto &p = *provider_;
    if (p.path != text) return failure("this execution already selected a provider");
    if (p.session) return failure("a session is already open");
    Handle session = 0;
    const int status = p.call(op, &session);
    if (status) return p.checked(status);
    if (!session) return failure("provider returned an invalid session");
    p.session = session;
    return {session, {}};
  }
  if (!provider_ || !provider_->session) return failure("no open session");
  if (op->layer_extension && !provider_->layers_supported)
    return failure("status -5: layer extension unsupported");

  // Preserve argument positions even when a position is text or a handle.
  std::array<Field, std::tuple_size<Arguments>::value> f{};
  for (std::size_t i = 0; i < op->parameters.size(); ++i) {
    if (op->parameters[i] != 'i') continue;
    if (args[i] < std::numeric_limits<Field>::min() || args[i] > std::numeric_limits<Field>::max())
      return failure("integer outside the provider's 32-bit range");
    f[i] = static_cast<Field>(args[i]);
  }

  auto &p = *provider_;
  const Handle h = args[0];
  Handle value = 0;
  int status;
  if (name == "close_session") {
    status = p.close_session(h);
    if (!status) p.session = 0;
  } else if (name == "output_count") {
    Field count = 0;
    status = p.call(op, h, &count);
    value = count;
  } else if (name == "output_at" || name == "wait") {
    status = p.call(op, h, f[1], &value);
  } else if (name == "output_field" || name == "event_field") {
    status = p.call(op, h, text.c_str(), &value);
  } else if (name == "begin_frame" || name == "poll" || name == "save_layer") {
    status = p.call(op, h, &value);
  } else if (name == "begin_layer") {
    status = p.call(op, h, args[1], &value);
  } else if (name == "submit_frame" || name == "release_event") {
    status = p.call(op, h);
  } else if (name == "set_role" || name == "push_fill" || name == "push_ring") {
    status = p.call(op, h, f[1], f[2], f[3], f[4], f[5]);
  } else if (name == "push_line" || name == "push_corner_marks") {
    status = p.call(op, h, f[1], f[2], f[3], f[4], f[5], f[6]);
  } else if (name == "push_bar") {
    status = p.call(op, h, f[1], f[2], f[3], f[4], f[5], f[6], f[7]);
  } else if (name == "push_text") {
    status = p.call(op, h, f[1], f[2], text.c_str(), f[4], f[5]);
  } else if (name == "push_content") {
    status = p.call(op, h, f[1], f[2], f[3], f[4], args[5]);
  } else {
    return failure("unimplemented operation");
  }
  return p.checked(status, value);
#else
  (void)name; (void)args; (void)text;
  return failure("display providers currently require Linux");
#endif
}
} // namespace ny::display

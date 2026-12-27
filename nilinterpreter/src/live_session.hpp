#pragma once
// The only peer is the launcher holding the other end of an inherited local
// socket pair. No listener, filesystem-based command queue, or remote paths.
#ifndef _WIN32
#include "nil_loader.hpp"
#include "live_controls.hpp"
#include "live_profile.hpp"
#include <memory>
#include "codegen.hpp"
#include <type_traits>
#include "builtin_call.hpp"
#include "../../common/strict_json.hpp"
#include <arpa/inet.h>
#include <array>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <fcntl.h>
#include <iomanip>
#include <poll.h>
#include <sstream>
#include <sys/socket.h>
#include <unistd.h>

namespace ny_live {
class Session {
  using Json = nil::detail::json;
  std::unique_ptr<FrameProfile> profile_;
  int fd_;
  bool cooperative_ = false, stopped_ = false;
  std::int32_t delivered_ = 0;
  std::uint32_t ticks_ = 0;
  std::string file_;
  int line_ = 0;
  bool sampled_ = false;
  using Clock = std::chrono::steady_clock;
  Clock::time_point check_{};

  static Json number(std::int64_t value) {
    Json n;
    n.type = Json::kind::number;
    n.text = std::to_string(value);
    return n;
  }
  // A probe previews at most four children per aggregate, two levels deep,
  // and 96 children across all locals. Even self-referential records and
  // arrays stop at the depth limit. Never copy an aggregate to inspect it.
  struct Preview {
    const ny::VM &vm;
    size_t remaining = 96;
    static constexpr size_t width = 4;
    static constexpr unsigned levels = 2;

    static Json text(const std::string &s) {
      if (s.size() <= 128) {
        try {
          nil::detail::valid_utf8(s);
          return Json::str(s);
        } catch (const std::runtime_error &) {}
      }
      return Json::str("<" + std::to_string(s.size()) + " bytes>");
    }

    static Json shape(const char *kind) {
      auto out = Json::map();
      out.object["kind"] = Json::str(kind);
      return out;
    }

    template <class Read>
    Json sequence(const char *kind, const std::string &element, size_t length,
                  unsigned depth, Read read) {
      auto out = shape(kind), items = Json::list();
      out.object["element_type"] = text(element);
      out.object["length"] = number(length);
      for (size_t i = 0; depth < levels && remaining && i < length && i < width; ++i) {
        --remaining;
        items.array.push_back(read(i));
      }
      if (items.array.size() != length) out.object["truncated"] = Json::flag(true);
      out.object["items"] = std::move(items);
      return out;
    }

    Json storage(const char *kind, const std::optional<ny::VM::LiveSequence> &view,
                 unsigned depth) {
      if (!view) {
        auto out = shape(kind);
        out.object["unavailable"] = Json::flag(true);
        return out;
      }
      const bool bytes = !view->bytes.empty();
      const auto size = bytes ? view->bytes.size() : view->values.size();
      return sequence(kind, view->element_type, size, depth, [&](size_t i) {
        return bytes ? number(static_cast<unsigned char>(view->bytes[i]))
                     : variant(view->values[i], view->element_type, depth + 1);
      });
    }

    Json record(const ny::StructValue &v, unsigned depth) {
      auto out = shape("struct"), fields = Json::map();
      out.object["type"] = text(v.type_name);
      // Use declaration order and checked field types rather than walking
      // arbitrarily large hash maps or treating raw pointer words as scalars.
      const auto &metadata = vm.getProgram().front().module_metadata;
      const ny::nil_struct_def *schema = nullptr;
      if (metadata && v.type_name.size() <= 128) {
        for (size_t i = 0; i < metadata->structs.size() && i < 256; ++i)
          if (metadata->structs[i].name == v.type_name) {
            schema = &metadata->structs[i];
            break;
          }
      }
      if (!schema || !v.data) {
        out.object["unavailable"] = Json::flag(true);
        return out;
      }
      out.object["length"] = number(schema->fields.size());
      for (size_t i = 0; depth < levels && remaining && i < schema->fields.size() && i < width; ++i) {
        --remaining;
        const auto &[name, type] = schema->fields[i];
        if (name.size() > 128 || !ny::valid_debug_utf8(name)) continue;
        const auto read = [&](const auto &map) {
          const auto it = map.find(name);
          if (it == map.end()) return false;
          fields.object.emplace(name, item(it->second, type, depth + 1));
          return true;
        };
        // Absent storage is not an implicit initialized field.
        if (read(v.array_fields()) || read(v.fields()) || read(v.string_fields()) ||
            read(v.double_fields()) || read(v.struct_fields()) || read(v.enum_fields()) ||
            read(v.anything_fields())) continue;
      }
      if (fields.object.size() != schema->fields.size()) out.object["truncated"] = Json::flag(true);
      out.object["fields"] = std::move(fields);
      return out;
    }

    template <class Variant>
    Json variant(const Variant &v, const std::string &type, unsigned depth) {
      return std::visit([&](const auto &part) { return item(part, type, depth); }, v);
    }

    template <class T>
    Json item(const T &value, const std::string &type, unsigned depth) {
      if constexpr (std::is_same_v<T, std::int64_t>) {
        if (type.rfind("*", 0) == 0 || type.rfind("ptr", 0) == 0 ||
            type.rfind("borrow<", 0) == 0 || type.rfind("borrow_mut<", 0) == 0 ||
            type.rfind("owned<", 0) == 0) return Json::str("<pointer>");
        return number(value);
      } else if constexpr (std::is_same_v<T, double>) {
        if (!std::isfinite(value)) return Json::str("<nonfinite>");
        std::ostringstream out;
        out.imbue(std::locale::classic());
        out << std::setprecision(17) << value;
        Json n;
        n.type = Json::kind::number;
        n.text = out.str();
        return n;
      } else if constexpr (std::is_same_v<T, std::string>) {
        return text(value);
      } else if constexpr (std::is_same_v<T, ny::ArrayHandle>) {
        return storage("array", vm.liveArray(value), depth);
      } else if constexpr (std::is_same_v<T, ny::ArrayValue>) {
        const auto element = type.size() <= 128 && type.rfind("array<", 0) == 0 && type.back() == '>'
            ? type.substr(6, type.size() - 7) : std::string("unknown");
        return sequence("array", element, value.elements.size(), depth,
                        [&](size_t i) { return variant(value.elements[i], element, depth + 1); });
      } else if constexpr (std::is_same_v<T, ny::StructValue>) {
        return record(value, depth);
      } else if constexpr (std::is_same_v<T, std::shared_ptr<ny::StructValue>>) {
        return value ? record(*value, depth) : Json{};
      } else if constexpr (std::is_same_v<T, ny::EnumValue>) {
        auto out = shape("enum");
        out.object["type"] = text(value.type_name);
        out.object["variant"] = text(value.variant_name);
        out.object["length"] = number(value.payloads.size());
        return out;
      } else if constexpr (std::is_same_v<T, ny::BoxedValue>) {
        auto out = shape("anything");
        if (value.box) out.object["type"] = text(value.box->type_name);
        return out;
      } else {
        return Json::str("<foreign>");
      }
    }
  };
  void send_event(ny::VM &vm, std::string name, Json out = Json::map()) {
    out.object.emplace("event", Json::str(std::move(name)));
    out.object.emplace("generation", number(vm.liveGeneration()));
    out.object.emplace("run", number(vm.liveRun()));
    out.object.emplace("pid", number(getpid()));
    std::string data = nil::detail::dump(out) + "\n";
    for (size_t pos = 0; pos < data.size();) {
      const auto n = ::send(fd_, data.data() + pos, data.size() - pos,
#ifdef MSG_NOSIGNAL
                            MSG_NOSIGNAL
#else
                            0
#endif
      );
      if (n < 0 && errno == EINTR) continue;
      if (n <= 0) { stop(vm); return; }
      pos += static_cast<size_t>(n);
    }
  }
  void stop(ny::VM &vm) {
    stopped_ = true;
    vm.endLiveSession();
  }
  bool read_exact(char *out, size_t size) {
    while (size) {
      auto n = recv(fd_, out, size, 0);
      if (n < 0 && errno == EINTR) continue;
      if (n <= 0) return false;
      out += n;
      size -= static_cast<size_t>(n);
    }
    return true;
  }
  static bool point(const ny::Instruction &ins) {
    return ins.op == ny::Opcode::CALL && ins.args.size() == 2 &&
           ins.args[0] == "__nil_live_point" && ins.args[1] == "0";
  }
  static bool cooperative(const std::vector<ny::Instruction> &program) {
    for (const auto &ins : program) if (point(ins)) return true;
    return false;
  }
  void reject(ny::VM &vm, std::string message, const ny::VM::LiveStateError *issue = nullptr) {
    auto error = Json::map();
    if (message.size() > 2048) message.resize(2048);
    try { nil::detail::valid_utf8(message); }
    catch (...) { message = "invalid replacement"; }
    error.object["message"] = Json::str(std::move(message));
    if (issue) {
      error.object["reason"] = Json::str(issue->reason);
      if (!issue->slot.empty() && issue->slot.size() <= 256 && ny::valid_debug_utf8(issue->slot))
        error.object["slot"] = Json::str(issue->slot);
    }
    send_event(vm, "rejected", std::move(error));
  }
  // A migration receipt identifies added storage without exposing live
  // contents. Bound names and total records independently of image size.
  static Json state_receipt(const ny::VM::LiveMigration &migration) {
    auto out = Json::map(), added = Json::list();
    out.object["preserved"] = number(migration.preserved);
    for (const auto &[name, type] : migration.added) {
      if (added.array.size() == 64) break;
      if (name.size() > 256) continue;
      auto slot = Json::map();
      slot.object["name"] = Json::str(name);
      slot.object["type"] = Json::str(type);
      added.array.push_back(std::move(slot));
    }
    if (added.array.size() != migration.added.size()) {
      out.object["truncated"] = Json::flag(true);
      out.object["added_count"] = number(migration.added.size());
    }
    out.object["added"] = std::move(added);
    return out;
  }
  enum class Phase { startup, polling, waiting };
  void packet(ny::VM &vm, Phase phase) {
    // Three network-order words and a probe path. The top four opcodes
    // distinguish commands from the bounded length of a replacement image.
    std::array<std::uint32_t, 3> header{};
    if (!read_exact(reinterpret_cast<char *>(header.data()), sizeof(header))) {
      stop(vm);
      return;
    }
    const auto bytes = ntohl(header[0]), size = ntohl(header[1]), line = ntohl(header[2]);
    const bool initial = phase == Phase::startup, inspect = bytes == UINT32_MAX - 1;
    const bool update = bytes == UINT32_MAX - 2, ui = bytes == UINT32_MAX - 3;
    const bool rerun = bytes == UINT32_MAX || update;
    if (!initial && !bytes) { stop(vm); return; }
    if (initial && bytes) throw std::runtime_error("invalid live startup packet");
    if ((!rerun && !inspect && !ui && bytes > 128u * 1024u * 1024u) || size > 16384) {
      reject(vm, "live packet exceeds size limit");
      stop(vm);  // The stream cannot be resynchronized without an unbounded read.
      return;
    }
    std::string file(size, '\0');
    if (!read_exact(file.data(), size)) {
      stop(vm);
      return;
    }
    auto length = inspect || ui ? 0u : bytes;
    bool retain = false;
    if (rerun) {
      std::uint32_t word;
      if (!read_exact(reinterpret_cast<char *>(&word), sizeof(word))) {
        stop(vm);
        return;
      }
      length = ntohl(word);
      retain = length == UINT32_MAX;
      if (retain) length = 0;
      if (length > 65536) {
        reject(vm, "rerun arguments exceed 65536 bytes");
        stop(vm);
        return;
      }
    }
    std::string data(length, '\0');
    if (!read_exact(data.data(), length)) {
      stop(vm);
      return;
    }
    std::string body;
    if (update || inspect || ui) {
      std::uint32_t word;
      if (!read_exact(reinterpret_cast<char *>(&word), sizeof(word))) { stop(vm); return; }
      const auto count = ntohl(word);
      if (count > 65536) {
        reject(vm, "live request exceeds 65536 bytes");
        stop(vm);
        return;
      }
      body.resize(count);
      if (!read_exact(body.data(), count)) { stop(vm); return; }
    }
    ny::VM::LiveMigration migration;
    auto info = Json::map();
    try {
      if (line > INT32_MAX || (size == 0) != (line == 0) ||
          file.find('\0') != std::string::npos)
        throw std::runtime_error("invalid live probe position");
      if (ui || inspect) {
        if (size || line) throw std::runtime_error("unexpected probe with live request");
        if (ui) {
#ifdef __linux__
          send_event(vm, "ui_result", control::interact(vm, body));
          return;
#else
          throw std::runtime_error("no live UI provider on this platform");
#endif
        }
        if (phase != Phase::waiting) throw std::runtime_error("inspection requires a waiting VM");
        send_event(vm, "state_snapshot", control::State(body, false).snapshot(vm));
        return;
      }
      if (rerun) {
        if (phase != Phase::waiting)
          throw std::runtime_error("rerun requires a waiting VM");
        std::optional<std::vector<std::string>> args;
        if (!retain) {
          args.emplace();
          for (size_t pos = 0; pos < data.size();) {
            auto end = data.find('\0', pos);
            if (end == std::string::npos)
              throw std::runtime_error("unterminated rerun argument");
            if (args->size() == 256) throw std::runtime_error("too many rerun arguments");
            args->emplace_back(data, pos, end - pos);
            pos = end + 1;
          }
        }
        if (update) {
          control::State request(body, true);
          auto changed = Json::list();
          for (const auto &name : request.names) changed.array.push_back(Json::str(name));
          info.object["updated"] = std::move(changed);
          vm.rerunLiveProgram(std::move(args), std::move(request.updates));
        } else vm.rerunLiveProgram(std::move(args));
      } else if (!initial) {
        std::istringstream input(data, std::ios::in | std::ios::binary);
        std::unordered_map<std::string, ny::Value> constants;
        auto program = ny::parseBinaryProgram(input, constants);
        if (cooperative(program) != cooperative_)
          throw std::runtime_error("reload cannot add or remove the last explicit reload point");
        migration = vm.replaceLiveProgram(program, constants);
      }
    } catch (const ny::VM::LiveStateError &ex) {
      reject(vm, ex.what(), &ex);
      return;
    } catch (const std::exception &ex) {
      if (initial) throw;
      reject(vm, ex.what());
      return;
    }
    file_ = std::move(file);
    line_ = static_cast<int>(line);
    sampled_ = false;
    if (profile_) profile_->reset(vm);
    if (initial) {
      if (profile_) {
        info.object["live_profile"] = Json::flag(true);
        if (!profile_->timing()) info.object["live_timing"] = Json::flag(false);
      }
      info.object["live_state"] = Json::flag(true);
#ifdef __linux__
      info.object["live_ui"] = Json::flag(true);
#endif
    }
    info.object["cooperative"] = Json::flag(cooperative_);
    if (migration.preserved || !migration.added.empty())
      info.object["state"] = state_receipt(migration);
    send_event(vm, initial ? "ready" : rerun ? "rerun" : "applied", std::move(info));
  }
  void wait(ny::VM &vm, Json info = Json::map()) {
    const auto previous = vm.liveGeneration();
    const auto run = vm.liveRun();
    if (profile_) {
      profile_->publish(vm, [&](const char *event, Json data) {
        send_event(vm, event, std::move(data));
        return !stopped_;
      });
      if (stopped_) return;
    }
    send_event(vm, "waiting", std::move(info));
    while (!stopped_ && previous == vm.liveGeneration() && run == vm.liveRun()) {
#ifdef __linux__
      if (vm.liveUI().live_pump()) {
        pollfd command{fd_, POLLIN, 0};
        if (poll(&command, 1, 16) == 0) continue;
      }
#endif
      packet(vm, Phase::waiting);
    }
  }
  void probe(ny::VM &vm) {
    if (!line_ || sampled_) return;
    const auto &ins = vm.getProgram().at(vm.getPC());
    if (ins.line != line_ || ins.source_file != file_) return;
    sampled_ = true;
    auto result = Json::map(), vars = Json::map();
    result.object["line"] = number(line_);
    result.object["pc"] = number(vm.getPC());
    const auto &locals = vm.liveLocals();
    Preview preview{vm};
    for (const auto &binding : ins.debug_locals) {
      if (vars.object.size() >= 128 || binding.name.size() > 128) {
        result.object["truncated"] = Json::flag(true);
        break;
      }
      auto item = locals.find(binding.storage);
      if (item == locals.end()) continue;
      vars.object[binding.name] = binding.type.rfind("owned<", 0) == 0
          ? preview.storage("owned", vm.liveOwned(binding), 0)
          : preview.variant(item->second, binding.type, 0);
    }
    result.object["locals"] = std::move(vars);
    send_event(vm, "probe", std::move(result));
  }

public:
  Session(int fd, ny::VM &vm, ProfileMode profile = ProfileMode::off) : fd_(fd) {
    sockaddr_storage addr{};
    socklen_t len = sizeof(addr);
    int kind = 0;
    socklen_t klen = sizeof(kind);
    if (fd_ < 3 || getsockopt(fd_, SOL_SOCKET, SO_TYPE, &kind, &klen) ||
        kind != SOCK_STREAM || getpeername(fd_, reinterpret_cast<sockaddr *>(&addr), &len) ||
        addr.ss_family != AF_UNIX || fcntl(fd_, F_SETFD, FD_CLOEXEC) == -1)
      throw std::runtime_error("live mode requires an inherited local stream socket");
#ifdef SO_NOSIGPIPE
    int enabled = 1;
    if (setsockopt(fd_, SOL_SOCKET, SO_NOSIGPIPE, &enabled, sizeof(enabled)))
      throw std::runtime_error("unable to configure live channel");
#endif
    for (const auto &name : {"__nil_live_point", "__nil_live_version", "__nil_live_run",
                             "__nil_live_is_enabled"})
      if (vm.hasFunction(name)) throw std::runtime_error("reserved live function name");
    cooperative_ = cooperative(vm.getProgram());
    if (profile != ProfileMode::off) profile_ = std::make_unique<FrameProfile>(profile);
    vm.beginLiveSession(profile_ != nullptr);
    packet(vm, Phase::startup);
    if (stopped_) throw std::runtime_error("live launcher disconnected during startup");
  }
  ~Session() { close(fd_); }
  bool next_run(ny::VM &vm) {
    // A command-line tool can finish before a watcher has seen any edit.
    // Keep the VM alive at normal return. An explicit application exit, or
    // the end of a cooperative loop, terminates the session as requested.
    if (stopped_ || delivered_ || vm.getRequestedExitCode()) return false;
    std::cout.flush();
    auto info = Json::map();
    info.object["exitCode"] = number(vm.getProgramExitCode());
    wait(vm, std::move(info));
    return !stopped_;
  }
  void boundary(ny::VM &vm) {
    if (stopped_ || vm.getPC() >= vm.getProgram().size()) return;
    if (profile_) profile_->finish(vm);
    if (cooperative_) {
      if (point(vm.getProgram()[vm.getPC()])) {
        std::cout.flush();
        if (delivered_ == vm.liveGeneration()) wait(vm);
        delivered_ = vm.liveGeneration();
      }
    } else if ((++ticks_ & 255u) == 0 && !vm.dispatchingFault() && Clock::now() >= check_) {
      // Programs without explicit frame boundaries can still accept edits
      // with compatible active frames, without a syscall on each instruction.
      check_ = Clock::now() + std::chrono::milliseconds(15);
      pollfd event{fd_, POLLIN, 0};
      if (poll(&event, 1, 0) > 0) packet(vm, Phase::polling);
    }
    if (!stopped_) {
      probe(vm);
      if (profile_ && !stopped_) profile_->start(vm);
    }
  }
};
} // namespace ny_live
#endif

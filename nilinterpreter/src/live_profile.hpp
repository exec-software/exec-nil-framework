#pragma once
// Optional frame measurements on the VM owner thread. No source values or
// allocation identities are retained, and no instruction outlives its image.
#include "live_controls.hpp"
#include "profile_dispatch.hpp"
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <map>
#include <string>
#include <vector>

namespace ny_live {
enum class ProfileMode { off, timed, counts };

class FrameProfile {
  using Clock = std::chrono::steady_clock;
  using Json = nil::detail::json;
  using VM = ny::VM;

  struct Site {
    std::uint64_t ns = 0, instructions = 0, bytes = 0, objects = 0;
    std::uint64_t calls = 0, raises = 0, rethrows = 0;
  };
  struct Cached {
    size_t pc = SIZE_MAX;
    Site *site = nullptr;
  };
  // Cache only the PC-to-site lookup, never an instruction reference. A
  // collision costs one lookup and cannot evict an accumulated measurement.
  static constexpr size_t max_cache = 65536, max_sites = 16384;
  static constexpr size_t max_paths = 1024 * 1024;
  const bool timing_;
  std::vector<Cached> cache_;
  std::map<std::string, std::map<int, Site>> files_;
  size_t paths_ = 0, sites_ = 0;
  bool truncated_ = false;
  Site *pending_ = nullptr;
  VM::LiveAllocations before_;
  Clock::time_point since_;

  Site *lookup(const ny::Instruction &ins) {
    const auto &path = ins.source_file;
    auto file = files_.find(path);
    if (file == files_.end()) {
      if (sites_ >= max_sites || path.size() > 16384 ||
          path.size() > max_paths - paths_ || !ny::valid_debug_utf8(path)) {
        truncated_ = true;
        return nullptr;
      }
      paths_ += path.size();
      file = files_.try_emplace(path).first;
    }
    const auto line = std::max(ins.line, 0);
    auto &lines = file->second;
    const auto old = lines.find(line);
    if (old != lines.end()) return &old->second;
    if (sites_ >= max_sites) {
      truncated_ = true;
      return nullptr;
    }
    ++sites_;
    return &lines[line];
  }

public:
  explicit FrameProfile(ProfileMode mode) : timing_(mode == ProfileMode::timed) {}
  bool timing() const { return timing_; }

  // Called only after an image or rerun has been accepted. An in-flight
  // replacement discards the unfinished frame, a rejection preserves it.
  void reset(const VM &vm) {
    pending_ = nullptr;
    cache_.assign(std::min(max_cache, vm.getProgram().size()), Cached{});
    files_.clear();
    paths_ = sites_ = 0;
    truncated_ = false;
  }

  // Start after processing all host commands and sending any probe. The
  // next boundary charges the previous instruction before servicing its host.
  void start(const VM &vm) {
    const auto pc = vm.getPC();
    if (pc >= vm.getProgram().size()) return;
    const auto &ins = vm.getProgram()[pc];
    auto &cached = cache_[pc % cache_.size()];
    if (cached.pc != pc) cached = {pc, lookup(ins)};
    pending_ = cached.site;
    if (!pending_) return;
    ++pending_->instructions;
    if (ny::isProfileCall(ins.op)) ++pending_->calls;
    if (ins.op == ny::Opcode::FAULT_RAISE) ++pending_->raises;
    if (ins.op == ny::Opcode::FAULT_RETHROW) ++pending_->rethrows;
    before_ = vm.liveAllocations();
    if (timing_) since_ = Clock::now();
  }

  void finish(const VM &vm, bool has_interval = true) {
    if (!pending_) return;
    if (timing_ && has_interval) {
      pending_->ns += std::chrono::duration_cast<std::chrono::nanoseconds>(
          Clock::now() - since_).count();
    }
    const auto after = vm.liveAllocations();
    pending_->bytes += after.bytes - before_.bytes;
    pending_->objects += after.objects - before_.objects;
    if (after.bytes == INT64_MAX || after.objects == INT64_MAX) truncated_ = true;
    pending_ = nullptr;
  }

  template<class Send>
  void publish(const VM &vm, Send send) {
    using control::number;
    // A normal return has no following dispatch. Keep the final instruction
    // and its allocations, omitting the interval that includes VM teardown.
    std::uint64_t untimed = timing_ && pending_ ? 1 : 0;
    finish(vm, false);
    std::uint64_t total_calls = 0;
    for (const auto &[file, lines] : files_) {
      auto it = lines.begin();
      while (it != lines.end()) {
        auto chunk = Json::map(), rows = Json::list(), calls = Json::list();
        chunk.object["file"] = Json::str(file);
        for (; it != lines.end() && rows.array.size() < 256; ++it) {
          const auto &[line, s] = *it;
          auto row = Json::list();
          row.array = {number(line), number(s.ns), number(s.instructions),
                       number(s.bytes), number(s.objects), number(s.raises),
                       number(s.rethrows)};
          rows.array.push_back(std::move(row));
          calls.array.push_back(number(s.calls));
          total_calls += s.calls;
          if (!timing_) untimed += s.instructions;
        }
        chunk.object["rows"] = std::move(rows);
        chunk.object["calls"] = std::move(calls);
        if (!send("profile_chunk", std::move(chunk))) return;
      }
    }
    auto end = Json::map();
    if (!timing_) end.object["timing"] = Json::flag(false);
    end.object["calls"] = number(total_calls);
    end.object["untimed_instructions"] = number(untimed);
    end.object["truncated"] = Json::flag(truncated_);
    send("profile_end", std::move(end));
  }
};
} // namespace ny_live

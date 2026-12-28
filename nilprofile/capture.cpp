// Private nilprofile worker. Only source locations and counters cross the
// process boundary. Program output never shares the report stream.
#include "nil_loader.hpp"
#include "profile_dispatch.hpp"
#include "vm.hpp"
#include "../common/strict_json.hpp"

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <map>
#include <memory>
#include <new>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

#include <fcntl.h>
#ifdef _WIN32
#include <io.h>
#include <sys/stat.h>
#else
#include <unistd.h>
#endif

namespace {
using Clock = std::chrono::steady_clock;
using Report = std::unique_ptr<std::FILE, int (*)(std::FILE *)>;

Report reserve(const char *path) {
#ifdef _WIN32
  const int fd = ::_open(path, _O_WRONLY | _O_CREAT | _O_EXCL | _O_BINARY |
                                  _O_NOINHERIT, _S_IREAD | _S_IWRITE);
  auto *file = fd < 0 ? nullptr : ::_fdopen(fd, "wb");
  if (!file && fd >= 0) ::_close(fd);
#else
  const int fd = ::open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
  auto *file = fd < 0 ? nullptr : ::fdopen(fd, "wb");
  if (!file && fd >= 0) ::close(fd);
#endif
  if (!file) throw std::runtime_error("could not create capture destination");
  return Report(file, &std::fclose);
}

void load(ny::VM &vm, const char *path) {
  std::ifstream input(path, std::ios::binary);
  char magic[4];
  if (!input.read(magic, sizeof magic) || !input.seekg(0))
    throw std::runtime_error("could not read NIL artifact");
  const bool binary = std::memcmp(magic, "NIL\0", 4) == 0 ||
                      std::memcmp(magic, "MIL\0", 4) == 0 ||
                      std::memcmp(magic, "\0LIM", 4) == 0;
  std::unordered_map<std::string, ny::Value> constants;
  const auto program = binary ? ny::parseBinaryProgram(input, constants)
                              : ny::parseProgram(input, constants);
  vm.loadProgram(program, constants);
  if (!vm.hasFunction("main"))
    throw std::runtime_error("no main function");
}

struct Sample {
  Clock::duration elapsed{};
  std::uint64_t instructions = 0;
};

struct Site : Sample {
  std::uint64_t calls = 0, raises = 0, rethrows = 0, errors = 0;
};

void run(ny::VM &vm, std::FILE *file, bool timing) {
  // The worker runs one immutable image. Aggregate by PC in the hot path so
  // even loops with millions of instructions do no string or map operations.
  const auto &program = vm.getProgram();
  std::vector<Sample> samples(program.size());
  std::size_t previous = program.size();
  Clock::time_point since;
  if (timing) {
    vm.setControlCallback([&](ny::VM &current) {
      const auto now = Clock::now();
      if (previous < samples.size()) samples[previous].elapsed += now - since;
      previous = current.getPC();
      ++samples.at(previous).instructions;
      since = now;
    });
  } else {
    vm.setControlCallback([&](ny::VM &current) {
      previous = current.getPC();
      ++samples.at(previous).instructions;
    });
  }

  const char *status = "completed";
  int exit_code = 1;
  bool failed = false;
  try {
    vm.execute();
    exit_code = vm.getRequestedExitCode().value_or(static_cast<int>(vm.getProgramExitCode()));
  } catch (const ny::UncaughtFault &) {
    // The raise is already counted at its original site, even if dispatch
    // and cleanup propagated it to this boundary via FAULT_RESUME.
    status = "fault";
  } catch (const std::bad_alloc &) {
    throw;
  } catch (const std::exception &) {
    if (previous == program.size()) throw; // Failure during capture setup.
    status = "error";
    failed = true;
  }
  vm.setControlCallback({});

  // The final interval also covers VM teardown and writing Aperture's
  // memory report. Count the instruction but omit that interval.
  std::uint64_t untimed = timing && previous < program.size() ? 1 : 0;
  std::map<std::pair<std::string, int>, Site> sites;
  for (std::size_t pc = 0; pc < program.size(); ++pc) {
    const auto &sample = samples[pc];
    if (!sample.instructions) continue;
    const auto &op = program[pc];
    auto &site = sites[{op.source_file, op.line > 0 ? op.line : 0}];
    site.elapsed += sample.elapsed;
    site.instructions += sample.instructions;
    if (!timing) untimed += sample.instructions;
    if (ny::isProfileCall(op.op)) site.calls += sample.instructions;
    const bool error = failed && pc == previous;
    if (error) ++site.errors;
    if (op.op == ny::Opcode::FAULT_RAISE) site.raises += sample.instructions - error;
    if (op.op == ny::Opcode::FAULT_RETHROW) site.rethrows += sample.instructions - error;
  }

  std::fprintf(file, "{\"status\":\"%s\",\"exit_code\":%d,%s\"untimed_instructions\":%llu,\"sites\":[",
               status, exit_code, timing ? "" : "\"timing\":false,",
               static_cast<unsigned long long>(untimed));
  bool first = true;
  for (const auto &[key, site] : sites) {
    const auto &[source, line] = key;
    nil::detail::valid_utf8(source);
    const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(site.elapsed).count();
    std::fprintf(file, "%s{\"file\":%s,\"line\":%d,\"ns\":%lld,\"instructions\":%llu,"
                       "\"calls\":%llu,\"raises\":%llu,\"rethrows\":%llu,\"errors\":%llu}",
                 first ? "" : ",", nil::detail::quote(source).c_str(), line,
                 static_cast<long long>(ns), static_cast<unsigned long long>(site.instructions),
                 static_cast<unsigned long long>(site.calls),
                 static_cast<unsigned long long>(site.raises),
                 static_cast<unsigned long long>(site.rethrows),
                 static_cast<unsigned long long>(site.errors));
    first = false;
  }
  std::fputs("]}\n", file);
}
} // namespace

int capture(int argc, char **argv, bool timing) try {
  if (argc < 5 || std::strcmp(argv[4], "--"))
    return 2;
  ny::VM vm;
  vm.setMemoryMode(ny::MemoryMode::SAFE_GC);
  vm.setStrictBounds(true);
  vm.setProcessExitTrapping(true);
  vm.setArgs(std::vector<std::string>(argv + 5, argv + argc));
  load(vm, argv[3]);
  auto file = reserve(argv[2]);
  run(vm, file.get(), timing);
  const bool ok = std::ferror(file.get()) == 0;
  return std::fclose(file.release()) == 0 && ok ? 0 : 1;
} catch (const std::exception &) {
  // Loader and runtime exception strings can contain application data.
  std::fputs("nilprofile: could not capture the NIL program\n", stderr);
  return 1;
}

#include "process_support.hpp"
#include "secure_file_io.hpp"

#include <cerrno>
#include <chrono>
#include <csignal>
#include <cstdlib>
#include <filesystem>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <termios.h>
#include <thread>
#include <unistd.h>

namespace {
namespace fs = std::filesystem;
using namespace ny::process_support;
using namespace std::chrono_literals;

volatile sig_atomic_t stopping = 0;
void stop(int) { stopping = 1; }

void require(bool satisfied, const char *message) {
  if (!satisfied)
    throw std::runtime_error(message);
}

struct Temporary {
  Temporary() {
    auto name = (fs::temp_directory_path() / "nil-process.XXXXXX").string();
    const auto *created = ::mkdtemp(name.data());
    require(created != nullptr, "cannot create fixture directory");
    path = fs::canonical(created);
  }
  ~Temporary() {
    std::error_code error;
    fs::remove_all(path, error);
  }
  fs::path path;
};

template <typename Predicate>
void until(Predicate ready) {
  const auto deadline = std::chrono::steady_clock::now() + 8s;
  while (!ready()) {
    require(std::chrono::steady_clock::now() < deadline, "fixture deadline expired");
    std::this_thread::sleep_for(5ms);
  }
}

Result wait_for(Job &job) {
  std::optional<Result> result;
  until([&] {
    result = collect(job);
    return result.has_value();
  });
  require(result->error == nullptr, result->error);
  return std::move(*result);
}

void check_controlling_terminal() {
  require(::isatty(STDIN_FILENO) && ::isatty(STDOUT_FILENO) && ::isatty(STDERR_FILENO),
          "child standard descriptors are not terminals");
  require(::tcgetpgrp(STDIN_FILENO) == ::getpgrp() && ::getsid(0) == ::getpid(),
          "child does not own its controlling terminal");
  const int terminal = ::open("/dev/tty", O_RDWR | O_CLOEXEC);
  require(terminal >= 0, "cannot open the controlling terminal");
  ::close(terminal);
}

winsize geometry() {
  winsize current{};
  require(::ioctl(STDIN_FILENO, TIOCGWINSZ, &current) == 0, "could not read terminal geometry");
  return current;
}

int child(const std::string &mode, const char *argument) {
  if (mode == "echo") {
    const auto number = std::stoi(argument);
    if (::fcntl(number, F_GETFD) != -1 || errno != EBADF)
      return 97;
    const std::string input((std::istreambuf_iterator<char>(std::cin)), {});
    std::cout << input;
    std::cerr << "stderr marker";
    return 17;
  }
  if (mode == "cwd") {
    std::ofstream("ready") << "yes";
    until([] { return fs::exists("release"); });
    std::ifstream marker("marker");
    std::cout << marker.rdbuf();
    return 0;
  }
  if (mode == "streams") {
    std::cout << "A\xf0\x9f" << std::flush;
    std::cerr << "err";
    until([] { return fs::exists("streams-release"); });
    std::cout << "\xa7\xaaXYZ\xf0\x9f";
    std::cerr.write("\0\xff", 2);
    return 19;
  }
  if (mode == "duplex" || mode == "duplex-closed" || mode == "duplex-stalled") {
    require(!::isatty(STDIN_FILENO) && !::isatty(STDOUT_FILENO) && !::isatty(STDERR_FILENO),
            "duplex process unexpectedly acquired a terminal");
    require(fs::exists("marker"), "duplex child lost its verified working directory");
    if (mode == "duplex-closed")
      ::close(STDIN_FILENO);
    std::cout << "ready\n" << std::flush;
    std::cerr << "warning\n";
    if (mode == "duplex") {
      const std::string payload((std::istreambuf_iterator<char>(std::cin)), {});
      std::cout << payload;
      return 24;
    }
    while (true)
      ::pause();
  }
  if (mode == "explicit-environment" || mode == "empty-environment") {
    require(!std::getenv("NIL_CHILD_AMBIENT"), "child inherited an ambient binding");
    if (mode == "empty-environment") {
      require(!environ[0], "empty explicit environment inherited bindings");
      return 0;
    }
    const auto *fixture = std::getenv("NIL_CHILD_LITERAL");
    const auto *empty = std::getenv("NIL_CHILD_EMPTY");
    require(fixture && std::string_view(fixture) == "space = value", "literal environment value changed");
    require(empty && !empty[0], "empty environment value was omitted");
    std::string line;
    require(static_cast<bool>(std::getline(std::cin, line)) && line == "probe", "child lost its duplex input");
    std::cout << fixture;
    return 0;
  }
  if (mode == "terminal") {
    check_controlling_terminal();
    const auto *term = std::getenv("TERM");
    require(term && std::string_view(term) == "xterm-256color", "terminal environment was not set");
    if (std::string_view(argument) == "explicit") {
      const auto *color = std::getenv("COLORTERM");
      const auto *secret = std::getenv("NIL_CHILD_LITERAL");
      require(secret && std::string_view(secret) == "space = value" && !std::getenv("NIL_CHILD_AMBIENT"),
              "PTY child did not receive only the explicit environment");
      require(color && std::string_view(color) == "truecolor", "streaming terminal has no color profile");
      std::ifstream command("/proc/self/cmdline", std::ios::binary);
      const std::string arguments((std::istreambuf_iterator<char>(command)), {});
      require(!arguments.empty() && arguments.find(secret) == std::string::npos,
              "explicit environment was exposed in terminal argv");
    }
    const auto initial = geometry();
    require(initial.ws_col == 100 && initial.ws_row == 35, "wrong initial terminal geometry");
    require(fs::exists("marker"), "terminal child lost its verified working directory");
    std::cout << "first stdout\n" << std::flush;
    std::cerr << "second stderr\n";
    until([] {
      const auto current = geometry();
      return current.ws_col == 140 && current.ws_row == 48;
    });
    std::cout << "resized\n" << std::flush;
    std::string line;
    require(static_cast<bool>(std::getline(std::cin, line)), "missing terminal input line");
    std::cout << "received " << line << '\n';
    return 18;
  }
  if (mode == "terminal-interrupt" || mode == "terminal-eof" || mode == "terminal-filled") {
    check_controlling_terminal();
    if (mode == "terminal-filled") {
      termios raw{};
      require(::tcgetattr(STDIN_FILENO, &raw) == 0, "could not read terminal attributes");
      ::cfmakeraw(&raw);
      require(::tcsetattr(STDIN_FILENO, TCSANOW, &raw) == 0, "could not set raw terminal mode");
    }
    std::cout << "waiting\n" << std::flush;
    if (mode == "terminal-eof") {
      std::string line;
      require(!std::getline(std::cin, line), "terminal EOF returned input");
      return 9;
    }
    while (true)
      ::pause();
  }
  if (mode == "terminal-force-close") {
    check_controlling_terminal();
    std::signal(SIGHUP, stop);
    std::cout << "waiting\n" << std::flush;
    until([] { return stopping != 0; });
    std::ofstream("unexpected-hangup") << "received";
    return 66;
  }
  if (mode == "terminal-rolling") {
    check_controlling_terminal();
    const auto *color = std::getenv("COLORTERM");
    require(color && std::string_view(color) == "truecolor", "streaming terminal has no color profile");
    std::cout << "A\xf0\x9f" << std::flush;
    until([] { return fs::exists("rolling-release"); });
    std::cout << "\xa7\xaa" << std::string(8192, 'p') << "\xf0\x9f\xa7\xaa"
              << std::string(4089, 'x') << "tail" << std::flush;
    until([] {
      const auto current = geometry();
      return current.ws_col == 140 && current.ws_row == 48;
    });
    std::string line;
    require(static_cast<bool>(std::getline(std::cin, line)), "missing rolling terminal input");
    std::cout << "received " << line << '\n';
    return 21;
  }
  if (mode == "terminal-job-groups") {
    check_controlling_terminal();
    std::signal(SIGHUP, SIG_IGN);
    std::signal(SIGTERM, SIG_IGN);
    const auto launch_job = [] {
      const auto pid = ::fork();
      require(pid >= 0, "cannot create terminal group fixture");
      if (pid == 0)
        while (true) ::pause();
      require(::setpgid(pid, pid) == 0, "cannot create terminal job's process group");
      return pid;
    };
    const auto background = launch_job();
    const auto foreground = launch_job();
    require(::tcsetpgrp(STDIN_FILENO, foreground) == 0, "cannot foreground the terminal job");
    std::ofstream("terminal-jobs") << foreground << ' ' << background;
    while (true)
      ::pause();
  }
  if (mode == "flood") {
    while (true)
      std::cout << std::string(8192, 'x') << std::flush;
  }
  if (mode == "grace") {
    std::signal(SIGTERM, stop);
    std::ofstream("ready") << "yes";
    while (!stopping)
      std::this_thread::sleep_for(5ms);
    std::cout << "retired";
    return 33;
  }
  if (mode == "linger") {
    std::signal(SIGTERM, SIG_IGN);
    const auto dependent = ::fork();
    require(dependent >= 0, "cannot fork fixture child");
    if (dependent != 0)
      std::ofstream("dependent") << dependent;
    while (true)
      ::pause();
  }
  return 98;
}

void checked_start(const Start &launch) {
  require(static_cast<bool>(launch.job), launch.error.c_str());
}

void check_terminal_jobs(const ny::detail::RootedDirectory &admitted) {
  ::setenv("TERM", "nil-test-parent-terminal", 1);
  const auto start = [&](std::string_view mode) {
    return start_terminal_verified(admitted.path, admitted.identity, "/proc/self/exe",
                                   {"--child", mode}, 100, 35, 5000, 4096);
  };
  const auto wait_output = [](Job &job, std::string_view expected) {
    until([&] {
      const auto captured = read_output(job, 0, 0, 4096);
      require(!captured.error && captured.standard_error.empty(), "terminal output used two streams");
      if (captured.finished)
        throw std::runtime_error("terminal process exited while its input was pending: " + captured.standard_output);
      return captured.standard_output.find(expected) != std::string::npos;
    });
  };

  const auto invalid = start_terminal_verified(admitted.path, admitted.identity, "/proc/self/exe",
                                               {}, 100, 4097, 5000, 4096);
  require(!invalid.job, "invalid terminal geometry was accepted");

  auto terminal = start("terminal");
  checked_start(terminal);
  require(std::string_view(std::getenv("TERM")) == "nil-test-parent-terminal", "host TERM changed");
  wait_output(*terminal.job, "first stdout\r\nsecond stderr\r\n");
  require(resize_terminal(*terminal.job, 100, 1).error, "invalid resize was accepted");
  require(resize_terminal(*terminal.job, 140, 48).accepted == 1, "terminal resize was rejected");
  wait_output(*terminal.job, "resized\r\n");
  require(write_terminal(*terminal.job, std::string(16385, 'x')).error,
          "oversized terminal write was accepted");
  const std::string line = "language \xf0\x9f\xa7\xaa";
  require(write_terminal(*terminal.job, line + '\r').accepted == static_cast<std::int64_t>(line.size() + 1),
          "could not queue Unicode terminal input");
  const auto completed = wait_for(*terminal.job);
  require(completed.exit_code == 18 && completed.signal == 0 && completed.standard_error.empty() &&
          completed.standard_output == "first stdout\r\nsecond stderr\r\nresized\r\n" +
              line + "\r\nreceived " + line + "\r\n", "terminal transcript did not preserve merged order");
  require(write_terminal(*terminal.job, "late").error, "finished terminal still accepted input");

  auto interrupted = start("terminal-interrupt");
  checked_start(interrupted);
  wait_output(*interrupted.job, "waiting\r\n");
  require(write_terminal(*interrupted.job, "\x03").accepted == 1, "Ctrl+C was rejected");
  const auto stopped = wait_for(*interrupted.job);
  require(stopped.signal == SIGINT && stopped.exit_code == 130 && !stopped.cancelled,
          "Ctrl+C did not interrupt the foreground terminal group");

  auto eof = start("terminal-eof");
  checked_start(eof);
  wait_output(*eof.job, "waiting\r\n");
  require(write_terminal(*eof.job, "\x04").accepted == 1, "Ctrl+D was rejected");
  require(wait_for(*eof.job).exit_code == 9, "Ctrl+D did not signal canonical EOF");

  auto stalled = start("terminal-filled");
  checked_start(stalled);
  wait_output(*stalled.job, "waiting\n");
  const std::string block(16384, 'a');
  Update last;
  for (int index = 0; index < 16; ++index) {
    last = write_terminal(*stalled.job, block);
    if (last.error)
      break;
    require(last.accepted == static_cast<std::int64_t>(block.size()), "partial terminal write accepted");
  }
  require(last.error && std::string_view(last.error) == "terminal input queue is full" && last.accepted == 0,
          "unread terminal input was not bounded");
  require(cancel(*stalled.job) && wait_for(*stalled.job).cancelled, "stalled terminal was not cancelled");
}

void check_streaming_terminal_jobs(const ny::detail::RootedDirectory &admitted) {
  const auto start = [&](std::string_view mode) {
    return start_streaming_terminal_verified(admitted.path, admitted.identity, "/proc/self/exe",
                                              {"--child", mode}, 100, 35, 4096);
  };
  require(!start_streaming_terminal_verified(admitted.path, admitted.identity, "/proc/self/exe",
                                             {}, 100, 35, 4095).job,
          "invalid streaming history limit was accepted");
  auto rolling = start("terminal-rolling");
  checked_start(rolling);
  auto &job = *rolling.job;
  require(is_streaming_terminal(job) && read_output(job, 0, 0, 4096).error &&
          read_streaming_terminal(job, -1, 4096).error && read_streaming_terminal(job, 0, 3).error &&
          read_streaming_terminal(job, 1000000, 4096).error,
          "invalid rolling reads were accepted");
  TerminalOutput output;
  until([&] {
    output = read_streaming_terminal(job, 0, 4096);
    return output.data == "A";
  });
  require(!output.finished && output.start == 0 && output.next == 1,
          "incomplete streaming UTF-8 changed the cursor");
  std::ofstream(fs::path(admitted.path) / "rolling-release") << "go";
  until([&] {
    output = read_streaming_terminal(job, 0, 4096);
    return output.data.size() >= 4 && output.data.substr(output.data.size() - 4) == "tail";
  });
  require(!output.finished && !output.drained && output.start == 8201 && output.next == 12294 &&
          output.data == std::string(4089, 'x') + "tail",
          "rolling history retained a partial UTF-8 scalar or lost the latest bytes");
  const auto cursor = output.next;
  require(resize_terminal(job, 140, 48).accepted == 1, "streaming terminal resize was rejected");
  const std::string input = "hello \xf0\x9f\xa7\xaa";
  require(write_terminal(job, input + '\r').accepted == static_cast<std::int64_t>(input.size() + 1),
          "streaming terminal input was rejected");
  until([&] {
    output = read_streaming_terminal(job, cursor, 4096);
    return output.finished;
  });
  require(output.drained && output.exit_code == 21 && output.signal == 0 && !output.cancelled &&
          output.data == input + "\r\nreceived " + input + "\r\n" &&
          read_streaming_terminal(job, cursor, 4096).data == output.data,
          "streaming terminal output or exit was lost during a non-consuming read");
  const auto completed = wait_for(job);
  require(completed.exit_code == 21 && !completed.output_limited && !completed.timed_out,
          "rolling output incorrectly applied a capture deadline or ceiling");

  auto grouped = start("terminal-job-groups");
  checked_start(grouped);
  pid_t foreground = 0, background = 0;
  until([&] {
    std::ifstream groups(fs::path(admitted.path) / "terminal-jobs");
    return static_cast<bool>(groups >> foreground >> background);
  });
  bool pidfds = false;
#if defined(SYS_pidfd_open) && defined(SYS_pidfd_send_signal)
  const int probe = static_cast<int>(::syscall(SYS_pidfd_open, ::getpid(), 0));
  if (probe >= 0) {
    pidfds = ::syscall(SYS_pidfd_send_signal, probe, 0, nullptr, 0) == 0;
    ::close(probe);
  }
#endif
  require(cancel(*grouped.job) && wait_for(*grouped.job).cancelled, "streaming terminal did not stop");
  if (!pidfds)
    ::kill(background, SIGKILL);
  for (const auto pid : {foreground, background}) {
    int status = 0;
    until([&] {
      const auto reaped = ::waitpid(pid, &status, WNOHANG);
      require(reaped >= 0 || errno == EINTR, "could not reap a terminal job group member");
      return reaped == pid;
    });
    require(WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL,
            "terminal teardown did not stop a separate process group");
  }
}

void check_duplex_jobs(const ny::detail::RootedDirectory &admitted) {
  const auto start = [&](std::string_view mode) {
    return start_duplex_verified(admitted.path, admitted.identity, "/proc/self/exe",
                                 {"--child", mode}, 5000, 4096);
  };
  const auto wait_ready = [](Job &job) {
    until([&] {
      const auto captured = read_output(job, 0, 0, 4096);
      require(!captured.error && !captured.finished, "duplex job closed before handshake");
      return captured.standard_output == "ready\n" && captured.standard_error == "warning\n";
    });
  };
  auto conversation = start("duplex");
  checked_start(conversation);
  wait_ready(*conversation.job);
  require(write_terminal(*conversation.job, "wrong").error && resize_terminal(*conversation.job, 90, 35).error,
          "duplex process accepted terminal operations");
  const std::string unicode = "input \xf0\x9f\xa7\xaa\n";
  const std::string binary("\x00\xff", 2);
  require(write_input(*conversation.job, unicode).accepted == static_cast<std::int64_t>(unicode.size()) &&
          write_input(*conversation.job, binary).accepted == static_cast<std::int64_t>(binary.size()),
          "duplex input writes failed");
  require(close_input(*conversation.job).accepted == 1 && close_input(*conversation.job).accepted == 0 &&
          write_input(*conversation.job, "late").error, "duplex EOF was not ordered or idempotent");
  const auto result = wait_for(*conversation.job);
  require(result.exit_code == 24 && result.standard_output == "ready\n" + unicode + binary &&
          result.standard_error == "warning\n", "duplex EOF truncated, changed, or merged the streams");

  auto closed = start("duplex-closed");
  checked_start(closed);
  wait_ready(*closed.job);
  until([&] { return write_input(*closed.job, "is stdin still open?").error != nullptr; });
  require(cancel(*closed.job) && wait_for(*closed.job).cancelled, "closed stdin prevented cancellation");

  auto stalled = start("duplex-stalled");
  checked_start(stalled);
  wait_ready(*stalled.job);
  require(write_input(*stalled.job, std::string(1048577, 'x')).error, "oversized duplex write was accepted");
  const std::string block(1048576, 'x');
  require(write_input(*stalled.job, block).accepted == static_cast<std::int64_t>(block.size()),
          "could not fill the duplex queue");
  const auto overflow = write_input(*stalled.job, block);
  require(overflow.error && std::string_view(overflow.error) == "stdin queue is full" && overflow.accepted == 0,
          "unread duplex input was not rejected atomically");
  require(cancel(*stalled.job) && wait_for(*stalled.job).cancelled, "stalled duplex process was not cancelled");
}

void check_explicit_environment(const ny::detail::RootedDirectory &admitted) {
  require(::setenv("NIL_CHILD_AMBIENT", "must stay in the parent", 1) == 0, "could not set parent test environment");
  const auto launch = [&](std::string_view mode, const std::vector<std::string_view> &environment) {
    return start_duplex_environment_verified(admitted.path, admitted.identity, "/proc/self/exe",
                                             {"--child", mode}, environment, 5000, 4096);
  };
  auto configured = launch("explicit-environment", {"NIL_CHILD_LITERAL=space = value", "NIL_CHILD_EMPTY="});
  checked_start(configured);
  require(write_input(*configured.job, "probe\n").accepted == 6, "explicit environment did not enable duplex stdin");
  const auto result = wait_for(*configured.job);
  require(result.exit_code == 0 && result.standard_output == "space = value", "configured child environment changed");
  auto empty = launch("empty-environment", {});
  checked_start(empty);
  require(wait_for(*empty.job).exit_code == 0, "could not use an empty process environment");

  const std::string invalid_nul("NIL_CHILD_NUL=a\0b", 17);
  const std::string oversized = "LARGE=" + std::string(128 * 1024, 'x');
  const std::vector<std::vector<std::string_view>> invalid{
      {"NO_VALUE"}, {"1INVALID=value"}, {"GLOB*=value"}, {"NAME=a", "NAME=b"}, {invalid_nul}, {oversized},
      std::vector<std::string_view>(257, "SAME=value"),
  };
  for (const auto &environment : invalid)
    require(!launch("empty-environment", environment).job, "accepted invalid explicit process environment");
  require(std::getenv("NIL_CHILD_AMBIENT") &&
          std::string_view(std::getenv("NIL_CHILD_AMBIENT")) == "must stay in the parent",
          "explicit child environment modified the parent");
  ::unsetenv("NIL_CHILD_AMBIENT");
}

void check_explicit_streaming_terminal(const ny::detail::RootedDirectory &admitted) {
  require(::setenv("NIL_CHILD_AMBIENT", "must stay in the parent", 1) == 0, "cannot set fixture environment");
  const auto launch = [&](const std::vector<std::string_view> &arguments,
                          const std::vector<std::string_view> &environment, std::int64_t timeout) {
    return start_streaming_terminal_environment_verified(admitted.path, admitted.identity, "/proc/self/exe",
                                                          arguments, environment, 100, 35, timeout, 4096);
  };
  for (const auto timeout : {0, 3600001})
    require(!launch({"--child", "terminal-interrupt"}, {}, timeout).job, "invalid PTY deadline accepted");
  require(!launch({"--child", "terminal-interrupt"}, {"DUP=a", "DUP=b"}, 5000).job, "invalid PTY environment accepted");
  auto configured = launch({"--child", "terminal", "explicit"},
                           {"NIL_CHILD_LITERAL=space = value", "TERM=override", "COLORTERM=override"}, 5000);
  checked_start(configured);
  auto &job = *configured.job;
  const std::string first = "first stdout\r\nsecond stderr\r\n";
  TerminalOutput sample;
  until([&] { sample = read_streaming_terminal(job, 0, 4096); return sample.data == first || sample.finished; });
  require(sample.data == first && sample.start == 0 && sample.next == first.size() && !sample.finished,
          "stdout and stderr did not share the live PTY cursor");
  require(resize_terminal(job, 140, 48).accepted == 1 && write_terminal(job, "probe\r").accepted == 6,
          "explicit PTY rejected resize or input");
  until([&] { sample = read_streaming_terminal(job, first.size(), 4096); return sample.finished; });
  require(sample.drained && sample.start == first.size() && sample.next == first.size() + sample.data.size() &&
          sample.data.find("resized\r\n") != std::string::npos && sample.data.find("received probe\r\n") != std::string::npos,
          "explicit PTY lost resized input or cursor progress");
  const auto normal = wait_for(job);
  require(normal.exit_code == 18 && !normal.timed_out && !normal.cancelled, "explicit PTY reported a false stop");

  const auto started_at = std::chrono::steady_clock::now();
  auto expiring = launch({"--child", "terminal-interrupt"}, {}, 350);
  checked_start(expiring);
  const auto timeout = wait_for(*expiring.job);
  require(timeout.timed_out && !timeout.cancelled && std::chrono::steady_clock::now() - started_at < 2s,
          "explicit PTY did not enforce its supervisor deadline");
  auto closing = launch({"--child", "terminal-interrupt"}, {}, 5000);
  checked_start(closing);
  until([&] { return read_streaming_terminal(*closing.job, 0, 4096).data == "waiting\r\n"; });
  require(cancel(*closing.job) && !cancel(*closing.job), "explicit PTY cancellation was not idempotent");
  const auto stopped = wait_for(*closing.job);
  require(stopped.cancelled && !stopped.timed_out, "explicit PTY reported cancellation as a timeout");
  auto forced = launch({"--child", "terminal-force-close"}, {}, 5000);
  checked_start(forced);
  until([&] { return read_streaming_terminal(*forced.job, 0, 4096).data == "waiting\r\n"; });
  require(force_close_streaming_terminal(*forced.job).accepted == 1 &&
          force_close_streaming_terminal(*forced.job).accepted == 0 &&
          !cancel(*forced.job), "force close was not idempotent");
  const auto killed = wait_for(*forced.job);
  require(killed.cancelled && !killed.timed_out && killed.signal == SIGKILL &&
          !fs::exists(fs::path(admitted.path) / "unexpected-hangup"),
          "force close delivered a graceful hangup instead of immediately stopping the owned terminal");
  require(std::getenv("NIL_CHILD_AMBIENT"), "launch altered the ambient environment");
  ::unsetenv("NIL_CHILD_AMBIENT");
}

int test_processes() {
  require(::prctl(PR_SET_CHILD_SUBREAPER, 1) == 0, "cannot own the orphaned fixture descendant");
  Temporary temporary;
  const auto workspace = temporary.path / "workspace with spaces";
  fs::create_directory(workspace);
  const auto admitted = ny::detail::inspect_rooted_directory_utf8(workspace.string());
  require(admitted.ok, "could not verify fixture directory");
  auto start = [&](const std::vector<std::string_view> &arguments, const std::string &input,
                   int timeout = 5000, int output = 1024) {
    return start_verified(admitted.path, admitted.identity, "/proc/self/exe", arguments,
                          input, timeout, output);
  };

  const auto inherited = ::fcntl(STDIN_FILENO, F_DUPFD, 100);
  require(inherited >= 100, "cannot create inheritable fixture descriptor");
  const std::string input("one\0two\n", 8);
  auto launched = start({"--child", "echo", std::to_string(inherited)}, input);
  ::close(inherited);
  if (!launched.job && launched.error.find("requires Linux with glibc") != std::string::npos)
    return 77;
  checked_start(launched);
  const auto output = wait_for(*launched.job);
  require(output.standard_output == input && output.standard_error == "stderr marker" &&
          output.exit_code == 17 && output.signal == 0 && !output.output_limited &&
          !output.cancelled && !output.timed_out, "capture streams or exit status disagree");

  auto streaming = start({"--child", "streams"}, "");
  checked_start(streaming);
  auto &job = *streaming.job;
  require(read_output(job, 0, 0, 3).error && read_output(job, -1, 0, 4).error &&
          read_output(job, 1048576, 0, 4).error, "bad capture cursors or limits were accepted");
  Output first;
  until([&] {
    first = read_output(job, 0, 0, 4);
    return first.standard_output == "A" && first.standard_error == "err";
  });
  require(!first.error && !first.finished && !first.drained && first.stdout_next == 1 &&
          first.stderr_next == 3 && !collect(job), "read_output did not expose a live, complete UTF-8 prefix");
  const auto waiting = read_output(job, first.stdout_next, first.stderr_next, 4);
  require(!waiting.error && waiting.standard_output.empty() && waiting.standard_error.empty() &&
          waiting.stdout_next == first.stdout_next && waiting.stderr_next == first.stderr_next,
          "an incomplete scalar advanced the live cursor");
  std::ofstream(workspace / "streams-release") << "go";
  Output second;
  until([&] {
    second = read_output(job, first.stdout_next, first.stderr_next, 4);
    return second.finished;
  });
  require(!second.error && !second.drained && second.standard_output == "\xf0\x9f\xa7\xaa" &&
          second.standard_error == "\xef\xbf\xbd\xef\xbf\xbd" &&
          second.stdout_next == 5 && second.stderr_next == 5,
          "split UTF-8 scalar, NUL or invalid byte was decoded incorrectly");
  const auto third = read_output(job, second.stdout_next, second.stderr_next, 4);
  require(!third.error && !third.drained && third.standard_output == "XYZ" && third.stdout_next == 8,
          "a scalar was split at the read limit");
  const auto tail = read_output(job, third.stdout_next, third.stderr_next, 4);
  require(!tail.error && tail.drained && tail.standard_output == "\xef\xbf\xbd" && tail.stdout_next == 10,
          "a terminal incomplete UTF-8 prefix was not consumed");
  const auto original = wait_for(job);
  require(original.standard_output == "A\xf0\x9f\xa7\xaaXYZ\xf0\x9f" &&
          original.standard_error == std::string("err\0\xff", 5) && original.exit_code == 19,
          "reading live output changed the full capture or exit status");

  const auto wrong_root = start_verified(admitted.path, "0:0", "/proc/self/exe", {}, "", 100, 512);
  require(!wrong_root.job && wrong_root.error.find("root identity changed") != std::string::npos,
          "stale working directory identity was accepted");
  const auto relative_tool = start_verified(admitted.path, admitted.identity, "printf", {}, "", 100, 512);
  require(!relative_tool.job && relative_tool.error.find("absolute") != std::string::npos,
          "relative executable was accepted");
  const auto missing_tool = start_verified(admitted.path, admitted.identity,
      (temporary.path / "missing").string(), {}, "", 100, 512);
  require(!missing_tool.job && missing_tool.error.find("could not launch") != std::string::npos,
          "missing executable did not fail at launch");

  std::ofstream(workspace / "marker") << "opened directory";
  auto anchored = start({"--child", "cwd"}, "");
  checked_start(anchored);
  require(write_terminal(*anchored.job, "wrong").error && resize_terminal(*anchored.job, 90, 35).error,
          "pipe job accepted terminal operations");
  require(force_close_streaming_terminal(*anchored.job).error, "pipe job accepted a terminal close");
  require(write_input(*anchored.job, "wrong").error && close_input(*anchored.job).error,
          "fixed-input job accepted duplex operations");
  until([&] { return fs::exists(workspace / "ready"); });
  require(!collect(*anchored.job), "poll reported completion while the tool was waiting");
  const auto moved = temporary.path / "moved workspace";
  fs::rename(workspace, moved);
  fs::create_directory(workspace);
  std::ofstream(workspace / "marker") << "replacement";
  std::ofstream(moved / "release") << "yes";
  const auto anchored_result = wait_for(*anchored.job);
  require(anchored_result.standard_output == "opened directory", "child lost its opened cwd");
  fs::remove_all(workspace);
  fs::rename(moved, workspace);
  fs::remove(workspace / "ready");

  check_terminal_jobs(admitted);
  check_streaming_terminal_jobs(admitted);
  check_duplex_jobs(admitted);
  check_explicit_environment(admitted);
  check_explicit_streaming_terminal(admitted);

  auto flooded = start({"--child", "flood"}, "", 5000, 127);
  checked_start(flooded);
  const auto capped = wait_for(*flooded.job);
  require(capped.output_limited && capped.standard_output == std::string(127, 'x'),
          "shared capture ceiling was not enforced");

  auto cancellable = start({"--child", "grace"}, "");
  checked_start(cancellable);
  until([&] { return fs::exists(workspace / "ready"); });
  require(cancel(*cancellable.job) && !cancel(*cancellable.job), "cancellation was not idempotent");
  const auto cancelled = wait_for(*cancellable.job);
  require(cancelled.cancelled && !cancelled.timed_out && cancelled.exit_code == 33 &&
          cancelled.standard_output == "retired", "cancellation did not allow graceful shutdown");

  auto lingering = start({"--child", "linger"}, "", 500);
  checked_start(lingering);
  int dependent = 0;
  until([&] {
    std::ifstream pid(workspace / "dependent");
    return static_cast<bool>(pid >> dependent);
  });
  const auto expired = wait_for(*lingering.job);
  require(expired.timed_out && expired.signal == SIGKILL, "deadline did not escalate to SIGKILL");
  int descendant_status = 0;
  until([&] {
    const auto reaped = ::waitpid(dependent, &descendant_status, WNOHANG);
    require(reaped >= 0 || errno == EINTR, "cannot reap fixture descendant");
    return reaped == dependent;
  });
  require(WIFSIGNALED(descendant_status) && WTERMSIG(descendant_status) == SIGKILL,
          "process group cleanup did not stop the fixture descendant");
  return 0;
}
} // namespace

int main(int argc, char **argv) {
  try {
    if (argc >= 3 && std::string_view(argv[1]) == "--child")
      return child(argv[2], argc == 4 ? argv[3] : "");
    return test_processes();
  } catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}

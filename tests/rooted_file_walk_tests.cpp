#include "../nilcompiler/src/secure_file_io.hpp"
#include "../nilcompiler/src/secure_workspace_mutation.hpp"
#include "../common/private_directory.hpp"

#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <stdexcept>
#include <string>
#include <sys/stat.h>

namespace {

namespace fs = std::filesystem;
using ny::detail::RootedFileVisitor;

class Fixture {
public:
  Fixture() : path(nil::detail::create_private_directory(fs::temp_directory_path(), "nil-rooted-walk-")) {}
  ~Fixture() { std::error_code ignored; fs::remove_all(path, ignored); }
  fs::path path;
};

void require(bool valid, const char *message) {
  if (!valid) throw std::runtime_error(message);
}

void write(const fs::path &path, const std::string &bytes) {
  std::ofstream file(path, std::ios::binary);
  file << bytes;
  file.close();
  require(!file.fail(), "could not create a private fixture file");
}

void exercise() {
  const Fixture room;
  const auto root = room.path / "root";
  const auto outside = room.path / "outside";
  fs::create_directories(root / "src" / "deep");
  fs::create_directory(root / "build");
  fs::create_directory(outside);
  write(root / "README", "read me");
  write(root / ".env", "synthetic");
  write(root / ".hidden", "skip");
  write(root / "src" / "main.matrix", "sample");
  write(root / "src" / "deep" / "test.matrix", "test");
  write(root / "build" / "cached.matrix", "cache");
  write(outside / "secret", "private fixture");
  fs::create_directory_symlink(outside, root / "dir-link");
  fs::create_symlink(outside / "secret", root / "file-link");
  fs::create_hard_link(outside / "secret", root / "hard-link");
  require(::mkfifo((root / "non-file").c_str(), 0600) == 0, "could not create the private fixture FIFO");

  const auto admitted = ny::detail::inspect_rooted_directory_utf8(root.u8string());
  require(admitted.ok, "root admission failed");
  const auto subdirectory = [&](const std::string &relative) {
    return ny::detail::inspect_verified_rooted_directory_utf8(admitted.path, admitted.identity, relative);
  };
  const auto nested = subdirectory("src/deep");
  const auto direct = ny::detail::inspect_rooted_directory_utf8((root / "src" / "deep").u8string());
  require(nested.ok && nested.path == direct.path && nested.identity == direct.identity,
          "rooted directory admission disagreed with direct descriptor inspection");
  for (const std::string invalid : {"", ".", "dir-link", "dir-link/inner", "src/../build", "src//deep", "/etc", "file-link", "README", "missing"})
    require(!subdirectory(invalid).ok, "rooted directory admission accepted an unverified path");
  const auto walk = [&](const std::string &relative, std::uint64_t limit, const RootedFileVisitor &visit) {
    return ny::detail::walk_verified_rooted_files_utf8(admitted.path, admitted.identity, relative,
                                                       {"build"}, {".env"}, limit, visit);
  };
  std::map<std::string, std::uint64_t> seen;
  const auto collect = [&](const std::string &path, std::uint64_t bytes) {
    seen.emplace(path, bytes);
    return true;
  };

  const auto all = walk(".", 100, collect);
  require(all.ok && !all.truncated && seen == std::map<std::string, std::uint64_t>{
            {".env", 9}, {"README", 7}, {"src/deep/test.matrix", 4}, {"src/main.matrix", 6}},
          "full walk must return only eligible relative files and accurate sizes");
  seen.clear();
  const auto scoped = walk("src/deep", 100, collect);
  require(scoped.ok && !scoped.truncated && seen == std::map<std::string, std::uint64_t>{{"src/deep/test.matrix", 4}},
          "subdirectory walk must retain the original root prefix");
  seen.clear();
  const auto selected = walk("build", 100, collect);
  require(selected.ok && !selected.truncated && seen == std::map<std::string, std::uint64_t>{{"build/cached.matrix", 5}},
          "exclusions apply beneath the explicitly selected directory");

  seen.clear();
  const auto capped = walk("", 1, collect);
  require(capped.ok && capped.truncated && seen.size() <= 1, "the entry budget did not stop the walk");
  std::size_t calls = 0;
  const auto stopped = walk("", 100, [&](const std::string &, std::uint64_t) { ++calls; return false; });
  require(stopped.ok && stopped.truncated && calls == 1, "the visitor did not stop the walk");

  seen.clear();
  for (const std::string invalid : {"dir-link", "src/../build", "src//deep", "/etc", "file-link", "README"}) {
    const auto refused = walk(invalid, 100, collect);
    require(!refused.ok && seen.empty(), "an inadmissible starting path invoked the visitor");
  }
  require(!walk("", 100001, collect).ok && !walk("", 100, {}).ok, "invalid visitor arguments were accepted");

  const auto failed = walk("", 100, [](const std::string &, std::uint64_t) -> bool {
    throw std::runtime_error("PRIVATE CALLBACK DIAGNOSTIC");
  });
  require(!failed.ok && failed.error.find("PRIVATE CALLBACK DIAGNOSTIC") == std::string::npos,
          "callback error was not contained");

  const auto moved_subtree = walk("src/deep", 100, [&](const std::string &path, std::uint64_t) {
    require(path == "src/deep/test.matrix", "moved subtree visitor received an unexpected path");
    fs::rename(root / "src" / "deep", root / "parked");
    fs::create_directory_symlink(outside, root / "src" / "deep");
    return false;
  });
  require(!moved_subtree.ok && moved_subtree.error.find("directory moved") != std::string::npos,
          "a callback stop hid a changed starting directory");

  const auto moved_root = walk("", 100, [&](const std::string &, std::uint64_t) {
    fs::rename(root, room.path / "moved");
    fs::create_directory(root);
    return false;
  });
  require(!moved_root.ok && moved_root.error.find("root identity changed") != std::string::npos,
          "a callback stop hid a replaced root");
  require(!walk("", 100, collect).ok, "the replaced root was accepted on a new walk");
  require(!subdirectory("src").ok, "rooted directory admission accepted the replaced owner root");
}

} // namespace

int main() {
  try {
    exercise();
    std::cout << "Verified rooted visitor scope, refusal, callback stop and namespace checks passed.\n";
    return 0;
  } catch (const std::exception &failure) {
    std::cerr << failure.what() << '\n';
    return 1;
  }
}

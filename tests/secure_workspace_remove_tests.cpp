/* Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT */
#include "secure_workspace_mutation.hpp"

#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <sys/mount.h>
#include <sys/stat.h>
#include <unistd.h>

namespace fs = std::filesystem;
using ny::detail::inspect_rooted_directory_utf8;
using ny::detail::remove_verified_rooted_entry_utf8;
using ny::detail::remove_owned_rooted_directory_utf8;
using ny::detail::remove_owned_rooted_directory_resumable_utf8;

namespace {
void require(bool condition, const std::string &reason) {
  if (!condition) throw std::runtime_error(reason);
}

struct Fixture {
  explicit Fixture() {
    auto pattern = (fs::temp_directory_path() / "nil-rooted-remove-XXXXXX").native();
    const char *created = ::mkdtemp(pattern.data());
    if (!created) throw std::runtime_error("could not create test fixture");
    base = created;
    root = base / "root";
    fs::create_directory(root);
    auto inspected = inspect_rooted_directory_utf8(root.native());
    require(inspected.ok, inspected.error);
    identity = inspected.identity;
  }
  ~Fixture() {
    std::error_code ignored;
    fs::remove_all(base, ignored);
  }
  ny::detail::AtomicFileWrite remove(const std::string &relative) const {
    return remove_verified_rooted_entry_utf8(root.native(), identity, relative);
  }
  bool no_staging() const {
    for (const auto &item : fs::directory_iterator(root))
      if (item.path().filename().native().rfind(".nil-remove-", 0) == 0) return false;
    return true;
  }
  fs::path base, root;
  std::string identity;
};

void write(const fs::path &path) {
  std::ofstream file(path);
  file << "fixture data\n";
  require(bool(file), "write fixture file");
}

void check_recursive_and_links() {
  Fixture fixture;
  const auto outside = fixture.base / "outside";
  const auto tree = fixture.root / "tree";
  fs::create_directory(outside);
  write(outside / "keep");
  fs::create_directories(tree / "nested");
  write(tree / "nested" / "document");
  write(tree / std::string("raw-\xff", 5));
  fs::create_symlink(outside / "missing", tree / "broken");
  fs::create_directory_symlink(outside, tree / "directory-link");
  fs::create_hard_link(outside / "keep", tree / "hard-link");
  fs::create_directory_symlink(outside, fixture.root / "outside-link");

  auto result = fixture.remove("outside-link");
  require(!result.ok && fs::is_symlink(fixture.root / "outside-link"), "refuse linked target");
  result = fixture.remove("outside-link/keep");
  require(!result.ok && fs::exists(outside / "keep"), "refuse linked ancestor");
  result = fixture.remove("tree");
  require(result.ok, result.error);
  require(!fs::exists(tree) && fs::exists(outside / "keep"), "remove tree without following links");
  require(fixture.remove("tree").ok && fixture.remove("missing/deeper/file").ok, "missing removal is idempotent");
  require(fixture.no_staging(), "no empty staging directories remain");
}

void check_owned_directory() {
  Fixture fixture;
  const auto current = fixture.root / "issue";
  const auto retired = fixture.root / "original";
  fs::create_directory(current);
  require(::chmod(current.c_str(), 0700) == 0, "make original private");
  write(current / "original-data");
  const auto owner = inspect_rooted_directory_utf8(current.native());
  require(owner.ok, owner.error);
  fs::rename(current, retired);
  fs::create_directory(current);
  require(::chmod(current.c_str(), 0700) == 0, "make replacement private");
  write(current / "replacement-data");
  const auto replacement = inspect_rooted_directory_utf8(current.native());
  require(replacement.ok && owner.identity != replacement.identity, "replacement has a different inode");
  const auto remove = [&](const std::string &relative, const std::string &expected) {
    return remove_owned_rooted_directory_utf8(fixture.root.native(), fixture.identity, relative, expected);
  };
  require(!remove("issue", owner.identity).ok && !remove("issue", "").ok,
          "a stale or missing directory identity cannot authorize removal");
  require(fs::exists(current / "replacement-data") && fs::exists(retired / "original-data"),
          "a stale request did not alter either workspace");
  require(::chmod(current.c_str(), 0755) == 0 && !remove("issue", replacement.identity).ok,
          "the exact directory must also still be private");
  require(::chmod(current.c_str(), 0700) == 0, "restore private ownership mode");
  const auto result = remove("issue", replacement.identity);
  require(result.ok, result.error);
  require(!fs::exists(current) && fs::exists(retired / "original-data") && fixture.no_staging(),
          "only the exact private issue directory was removed");
  require(!remove("issue", replacement.identity).ok, "a missing target cannot satisfy an exact witness");
}

void check_resumable_directory() {
  Fixture fixture;
  const auto current = fixture.root / "media";
  const auto stage = fixture.root / "removal";
  const auto outside = fixture.base / "untouched";
  write(outside);
  const auto reserve = [](const fs::path &path) {
    require(::mkdir(path.c_str(), 0700) == 0, "reserve a private directory");
    auto observed = inspect_rooted_directory_utf8(path.native());
    require(observed.ok, observed.error);
    return observed.identity;
  };
  const auto remove = [&](const std::string &media, const std::string &reserved) {
    return remove_owned_rooted_directory_resumable_utf8(fixture.root.native(), fixture.identity,
        "media", media, "removal", reserved);
  };

  auto bound_media = reserve(current);
  auto bound_stage = reserve(stage);
  write(current / "take");
  require(!remove(bound_media, bound_media).ok && fs::exists(current / "take"), "an unrelated stage cannot move the target");
  auto result = remove(bound_media, bound_stage);
  require(result.ok && !fs::exists(current) && !fs::exists(stage), result.error);
  require(remove(bound_media, bound_stage).ok, "retries after complete removal succeed");

  bound_media = reserve(current);
  bound_stage = reserve(stage);
  fs::create_symlink(outside, current / "link");
  write(current / "partial");
  // A process could stop after detachment, or after deleting a child.
  const auto detached = stage / current.filename();
  fs::rename(current, detached);
  fs::remove(detached / "partial");
  const auto replacement = reserve(current);
  write(current / "replacement");
  require(!remove(replacement, bound_stage).ok && fs::exists(detached / "link"), "the detachment has an exact identity");
  result = remove(bound_media, bound_stage);
  require(result.ok && !fs::exists(stage), result.error);
  require(fs::is_regular_file(outside) && fs::is_regular_file(current / "replacement"),
          "completing the detached removal leaves outside links and replacement directories alone");
  require(!remove(bound_media, bound_stage).ok, "a replacement never inherits the old removal");
}

void check_guard_and_preflight() {
  Fixture fixture;
  const auto target = fixture.root / "deep";
  auto leaf = target;
  for (unsigned i = 0; i < 130; ++i) leaf /= "d";
  fs::create_directories(leaf);
  write(leaf / "retained");
  require(!fixture.remove("").ok && !fixture.remove(".").ok &&
          !fixture.remove("../deep").ok && !fixture.remove(target.native()).ok,
          "reject root, absolute and parent paths");
  require(!remove_verified_rooted_entry_utf8(fixture.root.native(), "0:0", "deep").ok,
          "refuse changed root identity");
  const auto result = fixture.remove("deep");
  require(!result.ok && result.error.find("depth exceeds") != std::string::npos, result.error);
  require(fs::is_regular_file(leaf / "retained") && fixture.no_staging(),
          "preflight failure restores the original tree intact");
}

void check_partial_removal() {
  Fixture fixture;
  const auto tree = fixture.root / "partial";
  fs::create_directories(tree / "a");
  fs::create_directories(tree / "b");
  write(tree / "a" / "file");
  write(tree / "b" / "file");
  auto listing = fs::directory_iterator(tree);
  const auto first = listing->path();
  const auto last = (++listing)->path();
  require(::chmod(last.c_str(), 0500) == 0, "prepare denied removal");
  const auto result = fixture.remove("partial");
  require(::chmod(last.c_str(), 0700) == 0, "restore fixture directory access");
  require(!result.ok && result.error.find("partially removed") != std::string::npos, result.error);
  require(!fs::exists(first) && fs::is_regular_file(last / "file") && fixture.no_staging(),
          "partial failure restores remaining data without hiding its effects");
}

int check_bind_mount() {
  Fixture fixture;
  const auto source = fixture.base / "outside";
  const auto tree = fixture.root / "tree";
  const auto destination = tree / "bind";
  fs::create_directory(source);
  fs::create_directories(destination);
  write(source / "outside-file");
  write(tree / "tree-file");
  if (::mount(source.c_str(), destination.c_str(), nullptr, MS_BIND, nullptr) != 0) {
    std::cerr << "bind mount unavailable in the test namespace: " << std::strerror(errno) << '\n';
    return 77;
  }
  struct Unmount {
    const fs::path &path;
    ~Unmount() { ::umount2(path.c_str(), MNT_DETACH); }
  } unmount{destination};
  struct stat from {}, via {};
  require(::stat(source.c_str(), &from) == 0 && ::stat(destination.c_str(), &via) == 0 &&
          from.st_dev == via.st_dev && from.st_ino == via.st_ino, "fixture mount is a same-device bind");

  for (const auto *relative : {"tree/bind", "tree/bind/outside-file", "tree"}) {
    const auto result = fixture.remove(relative);
    require(!result.ok && result.error.find("mount point") != std::string::npos, result.error);
    require(fs::is_regular_file(source / "outside-file") && fs::is_regular_file(tree / "tree-file") &&
            fixture.no_staging(), "same-device mount refusal preserves both trees");
  }
  std::cout << "Same-device bind-mount refusal passed\n";
  return 0;
}
} // namespace

int main(int argc, char **argv) {
  try {
    if (argc == 2 && std::string(argv[1]) == "--bind-mount") return check_bind_mount();
    if (argc != 1) return 2;
    check_recursive_and_links();
    check_owned_directory();
    check_resumable_directory();
    check_guard_and_preflight();
    if (::geteuid() != 0) check_partial_removal();
    std::cout << "Rooted recursive removal checks passed\n";
    return 0;
  } catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}

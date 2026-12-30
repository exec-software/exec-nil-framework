#include "rooted_file_stage.hpp"
#include "secure_file_io.hpp"
#include "secure_workspace_mutation.hpp"
#include "../common/content_digest.hpp"

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstdarg>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace fs = std::filesystem;
using ny::detail::RootedFileStageRegistry;
using ny::detail::RootedStageResult;

namespace {
int writes_until_full = -1;
int sync_until_failure = -1;
bool unnamed_unsupported = false;
enum class RemovalRace { none, before_detach, after_detach, after_unlink };
RemovalRace removal_race = RemovalRace::none;
fs::path racing_file;
int racing_writer = -1;
bool replace_on_publication = false;
std::string replacement_bytes;

struct FixtureDirectory {
  fs::path path;
  FixtureDirectory() {
    auto example = (fs::temp_directory_path() / "nil-file-stage-XXXXXX").string();
    auto *created = ::mkdtemp(example.data());
    if (!created) throw std::runtime_error("cannot create test staging directory");
    path = created;
  }
  ~FixtureDirectory() {
    std::error_code ignored;
    fs::remove_all(path, ignored);
  }
};

void check(bool condition, const char *reason) {
  if (!condition) throw std::runtime_error(reason);
}

std::int64_t expect(RootedStageResult result) {
  if (!result.ok) throw std::runtime_error(result.error);
  return result.value;
}

void reject(RootedStageResult result, const char *reason) {
  if (result.ok || result.error.find(reason) == std::string::npos)
    throw std::runtime_error(std::string("expected ") + reason + ", got " + result.error);
}

std::string bytes_at(const fs::path &path) {
  std::ifstream stream(path, std::ios::binary);
  return {std::istreambuf_iterator<char>(stream), std::istreambuf_iterator<char>()};
}

void write_private(const fs::path &path, const std::string &content) {
  std::ofstream stream(path, std::ios::binary);
  stream.write(content.data(), static_cast<std::streamsize>(content.size()));
  stream.close();
  check(static_cast<bool>(stream) && ::chmod(path.c_str(), 0600) == 0, "could not write the fixture");
}

void check_owned_digest(const fs::path &root, const std::string &identity) {
  RootedFileStageRegistry stages;
  const auto directory = root / "local-models";
  fs::create_directory(directory);
  check(::chmod(directory.c_str(), 0755) == 0, "could not create a readable model directory");
  const auto file = directory / "weights.gguf";
  const std::string content(1024 * 1024 + 29, 'z');
  write_private(file, content);
  check(::chmod(file.c_str(), 0644) == 0, "could not set ordinary read permissions");
  const auto open = [&] { return stages.open_owned_digest(root.native(), identity, "local-models/weights.gguf", content.size()); };
  const auto token = expect(open());
  const auto first = stages.owned_witness(token);
  check(first.ok && first.size_bytes == static_cast<std::int64_t>(content.size()) &&
        first.revision.size() == 64 && first.sha256.empty(), "published an incomplete digest");
  expect(stages.verify(token, 1024 * 1024));
  check(stages.owned_witness(token).sha256.empty(), "library accepted a partial digest");
  expect(stages.verify(token, 1024 * 1024));
  const auto hashed = stages.owned_witness(token);
  check(hashed.ok && hashed.revision == first.revision && hashed.sha256 == nil::detail::content_digest(content),
        "owned digest or revision is wrong");
  expect(stages.check_witness(token));
  reject(stages.publish_link(token, "local-models/alias.gguf"), "cannot publish an alias");
  reject(stages.unlink_file(token), "not opened for removal");
  check(!fs::exists(directory / "alias.gguf"), "a digest token published an alias");

  fs::rename(file, directory / "old.gguf");
  write_private(file, content);
  check(!stages.owned_witness(token).ok, "accepted a replaced file");
  expect(stages.close(token, false));
  const auto successor = expect(open());
  check(stages.owned_witness(successor).revision != first.revision, "same-byte replacement recycled a revision");
  expect(stages.close(successor, false));

  check(::chmod(file.c_str(), 0664) == 0, "could not simulate a shared writer");
  reject(open(), "not owner-controlled");
  check(::chmod(file.c_str(), 0644) == 0 && ::chmod(directory.c_str(), 0775) == 0, "could not simulate a writable parent");
  reject(open(), "owner-controlled directory tree");
  check(::chmod(directory.c_str(), 0755) == 0, "could not restore the fixture directory");
  fs::remove(file);
  fs::create_symlink("old.gguf", file);
  reject(open(), "cannot open an owner-controlled regular file");
}

void check_file_removal(const fs::path &root, const std::string &identity, const std::string &content) {
  RootedFileStageRegistry stages;
  const auto file = root / "remove.bin";
  write_private(file, content);
  auto open = [&] { return stages.open_removal(root.string(), identity, "remove.bin", content.size()); };

  const auto reader = expect(stages.open_reader(root.string(), identity, "remove.bin", content.size()));
  reject(stages.unlink_file(reader), "not opened for removal");
  expect(stages.close(expect(open()), false));
  check(bytes_at(file) == content, "cancelled removal changed the file");

  auto token = expect(open());
  const auto held = root / "held.bin";
  fs::rename(file, held);
  write_private(file, content);
  reject(stages.unlink_file(token), "file or directory changed");
  check(bytes_at(file) == content && bytes_at(held) == content, "removal unlinked a replacement");
  expect(stages.close(reader, false));

  token = expect(open());
  expect(stages.unlink_file(token));
  reject(stages.unlink_file(token), "stale or foreign");
  check(!fs::exists(file) && bytes_at(held) == content, "removal did not unlink exactly the opened file");

  fs::create_symlink(held.filename(), file);
  reject(open(), "cannot open a private regular published file");
  check(fs::is_symlink(file), "opening a link for removal changed the link");
  fs::remove(file);
  fs::create_directory(file);
  write_private(file / "keep.bin", content);
  reject(open(), "cannot open a private regular published file");
  check(bytes_at(file / "keep.bin") == content, "opening a directory for removal changed its contents");
}

void check_versioned_removal(const fs::path &root, const std::string &identity) {
  using ny::detail::capture_rooted_missing_revision_utf8;
  using ny::detail::read_verified_rooted_snapshot_utf8;
  using ny::detail::unlink_versioned_owned_rooted_file_utf8;

  const auto directory = root / "user-unit.d";
  fs::create_directory(directory);
  check(::chmod(directory.c_str(), 0755) == 0, "could not make a readable fixture directory");
  const auto file = directory / "settings.conf";
  const auto held = directory / "settings.conf.held";
  const auto relative = file.lexically_relative(root).native();
  const std::string original = "synthetic configuration\n";
  const auto digest = nil::detail::content_digest(original);
  const auto admission = [&] {
    auto snapshot = read_verified_rooted_snapshot_utf8(root.native(), identity, relative, 64, true, true);
    check(snapshot.ok && !snapshot.revision.empty(), "could not capture a versioned fixture");
    return snapshot.revision;
  };
  const auto remove = [&](const std::string &revision) {
    return unlink_versioned_owned_rooted_file_utf8(root.native(), identity, relative, digest, revision, 64);
  };
  const auto no_staging = [&] {
    return std::none_of(fs::directory_iterator(directory), fs::directory_iterator(), [](const auto &entry) {
      return entry.path().filename().native().rfind(".nil-remove-", 0) == 0;
    });
  };

  write_private(file, original);
  RootedFileStageRegistry stages;
  check(!stages.open_removal(root.native(), identity, relative, 64).ok,
        "existing private removal accepted a merely owner-controlled parent");
  check(::chmod(file.c_str(), 0644) == 0, "could not make the fixture readable");
  racing_file = file;
  auto revision = admission();
  removal_race = RemovalRace::before_detach;
  auto denied = remove(revision);
  check(removal_race == RemovalRace::none && denied.revision.empty() && !denied.error.empty(),
        "a renamed target was accepted");
  check(bytes_at(file) == "replacement\n" && bytes_at(held) == original && no_staging(),
        "a replacement or the held original was removed");
  fs::remove(file);
  fs::rename(held, file);

  racing_writer = ::open(file.c_str(), O_WRONLY | O_CLOEXEC);
  check(racing_writer >= 0, "could not retain an independent write descriptor");
  revision = admission();
  removal_race = RemovalRace::after_detach;
  denied = remove(revision);
  ::close(racing_writer);
  racing_writer = -1;
  check(removal_race == RemovalRace::none && denied.revision.empty() && !denied.error.empty(),
        "a write to the detached inode was accepted");
  check(bytes_at(file) == "X" + original.substr(1) && no_staging(),
        "the independently changed bytes were not restored");

  write_private(file, original);
  revision = admission();
  removal_race = RemovalRace::after_unlink;
  denied = remove(revision);
  check(removal_race == RemovalRace::none && denied.revision.empty() &&
        denied.error.find("absence could not be confirmed") != std::string::npos,
        "an immediate replacement was reported absent");
  check(bytes_at(file) == "replacement\n" && no_staging(), "post-unlink replacement was changed");

  write_private(file, original);
  revision = admission();
  sync_until_failure = 0;
  denied = remove(revision);
  check(denied.revision.empty() && denied.error.find("synchronization") != std::string::npos &&
        !fs::exists(file) && no_staging(), "an unlink without confirmed durability obtained a revision");

  write_private(file, original);
  auto removed = remove(admission());
  const auto missing = capture_rooted_missing_revision_utf8(root.native(), identity, relative);
  check(removed.error.empty() && !removed.revision.empty() && removed.revision == missing.revision &&
        !fs::exists(file) && no_staging(), "successful versioned removal did not observe a reusable absence");
}

void check_owned_publication(const fs::path &root, const std::string &identity) {
  using ny::detail::capture_owned_rooted_missing_revision_utf8;
  using ny::detail::create_versioned_owned_rooted_file_utf8;
  const std::string relative = "versioned-owned.conf";
  racing_file = root / relative;
  auto missing = capture_owned_rooted_missing_revision_utf8(root.native(), identity, relative);
  check(missing.error.empty() && !missing.revision.empty(), "could not record the owned destination absence");
  replacement_bytes = "synthetic equal publication bytes\n";
  const std::vector<char> bytes(replacement_bytes.begin(), replacement_bytes.end());
  replace_on_publication = true;
  auto published = create_versioned_owned_rooted_file_utf8(root.native(), identity, relative, missing.revision, bytes, 64);
  check(!replace_on_publication && published.revision.empty() &&
        published.error.find("generation could not be confirmed") != std::string::npos,
        "the exact witness accepted a same-byte replacement after publication");
  check(bytes_at(racing_file) == replacement_bytes &&
        bytes_at(racing_file.string() + ".held") == replacement_bytes, "publication changed a competing file");
}

void check_owned_replacement(const fs::path &root, const std::string &identity) {
  using ny::detail::read_verified_rooted_snapshot_utf8;
  using ny::detail::replace_rooted_snapshot_utf8;
  const std::string relative = "owned-replacement/config";
  const auto target = root / relative;
  fs::create_directory(target.parent_path());
  check(::chmod(target.parent_path().c_str(), 0755) == 0, "could not set directory test mode");
  const std::string initial = "old private synthetic config";
  const std::string updated = "new private synthetic config";
  write_private(target, initial);
  const auto read = [&] { return read_verified_rooted_snapshot_utf8(root.native(), identity, relative, 64, true); };
  const auto digest = [](const std::vector<char> &bytes) {
    nil::detail::sha256 hash;
    hash.update(bytes.data(), bytes.size());
    return hash.finish();
  };
  const std::vector<char> bytes(updated.begin(), updated.end());
  const auto replace = [&](const auto &snapshot) {
    return replace_rooted_snapshot_utf8(root.native(), relative, digest(snapshot.bytes),
        bytes, 64, identity, snapshot.revision, true);
  };
  const auto admitted = read();
  check(admitted.ok && ::chmod(target.c_str(), 0644) == 0, "could not exercise private ownership");
  check(!replace(read()).ok && bytes_at(target) == initial, "replacement accepted a non-private existing file");
  check(::chmod(target.c_str(), 0600) == 0 && ::chmod(target.parent_path().c_str(), 0775) == 0,
        "could not exercise a shared directory");
  check(!replace(read()).ok && bytes_at(target) == initial, "replacement accepted a group-writable directory");
  check(::chmod(target.parent_path().c_str(), 0755) == 0, "could not restore an owned parent");
  check(!replace(admitted).ok && bytes_at(target) == initial, "replacement accepted a stale generation");

  racing_file = target;
  replacement_bytes = updated;
  replace_on_publication = true;
  const auto raced = replace(read());
  check(!replace_on_publication && !raced.ok && raced.revision.empty() &&
        raced.error.find("generation could not be confirmed") != std::string::npos,
        "owned replacement issued a revision for a same-byte competing inode");
  check(bytes_at(target) == updated && bytes_at(target.string() + ".held") == updated,
        "the competing publication was overwritten");

  const auto prior = read();
  const auto replaced = replace(prior);
  const auto current = read();
  struct stat mode {};
  check(replaced.ok && current.ok && replaced.revision == current.revision && replaced.revision != prior.revision &&
        replaced.sha256 == digest(current.bytes) && ::stat(target.c_str(), &mode) == 0 && (mode.st_mode & 07777) == 0600,
        "owned replacement did not return the exact reusable private revision");
}

void check_stream_staging(const fs::path &root, const std::string &identity, const std::string &contents,
                         const std::string &digest) {
  RootedFileStageRegistry stages;
  const auto open = [&](const std::string &relative, std::int64_t limit) {
    return expect(stages.open_stream(root.string(), identity, relative, limit));
  };
  const auto descriptor_count = [] {
    return std::distance(fs::directory_iterator("/proc/self/fd"), fs::directory_iterator{});
  };
  const auto baseline = descriptor_count();
  unnamed_unsupported = true;
  reject(stages.open_stream(root.string(), identity, "unsupported.bin", contents.size()), "does not support unnamed");
  unnamed_unsupported = false;
  check(stages.empty() && descriptor_count() == baseline && !fs::exists(root / "unsupported.bin"),
        "an unsupported file stage leaked a descriptor or created a named file");

  const auto name = root / "stream.bin";
  auto token = open("stream.bin", contents.size());
  reject(stages.publish(token), "not sealed");
  reject(stages.reset(token), "cannot reset");
  reject(stages.publish_link(token, "alias.bin"), "cannot publish an alias");
  const std::string over_limit = contents + 'x';
  reject(stages.append(token, 0, over_limit.data(), over_limit.size()), "byte limit");
  check(expect(stages.size(token)) == 0 && !fs::exists(name), "over-limit append changed an empty stream");

  writes_until_full = 1;
  reject(stages.append(token, 0, contents.data(), contents.size()), "write failed");
  check(expect(stages.size(token)) == 2 && !fs::exists(name), "short write changed stream visibility or size");
  const auto window = stages.read_check(token, 0, 1);
  check(!window.ok && window.bytes.empty(), "a writable stream was exposed as a read-only file window");
  expect(stages.append(token, 2, contents.data() + 2, contents.size() - 2));
  reject(stages.append(token, contents.size(), "x", 1), "byte limit");
  sync_until_failure = 0;
  const auto failed = stages.seal_stream(token);
  check(!failed.ok && failed.error.find("cannot synchronize") != std::string::npos && !fs::exists(name),
        "failed seal became visible");
  reject(stages.publish(token), "not sealed");
  const auto sealed = stages.seal_stream(token);
  check(sealed.ok && sealed.size_bytes == static_cast<std::int64_t>(contents.size()) && sealed.sha256 == digest &&
        !fs::exists(name), "exact-limit seal did not retain the byte count and hash");
  reject(stages.append(token, sealed.size_bytes, nullptr, 0), "is sealed");
  sync_until_failure = 0;
  const auto repeated = stages.seal_stream(token);
  check(repeated.ok && repeated.sha256 == digest, "an existing seal was synchronized again or changed");
  reject(stages.publish(token), "publication durability uncertain");
  reject(stages.size(token), "stale or foreign");
  check(bytes_at(name) == contents && descriptor_count() == baseline, "publication did not retain the complete clip");

  token = open("stream.bin", 0);
  const auto empty = stages.seal_stream(token);
  check(empty.ok && empty.size_bytes == 0 && empty.sha256 == nil::detail::content_digest(""),
        "empty stream seal failed");
  reject(stages.publish(token), "already exists");
  expect(stages.close(token, true));
  check(bytes_at(name) == contents && descriptor_count() == baseline,
        "closing a collided stream changed the destination or leaked the descriptor");

  token = open("category/cancel.bin", contents.size());
  expect(stages.append(token, 0, contents.data(), contents.size()));
  check(stages.seal_stream(token).ok && !fs::exists(root / "category"), "sealing created a destination directory");
  expect(stages.close(token, false));
  check(expect(stages.size(open("category/teardown.bin", 9))) == 0 && descriptor_count() > baseline,
        "an unnamed stage should pin open descriptors while active");
  stages.clear();
  check(descriptor_count() == baseline && !fs::exists(root / "category"), "teardown leaked a stage or published data");

  fs::create_directory(root / "category");
  check(::chmod((root / "category").c_str(), 0700) == 0, "the staging ancestor must be owner-controlled");
  token = open("category/child/rename.bin", contents.size());
  fs::rename(root / "category", root / "other-category");
  fs::create_directory(root / "category");
  check(::chmod((root / "category").c_str(), 0700) == 0, "the replacement ancestor must be owner-controlled");
  reject(stages.append(token, 0, contents.data(), contents.size()), "file or directory changed");
  const auto invalid = stages.seal_stream(token);
  check(!invalid.ok && invalid.error.find("file or directory changed") != std::string::npos, "seal used a moved destination");
  expect(stages.close(token, true));
  check(fs::is_empty(root / "category") && fs::is_empty(root / "other-category"),
        "discard touched a replaced destination directory");

  token = open("category/new/clip.bin", contents.size());
  expect(stages.append(token, 0, contents.data(), contents.size()));
  check(stages.seal_stream(token).ok && !fs::exists(root / "category/new"), "a deferred parent appeared early");
  expect(stages.publish(token));
  check(bytes_at(root / "category/new/clip.bin") == contents && descriptor_count() == baseline,
        "publication failed to use the sealed inode with a deferred destination");
}
} // namespace

extern "C" ssize_t __real_pwrite(int, const void *, std::size_t, off_t);
extern "C" int __real_fsync(int);
extern "C" int __real_openat(int, const char *, int, ...);

extern "C" int __wrap_openat(int directory, const char *path, int flags, ...) {
  const bool unnamed = (flags & O_TMPFILE) == O_TMPFILE;
  if (unnamed && unnamed_unsupported) {
    errno = EOPNOTSUPP;
    return -1;
  }
  if (!unnamed && (flags & O_CREAT) == 0) return __real_openat(directory, path, flags);
  std::va_list arguments;
  va_start(arguments, flags);
  const auto mode = va_arg(arguments, mode_t);
  va_end(arguments);
  return __real_openat(directory, path, flags, mode);
}

extern "C" ssize_t __wrap_pwrite(int fd, const void *bytes, std::size_t count, off_t offset) {
  if (writes_until_full < 0) return __real_pwrite(fd, bytes, count, offset);
  if (writes_until_full-- > 0) return __real_pwrite(fd, bytes, std::min(count, std::size_t{2}), offset);
  errno = ENOSPC;
  return -1;
}

extern "C" int __wrap_fsync(int fd) {
  struct stat status {};
  if (replace_on_publication && ::fstat(fd, &status) == 0 && S_ISDIR(status.st_mode) && fs::exists(racing_file)) {
    replace_on_publication = false;
    fs::rename(racing_file, racing_file.string() + ".held");
    write_private(racing_file, replacement_bytes);
  }
  if (sync_until_failure < 0 || sync_until_failure-- > 0) return __real_fsync(fd);
  errno = EIO;
  return -1;
}

extern "C" int __real_mkdirat(int directory, const char *name, mode_t mode);
extern "C" int __wrap_mkdirat(int directory, const char *name, mode_t mode) {
  const auto result = __real_mkdirat(directory, name, mode);
  if (result == 0 && removal_race == RemovalRace::before_detach && std::string_view(name).rfind(".nil-remove-", 0) == 0) {
    removal_race = RemovalRace::none;
    fs::rename(racing_file, racing_file.string() + ".held");
    write_private(racing_file, "replacement\n");
  }
  return result;
}

extern "C" off_t __real_lseek(int descriptor, off_t offset, int whence);
extern "C" off_t __wrap_lseek(int descriptor, off_t offset, int whence) {
  if (removal_race == RemovalRace::after_detach) {
    removal_race = RemovalRace::none;
    check(::pwrite(racing_writer, "X", 1, 0) == 1, "could not change the held fixture");
  }
  return __real_lseek(descriptor, offset, whence);
}

extern "C" int __real_unlinkat(int directory, const char *name, int flags);
extern "C" int __wrap_unlinkat(int directory, const char *name, int flags) {
  const auto result = __real_unlinkat(directory, name, flags);
  if (result == 0 && flags == 0 && removal_race == RemovalRace::after_unlink && racing_file.filename() == name) {
    removal_race = RemovalRace::none;
    write_private(racing_file, "replacement\n");
  }
  return result;
}

int main() {
  try {
    FixtureDirectory scratch;
    const auto root = scratch.path / "root";
    fs::create_directory(root);
    check(::chmod(root.c_str(), 0700) == 0, "test root is not private");
    const auto admission = ny::detail::inspect_rooted_directory_utf8(root.string());
    check(admission.ok, "could not admit the test root");
    const std::string contents{"\0\x80\xff\x74\x61\x69\x6c\xc3\0", 9};
    const auto digest = nil::detail::content_digest(contents);
    check_stream_staging(root, admission.identity, contents, digest);
    check_owned_digest(root, admission.identity);
    check_file_removal(root, admission.identity, contents);
    check_versioned_removal(root, admission.identity);
    check_owned_publication(root, admission.identity);
    check_owned_replacement(root, admission.identity);
    const auto partial = root / "work.partial";
    const auto final = root / "output.bin";
    RootedFileStageRegistry stages;
    RootedFileStageRegistry another;
    const auto reader_file = root / "reader.bin";
    write_private(reader_file, contents);
    check(::chmod(reader_file.c_str(), 0400) == 0, "could not make the reader fixture read-only");
    reject(stages.open_reader(root.string(), admission.identity, "reader.bin", 8), "reader byte limit");
    const auto reader = expect(stages.open_reader(root.string(), admission.identity, "reader.bin", 9));
    check(expect(stages.size(reader)) == 9, "reader did not measure size");
    auto slice = stages.read_check(reader, 3, 4);
    check(slice.ok && std::string(slice.bytes.begin(), slice.bytes.end()) == contents.substr(3, 4),
          "reader returned the wrong byte slice");
    slice = stages.read_check(reader, 9, 1);
    check(slice.ok && slice.bytes.empty(), "reader did not report EOF");
    check(!stages.read_check(reader, 10, 1).ok, "reader allowed a window beyond EOF");
    reject(stages.append(reader, 9, "x", 1), "read-only");
    reject(stages.verify(reader, 1), "does not verify");
    reject(stages.finish_check(reader), "does not verify");
    reject(stages.publish_link(reader, "alias"), "does not verify");
    fs::rename(reader_file, root / "old-reader");
    write_private(reader_file, contents);
    check(!stages.read_check(reader, 0, 1).ok, "reader followed a replacement inode");
    reject(stages.close(reader, true), "read-only");
    check(bytes_at(reader_file) == contents, "discard touched the replacement");
    fs::create_hard_link(reader_file, root / "hard-reader");
    reject(stages.open_reader(root.string(), admission.identity, "reader.bin", 9), "is not private");
    fs::create_symlink(reader_file, root / "linked-reader");
    reject(stages.open_reader(root.string(), admission.identity, "linked-reader", 9), "cannot open");
    fs::remove(root / "hard-reader");
    const auto reopened = expect(stages.open_reader(root.string(), admission.identity, "reader.bin", 9));
    expect(stages.close(reopened, false));
    const auto open = [&] {
      return expect(stages.open(root.string(), admission.identity, "work.partial", "output.bin", contents.size(), digest));
    };

    auto token = open();
    reject(another.size(token), "stale or foreign");
    reject(another.open(root.string(), admission.identity, "work.partial", "other.bin", contents.size(), digest), "already in use");
    std::vector<char> oversized(ny::detail::maximum_rooted_stage_chunk + 1);
    reject(stages.append(token, 0, oversized.data(), oversized.size()), "chunk limit");
    reject(stages.append(token, 0, contents.data(), contents.size() + 1), "expected size");
    reject(stages.append(token, 1, contents.data(), contents.size()), "offset must match");
    check(expect(stages.size(token)) == 0, "invalid append changed the stage");
    writes_until_full = 1;
    reject(stages.append(token, 0, contents.data(), contents.size()), "write failed");
    check(!fs::exists(final) && bytes_at(partial) == contents.substr(0, 2), "short write was not preserved");
    check(expect(stages.size(token)) == 2, "short write was not reflected in the byte count");
    expect(stages.close(token, false));
    reject(stages.size(token), "stale or foreign");

    auto resumed = open();
    check(resumed != token, "staged file token was reused");
    check(expect(stages.verify(resumed, 1)) == 1, "prefix chunk was not bounded");
    reject(stages.append(resumed, 2, contents.data() + 2, contents.size() - 2), "offset must match");
    check(expect(stages.verify(resumed, 4)) == 2, "could not finish hashing the prefix");
    expect(stages.append(resumed, 2, contents.data() + 2, contents.size() - 2));
    sync_until_failure = 0;
    reject(stages.publish(resumed), "cannot synchronize the staged file");
    check(!fs::exists(final) && bytes_at(partial) == contents, "a sync failure published the file");
    sync_until_failure = 1;
    reject(stages.publish(resumed), "publication durability uncertain");
    check(bytes_at(final) == contents && !fs::exists(partial), "published inode was not preserved");
    reject(stages.size(resumed), "stale or foreign");

    const auto open_check = [&] {
      return expect(stages.open_check(root.string(), admission.identity, "output.bin", contents.size(), digest));
    };
    auto check_token = open_check();
    const auto window = stages.read_check(check_token, 1, 4);
    check(window.ok && std::string(window.bytes.begin(), window.bytes.end()) == contents.substr(1, 4),
          "published byte window did not retain binary data");
    const auto eof = stages.read_check(check_token, contents.size(), 1);
    check(eof.ok && eof.bytes.empty(), "EOF was not an empty byte window");
    const auto shared_reader = expect(another.open_check(root.string(), admission.identity, "output.bin", contents.size(), digest));
    expect(another.close(shared_reader, false));
    reject(stages.check_witness(check_token), "check is incomplete");
    reject(stages.finish_check(check_token), "check is incomplete");
    reject(stages.reset(check_token), "read-only verification");
    reject(stages.publish(check_token), "read-only verification");
    reject(stages.append(check_token, 0, contents.data(), contents.size()), "read-only verification");
    check(expect(stages.verify(check_token, 1024)) == static_cast<std::int64_t>(contents.size()), "published inode was not fully hashed");
    expect(stages.check_witness(check_token));
    expect(stages.check_witness(check_token));
    expect(stages.finish_check(check_token));
    reject(stages.check_witness(check_token), "stale or foreign");
    const auto displaced = root / "displaced-output";
    check_token = open_check();
    expect(stages.verify(check_token, 1024));
    fs::rename(final, displaced);
    write_private(final, std::string(contents.size(), 'x'));
    const auto replaced_window = stages.read_check(check_token, 0, 2);
    check(!replaced_window.ok && replaced_window.bytes.empty(), "published file window read a replacement inode");
    reject(stages.check_witness(check_token), "file or directory changed");
    reject(stages.finish_check(check_token), "file or directory changed");
    expect(stages.close(check_token, false));
    check(bytes_at(displaced) == contents && bytes_at(final) == std::string(contents.size(), 'x'), "read-only check modified either pathname");
    fs::remove(final);
    fs::rename(displaced, final);

    token = open();
    expect(stages.append(token, 0, contents.data(), contents.size()));
    reject(stages.publish(token), "destination already exists");
    check(bytes_at(partial) == contents && bytes_at(final) == contents, "collision changed the files");
    expect(stages.close(token, true));
    check(!fs::exists(partial) && bytes_at(final) == contents, "discard affected the destination");

    token = open();
    expect(stages.append(token, 0, contents.data(), contents.size()));
    write_private(partial, std::string(contents.size(), 'x'));
    fs::last_write_time(partial, fs::last_write_time(partial) - std::chrono::minutes(1));
    reject(stages.publish(token), "file or directory changed");
    expect(stages.close(token, true));
    check(!fs::exists(partial), "a modified staging inode could not be discarded");

    token = open();
    const auto moved = root / "moved.partial";
    fs::rename(partial, moved);
    write_private(partial, "replacement");
    reject(stages.close(token, true), "file or directory changed");
    check(bytes_at(partial) == "replacement" && fs::exists(moved), "discard touched a replacement inode");
    fs::remove(partial);

    token = open();
    const auto moved_root = scratch.path / "displaced-root";
    fs::rename(root, moved_root);
    fs::create_directory(root);
    reject(stages.append(token, 0, contents.data(), contents.size()), "file or directory changed");
    reject(stages.close(token, true), "file or directory changed");
    check(fs::file_size(moved_root / partial.filename()) == 0 && fs::is_empty(root), "changed root was modified");
    check(stages.empty(), "stale tokens retained stage handles");

    std::cout << "Rooted staged streams, short-write recovery, sync outcomes, and identity checks passed.\n";
    return 0;
  } catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return 1;
  }
}

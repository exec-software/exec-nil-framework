#include "secure_file_io.hpp"
#include "../../common/strict_json.hpp"
#if defined(__linux__)
#include "../../common/content_digest.hpp"
#endif

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <cstring>
#include <filesystem>
#include <limits>
#include <memory>
#include <new>
#include <optional>
#include <random>
#include <utility>

#ifndef _WIN32
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/file.h>
#include <sys/types.h>
#include <unistd.h>
#if defined(__linux__)
#include <dirent.h>
#include <sys/xattr.h>
#endif
#ifdef __ANDROID__
#include <linux/fs.h>
#include <sys/syscall.h>
#endif

// These flags are part of the security and liveness contract below. A POSIX
// target that does not expose them must not silently compile a weaker version
// of the API.
#if !defined(O_NOFOLLOW)
#error "Ny secure file I/O requires O_NOFOLLOW on POSIX"
#endif
#if !defined(O_NONBLOCK)
#error "Ny secure file I/O requires O_NONBLOCK on POSIX"
#endif
#if !defined(O_CLOEXEC)
#error "Ny secure file I/O requires O_CLOEXEC on POSIX"
#endif
#if !defined(AT_SYMLINK_NOFOLLOW)
#error "Ny secure file I/O requires AT_SYMLINK_NOFOLLOW on POSIX"
#endif
#if !defined(O_DIRECTORY)
#error "Ny secure file I/O requires O_DIRECTORY on POSIX"
#endif
#else
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <winternl.h>
#include "windows_private_entries.hpp"
#include "windows_durable_publication.hpp"
#endif

namespace ny::detail {

bool valid_file_path(const std::string &path) {
  return !path.empty() && path.find('\0') == std::string::npos;
}

bool valid_file_path(const std::filesystem::path &path) {
  const auto &native = path.native();
  return !native.empty() &&
         native.find(std::filesystem::path::value_type{}) == native.npos;
}

bool valid_file_path(const char *path) {
  return path != nullptr && valid_file_path(std::string(path));
}

namespace {

std::optional<std::filesystem::path>
path_from_utf8_string(const std::string &path) {
  if (!valid_file_path(path))
    return std::nullopt;
  try {
    // Reuse the strict scalar validator before any filesystem access; its
    // JSON-specific diagnostic is deliberately not exposed by the file API.
    nil::detail::valid_utf8(path);
#ifdef _WIN32
    if (path.size() > static_cast<std::size_t>(
                          (std::numeric_limits<int>::max)()))
      return std::nullopt;
    const int narrow_size = static_cast<int>(path.size());
    const int wide_size = MultiByteToWideChar(
        CP_UTF8, MB_ERR_INVALID_CHARS, path.data(), narrow_size, nullptr, 0);
    if (wide_size <= 0)
      return std::nullopt;
    std::wstring wide(static_cast<std::size_t>(wide_size), L'\0');
    if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path.data(),
                            narrow_size, wide.data(), wide_size) != wide_size)
      return std::nullopt;
    return std::filesystem::path(std::move(wide));
#else
    return std::filesystem::path(path);
#endif
  } catch (...) {
    return std::nullopt;
  }
}

std::optional<std::filesystem::path>
path_from_api_string(const std::string &path) {
  if (!valid_file_path(path))
    return std::nullopt;
  try {
#ifdef _WIN32
    // Preserve the old CreateFileA-facing API contract for existing narrow
    // callers while routing the actual operation through the wide API. New
    // Unicode-aware callers should pass std::filesystem::path directly.
    if (path.size() > static_cast<std::size_t>(
                          (std::numeric_limits<int>::max)()))
      return std::nullopt;
    const int narrow_size = static_cast<int>(path.size());
    const int wide_size = MultiByteToWideChar(
        CP_ACP, 0, path.data(), narrow_size, nullptr, 0);
    if (wide_size <= 0)
      return std::nullopt;
    std::wstring wide(static_cast<std::size_t>(wide_size), L'\0');
    if (MultiByteToWideChar(CP_ACP, 0, path.data(), narrow_size, wide.data(),
                            wide_size) != wide_size)
      return std::nullopt;
    return std::filesystem::path(std::move(wide));
#else
    return std::filesystem::path(path);
#endif
  } catch (...) {
    return std::nullopt;
  }
}

#ifndef _WIN32
// A trailing separator makes POSIX lstat/open resolve the preceding symlink
// as a directory before their no-follow rule applies. Keep a named final
// component for entry inspection and directory synchronization. A pathname
// consisting entirely of separators names the root and has no such symlink.
bool valid_directory_entry_operand(const std::filesystem::path &path) {
  const auto &native = path.native();
  return !native.empty() &&
         (native.back() != '/' || native.find_first_not_of('/') == native.npos);
}
#endif

constexpr std::uint64_t rooted_snapshot_maximum = 512ULL * 1024 * 1024;

std::optional<std::filesystem::path>
rooted_directory_from_utf8(const std::string &root) {
  auto path = path_from_utf8_string(root);
  // A trailing separator or '/.' would make O_NOFOLLOW / OPEN_REPARSE_POINT
  // inspect the directory reached through a root symlink instead of the link.
  // Remove only these trailing spellings, never resolve '..' or ancestors.
  while (path && (path->filename().empty() || path->filename() == ".")) {
    auto parent = path->parent_path();
    if (parent.empty() || parent == *path)
      break;
    *path = std::move(parent);
  }
  return path;
}

RootedFileSnapshot rooted_failure(const char *reason) {
  return {false, {}, 0, std::string("file.read_rooted_snapshot: ") + reason};
}

std::optional<std::vector<std::filesystem::path>>
rooted_components(const std::string &relative) {
  if (!path_from_utf8_string(relative) || relative.front() == '/' ||
      relative.find('\\') != std::string::npos ||
      relative.find(':') != std::string::npos)
    return std::nullopt;
  std::vector<std::filesystem::path> components;
  std::size_t start = 0;
  for (;;) {
    const auto slash = relative.find('/', start);
    const std::string component = relative.substr(start, slash - start);
    if (component.empty() || component == "." || component == "..")
      return std::nullopt;
    const auto native = path_from_utf8_string(component);
    if (!native)
      return std::nullopt;
    components.push_back(*native);
    if (slash == std::string::npos)
      return components;
    start = slash + 1;
  }
}

} // namespace

#ifndef _WIN32

namespace {

class UniqueFileDescriptor {
public:
  explicit UniqueFileDescriptor(int descriptor = -1) : descriptor_(descriptor) {}
  ~UniqueFileDescriptor() {
    if (descriptor_ >= 0)
      ::close(descriptor_);
  }
  UniqueFileDescriptor(const UniqueFileDescriptor &) = delete;
  UniqueFileDescriptor &operator=(const UniqueFileDescriptor &) = delete;
  UniqueFileDescriptor(UniqueFileDescriptor &&other) noexcept
      : descriptor_(other.release()) {}
  UniqueFileDescriptor &operator=(UniqueFileDescriptor &&other) noexcept {
    if (this != &other) {
      if (descriptor_ >= 0)
        ::close(descriptor_);
      descriptor_ = other.release();
    }
    return *this;
  }
  int get() const { return descriptor_; }
  int release() {
    const int descriptor = descriptor_;
    descriptor_ = -1;
    return descriptor;
  }

private:
  int descriptor_;
};

bool same_regular_file_snapshot(const struct stat &before,
                                const struct stat &after) {
  if (before.st_dev != after.st_dev || before.st_ino != after.st_ino ||
      before.st_size != after.st_size || before.st_mtime != after.st_mtime ||
      before.st_ctime != after.st_ctime)
    return false;
#if defined(__APPLE__)
  return before.st_mtimespec.tv_nsec == after.st_mtimespec.tv_nsec &&
         before.st_ctimespec.tv_nsec == after.st_ctimespec.tv_nsec;
#elif defined(__linux__) || defined(__FreeBSD__) || defined(__NetBSD__) ||      \
    defined(__OpenBSD__)
  return before.st_mtim.tv_nsec == after.st_mtim.tv_nsec &&
         before.st_ctim.tv_nsec == after.st_ctim.tv_nsec;
#else
  return true;
#endif
}

std::optional<std::int64_t> modification_milliseconds(const struct stat &entry) {
#if defined(__APPLE__)
  const auto seconds = entry.st_mtimespec.tv_sec;
  const auto nanos = entry.st_mtimespec.tv_nsec;
#else
  const auto seconds = entry.st_mtim.tv_sec;
  const auto nanos = entry.st_mtim.tv_nsec;
#endif
  if (seconds < (std::numeric_limits<std::int64_t>::min)() / 1000 ||
      seconds > (std::numeric_limits<std::int64_t>::max)() / 1000 ||
      nanos < 0 || nanos >= 1000000000)
    return std::nullopt;
  const auto millis = static_cast<std::int64_t>(seconds) * 1000;
  const auto fraction = static_cast<std::int64_t>(nanos) / 1000000;
  if (millis > (std::numeric_limits<std::int64_t>::max)() - fraction)
    return std::nullopt;

  return millis + fraction;
}

RootedFileSnapshot read_open_rooted_snapshot(int input, std::uint64_t maximum_bytes) {
  struct stat before {};
  if (::fstat(input, &before) != 0 || !S_ISREG(before.st_mode))
    return rooted_failure("input is not a regular file");
  if (before.st_size < 0 || static_cast<std::uint64_t>(before.st_size) > maximum_bytes)
    return rooted_failure("input exceeds maximum_bytes");
  const auto modified = modification_milliseconds(before);
  if (!modified) return rooted_failure("invalid modification timestamp");

  std::vector<char> bytes;
  try {
    bytes.resize(static_cast<std::size_t>(before.st_size));
  } catch (const std::bad_alloc &) {
    return rooted_failure("cannot allocate snapshot");
  }
  std::size_t offset = 0;
  while (offset < bytes.size()) {
    const ssize_t count = ::read(input, bytes.data() + offset, bytes.size() - offset);
    if (count < 0 && errno == EINTR)
      continue;
    if (count <= 0)
      return rooted_failure("input changed or read failed");
    offset += static_cast<std::size_t>(count);
  }
  char extra = 0;
  ssize_t count = -1;
  do {
    count = ::read(input, &extra, 1);
  } while (count < 0 && errno == EINTR);
  struct stat after {};
  if (count != 0 || ::fstat(input, &after) != 0 ||
      !S_ISREG(after.st_mode) || !same_regular_file_snapshot(before, after))
    return rooted_failure("input changed or read failed");
  return {true, std::move(bytes), *modified, {}};
}

std::string atomic_temporary_name() {
  static std::atomic<std::uint64_t> sequence{0};
  static std::random_device entropy;
  const std::uint64_t random_bits =
      (static_cast<std::uint64_t>(entropy()) << 32U) ^ entropy();
  return ".ny-write-" + std::to_string(static_cast<unsigned long>(::getpid())) +
         "-" + std::to_string(random_bits) + "-" +
         std::to_string(sequence.fetch_add(1, std::memory_order_relaxed));
}

} // namespace

BoundedFileRead read_regular_file_bounded(const std::filesystem::path &path,
                                          std::uint64_t maximum_bytes) {
  if (!valid_file_path(path))
    return {false, {}, "file.read_regular_bytes: invalid path"};

  // Opening a FIFO for reading can otherwise block before fstat can reject it.
  const int flags = O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW;
  UniqueFileDescriptor input(::open(path.c_str(), flags));
  if (input.get() < 0)
    return {false, {},
            "file.read_regular_bytes: cannot open a no-follow regular file"};

  struct stat before {};
  if (::fstat(input.get(), &before) != 0 || !S_ISREG(before.st_mode))
    return {false, {},
            "file.read_regular_bytes: input is not a regular file"};
  if (before.st_size < 0 ||
      static_cast<std::uint64_t>(before.st_size) > maximum_bytes)
    return {false, {},
            "file.read_regular_bytes: input exceeds maximum_bytes"};

  std::vector<char> bytes(static_cast<std::size_t>(before.st_size));
  std::size_t offset = 0;
  while (offset < bytes.size()) {
    const ssize_t count =
        ::read(input.get(), bytes.data() + offset, bytes.size() - offset);
    if (count < 0 && errno == EINTR)
      continue;
    if (count <= 0)
      return {false, {},
              count == 0
                  ? "file.read_regular_bytes: input changed while reading"
                  : "file.read_regular_bytes: input read failed"};
    offset += static_cast<std::size_t>(count);
  }

  char extra = 0;
  ssize_t extra_count = -1;
  do {
    extra_count = ::read(input.get(), &extra, 1);
  } while (extra_count < 0 && errno == EINTR);
  if (extra_count != 0)
    return {false, {},
            extra_count > 0
                ? "file.read_regular_bytes: input changed while reading"
                : "file.read_regular_bytes: input read failed"};

  struct stat after {};
  if (::fstat(input.get(), &after) != 0 || !S_ISREG(after.st_mode) ||
      !same_regular_file_snapshot(before, after))
    return {false, {},
            "file.read_regular_bytes: input changed while reading"};
  return {true, std::move(bytes), {}};
}

RootedFileSnapshot read_rooted_file_snapshot_utf8(const std::string &root,
                                                 const std::string &relative,
                                                 std::uint64_t maximum_bytes) {
  if (maximum_bytes > rooted_snapshot_maximum)
    return rooted_failure("invalid maximum_bytes");
  const auto native_root = rooted_directory_from_utf8(root);
  const auto components = rooted_components(relative);
  if (!native_root || !components)
    return rooted_failure("invalid path");

  const int directory_flags = O_RDONLY | O_CLOEXEC | O_DIRECTORY | O_NOFOLLOW;
  UniqueFileDescriptor directory(::open(native_root->c_str(), directory_flags));
  if (directory.get() < 0)
    return rooted_failure("cannot open root directory");
  for (std::size_t index = 0; index + 1 < components->size(); ++index) {
    UniqueFileDescriptor child(::openat(directory.get(), (*components)[index].c_str(),
                                        directory_flags));
    if (child.get() < 0)
      return rooted_failure("cannot open descendant directory");
    directory = std::move(child);
  }
  UniqueFileDescriptor input(::openat(
      directory.get(), components->back().c_str(),
      O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW));
  if (input.get() < 0)
    return rooted_failure("cannot open regular file");

  return read_open_rooted_snapshot(input.get(), maximum_bytes);
}

static AtomicFileWrite write_file_atomic_posix(const std::filesystem::path &path,
                                               const std::vector<char> &bytes,
                                               bool replace, bool durable) {
  const std::string operation = durable ? "file.write_bytes_durable"
                                        : "file.write_bytes_atomic";
  const auto failure = [&](const char *reason) {
    return AtomicFileWrite{false, operation + ": " + reason};
  };
  if (!valid_file_path(path))
    return failure("invalid destination path");
  const std::filesystem::path destination = path;
  const std::filesystem::path filename = destination.filename();
  if (filename.empty() || filename == "." || filename == "..")
    return failure("invalid destination path");
  std::filesystem::path parent = destination.parent_path();
  if (parent.empty())
    parent = ".";

  const int directory_flags = O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_DIRECTORY;
  UniqueFileDescriptor directory(::open(parent.c_str(), directory_flags));
  if (directory.get() < 0)
    return failure("cannot open destination directory");

  if (replace) {
    struct stat destination_status {};
    if (::fstatat(directory.get(), filename.c_str(), &destination_status,
                  AT_SYMLINK_NOFOLLOW) == 0) {
      if (!S_ISREG(destination_status.st_mode))
        return failure("destination is not a regular file");
    } else if (errno != ENOENT) {
      return failure("cannot inspect destination");
    }
  }

  std::string temporary_name;
  UniqueFileDescriptor temporary;
  for (int attempt = 0; attempt < 128; ++attempt) {
    temporary_name = atomic_temporary_name();
    // Publication deliberately uses this fresh private inode even when it
    // replaces an existing file; metadata from the old inode is not copied.
    const int temporary_flags =
        O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW;
    const int descriptor = ::openat(directory.get(), temporary_name.c_str(),
                                    temporary_flags, 0600);
    if (descriptor >= 0) {
      temporary = UniqueFileDescriptor(descriptor);
      break;
    }
    if (errno != EEXIST)
      return failure("cannot create staging file");
  }
  if (temporary.get() < 0)
    return failure("cannot create staging file");

  // openat's creation mode is filtered through the caller's umask. Enforce the
  // API's exact private-inode contract before any content becomes observable.
  int chmod_status = -1;
  do {
    chmod_status = ::fchmod(temporary.get(), S_IRUSR | S_IWUSR);
  } while (chmod_status != 0 && errno == EINTR);
  if (chmod_status != 0) {
    ::unlinkat(directory.get(), temporary_name.c_str(), 0);
    return failure("cannot secure staging file");
  }

  // Cleanup is best effort. In particular, publication cannot be safely
  // reported as failed or rolled back after linkat has made the destination
  // visible, so a rare unlink failure can leave the private staging name.
  auto discard_temporary = [&]() {
    if (!temporary_name.empty())
      ::unlinkat(directory.get(), temporary_name.c_str(), 0);
  };
  std::size_t offset = 0;
  while (offset < bytes.size()) {
    const ssize_t count = ::write(temporary.get(), bytes.data() + offset,
                                  bytes.size() - offset);
    if (count < 0 && errno == EINTR)
      continue;
    if (count <= 0) {
      discard_temporary();
      return failure("staging write failed");
    }
    offset += static_cast<std::size_t>(count);
  }
  int flush_status = -1;
  do {
    flush_status = ::fsync(temporary.get());
  } while (durable && flush_status != 0 && errno == EINTR);
  if (flush_status != 0) {
    discard_temporary();
    return failure("staging flush failed");
  }
  const int temporary_descriptor = temporary.release();
  if (::close(temporary_descriptor) != 0) {
    discard_temporary();
    return failure("staging close failed");
  }

  const auto finish_publication = [&]() -> AtomicFileWrite {
    if (durable) {
      int status = -1;
      do {
        status = ::fsync(directory.get());
      } while (status != 0 && errno == EINTR);
      // The new inode is already visible. Never undo publication or imply that
      // the previous destination survived an uncertain durability barrier.
      if (status != 0)
        return failure("publication durability uncertain");
    }
    return {true, {}};
  };

  if (!replace) {
#ifdef __ANDROID__
    // Android app storage can forbid hard links. Move the staging entry
    // atomically instead, keeping the kernel's no-replace guarantee. The
    // API 29 NDK has the syscall number but no libc renameat2 wrapper.
    if (::syscall(SYS_renameat2, directory.get(), temporary_name.c_str(),
                  directory.get(), filename.c_str(), RENAME_NOREPLACE) != 0) {
#else
    // linkat is an atomic no-clobber publication: every existing directory
    // entry, including a dangling symlink, makes it fail with EEXIST.
    if (::linkat(directory.get(), temporary_name.c_str(), directory.get(),
                 filename.c_str(), 0) != 0) {
#endif
      const int publish_error = errno;
      discard_temporary();
      return failure(publish_error == EEXIST ? "destination already exists"
                                            : "cannot publish staging file");
    }
#ifndef __ANDROID__
    discard_temporary(); // A successful rename already consumed the staging entry.
#endif
    return finish_publication();
  }

  // renameat replaces the destination directory entry; it never follows a
  // symlink that may be introduced after the no-follow preflight above.
  if (::renameat(directory.get(), temporary_name.c_str(), directory.get(),
                 filename.c_str()) != 0) {
    discard_temporary();
    return failure("cannot publish staging file");
  }
  return finish_publication();
}

AtomicFileWrite write_file_atomic(const std::filesystem::path &path,
                                  const std::vector<char> &bytes,
                                  bool replace) {
  return write_file_atomic_posix(path, bytes, replace, false);
}

#else

namespace {

class UniqueWindowsHandle {
public:
  explicit UniqueWindowsHandle(HANDLE handle = INVALID_HANDLE_VALUE)
      : handle_(handle) {}
  ~UniqueWindowsHandle() {
    if (handle_ != INVALID_HANDLE_VALUE)
      CloseHandle(handle_);
  }
  UniqueWindowsHandle(const UniqueWindowsHandle &) = delete;
  UniqueWindowsHandle &operator=(const UniqueWindowsHandle &) = delete;
  UniqueWindowsHandle(UniqueWindowsHandle &&other) noexcept
      : handle_(other.release()) {}
  UniqueWindowsHandle &operator=(UniqueWindowsHandle &&other) noexcept {
    if (this != &other) {
      if (handle_ != INVALID_HANDLE_VALUE)
        CloseHandle(handle_);
      handle_ = other.release();
    }
    return *this;
  }
  HANDLE get() const { return handle_; }
  HANDLE release() {
    const HANDLE handle = handle_;
    handle_ = INVALID_HANDLE_VALUE;
    return handle;
  }

private:
  HANDLE handle_;
};

bool same_regular_file_snapshot(const BY_HANDLE_FILE_INFORMATION &before,
                                const BY_HANDLE_FILE_INFORMATION &after) {
  return before.dwVolumeSerialNumber == after.dwVolumeSerialNumber &&
         before.nFileIndexHigh == after.nFileIndexHigh &&
         before.nFileIndexLow == after.nFileIndexLow &&
         before.nFileSizeHigh == after.nFileSizeHigh &&
         before.nFileSizeLow == after.nFileSizeLow &&
         CompareFileTime(&before.ftLastWriteTime, &after.ftLastWriteTime) == 0;
}

std::filesystem::path
atomic_temporary_path(const std::filesystem::path &parent) {
  static std::atomic<std::uint64_t> sequence{0};
  static std::random_device entropy;
  const std::uint64_t random_bits =
      (static_cast<std::uint64_t>(entropy()) << 32U) ^ entropy();
  const std::string name =
      ".ny-write-" + std::to_string(GetCurrentProcessId()) + "-" +
      std::to_string(random_bits) + "-" +
      std::to_string(sequence.fetch_add(1, std::memory_order_relaxed));
  return parent / name;
}

} // namespace

BoundedFileRead read_regular_file_bounded(const std::filesystem::path &path,
                                          std::uint64_t maximum_bytes) {
  if (!valid_file_path(path))
    return {false, {}, "file.read_regular_bytes: invalid path"};

  UniqueWindowsHandle input(CreateFileW(
      path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING,
      FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr));
  if (input.get() == INVALID_HANDLE_VALUE)
    return {false, {},
            "file.read_regular_bytes: cannot open a no-follow regular file"};

  BY_HANDLE_FILE_INFORMATION before {};
  if (GetFileType(input.get()) != FILE_TYPE_DISK ||
      !GetFileInformationByHandle(input.get(), &before) ||
      (before.dwFileAttributes &
       (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0)
    return {false, {},
            "file.read_regular_bytes: input is not a regular file"};
  const std::uint64_t size =
      (static_cast<std::uint64_t>(before.nFileSizeHigh) << 32U) |
      before.nFileSizeLow;
  if (size > maximum_bytes)
    return {false, {},
            "file.read_regular_bytes: input exceeds maximum_bytes"};

  std::vector<char> bytes(static_cast<std::size_t>(size));
  std::size_t offset = 0;
  while (offset < bytes.size()) {
    DWORD count = 0;
    const DWORD requested = static_cast<DWORD>(std::min<std::size_t>(
        bytes.size() - offset, (std::numeric_limits<DWORD>::max)()));
    if (!ReadFile(input.get(), bytes.data() + offset, requested, &count,
                  nullptr) || count == 0)
      return {false, {},
              "file.read_regular_bytes: input changed while reading"};
    offset += count;
  }
  char extra = 0;
  DWORD extra_count = 0;
  if (!ReadFile(input.get(), &extra, 1, &extra_count, nullptr))
    return {false, {}, "file.read_regular_bytes: input read failed"};

  BY_HANDLE_FILE_INFORMATION after {};
  if (extra_count != 0 || !GetFileInformationByHandle(input.get(), &after) ||
      !same_regular_file_snapshot(before, after))
    return {false, {},
            "file.read_regular_bytes: input changed while reading"};
  return {true, std::move(bytes), {}};
}

namespace {

using RootedNtCreateFile = NTSTATUS (NTAPI *)(
    PHANDLE, ACCESS_MASK, POBJECT_ATTRIBUTES, PIO_STATUS_BLOCK, PLARGE_INTEGER,
    ULONG, ULONG, ULONG, ULONG, PVOID, ULONG);

RootedNtCreateFile rooted_nt_create_file() {
  static const auto function = []() -> RootedNtCreateFile {
    const HMODULE module = GetModuleHandleW(L"ntdll.dll");
    const FARPROC symbol = module ? GetProcAddress(module, "NtCreateFile") : nullptr;
    RootedNtCreateFile function = nullptr;
    static_assert(sizeof(function) == sizeof(symbol), "Windows function pointer size");
    std::memcpy(&function, &symbol, sizeof(function));
    return function;
  }();
  return function;
}

UniqueWindowsHandle open_rooted_child(HANDLE directory,
                                      const std::filesystem::path &component,
                                      bool is_directory) {
  const auto create = rooted_nt_create_file();
  const auto &name = component.native();
  if (!create || name.empty() || name.size() > 32767)
    return UniqueWindowsHandle();
  UNICODE_STRING string {};
  string.Buffer = const_cast<wchar_t *>(name.data());
  string.Length = static_cast<USHORT>(name.size() * sizeof(wchar_t));
  string.MaximumLength = string.Length;
  OBJECT_ATTRIBUTES attributes {};
  attributes.Length = sizeof(attributes);
  attributes.RootDirectory = directory;
  attributes.ObjectName = &string;
  attributes.Attributes = 0x40; // OBJ_CASE_INSENSITIVE; do not inherit handles.
  IO_STATUS_BLOCK io {};
  HANDLE child = INVALID_HANDLE_VALUE;
  constexpr ULONG open_existing = 1; // FILE_OPEN
  constexpr ULONG open_reparse = 0x00200000; // FILE_OPEN_REPARSE_POINT
  constexpr ULONG synchronous = 0x20; // FILE_SYNCHRONOUS_IO_NONALERT
  constexpr ULONG directory_only = 1; // FILE_DIRECTORY_FILE
  constexpr ULONG non_directory_only = 0x40; // FILE_NON_DIRECTORY_FILE
  const ULONG sharing = is_directory
      ? FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE : FILE_SHARE_READ;
  const NTSTATUS status = create(
      &child, GENERIC_READ | SYNCHRONIZE, &attributes, &io, nullptr, 0,
      sharing, open_existing,
      open_reparse | synchronous | (is_directory ? directory_only : non_directory_only),
      nullptr, 0);
  if (status != 0 || io.Status != 0 || io.Information != 1 ||
      child == nullptr || child == INVALID_HANDLE_VALUE) {
    if (child != nullptr && child != INVALID_HANDLE_VALUE)
      CloseHandle(child);
    return UniqueWindowsHandle();
  }
  UniqueWindowsHandle held(child);
  BY_HANDLE_FILE_INFORMATION information {};
  if (GetFileType(held.get()) != FILE_TYPE_DISK ||
      !GetFileInformationByHandle(held.get(), &information) ||
      (information.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0 ||
      ((information.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) != is_directory)
    return UniqueWindowsHandle();
  return held;
}

} // namespace

RootedFileSnapshot read_rooted_file_snapshot_utf8(const std::string &root,
                                                 const std::string &relative,
                                                 std::uint64_t maximum_bytes) {
  if (maximum_bytes > rooted_snapshot_maximum)
    return rooted_failure("invalid maximum_bytes");
  const auto native_root = rooted_directory_from_utf8(root);
  const auto components = rooted_components(relative);
  if (!native_root || !components)
    return rooted_failure("invalid path");
  UniqueWindowsHandle directory(CreateFileW(
      native_root->c_str(), GENERIC_READ,
      FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING,
      FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, nullptr));
  BY_HANDLE_FILE_INFORMATION root_information {};
  if (directory.get() == INVALID_HANDLE_VALUE ||
      GetFileType(directory.get()) != FILE_TYPE_DISK ||
      !GetFileInformationByHandle(directory.get(), &root_information) ||
      (root_information.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0 ||
      (root_information.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) == 0)
    return rooted_failure("cannot open root directory");
  for (std::size_t index = 0; index + 1 < components->size(); ++index) {
    auto child = open_rooted_child(directory.get(), (*components)[index], true);
    if (child.get() == INVALID_HANDLE_VALUE)
      return rooted_failure("cannot open descendant directory");
    directory = std::move(child);
  }
  auto input = open_rooted_child(directory.get(), components->back(), false);
  if (input.get() == INVALID_HANDLE_VALUE)
    return rooted_failure("cannot open regular file");
  BY_HANDLE_FILE_INFORMATION before {};
  if (!GetFileInformationByHandle(input.get(), &before))
    return rooted_failure("cannot inspect regular file");
  const std::uint64_t size = (static_cast<std::uint64_t>(before.nFileSizeHigh) << 32U) |
                             before.nFileSizeLow;
  if (size > maximum_bytes)
    return rooted_failure("input exceeds maximum_bytes");
  const std::uint64_t ticks = (static_cast<std::uint64_t>(before.ftLastWriteTime.dwHighDateTime) << 32U) |
                              before.ftLastWriteTime.dwLowDateTime;
  // Divide before converting: even the largest FILETIME quotient fits i64.
  const std::int64_t modified = static_cast<std::int64_t>(ticks / 10000) - 11644473600000LL;
  std::vector<char> bytes;
  try {
    bytes.resize(static_cast<std::size_t>(size));
  } catch (const std::bad_alloc &) {
    return rooted_failure("cannot allocate snapshot");
  }
  std::size_t offset = 0;
  while (offset < bytes.size()) {
    const DWORD requested = static_cast<DWORD>(std::min<std::size_t>(
        bytes.size() - offset, (std::numeric_limits<DWORD>::max)()));
    DWORD count = 0;
    if (!ReadFile(input.get(), bytes.data() + offset, requested, &count, nullptr) ||
        count == 0 || count > requested)
      return rooted_failure("input changed or read failed");
    offset += count;
  }
  char extra = 0;
  DWORD count = 0;
  BY_HANDLE_FILE_INFORMATION after {};
  if (!ReadFile(input.get(), &extra, 1, &count, nullptr) || count != 0 ||
      !GetFileInformationByHandle(input.get(), &after) ||
      !same_regular_file_snapshot(before, after))
    return rooted_failure("input changed or read failed");
  return {true, std::move(bytes), modified, {}};
}

AtomicFileWrite write_file_atomic(const std::filesystem::path &path,
                                  const std::vector<char> &bytes,
                                  bool replace) {
  if (!valid_file_path(path))
    return {false, "file.write_bytes_atomic: invalid destination path"};
  const std::filesystem::path destination = path;
  if (destination.filename().empty() || destination.filename() == "." ||
      destination.filename() == "..")
    return {false, "file.write_bytes_atomic: invalid destination path"};
  std::filesystem::path parent = destination.parent_path();
  if (parent.empty())
    parent = ".";

  if (replace) {
    const DWORD attributes = GetFileAttributesW(path.c_str());
    if (attributes != INVALID_FILE_ATTRIBUTES) {
      if ((attributes &
           (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) != 0)
        return {false,
                "file.write_bytes_atomic: destination is not a regular file"};
    } else {
      const DWORD status = GetLastError();
      if (status != ERROR_FILE_NOT_FOUND && status != ERROR_PATH_NOT_FOUND)
        return {false,
                "file.write_bytes_atomic: cannot inspect destination"};
    }
  }

  std::filesystem::path temporary_path;
  UniqueWindowsHandle temporary;
  for (int attempt = 0; attempt < 128; ++attempt) {
    temporary_path = atomic_temporary_path(parent);
    const HANDLE handle = CreateFileW(
        temporary_path.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
        FILE_ATTRIBUTE_TEMPORARY | FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (handle != INVALID_HANDLE_VALUE) {
      temporary = UniqueWindowsHandle(handle);
      break;
    }
    const DWORD create_error = GetLastError();
    if (create_error != ERROR_FILE_EXISTS &&
        create_error != ERROR_ALREADY_EXISTS)
      return {false,
              "file.write_bytes_atomic: cannot create staging file"};
  }
  if (temporary.get() == INVALID_HANDLE_VALUE)
    return {false, "file.write_bytes_atomic: cannot create staging file"};

  // Cleanup is best effort. A sharing or host I/O failure can leave the named
  // staging artifact behind; it does not change publication's result.
  auto discard_temporary = [&]() {
    if (!temporary_path.empty())
      DeleteFileW(temporary_path.c_str());
  };
  std::size_t offset = 0;
  while (offset < bytes.size()) {
    DWORD count = 0;
    const DWORD requested = static_cast<DWORD>(std::min<std::size_t>(
        bytes.size() - offset, (std::numeric_limits<DWORD>::max)()));
    if (!WriteFile(temporary.get(), bytes.data() + offset, requested, &count,
                   nullptr) || count == 0) {
      const HANDLE failed = temporary.release();
      CloseHandle(failed);
      discard_temporary();
      return {false, "file.write_bytes_atomic: staging write failed"};
    }
    offset += count;
  }
  if (!FlushFileBuffers(temporary.get())) {
    const HANDLE failed = temporary.release();
    CloseHandle(failed);
    discard_temporary();
    return {false, "file.write_bytes_atomic: staging flush failed"};
  }
  const HANDLE staged = temporary.release();
  if (!CloseHandle(staged)) {
    discard_temporary();
    return {false, "file.write_bytes_atomic: staging close failed"};
  }

  const DWORD move_flags =
      MOVEFILE_WRITE_THROUGH | (replace ? MOVEFILE_REPLACE_EXISTING : 0);
  if (!MoveFileExW(temporary_path.c_str(), path.c_str(), move_flags)) {
    const DWORD publish_error = GetLastError();
    discard_temporary();
    return {false,
            !replace && (publish_error == ERROR_FILE_EXISTS ||
                         publish_error == ERROR_ALREADY_EXISTS)
                ? "file.write_bytes_atomic: destination already exists"
                : "file.write_bytes_atomic: cannot publish staging file"};
  }
  return {true, {}};
}

#endif

BoundedFileRead read_regular_file_bounded_utf8(const std::string &path,
                                              std::uint64_t maximum_bytes) {
  const auto native_path = path_from_utf8_string(path);
  if (!native_path)
    return {false, {}, "file.read_regular_bytes: invalid path"};
  return read_regular_file_bounded(*native_path, maximum_bytes);
}

#if defined(__linux__)
namespace {

constexpr int workspace_directory_flags = O_RDONLY | O_CLOEXEC | O_DIRECTORY | O_NOFOLLOW;
constexpr std::size_t maximum_workspace_path = 4096;
constexpr std::uint64_t maximum_workspace_entries = 10000;
constexpr std::uint64_t maximum_directory_scan = 65536;

std::string directory_identity(const struct stat &entry) {
  return std::to_string(static_cast<std::uintmax_t>(entry.st_dev)) + ":" +
         std::to_string(static_cast<std::uintmax_t>(entry.st_ino));
}

bool same_inode(const struct stat &left, const struct stat &right) {
  return left.st_dev == right.st_dev && left.st_ino == right.st_ino;
}

std::string proc_descriptor(int fd) {
  return "/proc/self/fd/" + std::to_string(fd);
}

UniqueFileDescriptor open_workspace_root(const std::string &root, const std::string &identity,
                                         const char *&reason) {
  if (root.size() > maximum_workspace_path || identity.size() > 64) {
    reason = "invalid absolute root directory";
    return UniqueFileDescriptor{};
  }
  const auto native = rooted_directory_from_utf8(root);
  if (!native || !native->is_absolute()) {
    reason = "invalid absolute root directory";
    return UniqueFileDescriptor{};
  }
  UniqueFileDescriptor selected(::open(native->c_str(), workspace_directory_flags));
  struct stat entry {};
  if (selected.get() < 0 || ::fstat(selected.get(), &entry) != 0 || !S_ISDIR(entry.st_mode)) {
    reason = "cannot open root directory";
    return UniqueFileDescriptor{};
  }
  if (!identity.empty() && identity != directory_identity(entry)) {
    reason = "root identity changed";
    return UniqueFileDescriptor{};
  }
  return selected;
}

UniqueFileDescriptor walk_directory(int root, const std::vector<std::filesystem::path> &components,
                                     std::size_t count) {
  // Each lookup is anchored to the currently open directory. Reopen "." to
  // give fdopendir its own offset even when the caller selects the root.
  UniqueFileDescriptor directory(::openat(root, ".", workspace_directory_flags));
  for (std::size_t index = 0; directory.get() >= 0 && index < count; ++index) {
    directory = UniqueFileDescriptor(
        ::openat(directory.get(), components[index].c_str(), workspace_directory_flags));
  }
  return directory;
}

bool directory_still_reached(int root, const std::vector<std::filesystem::path> &components,
                             std::size_t count, int directory) {
  auto reopened = walk_directory(root, components, count);
  struct stat before {}, after {};
  return reopened.get() >= 0 && ::fstat(directory, &before) == 0 &&
         ::fstat(reopened.get(), &after) == 0 && same_inode(before, after);
}

UniqueFileDescriptor open_regular_workspace_item(int directory, const std::filesystem::path &name,
                                                  int access, struct stat &entry) {
  // O_PATH does not open a FIFO/device for I/O even if a racing writer
  // installed it. Reopen only the same now-pinned regular file descriptor.
  UniqueFileDescriptor entry_path(::openat(directory, name.c_str(), O_PATH | O_CLOEXEC | O_NOFOLLOW));
  struct stat pinned {};
  if (entry_path.get() < 0 || ::fstat(entry_path.get(), &pinned) != 0 || !S_ISREG(pinned.st_mode))
    return UniqueFileDescriptor{};
  UniqueFileDescriptor item(::open(proc_descriptor(entry_path.get()).c_str(),
                                   access | O_CLOEXEC | O_NONBLOCK));
  if (item.get() < 0 || ::fstat(item.get(), &entry) != 0 || !S_ISREG(entry.st_mode) ||
      !same_inode(pinned, entry))
    return UniqueFileDescriptor{};
  return item;
}

bool write_workspace_bytes(int fd, const std::vector<char> &bytes) {
  for (std::size_t offset = 0; offset < bytes.size();) {
    const auto wrote = ::write(fd, bytes.data() + offset, bytes.size() - offset);
    if (wrote < 0 && errno == EINTR) continue;
    if (wrote <= 0) return false;
    offset += static_cast<std::size_t>(wrote);
  }
  return true;
}

bool sync_workspace_fd(int fd) {
  int state;
  do { state = ::fsync(fd); } while (state < 0 && errno == EINTR);
  return state == 0;
}

bool regular_replacement_target(const struct stat &entry, std::uint64_t maximum) {
  constexpr auto special_modes = S_ISUID | S_ISGID | S_ISVTX;
  return S_ISREG(entry.st_mode) && entry.st_uid == ::geteuid() &&
         entry.st_nlink == 1 && !(entry.st_mode & special_modes) &&
         entry.st_size >= 0 && static_cast<std::uint64_t>(entry.st_size) <= maximum;
}

bool same_target(const struct stat &before, const struct stat &after, std::uint64_t maximum) {
  return regular_replacement_target(after, maximum) &&
         before.st_mode == after.st_mode && before.st_gid == after.st_gid &&
         same_regular_file_snapshot(before, after);
}

bool match_current_bytes(int fd, const struct stat &before, const std::string &expected,
                         std::uint64_t maximum) {
  nil::detail::sha256 hash;
  std::uint64_t left = static_cast<std::uint64_t>(before.st_size);
  char chunk[65536];
  while (left) {
    const auto read = ::read(fd, chunk, static_cast<std::size_t>(std::min<std::uint64_t>(left, sizeof(chunk))));
    if (read < 0 && errno == EINTR) continue;
    if (read <= 0) return false;
    hash.update(chunk, static_cast<std::size_t>(read));
    left -= static_cast<std::uint64_t>(read);
  }
  ssize_t extra;
  do { extra = ::read(fd, chunk, 1); } while (extra < 0 && errno == EINTR);
  struct stat after {};
  return extra == 0 && ::fstat(fd, &after) == 0 && same_target(before, after, maximum) &&
         hash.finish() == expected;
}

bool valid_sha256(const std::string &digest) {
  return digest.size() == 64 && std::all_of(digest.begin(), digest.end(), [](char ch) {
    return (ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f');
  });
}

bool absence_of_xattr(int error) { return error == ENODATA || error == ENOTSUP; }

bool preserve_workspace_permissions(int original, int staging, const struct stat &before) {
  constexpr const char *acl = "system.posix_acl_access";
  const auto length = ::fgetxattr(original, acl, nullptr, 0);
  if (length < 0 && !absence_of_xattr(errno)) return false;
  if (length > 65536) return false;
  std::vector<char> permissions(length > 0 ? static_cast<std::size_t>(length) : 0);
  if (!permissions.empty() &&
      ::fgetxattr(original, acl, permissions.data(), permissions.size()) != length)
    return false;

  struct stat prepared {};
  if (::fstat(staging, &prepared) != 0 || prepared.st_uid != before.st_uid) return false;
  if (prepared.st_gid != before.st_gid &&
      ::fchown(staging, static_cast<uid_t>(-1), before.st_gid) != 0)
    return false;
  if (::fremovexattr(staging, acl) != 0 && !absence_of_xattr(errno)) return false;
  if (::fchmod(staging, before.st_mode & 0777) != 0) return false;
  return permissions.empty() ||
         ::fsetxattr(staging, acl, permissions.data(), permissions.size(), 0) == 0;
}

struct DiscardStaging {
  int parent;
  std::string name;
  bool active = false;
  ~DiscardStaging() { if (active) ::unlinkat(parent, name.c_str(), 0); }
};

} // namespace

RootedDirectory inspect_rooted_directory_utf8(const std::string &root) {
  const char *reason = nullptr;
  auto directory = open_workspace_root(root, "", reason);
  const auto rejected = [](const char *why) {
    return RootedDirectory{false, {}, {}, std::string("file.inspect_rooted_directory: ") + why};
  };
  if (directory.get() < 0) return rejected(reason);
  char name[maximum_workspace_path + 1];
  const auto length = ::readlink(proc_descriptor(directory.get()).c_str(), name, sizeof(name));
  if (length <= 0 || static_cast<std::size_t>(length) >= sizeof(name))
    return rejected("cannot identify opened root directory");
  std::string physical(name, static_cast<std::size_t>(length));
  if (!path_from_utf8_string(physical) || physical.front() != '/')
    return rejected("cannot represent opened root directory");
  struct stat opened {}, pending {};
  if (::fstat(directory.get(), &opened) != 0 || ::lstat(physical.c_str(), &pending) != 0 ||
      !S_ISDIR(pending.st_mode) || !same_inode(opened, pending))
    return rejected("root moved during admission");
  return {true, std::move(physical), directory_identity(opened), {}};
}

RootedDirectoryListing list_rooted_directory_utf8(const std::string &root, const std::string &relative,
                                                  std::uint64_t maximum_entries, const std::string &root_identity) {
  const auto rejected = [](const char *why) {
    return RootedDirectoryListing{false, {}, std::string("file.list_rooted_directory: ") + why};
  };
  if (!maximum_entries || maximum_entries > maximum_workspace_entries ||
      relative.size() > maximum_workspace_path)
    return rejected("invalid arguments");
  const auto components = relative.empty() ?
      std::optional<std::vector<std::filesystem::path>>(std::in_place) : rooted_components(relative);
  if (!components) return rejected("invalid relative path");
  const char *reason = nullptr;
  auto anchored = open_workspace_root(root, root_identity, reason);
  if (anchored.get() < 0) return rejected(reason);
  auto selected = walk_directory(anchored.get(), *components, components->size());
  if (selected.get() < 0) return rejected("cannot open descendant directory");
  const auto close_directory = [](DIR *stream) { ::closedir(stream); };
  std::unique_ptr<DIR, decltype(close_directory)> directory(::fdopendir(selected.get()), close_directory);
  if (!directory) return rejected("cannot list directory");
  const int fd = selected.release();

  std::vector<RootedDirectoryEntry> entries;
  std::uint64_t scanned = 0;
  for (;;) {
    errno = 0;
    const auto *entry = ::readdir(directory.get());
    if (!entry) {
      if (errno != 0) return rejected("directory enumeration failed");
      break;
    }
    if (++scanned > maximum_directory_scan) return rejected("directory scan limit exceeded");
    std::string name(entry->d_name);
    if (!rooted_components(name)) continue;
    struct stat status {};
    if (::fstatat(fd, name.c_str(), &status, AT_SYMLINK_NOFOLLOW) != 0) {
      if (errno == ENOENT) continue;
      return rejected("cannot inspect a directory entry");
    }
    if (!S_ISREG(status.st_mode) && !S_ISDIR(status.st_mode)) continue;
    if (entries.size() >= maximum_entries) return rejected("directory entry limit exceeded");
    const auto modified = modification_milliseconds(status);
    if (!modified || status.st_size < 0) return rejected("invalid directory entry metadata");
    entries.push_back({std::move(name), S_ISDIR(status.st_mode) ? "directory" : "file",
                       S_ISDIR(status.st_mode) ? 0 : static_cast<std::int64_t>(status.st_size), *modified});
  }
  if (!directory_still_reached(anchored.get(), *components, components->size(), fd))
    return rejected("directory moved during enumeration");
  std::sort(entries.begin(), entries.end(), [](const auto &a, const auto &b) { return a.name < b.name; });
  return {true, std::move(entries), {}};
}

RootedFileSnapshot read_verified_rooted_snapshot_utf8(const std::string &root, const std::string &root_identity,
                                                       const std::string &relative, std::uint64_t maximum_bytes) {
  if (root_identity.empty() || relative.size() > maximum_workspace_path || maximum_bytes > rooted_snapshot_maximum)
    return rooted_failure("invalid arguments");
  const auto components = rooted_components(relative);
  if (!components) return rooted_failure("invalid relative path");
  const char *reason = nullptr;
  auto anchored = open_workspace_root(root, root_identity, reason);
  if (anchored.get() < 0) return rooted_failure(reason);
  auto parent = walk_directory(anchored.get(), *components, components->size() - 1);
  struct stat entry {};
  if (parent.get() < 0) return rooted_failure("cannot open descendant directory");
  auto file = open_regular_workspace_item(parent.get(), components->back(), O_RDONLY, entry);
  if (file.get() < 0 || entry.st_nlink != 1)
    return rooted_failure("cannot open singly linked regular file");
  auto snapshot = read_open_rooted_snapshot(file.get(), maximum_bytes);
  struct stat still_named {};
  if (snapshot.ok &&
      (!directory_still_reached(anchored.get(), *components, components->size() - 1, parent.get()) ||
       ::fstatat(parent.get(), components->back().c_str(), &still_named, AT_SYMLINK_NOFOLLOW) != 0 ||
       !S_ISREG(still_named.st_mode) || still_named.st_nlink != 1 || !same_inode(entry, still_named)))
    return rooted_failure("file moved during read");
  return snapshot;
}

RootedReplacement replace_rooted_snapshot_utf8(const std::string &root, const std::string &relative,
                                                const std::string &expected_sha256, const std::vector<char> &bytes,
                                                std::uint64_t maximum_bytes, const std::string &root_identity) {
  const auto rejected = [](const char *why) {
    return RootedReplacement{false, {}, std::string("file.replace_rooted_snapshot: ") + why};
  };
  if (relative.size() > maximum_workspace_path || maximum_bytes > rooted_snapshot_maximum ||
      bytes.size() > maximum_bytes || !valid_sha256(expected_sha256))
    return rejected("invalid arguments");
  const auto components = rooted_components(relative);
  if (!components) return rejected("invalid relative path");
  const char *reason = nullptr;
  auto anchored = open_workspace_root(root, root_identity, reason);
  if (anchored.get() < 0) return rejected(reason);
  auto parent = walk_directory(anchored.get(), *components, components->size() - 1);
  if (parent.get() < 0) return rejected("cannot open descendant directory");
  const auto &filename = components->back();
  struct stat before {};
  auto original = open_regular_workspace_item(parent.get(), filename, O_RDWR, before);
  if (original.get() < 0 || !regular_replacement_target(before, maximum_bytes))
    return rejected("destination is not an eligible writable regular file");
  if (::flock(original.get(), LOCK_EX | LOCK_NB) != 0)
    return rejected(errno == EWOULDBLOCK ? "destination is busy" : "cannot lock destination");
  // Restat after taking the cooperative lock. The final anchored name check
  // below also rejects a file replaced before this inode lock was acquired.
  if (::fstat(original.get(), &before) != 0 || !regular_replacement_target(before, maximum_bytes))
    return rejected("content changed");

  nil::detail::sha256 new_hash;
  new_hash.update(bytes.data(), bytes.size());
  auto new_sha256 = new_hash.finish();
  DiscardStaging cleanup{parent.get(), {}};
  UniqueFileDescriptor staging;
  for (int i = 0; i < 128; ++i) {
    cleanup.name = atomic_temporary_name();
    staging = UniqueFileDescriptor(::openat(parent.get(), cleanup.name.c_str(),
        O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600));
    if (staging.get() >= 0) {
      cleanup.active = true;
      break;
    }
    if (errno != EEXIST) break;
  }
  if (staging.get() < 0) return rejected("cannot create staging file");
  if (!write_workspace_bytes(staging.get(), bytes) ||
      !preserve_workspace_permissions(original.get(), staging.get(), before) ||
      !sync_workspace_fd(staging.get()))
    return rejected("cannot prepare staging file");

  struct stat staged {}, staged_name {}, current {};
  if (::fstat(staging.get(), &staged) != 0 || staged.st_size < 0 ||
      static_cast<std::uint64_t>(staged.st_size) != bytes.size())
    return rejected("cannot inspect staging file");
  if (!match_current_bytes(original.get(), before, expected_sha256, maximum_bytes))
    return rejected("content changed");
  if (!directory_still_reached(anchored.get(), *components, components->size() - 1, parent.get()) ||
      ::fstatat(parent.get(), cleanup.name.c_str(), &staged_name, AT_SYMLINK_NOFOLLOW) != 0 ||
      !S_ISREG(staged_name.st_mode) || !same_regular_file_snapshot(staged, staged_name) ||
      ::fstatat(parent.get(), filename.c_str(), &current, AT_SYMLINK_NOFOLLOW) != 0 ||
      !same_target(before, current, maximum_bytes))
    return rejected("content changed");

  // Linux renameat never follows a destination symlink. Noncooperating
  // writers can nevertheless race the final checks and publication.
  if (::renameat(parent.get(), cleanup.name.c_str(), parent.get(), filename.c_str()) != 0)
    return rejected("cannot publish staging file");
  cleanup.active = false;
  if (!sync_workspace_fd(parent.get())) return rejected("publication durability uncertain");
  return {true, std::move(new_sha256), {}};
}

#else
RootedDirectory inspect_rooted_directory_utf8(const std::string &) {
  return {false, {}, {}, "file.inspect_rooted_directory: unavailable on this platform"};
}
RootedDirectoryListing list_rooted_directory_utf8(const std::string &, const std::string &, std::uint64_t,
                                                  const std::string &) {
  return {false, {}, "file.list_rooted_directory: unavailable on this platform"};
}
RootedFileSnapshot read_verified_rooted_snapshot_utf8(const std::string &, const std::string &,
                                                       const std::string &, std::uint64_t) {
  return rooted_failure("verified root identity unavailable on this platform");
}
RootedReplacement replace_rooted_snapshot_utf8(const std::string &, const std::string &, const std::string &,
                                                const std::vector<char> &, std::uint64_t, const std::string &) {
  return {false, {}, "file.replace_rooted_snapshot: unavailable on this platform"};
}
#endif

AtomicFileWrite write_file_atomic_utf8(const std::string &path,
                                      const std::vector<char> &bytes,
                                      bool replace) {
  const auto native_path = path_from_utf8_string(path);
  if (!native_path)
    return {false, "file.write_bytes_atomic: invalid destination path"};
  return write_file_atomic(*native_path, bytes, replace);
}

BoundedFileRead read_regular_file_bounded(const std::string &path,
                                          std::uint64_t maximum_bytes) {
  const auto native_path = path_from_api_string(path);
  if (!native_path)
    return {false, {}, "file.read_regular_bytes: invalid path"};
  return read_regular_file_bounded(*native_path, maximum_bytes);
}

BoundedFileRead read_regular_file_bounded(const char *path,
                                          std::uint64_t maximum_bytes) {
  if (path == nullptr)
    return {false, {}, "file.read_regular_bytes: invalid path"};
  return read_regular_file_bounded(std::string(path), maximum_bytes);
}

AtomicFileWrite write_file_atomic(const std::string &path,
                                  const std::vector<char> &bytes,
                                  bool replace) {
  const auto native_path = path_from_api_string(path);
  if (!native_path)
    return {false, "file.write_bytes_atomic: invalid destination path"};
  return write_file_atomic(*native_path, bytes, replace);
}

AtomicFileWrite write_file_atomic(const char *path,
                                  const std::vector<char> &bytes,
                                  bool replace) {
  if (path == nullptr)
    return {false, "file.write_bytes_atomic: invalid destination path"};
  return write_file_atomic(std::string(path), bytes, replace);
}

AtomicFileWrite sync_directory_utf8(const std::string &path) {
#ifdef _WIN32
  const auto native_path = path_from_utf8_string(path);
  if (!native_path)
    return {false, "file.sync_directory: invalid directory path"};
  return windows_durable_publication::sync_directory(*native_path);
#else
  const auto native_path = path_from_utf8_string(path);
  if (!native_path || !valid_directory_entry_operand(*native_path))
    return {false, "file.sync_directory: invalid directory path"};
  const int flags = O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK;
  UniqueFileDescriptor directory(::open(native_path->c_str(), flags));
  if (directory.get() < 0)
    return {false, "file.sync_directory: cannot open directory"};
  int status = -1;
  do {
    status = ::fsync(directory.get());
  } while (status != 0 && errno == EINTR);
  if (status != 0)
    return {false, "file.sync_directory: synchronization failed"};
  return {true, {}};
#endif
}

AtomicFileWrite write_file_durable_utf8(const std::string &path,
                                       const std::vector<char> &bytes,
                                       bool replace) {
#ifdef _WIN32
  const auto native_path = path_from_utf8_string(path);
  if (!native_path)
    return {false, "file.write_bytes_durable: invalid destination path"};
  return windows_durable_publication::write_file(*native_path, bytes, replace);
#else
  const auto native_path = path_from_utf8_string(path);
  if (!native_path)
    return {false, "file.write_bytes_durable: invalid destination path"};
  return write_file_atomic_posix(*native_path, bytes, replace, true);
#endif
}

namespace {

std::atomic<std::uint64_t> next_lock_token{1};

#ifndef _WIN32
bool private_lock_file(const struct stat &status) {
  return S_ISREG(status.st_mode) && status.st_uid == ::geteuid() &&
         status.st_nlink == 1 && (status.st_mode & 07777) == 0600;
}
#endif

} // namespace

AtomicFileWrite create_private_directory_utf8(const std::string &path) {
#ifdef _WIN32
  const auto native_path = path_from_utf8_string(path);
  if (!native_path)
    return {false, "file.create_private_directory: invalid directory path"};
  return windows_private_entries::create_directory(*native_path);
#else
  const auto native_path = path_from_utf8_string(path);
  if (!native_path)
    return {false, "file.create_private_directory: invalid directory path"};
  // The requested mode is applied by creation. A default-permission mkdir
  // followed by chmod would expose a writable directory in between. An
  // existing entry is reported, never adopted, so a caller cannot be handed
  // someone else's directory as if it had just created it.
  if (::mkdir(native_path->c_str(), 0700) != 0) {
    if (errno == EEXIST)
      return {false, "file.create_private_directory: entry already exists"};
    return {false, "file.create_private_directory: cannot create directory"};
  }
  // mkdir's mode is filtered by the process umask. Never report success for
  // an unusable or non-private directory, and never change the embedding
  // process's umask to make the request succeed. A failed check leaves the
  // new entry in place: path-based repair or removal could affect a replaced
  // entry, and opening with relaxed permissions would weaken this contract.
  struct stat created {};
  if (::lstat(native_path->c_str(), &created) != 0 ||
      !S_ISDIR(created.st_mode) || created.st_uid != ::geteuid() ||
      (created.st_mode & 07777) != 0700)
    return {false, "file.create_private_directory: created directory is not owner-only"};
  return {true, {}};
#endif
}

FileCheck private_regular_file_utf8(const std::string &path) {
#ifdef _WIN32
  const auto native_path = path_from_utf8_string(path);
  if (!native_path)
    return {false, false, "file.is_private_regular_file: invalid file path"};
  return windows_private_entries::inspect_regular_file(*native_path);
#else
  const auto native_path = path_from_utf8_string(path);
  if (!native_path)
    return {false, false, "file.is_private_regular_file: invalid file path"};
  struct stat status {};
  // lstat, so a symlink is judged as itself and reports false rather than
  // silently describing its target.
  if (::lstat(native_path->c_str(), &status) != 0)
    return {false, false,
            "file.is_private_regular_file: cannot inspect entry"};
  return {true, private_lock_file(status), {}};
#endif
}

FileCheck private_directory_utf8(const std::string &path) {
#ifdef _WIN32
  const auto native_path = path_from_utf8_string(path);
  if (!native_path)
    return {false, false, "file.is_private_directory: invalid directory path"};
  return windows_private_entries::inspect_directory(*native_path);
#else
  const auto native_path = path_from_utf8_string(path);
  if (!native_path || !valid_directory_entry_operand(*native_path))
    return {false, false, "file.is_private_directory: invalid directory path"};
  struct stat status {};
  if (::lstat(native_path->c_str(), &status) != 0)
    return {false, false, "file.is_private_directory: cannot inspect entry"};
  const bool owner_only = S_ISDIR(status.st_mode) &&
                          status.st_uid == ::geteuid() &&
                          (status.st_mode & 07777) == 0700;
  return {true, owner_only, {}};
#endif
}

FileLockRegistry::~FileLockRegistry() noexcept { clear(); }

FileLockResult FileLockRegistry::acquire(const std::string &path, bool create) {
#ifdef _WIN32
  const auto failure = [](const char *reason) {
    return FileLockResult{false, 0, std::string("file.acquire_file_lock: ") + reason};
  };
  const auto native_path = path_from_utf8_string(path);
  if (!native_path || !windows_private_entries::valid_path(*native_path))
    return failure("invalid lock path");
  if (descriptors_.size() >= 4096)
    return failure("lock limit exceeded");
  nil::detail::owner_security security;
  std::error_code error;
  if (!security.initialize(false, error))
    return failure("cannot inspect effective identity");
  auto attributes = security.attributes();
  // Permit another cooperating opener to reach LockFileEx, but pin this
  // backing entry against rename/delete while the context holds its lock.
  UniqueWindowsHandle lock(CreateFileW(native_path->c_str(),
      GENERIC_READ | GENERIC_WRITE | READ_CONTROL | FILE_READ_ATTRIBUTES,
      FILE_SHARE_READ | FILE_SHARE_WRITE, create ? &attributes : nullptr,
      create ? CREATE_NEW : OPEN_EXISTING,
      FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS, nullptr));
  if (lock.get() == INVALID_HANDLE_VALUE)
    return failure("cannot open lock file");
  const auto private_entry = windows_private_entries::inspect_handle(
      lock.get(), false, "file.acquire_file_lock", security);
  if (!private_entry.ok || !private_entry.value)
    return failure("lock file is not private and regular");
  // Windows participants coordinate over byte zero (including empty files).
  // The immediate flag also applies to synchronous handles: never wait on a
  // foreign context's lock, and never issue an asynchronous request.
  OVERLAPPED range{};
  if (!LockFileEx(lock.get(), LOCKFILE_EXCLUSIVE_LOCK | LOCKFILE_FAIL_IMMEDIATELY,
                  0, 1, 0, &range))
    return failure(GetLastError() == ERROR_LOCK_VIOLATION ? "lock is busy"
                                                        : "cannot acquire lock");
  UniqueWindowsHandle visible(CreateFileW(native_path->c_str(),
      READ_CONTROL | FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE,
      nullptr, OPEN_EXISTING,
      FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS, nullptr));
  BY_HANDLE_FILE_INFORMATION held_info{}, visible_info{};
  const auto visible_private = windows_private_entries::inspect_handle(
      visible.get(), false, "file.acquire_file_lock", security);
  const auto still_private = windows_private_entries::inspect_handle(
      lock.get(), false, "file.acquire_file_lock", security);
  if (!visible_private.ok || !visible_private.value || !still_private.ok ||
      !still_private.value || !GetFileInformationByHandle(lock.get(), &held_info) ||
      !GetFileInformationByHandle(visible.get(), &visible_info) ||
      held_info.dwVolumeSerialNumber != visible_info.dwVolumeSerialNumber ||
      held_info.nFileIndexHigh != visible_info.nFileIndexHigh ||
      held_info.nFileIndexLow != visible_info.nFileIndexLow)
    return failure("lock file changed while acquiring");
  auto token = next_lock_token.load(std::memory_order_relaxed);
  do {
    if (token > static_cast<std::uint64_t>((std::numeric_limits<std::int64_t>::max)()))
      return failure("lock token space exhausted");
  } while (!next_lock_token.compare_exchange_weak(token, token + 1,
                                                  std::memory_order_relaxed));
  try {
    descriptors_.emplace(static_cast<std::int64_t>(token), lock.get());
  } catch (const std::bad_alloc &) {
    return failure("cannot track lock");
  }
  lock.release();
  return {true, static_cast<std::int64_t>(token), {}};
#else
  const auto failure = [](const char *reason) {
    return FileLockResult{false, 0, std::string("file.acquire_file_lock: ") + reason};
  };
  const auto native_path = path_from_utf8_string(path);
  if (!native_path || native_path->filename().empty() ||
      native_path->filename() == "." || native_path->filename() == "..")
    return failure("invalid lock path");
  if (descriptors_.size() >= 4096)
    return failure("lock limit exceeded");

  int flags = O_RDWR | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC;
  if (create)
    flags |= O_CREAT | O_EXCL;
  int descriptor = -1;
  do {
    descriptor = ::open(native_path->c_str(), flags, 0600);
  } while (descriptor < 0 && errno == EINTR);
  UniqueFileDescriptor lock(descriptor);
  if (lock.get() < 0)
    return failure("cannot open lock file");
  if (create) {
    int status = -1;
    do {
      status = ::fchmod(lock.get(), S_IRUSR | S_IWUSR);
    } while (status != 0 && errno == EINTR);
    if (status != 0)
      return failure("cannot secure lock file");
  }
  struct stat held {};
  if (::fstat(lock.get(), &held) != 0 || !private_lock_file(held))
    return failure("lock file is not private and regular");

  int status = -1;
  do {
    status = ::flock(lock.get(), LOCK_EX | LOCK_NB);
  } while (status != 0 && errno == EINTR);
  if (status != 0)
    return failure(errno == EWOULDBLOCK || errno == EAGAIN ? "lock is busy"
                                                         : "cannot acquire lock");

  // Advisory locking is over the opened inode, not its path. Reject observed
  // namespace replacement so cooperating callers do not knowingly lock two
  // different files under the same name. Trusted ancestry remains required.
  struct stat visible {};
  if (::fstat(lock.get(), &held) != 0 || !private_lock_file(held) ||
      ::lstat(native_path->c_str(), &visible) != 0 ||
      !private_lock_file(visible) || held.st_dev != visible.st_dev ||
      held.st_ino != visible.st_ino)
    return failure("lock file changed while acquiring");

  auto token = next_lock_token.load(std::memory_order_relaxed);
  do {
    if (token > static_cast<std::uint64_t>(
                    (std::numeric_limits<std::int64_t>::max)()))
      return failure("lock token space exhausted");
  } while (!next_lock_token.compare_exchange_weak(token, token + 1,
                                                  std::memory_order_relaxed));
  try {
    descriptors_.emplace(static_cast<std::int64_t>(token), lock.get());
  } catch (const std::bad_alloc &) {
    return failure("cannot track lock");
  }
  lock.release();
  return {true, static_cast<std::int64_t>(token), {}};
#endif
}

FileCheck FileLockRegistry::is_held(std::int64_t token) const {
  return {true, token > 0 && descriptors_.find(token) != descriptors_.end(), {}};
}

AtomicFileWrite FileLockRegistry::release(std::int64_t token) {
#ifdef _WIN32
  const auto found = descriptors_.find(token);
  if (found == descriptors_.end())
    return {false, "file.release_file_lock: invalid lock token"};
  const HANDLE handle = found->second;
  descriptors_.erase(found);
  OVERLAPPED range{};
  const BOOL unlocked = UnlockFileEx(handle, 0, 1, 0, &range);
  const BOOL closed = CloseHandle(handle);
  if (!unlocked || !closed)
    return {false, "file.release_file_lock: release failed"};
  return {true, {}};
#else
  const auto found = descriptors_.find(token);
  if (found == descriptors_.end())
    return {false, "file.release_file_lock: invalid lock token"};
  const int descriptor = found->second;
  descriptors_.erase(found);
  int status = -1;
  do {
    status = ::flock(descriptor, LOCK_UN);
  } while (status != 0 && errno == EINTR);
  // A failed close is uncertain and must not leave a reusable program token.
  // Do not retry close after EINTR: some hosts already closed the descriptor.
  const int closed = ::close(descriptor);
  if (status != 0 || closed != 0)
    return {false, "file.release_file_lock: release failed"};
  return {true, {}};
#endif
}

void FileLockRegistry::clear() noexcept {
#ifdef _WIN32
  for (const auto &entry : descriptors_) {
    OVERLAPPED range{};
    UnlockFileEx(entry.second, 0, 1, 0, &range);
    CloseHandle(entry.second);
  }
#else
  for (const auto &entry : descriptors_)
    ::close(entry.second);
#endif
  descriptors_.clear();
}

} // namespace ny::detail

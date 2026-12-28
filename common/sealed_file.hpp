#pragma once

#if defined(__linux__)
#include <cerrno>
#include <fcntl.h>
#include <string_view>
#include <sys/mman.h>
#include <unistd.h>

namespace nil::detail {

// Callers own the returned close-on-exec descriptor. The bytes cannot change
// once the descriptor has been returned, including through another proc link.
inline int create_sealed_file(const char *name, std::string_view bytes) {
  const int fd = ::memfd_create(name, MFD_CLOEXEC | MFD_ALLOW_SEALING);
  if (fd < 0) return -1;
  while (!bytes.empty()) {
    const auto written = ::write(fd, bytes.data(), bytes.size());
    if (written > 0) bytes.remove_prefix(static_cast<std::size_t>(written));
    else if (written == 0 || errno != EINTR) {
      ::close(fd);
      return -1;
    }
  }
  if (::lseek(fd, 0, SEEK_SET) < 0 ||
      ::fcntl(fd, F_ADD_SEALS, F_SEAL_WRITE | F_SEAL_GROW | F_SEAL_SHRINK | F_SEAL_SEAL) < 0) {
    ::close(fd);
    return -1;
  }
  return fd;
}

} // namespace nil::detail
#endif

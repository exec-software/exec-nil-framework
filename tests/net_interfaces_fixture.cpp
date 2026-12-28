#include <arpa/inet.h>
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <ifaddrs.h>
#include <net/if.h>
#include <netinet/in.h>

namespace {
struct Address {
  const char *name;
  const char *numeric;
  int family;
  unsigned int flags;
  unsigned int scope;
};

constexpr Address fixture[] = {
    {"lo", "::1", AF_INET6, IFF_LOOPBACK | IFF_UP, 0},
    {"vpn0", "2001:0db8:0000:0000:0000:0000:0000:0042", AF_INET6, IFF_UP, 0},
    {"ether1", "192.0.2.10", AF_INET, 0, 0},
    {"ether0", "198.51.100.8", AF_INET, IFF_UP, 0},
    {"ether0", "FE80:0000:0000:0000:0000:0000:0000:00AF", AF_INET6, IFF_UP, 9},
    {"ether0", "198.51.100.8", AF_INET, IFF_UP, 0},
    {"without-address", nullptr, AF_INET, IFF_UP, 0},
    {"unspecified-family", nullptr, AF_UNSPEC, IFF_UP, 0},
    {"ether1", "fe80::af", AF_INET6, 0, 22},
    {"lo", "127.0.0.1", AF_INET, IFF_LOOPBACK | IFF_UP, 0},
};
} // namespace

extern "C" int getifaddrs(ifaddrs **head) noexcept {
  const auto *mode = std::getenv("NIL_TEST_INTERFACE_MODE");
  *head = nullptr;
  if (mode && std::strcmp(mode, "failure") == 0) {
    errno = EIO;
    return -1;
  }
  if (mode && std::strcmp(mode, "empty") == 0) return 0;

  constexpr auto count = sizeof(fixture) / sizeof(fixture[0]);
  static sockaddr_storage storage[count];
  static ifaddrs rows[count];
  for (std::size_t index = 0; index < count; ++index) {
    const auto &source = fixture[index];
    auto &row = rows[index];
    row.ifa_name = const_cast<char *>(source.name);
    row.ifa_flags = source.flags;
    row.ifa_next = index + 1 == count ? nullptr : &rows[index + 1];
    auto *address = reinterpret_cast<sockaddr *>(&storage[index]);
    address->sa_family = source.family;
    row.ifa_addr = source.family == AF_UNSPEC || source.numeric ? address : nullptr;
    if (source.numeric && source.family == AF_INET) {
      auto *ipv4 = reinterpret_cast<sockaddr_in *>(address);
      ::inet_pton(AF_INET, source.numeric, &ipv4->sin_addr);
    } else if (source.numeric && source.family == AF_INET6) {
      auto *ipv6 = reinterpret_cast<sockaddr_in6 *>(address);
      ::inet_pton(AF_INET6, source.numeric, &ipv6->sin6_addr);
      ipv6->sin6_scope_id = source.scope;
    }
  }
  *head = rows;
  return 0;
}

extern "C" void freeifaddrs(ifaddrs *) noexcept {}

#ifndef NIL_NET_RESOLVE_HPP
#define NIL_NET_RESOLVE_HPP

#include "net_support.hpp"

#include <atomic>
#include <memory>
#include <thread>

namespace ny::net_support {

inline constexpr unsigned max_resolver_workers = 16;
inline constexpr std::size_t max_resolutions_per_vm = 64;
inline constexpr std::size_t max_resolved_addresses = 16;

enum class ResolutionProgress { pending, resolved, failed };

struct AsyncResolution {
  std::atomic<ResolutionProgress> progress{ResolutionProgress::pending};
  // Once progress is published, only the VM reads or moves these results.
  std::vector<std::string> addresses;
};

struct StartedResolution {
  std::shared_ptr<AsyncResolution> job;
  std::string error;
};

namespace resolution_detail {

inline std::atomic<unsigned> active_workers{0};

inline bool valid_hostname(const std::string &host) {
  // The caller can supply an A-label for an internationalized DNS name.
  if (host.empty() || host.size() > 254) return false;
  const std::size_t end = host.back() == '.' ? host.size() - 1 : host.size();
  if (end == 0 || end > 253) return false;
  std::size_t label_size = 0;
  char previous = '\0';
  for (std::size_t index = 0; index < end; ++index) {
    const char octet = host[index];
    if (octet == '.') {
      if (label_size == 0 || previous == '-') return false;
      label_size = 0;
    } else {
      const bool alpha = (octet >= 'A' && octet <= 'Z') ||
                         (octet >= 'a' && octet <= 'z');
      const bool digit = octet >= '0' && octet <= '9';
      if (!(alpha || digit || (octet == '-' && label_size > 0))) return false;
      if (++label_size > 63) return false;
    }
    previous = octet;
  }
  return label_size != 0 && previous != '-';
}

inline bool reserve_worker() noexcept {
  unsigned used = active_workers.load(std::memory_order_relaxed);
  while (used < max_resolver_workers) {
    if (active_workers.compare_exchange_weak(
            used, used + 1, std::memory_order_relaxed)) return true;
  }
  return false;
}

struct ReleaseWorker {
  ~ReleaseWorker() { active_workers.fetch_sub(1, std::memory_order_relaxed); }
};

inline std::vector<std::string> system_resolve(const std::string &host) {
#if defined(_WIN32)
  // Each worker owns a Winsock reference for the duration of its system call.
  // It may outlive the VM or a reference used by ordinary socket operations.
  WSADATA data{};
  if (::WSAStartup(MAKEWORD(2, 2), &data) != 0) return {};
  struct WinsockCleanup { ~WinsockCleanup() { ::WSACleanup(); } } winsock;
#endif
  addrinfo hints{};
  hints.ai_family = AF_UNSPEC;
  hints.ai_socktype = SOCK_STREAM;
  hints.ai_protocol = IPPROTO_TCP;
  addrinfo *reported = nullptr;
  if (::getaddrinfo(host.c_str(), nullptr, &hints, &reported) != 0 ||
      reported == nullptr)
    return {};
  const std::unique_ptr<addrinfo, decltype(&::freeaddrinfo)> results(
      reported, &::freeaddrinfo);
  std::vector<std::string> addresses;
  for (const addrinfo *entry = results.get();
       entry != nullptr && addresses.size() < max_resolved_addresses;
       entry = entry->ai_next) {
    const void *address = nullptr;
    if (entry->ai_family == AF_INET && entry->ai_addr &&
        entry->ai_addrlen >= sizeof(sockaddr_in)) {
      address = &reinterpret_cast<const sockaddr_in *>(entry->ai_addr)->sin_addr;
    } else if (entry->ai_family == AF_INET6 && entry->ai_addr &&
               entry->ai_addrlen >= sizeof(sockaddr_in6)) {
      const auto *ipv6 = reinterpret_cast<const sockaddr_in6 *>(entry->ai_addr);
      // A zone identifier is not a bare numeric candidate for connect.
      if (ipv6->sin6_scope_id == 0) address = &ipv6->sin6_addr;
    }
    char literal[INET6_ADDRSTRLEN]{};
    if (address && ::inet_ntop(entry->ai_family, address, literal, sizeof(literal)) &&
        std::find(addresses.begin(), addresses.end(), literal) == addresses.end())
      addresses.emplace_back(literal);
  }
  return addresses;
}

using Lookup = std::vector<std::string> (*)(const std::string &);

inline StartedResolution start(const std::string &host, Lookup lookup) {
  if (!valid_hostname(host))
    return {{}, "net: expected an ASCII DNS host name"};
  if (!reserve_worker())
    return {{}, "net: too many hostname lookups are in progress"};
  try {
    auto job = std::make_shared<AsyncResolution>();
    std::thread([job, host, lookup] {
      const ReleaseWorker slot;
      // Dropping the VM's reference can skip work that has not started yet.
      // A system resolver that has already been entered may finish later.
      if (job.use_count() == 1) return;
      try {
        job->addresses = lookup(host);
        if (!job->addresses.empty()) {
          job->progress.store(ResolutionProgress::resolved, std::memory_order_release);
          return;
        }
      } catch (...) {
        // Exceptions cannot cross the worker thread boundary.
      }
      job->progress.store(ResolutionProgress::failed, std::memory_order_release);
    }).detach();
    return {std::move(job), {}};
  } catch (...) {
    active_workers.fetch_sub(1, std::memory_order_relaxed);
    return {{}, "net: could not start a hostname lookup worker"};
  }
}

} // namespace resolution_detail

inline StartedResolution begin_resolution(const std::string &host) {
  return resolution_detail::start(host, resolution_detail::system_resolve);
}

} // namespace ny::net_support

#endif

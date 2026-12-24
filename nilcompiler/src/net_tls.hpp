#ifndef NIL_NET_TLS_HPP
#define NIL_NET_TLS_HPP

#include "net_support.hpp"
#include <memory>

namespace ny::tls_support {

struct Session;

struct Opened {
  std::shared_ptr<Session> session;
  std::string error;
};

// The VM still owns the descriptor. A session owns the OpenSSL resources and
// never falls back to writing application data past the TLS layer.
Opened begin(net_support::socket_descriptor descriptor, const std::string &peer,
             const std::string &ca_file);
net_support::ConnectProgress poll(Session &session);
net_support::Transferred receive(Session &session, std::int64_t wanted);
net_support::Transferred send_some(Session &session, const std::string &data, std::size_t offset);

} // namespace ny::tls_support

#endif

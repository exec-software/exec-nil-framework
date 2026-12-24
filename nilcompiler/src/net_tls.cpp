#include "net_tls.hpp"
#include "secure_file_io.hpp"

#include <cstring>
#include <memory>
#include <string_view>

#include <openssl/err.h>
#include <openssl/pem.h>
#include <openssl/ssl.h>
#include <openssl/x509v3.h>

namespace ny::tls_support {
namespace {

constexpr auto max_transfer = 64 * 1024;
constexpr auto max_trust_bytes = 4 * 1024 * 1024;

bool ascii_alnum(char c) {
  return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
         (c >= '0' && c <= '9');
}

bool dns_name(std::string_view peer) {
  if (peer.empty() || peer.size() > 253 || peer.back() == '.') return false;
  while (!peer.empty()) {
    const auto dot = peer.find('.');
    const auto label = peer.substr(0, dot);
    if (label.empty() || label.size() > 63 || !ascii_alnum(label.front()) ||
        !ascii_alnum(label.back()))
      return false;
    for (const char c : label) {
      if (!ascii_alnum(c) && c != '-') return false;
    }
    if (dot == std::string_view::npos) break;
    peer.remove_prefix(dot + 1);
  }
  return true;
}

int socket_read(BIO *bio, char *data, int width) {
  BIO_clear_retry_flags(bio);
  if (width <= 0) return 0;
  const auto *descriptor = static_cast<int *>(BIO_get_data(bio));
  ssize_t n;
  do {
    n = ::recv(*descriptor, data, static_cast<std::size_t>(width), MSG_DONTWAIT);
  } while (n < 0 && errno == EINTR);
  if (n < 0 && net_support::last_call_would_block()) BIO_set_retry_read(bio);
  return static_cast<int>(n);
}

int socket_write(BIO *bio, const char *data, int width) {
  BIO_clear_retry_flags(bio);
  if (width <= 0) return 0;
  const auto *descriptor = static_cast<int *>(BIO_get_data(bio));
  ssize_t n;
  do {
    // OpenSSL's ordinary Linux socket BIO can raise SIGPIPE. Keep suppression
    // per operation, with no process-global signal disposition change.
    n = ::send(*descriptor, data, static_cast<std::size_t>(width),
               MSG_DONTWAIT | MSG_NOSIGNAL);
  } while (n < 0 && errno == EINTR);
  if (n < 0 && net_support::last_call_would_block()) BIO_set_retry_write(bio);
  return static_cast<int>(n);
}

long socket_ctrl(BIO *, int command, long, void *) {
  return command == BIO_CTRL_FLUSH ? 1 : 0;
}

const BIO_METHOD *socket_method() {
  static const auto method = [] {
    std::unique_ptr<BIO_METHOD, decltype(&BIO_meth_free)> built(
        BIO_meth_new(BIO_get_new_index() | BIO_TYPE_SOURCE_SINK, "NIL nonblocking socket"),
        &BIO_meth_free);
    if (!built || BIO_meth_set_read(built.get(), socket_read) != 1 ||
        BIO_meth_set_write(built.get(), socket_write) != 1 ||
        BIO_meth_set_ctrl(built.get(), socket_ctrl) != 1)
      built.reset();
    return built;
  }();
  return method.get();
}

int no_password(char *, int, int, void *) { return 0; }

bool use_trust(SSL_CTX *context, const std::string &ca_file) {
  if (ca_file.empty()) return SSL_CTX_set_default_verify_paths(context) == 1;

  // Read the explicit PEM source as a regular file through the framework's
  // bounded read helper. The TLS configuration path never waits for a pipe.
  const auto loaded = detail::read_regular_file_bounded_utf8(ca_file, max_trust_bytes);
  if (!loaded.ok || loaded.bytes.empty()) return false;
  std::unique_ptr<BIO, decltype(&BIO_free)> bio(
      BIO_new_mem_buf(loaded.bytes.data(), static_cast<int>(loaded.bytes.size())), &BIO_free);
  if (!bio) return false;
  auto release_infos = [](STACK_OF(X509_INFO) *infos) {
    sk_X509_INFO_pop_free(infos, X509_INFO_free);
  };
  std::unique_ptr<STACK_OF(X509_INFO), decltype(release_infos)> certificates(
      PEM_X509_INFO_read_bio(bio.get(), nullptr, no_password, nullptr), release_infos);
  if (!certificates) return false;

  auto *store = SSL_CTX_get_cert_store(context);
  bool added = false;
  for (int i = 0; i < sk_X509_INFO_num(certificates.get()); ++i) {
    const auto *info = sk_X509_INFO_value(certificates.get(), i);
    if (!info->x509) continue;
    if (X509_STORE_add_cert(store, info->x509) != 1) return false;
    added = true;
  }
  return added;
}

std::string tls_error(SSL *ssl, const char *operation) {
  const auto verification = SSL_get_verify_result(ssl);
  if (verification != X509_V_OK)
    return std::string("net: TLS certificate verification failed: ") +
           X509_verify_cert_error_string(verification);
  const char *reason = ERR_reason_error_string(ERR_peek_error());
  std::string message = std::string("net: TLS ") + operation + " failed";
  if (reason) message += std::string(": ") + reason;
  return message;
}

} // namespace

struct Session {
  explicit Session(int owned) : descriptor(owned) {}
  int descriptor;
  std::unique_ptr<SSL, decltype(&SSL_free)> ssl{nullptr, &SSL_free};
  bool verified = false;
  std::string pending_write;
};

Opened begin(net_support::socket_descriptor descriptor, const std::string &peer,
             const std::string &ca_file) {
  in_addr ipv4{};
  in6_addr ipv6{};
  if (peer.find('\0') != std::string::npos)
    return {nullptr, "net: TLS peer identity contains a NUL byte"};
  const bool ip = ::inet_pton(AF_INET, peer.c_str(), &ipv4) == 1 ||
                  ::inet_pton(AF_INET6, peer.c_str(), &ipv6) == 1;
  if (!ip && !dns_name(peer)) return {nullptr, "net: TLS requires a DNS name or numeric IP identity"};

  ERR_clear_error();
  std::unique_ptr<SSL_CTX, decltype(&SSL_CTX_free)> context(SSL_CTX_new(TLS_client_method()), &SSL_CTX_free);
  if (!context || SSL_CTX_set_min_proto_version(context.get(), TLS1_2_VERSION) != 1)
    return {nullptr, "net: TLS client context initialization failed"};
  SSL_CTX_set_verify(context.get(), SSL_VERIFY_PEER, nullptr);
  SSL_CTX_set_options(context.get(), SSL_OP_NO_COMPRESSION | SSL_OP_NO_RENEGOTIATION);
  SSL_CTX_set_max_cert_list(context.get(), 128 * 1024);
  if (!use_trust(context.get(), ca_file))
    return {nullptr, "net: TLS could not load the configured trust certificates"};

  auto session = std::make_shared<Session>(descriptor);
  session->ssl.reset(SSL_new(context.get()));
  if (!session->ssl) return {nullptr, "net: TLS session initialization failed"};
  SSL *ssl = session->ssl.get();
  auto *parameters = SSL_get0_param(ssl);
  if (ip) {
    if (X509_VERIFY_PARAM_set1_ip_asc(parameters, peer.c_str()) != 1)
      return {nullptr, "net: TLS IP verification configuration failed"};
  } else {
    X509_VERIFY_PARAM_set_hostflags(parameters, X509_CHECK_FLAG_NO_PARTIAL_WILDCARDS |
                                                   X509_CHECK_FLAG_NEVER_CHECK_SUBJECT);
    if (SSL_set1_host(ssl, peer.c_str()) != 1 || SSL_set_tlsext_host_name(ssl, peer.c_str()) != 1)
      return {nullptr, "net: TLS hostname verification configuration failed"};
  }
  const auto *method = socket_method();
  BIO *bio = method ? BIO_new(method) : nullptr;
  if (!bio) return {nullptr, "net: TLS socket BIO initialization failed"};
  BIO_set_data(bio, &session->descriptor);
  BIO_set_init(bio, 1);
  SSL_set_bio(ssl, bio, bio);
  SSL_set_connect_state(ssl);
  SSL_set_mode(ssl, SSL_MODE_ENABLE_PARTIAL_WRITE);
  return {std::move(session), {}};
}

net_support::ConnectProgress poll(Session &session) {
  if (session.verified) return {true, {}};
  SSL *ssl = session.ssl.get();
  ERR_clear_error();
  const int accepted = SSL_connect(ssl);
  if (accepted == 1) {
    if (SSL_get_verify_result(ssl) != X509_V_OK || !SSL_get0_peer_certificate(ssl))
      return {false, "net: TLS peer did not present a verified certificate"};
    session.verified = true;
    return {true, {}};
  }
  const int code = SSL_get_error(ssl, accepted);
  if (code == SSL_ERROR_WANT_READ || code == SSL_ERROR_WANT_WRITE) return {};
  return {false, tls_error(ssl, "handshake")};
}

net_support::Transferred receive(Session &session, std::int64_t wanted) {
  net_support::Transferred received;
  if (!session.verified) {
    received.error = "net: poll the pending TLS handshake before receiving";
    return received;
  }
  if (!session.pending_write.empty()) {
    received.error = "net: a pending TLS write must complete before receiving";
    return received;
  }
  if (wanted < 1) {
    received.error = "net: a TLS read must ask for at least one byte";
    return received;
  }
  std::string bytes(static_cast<std::size_t>(std::min<std::int64_t>(wanted, max_transfer)), '\0');
  std::size_t count = 0;
  SSL *ssl = session.ssl.get();
  ERR_clear_error();
  const int read = SSL_read_ex(ssl, bytes.data(), bytes.size(), &count);
  if (read == 1) {
    bytes.resize(count);
    received.data = std::move(bytes);
    received.count = static_cast<std::int64_t>(count);
    return received;
  }
  const int code = SSL_get_error(ssl, read);
  if (code == SSL_ERROR_WANT_READ || code == SSL_ERROR_WANT_WRITE) received.would_block = true;
  else if (code == SSL_ERROR_ZERO_RETURN) received.closed = true;
  else received.error = tls_error(ssl, "read");
  return received;
}

net_support::Transferred send_some(Session &session, const std::string &data, std::size_t offset) {
  net_support::Transferred sent;
  if (!session.verified) {
    sent.error = "net: poll the pending TLS handshake before sending";
    return sent;
  }
  if (offset > data.size()) {
    sent.error = "net: TLS write offset exceeds the data length";
    return sent;
  }
  const std::string_view chunk = std::string_view(data).substr(offset, max_transfer);
  // SSL_write_ex requires identical data and buffer address after WANT_*. Keep
  // one bounded owned copy until OpenSSL consumes it.
  if (session.pending_write.empty()) {
    if (chunk.empty()) return sent;
    session.pending_write.assign(chunk);
  } else if (session.pending_write != chunk) {
    sent.error = "net: retry a pending TLS write with the same bytes";
    return sent;
  }
  std::size_t count = 0;
  SSL *ssl = session.ssl.get();
  ERR_clear_error();
  const int written = SSL_write_ex(ssl, session.pending_write.data(), session.pending_write.size(), &count);
  if (written == 1) {
    session.pending_write.clear();
    sent.count = static_cast<std::int64_t>(count);
    return sent;
  }
  const int code = SSL_get_error(ssl, written);
  if (code == SSL_ERROR_WANT_READ || code == SSL_ERROR_WANT_WRITE) sent.would_block = true;
  else sent.error = tls_error(ssl, "write");
  return sent;
}

} // namespace ny::tls_support

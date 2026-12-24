#include "keyring_support.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <limits>
#include <thread>

#ifdef NIL_ENABLE_LIBSECRET_KEYRING
#include <gio/gio.h>
// libsecret owns Secret Service session negotiation and crypto. The path API
// lets our GDBus calls decline prompts without requesting one from the daemon.
#define SECRET_API_SUBJECT_TO_CHANGE
#include <libsecret/secret.h>
#endif

namespace ny::keyring_support {

namespace {
using Clock = std::chrono::steady_clock;
constexpr auto operation_timeout = std::chrono::seconds(5);
constexpr std::size_t maximum_secret_bytes = 8192;
std::atomic<std::int64_t> tickets{1};

Reply terminal(const char *status, const char *complaint = "") {
  return {status, {}, complaint, true};
}

bool namespace_char(char ch) {
  return (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') ||
         (ch >= '0' && ch <= '9') || ch == '.' || ch == '_' || ch == '-';
}
} // namespace

struct Operation {
  Clock::time_point deadline = Clock::now() + operation_timeout;
  std::atomic<bool> completed{false};
  Reply result;
#ifdef NIL_ENABLE_LIBSECRET_KEYRING
  std::unique_ptr<GCancellable, decltype(&g_object_unref)> cancellation{
      g_cancellable_new(), &g_object_unref};
#endif
};

std::int64_t next_ticket() noexcept {
  auto ticket = tickets.load(std::memory_order_relaxed);
  while (ticket < (std::numeric_limits<std::int64_t>::max)()) {
    if (tickets.compare_exchange_weak(ticket, ticket + 1, std::memory_order_relaxed))
      return ticket;
  }
  return 0;
}

#ifdef NIL_ENABLE_LIBSECRET_KEYRING
namespace {
constexpr unsigned maximum_workers = 16;
std::atomic<unsigned> active_workers{0};
constexpr char bus_name[] = "org.freedesktop.secrets";
constexpr char service_path[] = "/org/freedesktop/secrets";
constexpr char secret_service[] = "org.freedesktop.Secret.Service";
constexpr char secret_collection[] = "org.freedesktop.Secret.Collection";
constexpr char secret_item[] = "org.freedesktop.Secret.Item";
constexpr char encrypted_algorithm[] = "dh-ietf1024-sha256-aes128-cbc-pkcs7";
constexpr char schema[] = "org.nilframework.Keyring.v1";

template<typename T>
using Object = std::unique_ptr<T, decltype(&g_object_unref)>;
using Error = std::unique_ptr<GError, decltype(&g_error_free)>;
using Variant = std::unique_ptr<GVariant, decltype(&g_variant_unref)>;
using Secret = std::unique_ptr<SecretValue, decltype(&secret_value_unref)>;

bool reserve_worker() noexcept {
  auto used = active_workers.load(std::memory_order_relaxed);
  while (used < maximum_workers) {
    if (active_workers.compare_exchange_weak(used, used + 1, std::memory_order_relaxed))
      return true;
  }
  return false;
}

struct ReleaseWorker {
  ~ReleaseWorker() { active_workers.fetch_sub(1, std::memory_order_relaxed); }
};

struct RequestContext {
  Operation &operation;
  std::unique_ptr<GMainContext, decltype(&g_main_context_unref)> context{
      g_main_context_new(), &g_main_context_unref};
  std::unique_ptr<GMainLoop, decltype(&g_main_loop_unref)> loop{
      g_main_loop_new(context.get(), FALSE), &g_main_loop_unref};
  std::unique_ptr<GSource, decltype(&g_source_unref)> deadline_source{
      g_timeout_source_new(static_cast<guint>(
          std::chrono::duration_cast<std::chrono::milliseconds>(operation_timeout).count())),
      &g_source_unref};

  explicit RequestContext(Operation &pending) : operation(pending) {
    g_main_context_push_thread_default(context.get());
    g_source_set_ready_time(deadline_source.get(), g_get_monotonic_time() +
        std::max<std::int64_t>(0, std::chrono::duration_cast<std::chrono::microseconds>(
            operation.deadline - Clock::now()).count()));
    g_source_set_callback(deadline_source.get(), [](gpointer cancel) -> gboolean {
      g_cancellable_cancel(G_CANCELLABLE(cancel));
      return G_SOURCE_REMOVE;
    }, operation.cancellation.get(), nullptr);
    g_source_attach(deadline_source.get(), context.get());
  }

  ~RequestContext() {
    g_source_destroy(deadline_source.get());
    g_main_context_pop_thread_default(context.get());
  }

  template<typename Start>
  Object<GAsyncResult> await(Start start) {
    struct Completion {
      GMainLoop *loop;
      GAsyncResult *result = nullptr;
    } completion{loop.get()};
    start([](GObject *, GAsyncResult *result, gpointer data) {
      auto &ready = *static_cast<Completion *>(data);
      ready.result = G_ASYNC_RESULT(g_object_ref(result));
      g_main_loop_quit(ready.loop);
    }, &completion);
    if (!completion.result) g_main_loop_run(loop.get());
    return Object<GAsyncResult>(completion.result, &g_object_unref);
  }

  Variant call(GDBusConnection *connection, const char *name, const char *path,
               const char *interface, const char *method, GVariant *arguments,
               const GVariantType *reply, GError **error) {
    auto result = await([&](GAsyncReadyCallback complete, gpointer data) {
      g_dbus_connection_call(connection, name, path, interface, method,
          arguments, reply, G_DBUS_CALL_FLAGS_NO_AUTO_START, -1,
          operation.cancellation.get(), complete, data);
    });
    return Variant(g_dbus_connection_call_finish(connection, result.get(), error), &g_variant_unref);
  }
};

struct CloseSession {
  GDBusConnection *connection;
  const char *owner;
  const char *path;

  ~CloseSession() {
    if (path)
      g_dbus_connection_call(connection, owner, path, "org.freedesktop.Secret.Session",
          "Close", nullptr, nullptr, G_DBUS_CALL_FLAGS_NO_AUTO_START, 1000,
          nullptr, nullptr, nullptr);
  }
};

bool missing_service(const GError *error) {
  return error &&
      (g_error_matches(error, G_DBUS_ERROR, G_DBUS_ERROR_NAME_HAS_NO_OWNER) ||
       g_error_matches(error, G_DBUS_ERROR, G_DBUS_ERROR_SERVICE_UNKNOWN) ||
       g_error_matches(error, G_DBUS_ERROR, G_DBUS_ERROR_NO_REPLY) ||
       g_error_matches(error, G_DBUS_ERROR, G_DBUS_ERROR_DISCONNECTED) ||
       g_error_matches(error, G_IO_ERROR, G_IO_ERROR_CLOSED) ||
       g_error_matches(error, G_IO_ERROR, G_IO_ERROR_CANCELLED) ||
       g_error_matches(error, G_IO_ERROR, G_IO_ERROR_TIMED_OUT));
}

bool locked_collection(const GError *error) {
  if (!error) return false;
  if (g_error_matches(error, SECRET_ERROR, SECRET_ERROR_IS_LOCKED)) return true;
  std::unique_ptr<gchar, decltype(&g_free)> name(g_dbus_error_get_remote_error(error), &g_free);
  return g_strcmp0(name.get(), "org.freedesktop.Secret.Error.IsLocked") == 0;
}

Reply classify(GError *error, const char *failure) {
  if (locked_collection(error)) return terminal("unavailable", "The default keyring collection is locked.");
  if (missing_service(error)) return terminal("unavailable", "No usable Secret Service session is available.");
  return terminal("failure", failure);
}

Variant attributes(const std::string &application, const std::string &account) {
  GVariantBuilder builder;
  g_variant_builder_init(&builder, G_VARIANT_TYPE("a{ss}"));
  g_variant_builder_add(&builder, "{ss}", "xdg:schema", schema);
  g_variant_builder_add(&builder, "{ss}", "application", application.c_str());
  g_variant_builder_add(&builder, "{ss}", "account", account.c_str());
  return Variant(g_variant_ref_sink(g_variant_builder_end(&builder)), &g_variant_unref);
}

Reply execute(Operation &operation, Action action, const std::string &application,
              const std::string &account, Secret stored_value) {
  RequestContext runner(operation);
  GError *raw_error = nullptr;
  auto bus_result = runner.await([&](GAsyncReadyCallback callback, gpointer data) {
    g_bus_get(G_BUS_TYPE_SESSION, operation.cancellation.get(), callback, data);
  });
  Object<GDBusConnection> bus(g_bus_get_finish(bus_result.get(), &raw_error), &g_object_unref);
  Error error(raw_error, &g_error_free);
  if (!bus) return terminal("unavailable", "The desktop session bus is unavailable.");
  auto call = [&](const char *name, const char *path, const char *interface, const char *method,
                  GVariant *arguments, const GVariantType *output) {
    GError *failure = nullptr;
    auto response = runner.call(bus.get(), name, path, interface, method, arguments, output, &failure);
    error.reset(failure);
    return response;
  };

  auto owner = call("org.freedesktop.DBus", "/org/freedesktop/DBus",
      "org.freedesktop.DBus", "GetNameOwner", g_variant_new("(s)", bus_name), G_VARIANT_TYPE("(s)"));
  if (!owner) return classify(error.get(), "Could not identify the active Secret Service.");
  const gchar *name = nullptr;
  g_variant_get(owner.get(), "(&s)", &name);
  if (!g_dbus_is_unique_name(name)) return terminal("failure", "Secret Service returned an invalid owner.");

  auto alias = call(name, service_path, secret_service, "ReadAlias",
      g_variant_new("(s)", "default"), G_VARIANT_TYPE("(o)"));
  if (!alias) return classify(error.get(), "Could not find the default keyring collection.");
  const gchar *collection = nullptr;
  g_variant_get(alias.get(), "(&o)", &collection);
  if (g_strcmp0(collection, "/") == 0)
    return terminal("unavailable", "There is no default keyring collection.");

  auto lock = call(name, collection, "org.freedesktop.DBus.Properties", "Get",
      g_variant_new("(ss)", secret_collection, "Locked"), G_VARIANT_TYPE("(v)"));
  if (!lock) return classify(error.get(), "Could not check the default keyring collection.");
  GVariant *locked = nullptr;
  g_variant_get(lock.get(), "(v)", &locked);
  Variant state(locked, &g_variant_unref);
  if (!g_variant_is_of_type(state.get(), G_VARIANT_TYPE_BOOLEAN))
    return terminal("failure", "Secret Service returned an invalid keyring property.");
  if (g_variant_get_boolean(state.get()))
    return terminal("unavailable", "The default keyring collection is locked.");
  if (action == Action::available) return terminal("ready");

  auto match = attributes(application, account);
  std::string item;
  if (action != Action::store) {
    auto listed = call(name, collection, secret_collection, "SearchItems",
        g_variant_new("(@a{ss})", g_variant_ref(match.get())), G_VARIANT_TYPE("(ao)"));
    if (!listed) return classify(error.get(), "The keyring lookup failed.");
    Variant matches(g_variant_get_child_value(listed.get(), 0), &g_variant_unref);
    const auto count = g_variant_n_children(matches.get());
    if (count == 0) return terminal("missing");
    if (count != 1) return terminal("failure", "The keyring has ambiguous items for this account.");
    Variant path(g_variant_get_child_value(matches.get(), 0), &g_variant_unref);
    item = g_variant_get_string(path.get(), nullptr);
  }

  if (action == Action::remove) {
    auto reply = call(name, item.c_str(), secret_item, "Delete", nullptr, G_VARIANT_TYPE("(o)"));
    if (!reply) return classify(error.get(), "The keyring removal failed.");
    const gchar *prompt = nullptr;
    g_variant_get(reply.get(), "(&o)", &prompt);
    return g_strcmp0(prompt, "/") == 0 ? terminal("ready") :
        terminal("unavailable", "Keyring removal requires desktop interaction.");
  }

  auto session_result = runner.await([&](GAsyncReadyCallback callback, gpointer data) {
    secret_service_open(SECRET_TYPE_SERVICE, name, SECRET_SERVICE_OPEN_SESSION,
        operation.cancellation.get(), callback, data);
  });
  raw_error = nullptr;
  Object<SecretService> session(secret_service_open_finish(session_result.get(), &raw_error), &g_object_unref);
  error.reset(raw_error);
  if (!session) return classify(error.get(), "Could not open a keyring transfer session.");
  const auto *session_path = secret_service_get_session_dbus_path(session.get());
  const CloseSession release_session{bus.get(), name, session_path};
  if (!session_path) return terminal("failure", "Secret Service returned no keyring session.");
  if (g_strcmp0(secret_service_get_session_algorithms(session.get()), encrypted_algorithm) != 0)
    return terminal("unavailable", "Secret Service did not negotiate an encrypted transfer session.");

  if (action == Action::store) {
    GVariant *encoded = secret_service_encode_dbus_secret(session.get(), stored_value.get());
    if (!encoded) return terminal("failure", "Could not encode the keyring item.");
    GVariantBuilder properties;
    g_variant_builder_init(&properties, G_VARIANT_TYPE("a{sv}"));
    g_variant_builder_add(&properties, "{sv}", "org.freedesktop.Secret.Item.Label",
                           g_variant_new_string(application.c_str()));
    g_variant_builder_add(&properties, "{sv}", "org.freedesktop.Secret.Item.Attributes", match.get());
    auto reply = call(name, collection, secret_collection, "CreateItem",
        g_variant_new("(@a{sv}@(oayays)b)", g_variant_builder_end(&properties), encoded, TRUE),
        G_VARIANT_TYPE("(oo)"));
    if (!reply) return classify(error.get(), "The keyring write failed.");
    const gchar *path = nullptr;
    const gchar *prompt = nullptr;
    g_variant_get(reply.get(), "(&o&o)", &path, &prompt);
    if (g_strcmp0(prompt, "/") != 0)
      return terminal("unavailable", "The keyring write requires desktop interaction.");
    return g_strcmp0(path, "/") != 0 ? terminal("ready") :
        terminal("failure", "Secret Service did not create the keyring item.");
  }

  auto reply = call(name, item.c_str(), secret_item, "GetSecret",
      g_variant_new("(o)", session_path), G_VARIANT_TYPE("((oayays))"));
  if (!reply) return classify(error.get(), "The keyring read failed.");
  Variant encoded(g_variant_get_child_value(reply.get(), 0), &g_variant_unref);
  Secret decoded(secret_service_decode_dbus_secret(session.get(), encoded.get()), &secret_value_unref);
  if (!decoded) return terminal("failure", "Could not decode the keyring item.");
  gsize length = 0;
  const char *value = secret_value_get(decoded.get(), &length);
  if (!value || !length || length > maximum_secret_bytes || !g_utf8_validate(value, length, nullptr))
    return terminal("failure", "The keyring item does not contain supported UTF-8 text.");
  return {"ready", std::string(value, length), "", true};
}

} // namespace
#endif

Started begin(Action action, std::string_view application, std::string_view account,
              std::string_view secret) {
  if (action != Action::available) {
    if (application.empty() || application.size() > 128 ||
        !std::all_of(application.begin(), application.end(), namespace_char))
      return {{}, "keyring: expected an ASCII application namespace of 1 to 128 bytes"};
    if (account.empty() || account.size() > 512 ||
        !std::all_of(account.begin(), account.end(), [](unsigned char ch) { return ch >= 33 && ch <= 126; }))
      return {{}, "keyring: expected a printable ASCII account of 1 to 512 bytes"};
  }
  if (action == Action::store &&
      (secret.empty() || secret.size() > maximum_secret_bytes || secret.find('\0') != std::string_view::npos))
    return {{}, "keyring: expected nonempty UTF-8 secret text of at most 8192 bytes"};

  auto operation = std::make_shared<Operation>();
#ifdef NIL_ENABLE_LIBSECRET_KEYRING
  if (action == Action::store && !g_utf8_validate(secret.data(), secret.size(), nullptr))
    return {{}, "keyring: expected valid UTF-8 secret text"};
  if (!reserve_worker()) return {{}, "keyring: too many desktop keyring operations are in progress"};
  try {
    Secret value(action == Action::store ? secret_value_new(secret.data(), secret.size(), "text/plain") : nullptr,
                 &secret_value_unref);
    std::thread([operation, action, app = std::string(application), key = std::string(account),
                 value = std::move(value)]() mutable {
      const ReleaseWorker slot;
      try {
        operation->result = execute(*operation, action, app, key, std::move(value));
      } catch (...) {
        operation->result = terminal("failure", "The desktop keyring operation failed.");
      }
      operation->completed.store(true, std::memory_order_release);
    }).detach();
  } catch (...) {
    active_workers.fetch_sub(1, std::memory_order_relaxed);
    return {{}, "keyring: could not start a desktop keyring worker"};
  }
#else
  operation->result = terminal("unavailable", "The desktop keyring is unavailable in this interpreter build.");
  operation->completed.store(true, std::memory_order_release);
#endif
  return {std::move(operation), {}};
}

Reply poll(Operation &operation) {
  if (operation.completed.load(std::memory_order_acquire)) return std::move(operation.result);
  if (Clock::now() >= operation.deadline) {
    cancel(operation);
    return terminal("unavailable", "The desktop keyring did not respond before the deadline.");
  }
  return {};
}

void cancel(Operation &operation) noexcept {
#ifdef NIL_ENABLE_LIBSECRET_KEYRING
  g_cancellable_cancel(operation.cancellation.get());
#else
  (void)operation;
#endif
}

} // namespace ny::keyring_support

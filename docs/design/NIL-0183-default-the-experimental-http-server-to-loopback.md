# NIL-0183: Default the experimental HTTP server to loopback

- **Status** Implemented in the experimental Ny and native HTTP server.
- **Scope** IPv4 listener selection in the optional `ml_nyhttp` provider.

## Context

A developer can start the experimental server by supplying only a port.
An omitted host should keep the service local. A configuration error must
never broaden the set of interfaces on which it listens.

## Decision

[Ny server configuration](../../nilstd/experimental/net/http_server/server.ny)
defaults to `127.0.0.1`. The port-only constructor inherits this address.
The [native provider](../../nilstd/native/net/http_server/http_parse.cpp) uses
the same IPv4 loopback address when its host argument is null.

Explicit hosts must be numeric IPv4 addresses. An empty string, hostname,
IPv6 literal or malformed address causes creation to return `-1` before
opening a socket. The caller can read the diagnostic with
`ml_http_server_error()`. A valid address that the operating system
cannot bind also fails without retrying on a different interface.

## Compatibility and verification

Callers that need a specific interface must supply its address. An
explicit `0.0.0.0` still selects all IPv4 interfaces. The default port
remains 8080. This provider is experimental and is absent from the
standard SDK.

On Linux with Python 3, a C++17 compiler and GNU ld, run the
[regression test](../../nilstd/tests/native/test_http_server_host.py) from the
repository root.

```sh
python3 -B nilstd/tests/native/test_http_server_host.py -v
```

The test checks the Ny defaults and substitutes local functions for
socket operations in the native provider. It checks address selection,
rejection before socket creation and cleanup after a simulated bind
failure without opening a listener.

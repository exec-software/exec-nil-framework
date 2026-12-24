@pragma once

# nil.std.net provides transport-independent HTTP protocol values and
# request/response construction (http.ny), and TCP stream sockets backed by
# runtime intrinsics (socket.ny). Sockets are interpreter-backed; the native
# route does not carry them yet.
#
# http_client.matrix is the provider http.ny said it was waiting for: HTTP/1.1
# over those sockets, with declared, chunked and streamed bodies. Deliberately a
# client and not a library -- no pool, no redirects, no cookies, no retry, each
# of which is a policy that hides something when it sits inside a transport.
#
# The HTTP server, WebSocket, IMAP and SMTP designs remain under experimental/
# until a built provider and route-level integration tests ship with the SDK.
package nil.std.net

import nil.std.net.http
import nil.std.net.http_client
import nil.std.net.socket

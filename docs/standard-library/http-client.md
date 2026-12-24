# HTTP client

`nil.std.net.http_client` — HTTP/1.1 over `nil.std.net`'s sockets.

`nil.std.net` has had the protocol values since before it had sockets, and
`http.ny` said in its own comments that network I/O was "intentionally absent
from this active module until an HTTP provider is built and tested". This is
that provider.

It is deliberately a client and not a library. No connection pool, no redirect
following, no cookie jar, no retry. Each of those is a policy, and a policy
inside a transport is a policy nobody can see: a retry hides a server that is
failing, a redirect hides a URL that moved, a pool hides which connection a
request went down. A caller who wants one writes four lines and owns the
decision.

Interpreter-backed, like the sockets under it.

## One request

```matrix
consider nil.std.net::request with host being "127.0.0.1", port being 8080,
        method being "GET", path being "/v1/models", headers being "", body being "",
        timeout-ms being 10000
    when Result.Ok holding answered then
        say formatted "{answered.status}: {answered.body}"
    when Result.Error holding why then say why
    otherwise evaluate 0
end consider
```

`request` opens a connection, sends, reads the whole answer and closes. `Host`,
`Content-Length` and `Connection` are written for you, because getting any of
them wrong is a protocol error rather than a preference; `headers` is the rest,
one field per line, each ended with `nil.std.net::carriage-return`.

A status that is not 200 is an **answer**, not an error. A client that turned a
404 into a failure would throw away the body that explains it.

## A body, however its length was stated

Three ways, all handled:

| How the server says it | What happens |
| --- | --- |
| `Content-Length` | exactly that many bytes are read |
| `Transfer-Encoding: chunked` | the pieces are joined; the sizes never reach the caller |
| neither | the body is everything up to the close |

## A stream

For an answer that arrives over time — tokens from a model server, an event
stream — read the head, decide, then take lines as they come.

```matrix
consider nil.std.net::connect-http with host being host, port being port
    when Result.Ok holding link then begin block
        evaluate nil.std.net::set-read-timeout with link being link, milliseconds being 40
        evaluate nil.std.net::send-request with link being link, method being "POST",
            path being "/v1/chat/completions", host-header being host-header,
            headers being headers, body being body
        evaluate nil.std.net::read-head with link being link

        repeat while (link.at-end) equals false
            consider nil.std.net::poll-line with link being link
                when Option.Some holding line then evaluate show with line being line
                otherwise evaluate draw-a-frame with nothing
            end consider
        end repeat
        evaluate nil.std.net::close-http with link being link
    end block
    otherwise evaluate 0
end consider
```

`poll-line` answers `None` both when nothing has arrived yet and when the stream
has finished. `link.at-end` tells those apart, and the caller has to look,
because the two mean opposite things.

Set a short deadline with `set-read-timeout` first. Without one the socket has no
deadline to miss and the read blocks, which is the whole thing `poll-line` exists
to avoid. `next-line` is the waiting version, for a caller with nothing else to
do.

## Why three outcomes for one read

A socket deadline and a closed socket are different facts, and a client that
confuses them either hangs or ends an answer halfway through. `ARRIVED`,
`NOTHING-YET` and `STREAM-CLOSED` name the three, and the runtime's deadline
error is the one error that does not mean the connection is finished.

## No TLS

`nil.std.net` has `begin_tls` and `poll_tls`, and this client does not use them.
Wiring them in needs its own decision about certificate verification, which is
not a thing to settle in passing: a client that accepts any certificate is worse
than one that refuses, because it looks like it is protecting something.

So: plain HTTP, for a server on your own machine or your own network. Anything
else needs the TLS question answered first.

## A note for anyone writing Matrix in `nil.std.net`

`http.ny` declares an `http_method` enum in the same module, and Matrix folds
case, so a local binding named `head` becomes its `HEAD` variant. That resolved
one way through the ordinary route and another through the SDK's strict
packaging, which is where it was caught. Bindings in this module avoid the
method names.

## What is checked

`nil.http-client-routes` runs the client against a socket server that answers in
every shape at once: a declared length, a chunked body, a body ended only by the
close, a request body echoed back, a 404 with a message in it, and a stream that
pauses between frames so the client has to come back for more. The stream check
also asserts that the client *did* come back empty-handed at least once, since
a client that blocked would otherwise pass.

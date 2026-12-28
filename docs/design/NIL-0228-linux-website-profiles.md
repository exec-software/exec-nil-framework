# NIL-0228: Select a website profile when mounting a Linux view

**Status:** Implemented as an optional Linux GTK4 extension in the hosted SDK.

## Problem

A browser needs its website storage to survive restarting the application.
An ordinary embedded view should continue using its existing provider defaults.
The v1 API table has no profile argument, and a session cannot change its
storage directory after mounting.

## Decision

Expose `webview.v1.mount_profile(i64, text) -> Result<i64,text>`.
The [GTK4 extension header](../../common/webview_gtk4_v1.h) declares the
optional C function `nilwebview_provider_v1_mount_profile_gtk4`. It takes a
provider context, a borrowed GTK box, a `nilwv_text_v1` by value and a result
pointer. Directory bytes are borrowed only for the call. An asynchronous
provider must copy them. Keep the base table and ordinary mount unchanged.

The runtime validates the text and requires an absolute Linux path. It checks
the optional symbol before reserving the slot. Both mount operations share
the same UI thread, capacity, handle, event and close rules. A failed profile
request returns a checked error and never falls back to ordinary storage.
Browser navigation and page permissions remain separate decisions.

The application chooses an existing private directory owned by the current
user and holds the lock that excludes concurrent applications. The provider
enforces its storage rules and owns the data and cache below the directory.
The mount operation neither creates directories nor locks them. On the UI
thread the VM detaches the UI and closes providers before releasing application
file locks at invocation end or VM destruction. Early release would allow
a second application to change storage while the provider was closing. See the
[UI manual](../standard-library/ui.md#persistent-website-profiles-on-linux).

## Tradeoffs

A provider may implement ordinary mounts without profiles. Callers must
handle that case and decide whether to offer an explicit temporary session.
Passing a path leaves filesystem policy with the components that manage its
lifetime. The SDK tests can verify the boundary independently of WebKit.
Storage across restarts requires a provider and application integration test.
All remaining file locks stay held for the duration of provider teardown.
This can delay a waiting application until shutdown completes.

## Verification

Build with LLVM, GTK4, Xvfb and xauth available. Run the checked ABI and
display tests on a private display.

```sh
./djinn build
ctest --test-dir .execute/djinn-void/cmake --no-tests=error --output-on-failure \
  -R '^nil[.](webview-(runtime|intrinsic-contract)|ui-(display|intrinsic-contract)|durable-vm-lifecycle)$'
```

The fixtures cover malformed signatures, missing symbols, invalid directory
text, exact UTF-8 byte lengths, failed mounts, reuse, cross-context access,
the 32-view limit and teardown. The synthetic libraries hide their private
C++ types so that separately loaded peers cannot share constructors for
different internal layouts. Only their explicit ABI exports are visible.
The VM lifecycle test checks that a second lock owner is refused inside
provider destruction and can acquire the same file after cleanup returns.

# NIL-0252: Receive browser link requests separately from navigation

**Status:** Implemented on hosted Linux with a matching WebView provider.

## Problem

Browser applications need to decide where to display an explicitly requested
new window. Existing embedded applications must retain their navigation policy.
A request for a new panel must leave the current view and its event queues intact.

## Decision

Adopt the compiler runtime from NIL-0251 and the matching optional
[browser header](https://github.com/exec-software/exec-nilf-webview/blob/2a00c287435f381b784232434ebb30ab502bb1ac/native/include/nilwebview/browser_v1.h).
After enabling browser mode on a mounted view, the host may enable link
requests for that view with command 10. Command 11 consumes one proposed
HTTP(S) address, or returns empty text if there is no proposal. The address
has no event tag. Close and remount require a fresh opt-in.

The external provider checks for a user-activated GET and cancels the
native window. The host decides whether to open a panel. NIL checks reply
shape and lifetime. Existing browser events, operation results, message
origins, downloads, profiles and the v1 table are unchanged.

## Tradeoffs

The host must pump events and explicitly poll for proposals. It must treat
each URL as untrusted input. No proposal carries permission, opener state
or a promise that the destination will be visited. Older providers can
refuse these commands while retaining ordinary navigation.

## Verification

Build the SDK with Djinn, then run the two WebView contracts.

```sh
ctest --test-dir .execute/djinn-void/cmake --output-on-failure -R '^nil[.]webview-(runtime|intrinsic-contract)$'
```

Check disabled and legacy behavior, malformed replies, copied links, queue
isolation, stale handles and empty drains across VM, bundles, JIT and linked
programs. With the external `nilwebview.links` book and a matching Linux
provider, enable and poll on a real mounted profile in strict VM and native
clients. Check that remounting resets opt-in. The provider's separate WebKit
gesture tests cover user activation and cancellation of native windows.

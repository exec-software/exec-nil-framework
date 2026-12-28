# NIL-0239: Require explicit host decisions for WebView downloads

**Status:** Available in the hosted Linux SDK with a compatible provider.

## Problem

Browser applications need to offer downloads without giving a page
permission to select a filesystem destination. Applications using the
original embedding contract must continue to work with older providers.

## Decision

Expose the optional [download commands](../standard-library/ui.md#approved-downloads-on-linux)
through the same checked interface on the VM and LLVM. The host opts in
per view and drains proposals. Acceptance takes a positive transfer ID
and an absolute destination chosen by the host. Cancellation takes only
the ID. The runtime forwards the decision to the configured provider
and grants no additional filesystem capability.

## Tradeoffs

The provider and application must agree on the event document. The
framework preserves its UTF-8 bytes without interpreting provider-specific
fields. The application owns the decision UI. An unsupported backend
returns a checked error, so the host can hide its download controls.

## Verification

Run `nil.webview-runtime` and `nil.webview-intrinsic-contract` after
`./djinn build --offline`. The synthetic Linux provider reports one
proposal and a drained queue, checks the destination bytes and verifies
a cancellation. No test transfer writes to disk. Test the legacy provider
separately and verify that a failed download request leaves its window usable.

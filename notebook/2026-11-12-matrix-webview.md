# Matrix WebView qualification · 12–13 November 2026

The initial Matrix bridge supported asynchronous results from WebView2,
WebKitGTK 6 and WKWebView. The application explicitly authorizes a
navigation. Redirects and page-initiated requests require further approval.
Popups, downloads and native host commands remain outside this profile.

The bridge passed 57 host and 28 intrinsic checks plus four routes with a
synthetic provider. Browser behavior had a separate test. At WebView
`63d3e49` and framework `e7bc2a0`, Linux, Windows, Intel macOS and Apple
Silicon each ran 17 browser groups through textual NIL, binary NIL, AOT
and JIT. Each also ran four synthetic-provider routes, 209 shared controls
and 36 JavaScript checks.

The [provider qualification](https://github.com/exec-software/exec-nil-framework-webview/blob/63d3e49d953179c81231402cf07dc7d6dbe17939/docs/platform-support.md)
records engine versions and cleanup limits. The result applies to that API
profile. It did not replace an installed SDK or port every archived feature.

## Component notes

- [NIL Compiler](https://github.com/exec-software/exec-nilf-compiler/blob/v1-rc.1/notebook/2026-11-12-matrix-webview.md) — WebView provider contracts

---

Source record · NIL Framework `22516aa` · `notebook/2026-11-12-matrix-webview.md`

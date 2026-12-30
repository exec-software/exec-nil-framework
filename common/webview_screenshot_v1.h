/* One explicitly selected OS portal window, parented to an owned WebView.
 * Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT */
#ifndef NILWEBVIEW_SCREENSHOT_V1_H
#define NILWEBVIEW_SCREENSHOT_V1_H
#ifndef NILWEBVIEW_PROVIDER_V1_H
#error "Include the provider ABI before the screenshot extension"
#endif

#define NILWV_SCREENSHOT_V1_SYMBOL "nilwebview_provider_v1_screenshot"
#define NILWV_SCREENSHOT_MAX_AXIS UINT32_C(4096)
#define NILWV_SCREENSHOT_MAX_PIXELS UINT64_C(8388608)
#define NILWV_SCREENSHOT_MAX_PNG UINT64_C(36175872)
#define NILWV_SCREENSHOT_CHUNK UINT64_C(196608)

enum nilwv_screenshot_command_v1 {
    NILWV_SCREENSHOT_PROBE = 1,
    NILWV_SCREENSHOT_BEGIN = 2,
    NILWV_SCREENSHOT_POLL = 3,
    NILWV_SCREENSHOT_READ = 4,
    NILWV_SCREENSHOT_CANCEL = 5
};

/* PROBE returns "pending", "available", or "unavailable". It never captures.
 * BEGIN requires an owned mapped native parent. It requests a single new OS
 * Window selection and returns a positive decimal ticket. PROBE and BEGIN
 * take empty text. POLL takes that ticket and returns pending, cancelled, or
 * ready with width, height and byte count as JSON. READ takes ticket:offset
 * and returns one independently Base64-encoded PNG slice. CANCEL releases
 * the pending or ready ticket. A native caller must only BEGIN in response to
 * its own explicit per-call approval. Native UI owns OS source selection.
 * There are no inputs for filenames, window titles, or other capture modes.
 * All successful results use result.number = 0. Older providers have no
 * symbol and are unavailable. */
typedef void (NILWV_CALL *nilwv_screenshot_v1_fn)(
    nilwv_context_v1 *, int64_t, int64_t, nilwv_text_v1, nilwv_result_v1 *);

#endif

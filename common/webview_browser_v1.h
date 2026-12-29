/* Optional engine-managed navigation for a mounted WebView.
 * Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT
 */
#ifndef NILWEBVIEW_BROWSER_V1_H
#define NILWEBVIEW_BROWSER_V1_H
#ifndef NILWEBVIEW_PROVIDER_V1_H
#error "Include the checked WebView provider ABI before browser navigation"
#endif

#define NILWV_BROWSER_V1_SYMBOL "nilwebview_provider_v1_browser"

enum nilwv_browser_command_v1 {
    NILWV_BROWSER_ENABLE = 1,
    NILWV_BROWSER_BACK = 2,
    NILWV_BROWSER_FORWARD = 3,
    NILWV_BROWSER_RELOAD = 4,
    NILWV_BROWSER_STOP = 5,
    NILWV_BROWSER_CAN_BACK = 6,
    NILWV_BROWSER_CAN_FORWARD = 7,
    NILWV_BROWSER_POLL = 8,
    NILWV_BROWSER_URI = 9,
    NILWV_BROWSER_ENABLE_LINKS = 10,
    NILWV_BROWSER_POLL_LINK = 11
};

enum nilwv_browser_event_v1 {
    NILWV_BROWSER_STARTED = 1,
    NILWV_BROWSER_REDIRECTED = 2,
    NILWV_BROWSER_COMMITTED = 3,
    NILWV_BROWSER_FINISHED = 4,
    NILWV_BROWSER_FAILED = 5,
    NILWV_BROWSER_URI_CHANGED = 6
};

/* ENABLE opts one ready, idle mounted view into engine-managed HTTP(S)
 * navigation until close. No new-window or permission grants. Continue using
 * the base poll call to pump native events and receive operation completions.
 * Actions return number=1. CAN_* return 0/1. URI returns number=0 and the
 * main view URI. POLL removes one event and returns its kind plus the main
 * view URI at notification time, or number=0 and empty text when drained.
 * These URIs are display state and never establish the sender of a message.
 * ENABLE_LINKS separately opts a browser into user-activated link requests.
 * POLL_LINK consumes one proposed HTTP(S) address, returning number=0 and
 * empty text when drained. No native window or navigation is authorized.
 * All text and handles follow the base ABI's ownership and lifetime rules. */
typedef void (NILWV_CALL *nilwv_browser_v1_fn)(
    nilwv_context_v1 *, int64_t window, int64_t command, nilwv_result_v1 *);

#endif

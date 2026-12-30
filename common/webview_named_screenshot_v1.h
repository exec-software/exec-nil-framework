/* Explicit named-window screenshot for a trusted native approval flow.
 * Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT */
#ifndef NILWEBVIEW_NAMED_SCREENSHOT_V1_H
#define NILWEBVIEW_NAMED_SCREENSHOT_V1_H
#ifndef NILWEBVIEW_PROVIDER_V1_H
#error "Include the provider ABI before the named screenshot extension"
#endif

#define NILWV_NAMED_SCREENSHOT_V1_SYMBOL "nilwebview_provider_v1_named_screenshot"
#define NILWV_NAMED_SCREENSHOT_QUERY_MAX UINT32_C(256)
#define NILWV_NAMED_SCREENSHOT_TITLE_MAX UINT32_C(1024)

enum nilwv_named_screenshot_command_v1 {
    NILWV_NAMED_SCREENSHOT_PREPARE = 1,
    NILWV_NAMED_SCREENSHOT_BEGIN = 2,
    NILWV_NAMED_SCREENSHOT_POLL = 3,
    NILWV_NAMED_SCREENSHOT_READ = 4,
    NILWV_NAMED_SCREENSHOT_CANCEL = 5,
    NILWV_NAMED_SCREENSHOT_PROBE = 6,
    NILWV_NAMED_SCREENSHOT_CHECK_OWNED = 7,
    NILWV_NAMED_SCREENSHOT_BEGIN_OWNED = 8
};

/* PROBE takes empty text and reports available or unavailable. It never
 * lists titles or captures. PREPARE returns {"ticket":"<opaque>","title":"<one matching title>"} for
 * native human approval. No pixels are taken here. BEGIN consumes that ticket
 * after explicit approval and returns the same ticket on success. POLL,
 * READ (ticket:offset) and CANCEL release/read the result with the same PNG
 * bounds and shape as the interactive portal extension. The named and portal
 * ticket namespaces cannot call each other's capture path. CHECK_OWNED
 * reports "owned" or "external" for that exact unconsumed ticket.
 * BEGIN_OWNED consumes the ticket only as an attempt to capture a currently
 * registered native window in this context. Other windows require BEGIN
 * and the application's authorization. */
typedef void (NILWV_CALL *nilwv_named_screenshot_v1_fn)(
    nilwv_context_v1 *, int64_t, int64_t, nilwv_text_v1, nilwv_result_v1 *);

#endif

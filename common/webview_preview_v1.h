/* Isolated loopback browser surfaces for an owned WebView window.
 * Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT */
#ifndef NILWEBVIEW_PREVIEW_V1_H
#define NILWEBVIEW_PREVIEW_V1_H
#ifndef NILWEBVIEW_PROVIDER_V1_H
#error "Include the provider ABI before the preview extension"
#endif

#define NILWV_PREVIEW_V1_SYMBOL "nilwebview_provider_v1_preview"
#define NILWV_PREVIEW_SNAPSHOT_MAX_AXIS UINT32_C(4096)
#define NILWV_PREVIEW_SNAPSHOT_MAX_PIXELS UINT64_C(4194304)
#define NILWV_PREVIEW_SNAPSHOT_MAX_PNG UINT64_C(20971520)
#define NILWV_PREVIEW_SNAPSHOT_CHUNK UINT64_C(196608)
#define NILWV_PREVIEW_INSPECT_MAX_REPLY UINT64_C(65536)

enum nilwv_preview_command_v1 {
    NILWV_PREVIEW_OPEN = 1,
    NILWV_PREVIEW_BOUNDS = 2,
    NILWV_PREVIEW_BACK = 3,
    NILWV_PREVIEW_FORWARD = 4,
    NILWV_PREVIEW_RELOAD = 5,
    NILWV_PREVIEW_CLOSE = 6,
    NILWV_PREVIEW_STATE = 7,
    NILWV_PREVIEW_SNAPSHOT_BEGIN = 8,
    NILWV_PREVIEW_SNAPSHOT_POLL = 9,
    NILWV_PREVIEW_SNAPSHOT_READ = 10,
    NILWV_PREVIEW_SNAPSHOT_CANCEL = 11,
    NILWV_PREVIEW_INSPECT_BEGIN = 12,
    NILWV_PREVIEW_INSPECT_POLL = 13,
    NILWV_PREVIEW_INSPECT_CANCEL = 14
};

/* OPEN accepts an HTTP IPv4 loopback URL with an explicit port, distinct
 * from the owning page. BOUNDS accepts a JSON array of four logical-pixel
 * integers, or empty text to hide. STATE returns a JSON object. Other
 * non-snapshot operations carry empty text. The view does not share its session,
 * JavaScript channels, or native callbacks with the owning page. */

/* Snapshot commands capture only the currently mapped embedded preview's
 * visible pixels. BEGIN takes empty text and returns a positive decimal
 * ticket. POLL takes that ticket and returns {"status":"pending"} or
 * {"status":"ready","width":W,"height":H,"bytes":N}. READ takes
 * "<ticket>:<byte-offset>" and returns one independently Base64-encoded
 * PNG slice, without newlines. CANCEL takes the ticket and releases a
 * pending or ready capture. Tickets are owner-window scoped and expire on
 * view changes, cancellation, deadline, or disposal. Results never contain
 * a filename or bytes from a different surface. Older providers may reject
 * these additive commands. All successful results use result.number = 0. */
/* Inspection BEGIN takes empty text and returns an owner-scoped decimal
 * ticket. POLL takes the ticket and returns {"status":"pending"} or an object
 * with status "ready", URL, title, rendered text, truncation flag, total
 * message count, and a bounded array of console warnings/errors. CANCEL
 * releases that ticket. The fixed inspection never takes script from callers
 * and observes only the mapped owned Preview, never its parent document. */
typedef void (NILWV_CALL *nilwv_preview_v1_fn)(
    nilwv_context_v1 *, int64_t, int64_t, nilwv_text_v1, nilwv_result_v1 *);

#endif

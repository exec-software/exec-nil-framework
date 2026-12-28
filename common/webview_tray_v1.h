/* Optional desktop tray for the checked WebView provider.
 * Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT
 */
#ifndef NILWEBVIEW_TRAY_V1_H
#define NILWEBVIEW_TRAY_V1_H
#ifndef NILWEBVIEW_PROVIDER_V1_H
#error "Include the checked WebView provider ABI before the tray extension"
#endif

#define NILWV_TRAY_V1_SYMBOL "nilwebview_provider_v1_tray"
#define NILWV_TRAY_MAX_CONFIG_BYTES UINT64_C(16384)
#define NILWV_TRAY_MAX_ENTRIES INT64_C(12)

enum nilwv_tray_command_v1 {
    NILWV_TRAY_CREATE = 0,
    NILWV_TRAY_AVAILABLE = 1,
    NILWV_TRAY_TAKE_ACTION = 2,
    NILWV_TRAY_DESTROY = 3
};

/* One optional tray belongs to a ready Window in a provider context. Create
 * accepts LF-separated UTF-8: title, base64 PNG, then 1–12 menu labels.
 * An empty label is a separator. The first row is a label and is also the
 * icon's primary activation. Menu action numbers are one-based row indices.
 * Other calls take empty text. Create/destroy return number=1 on acceptance.
 * Availability is 0/1 and requires a registered native tray host. Taking an
 * action returns 0 if none is queued, or the row number if activated. Calls
 * return no text on success and obey the provider's thread/handle rules. */
typedef void (NILWV_CALL *nilwv_tray_v1_fn)(
    nilwv_context_v1 *, int64_t, int64_t, nilwv_text_v1, nilwv_result_v1 *);

#endif

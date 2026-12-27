/* Optional native GTK4 mount for WebView v1.
 * Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT
 * Include after the base provider_v1.h ABI. No change to its table size.
 */
#ifndef NILWEBVIEW_GTK4_V1_H
#define NILWEBVIEW_GTK4_V1_H
#ifdef __cplusplus
extern "C" {
#endif

/* Framework/provider boundary only. parent_box is a borrowed GtkBox from the
 * current execution's UI context. It must be empty, remain live during the
 * call and be released by the UI owner only after closing the child. The
 * result is a normal provider window ID with the same events and lifetime,
 * but show reveals only the child. Never pass native addresses to NIL code. */
typedef void (NILWV_CALL *nilwv_mount_gtk4_v1_fn)(nilwv_context_v1 *, void *, nilwv_result_v1 *);
NILWV_EXPORT void NILWV_CALL nilwebview_provider_v1_mount_gtk4(
    nilwv_context_v1 *context, void *parent_box, nilwv_result_v1 *out);

#ifdef __cplusplus
}
#endif
#endif

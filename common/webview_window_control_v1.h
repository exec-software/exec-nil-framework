/* Optional window controls for the checked WebView provider ABI.
 * Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT
 */
#ifndef NILWEBVIEW_WINDOW_CONTROL_V1_H
#define NILWEBVIEW_WINDOW_CONTROL_V1_H
#ifndef NILWEBVIEW_PROVIDER_V1_H
#error "Include the checked WebView provider ABI before window controls"
#endif

#define NILWV_WINDOW_CONTROL_V1_SYMBOL "nilwebview_provider_v1_window_control"
#define NILWV_CONFIGURE_MODAL_V1_SYMBOL "nilwebview_provider_v1_configure_modal"
#define NILWV_CONFIGURE_CHROME_V1_SYMBOL "nilwebview_provider_v1_configure_chrome"
#define NILWV_CONFIGURE_SPELLING_V1_SYMBOL "nilwebview_provider_v1_configure_spelling"
#define NILWV_CONFIGURE_INSPECTOR_V1_SYMBOL "nilwebview_provider_v1_configure_inspector"
#define NILWV_WINDOW_BOUNDS_V1_SYMBOL "nilwebview_provider_v1_window_bounds"
#define NILWV_SET_MINIMUM_WINDOW_SIZE_V1_SYMBOL "nilwebview_provider_v1_set_minimum_window_size"

enum nilwv_window_control_command_v1 {
    NILWV_WINDOW_QUERY_STATE = 0,
    NILWV_WINDOW_MINIMIZE = 1,
    NILWV_WINDOW_MAXIMIZE = 2,
    NILWV_WINDOW_UNMAXIMIZE = 3,
    NILWV_WINDOW_FULLSCREEN = 4,
    NILWV_WINDOW_UNFULLSCREEN = 5,
    NILWV_WINDOW_KEEP_ABOVE = 6,
    NILWV_WINDOW_CLEAR_ABOVE = 7,
    NILWV_WINDOW_DECORATE = 8,
    NILWV_WINDOW_UNDECORATE = 9,
    NILWV_WINDOW_HIDE = 10,
    NILWV_WINDOW_FIX_SIZE = 11,
    NILWV_WINDOW_ALLOW_RESIZE = 12,
    NILWV_WINDOW_CLEAR_BACKGROUND = 13,
    NILWV_WINDOW_RESTORE_BACKGROUND = 14,
    NILWV_WINDOW_SKIP_TASKBAR = 15,
    NILWV_WINDOW_USE_TASKBAR = 16,
    NILWV_WINDOW_SHOW_INACTIVE = 17,
    NILWV_WINDOW_MODAL_CLOSE_ON_OWNER_HIDE = 18,
    NILWV_WINDOW_QUERY_PRESENTATION = 19,
    NILWV_WINDOW_QUERY_CLIENT_CHROME = 20
};

#define NILWV_WINDOW_STATE_MINIMIZED INT64_C(1)
#define NILWV_WINDOW_STATE_MAXIMIZED INT64_C(2)
#define NILWV_WINDOW_STATE_FULLSCREEN INT64_C(4)
#define NILWV_WINDOW_STATE_ABOVE INT64_C(8)
#define NILWV_WINDOW_STATE_CAN_KEEP_ABOVE INT64_C(16)
#define NILWV_WINDOW_STATE_DECORATED INT64_C(32)
#define NILWV_WINDOW_STATE_KNOWN_MASK INT64_C(63)

/* The optional export leaves the base ABI table and capability bits intact.
 * QUERY_PRESENTATION returns zero while not mapped or minimized, and a positive
 * generation that changes after the native window is withdrawn or minimized.
 * QUERY_CLIENT_CHROME returns one when client chrome can be configured on the
 * window's current display, otherwise zero. It does not change the window.
 * Providers without this optional command return an ordinary unsupported error.
 * A snapshot reports observed native state, not pending requests. Changes
 * return number=1 when accepted. The owner must continue polling and query
 * again to observe the window manager's decision. A provider may reject an
 * unavailable control without taking down its context. No event is emitted
 * specifically for these calls except for an opted-in child closure. Normal
 * handle/thread/ready rules apply.
 *
 * MODAL_CLOSE_ON_OWNER_HIDE is accepted before showing a configured modal
 * child. A subsequent provider-issued Hide or Minimize on its owner disposes
 * the child view before requesting the window-manager change and queues
 * CloseRequested for the caller to release the child handle. The native view
 * is already gone at that point. Reconfiguring the modal clears the policy.
 * If the provider observes a manager-initiated minimize before the child
 * capture becomes hidden or is revoked, it may dispose the marked capture
 * view then. Otherwise the existing immediate revocation still applies. */
typedef void (NILWV_CALL *nilwv_window_control_v1_fn)(
    nilwv_context_v1 *, int64_t, int64_t, nilwv_result_v1 *);

/* Accepts a child and its native parent before the child is presented. The
 * provider adopts the child as a fixed-size modal transient. The caller
 * continues to own both handles and closes them explicitly. */
typedef void (NILWV_CALL *nilwv_configure_modal_v1_fn)(
    nilwv_context_v1 *, int64_t, int64_t, nilwv_result_v1 *);

/* Opts a window into client chrome for one exact trusted document URI before
 * the first presentation. The provider retains authority over native input. */
typedef void (NILWV_CALL *nilwv_configure_chrome_v1_fn)(
    nilwv_context_v1 *, int64_t, nilwv_text_v1, nilwv_result_v1 *);

/* Adds local dictionary suggestions to native menus for one exact trusted
 * document before presentation. The provider may report that no dictionary is
 * installed. This does not change the browser-wide spelling setting. */
typedef void (NILWV_CALL *nilwv_configure_spelling_v1_fn)(
    nilwv_context_v1 *, int64_t, nilwv_text_v1, nilwv_result_v1 *);

enum nilwv_window_inspector_mode_v1 {
    NILWV_WINDOW_INSPECTOR_TOGGLE = 0,
    NILWV_WINDOW_INSPECTOR_TOGGLE_AND_DOCK = 1
};

/* Installs focused native inspector shortcuts for one exact trusted document
 * URI before it is shown. The mode chooses whether the dock shortcuts are
 * provided. There is no page-driven command or remote inspector endpoint.
 * The base provider table is unchanged. */
typedef void (NILWV_CALL *nilwv_configure_inspector_v1_fn)(
    nilwv_context_v1 *, int64_t, int64_t, nilwv_text_v1, nilwv_result_v1 *);

/* A rectangle uses logical screen coordinates and client dimensions. All
 * four inputs zero request the current bounds as a JSON object. Zero x/y
 * and -1 width/height request the monitor work area, including before the
 * window is shown. Other calls request a rectangle through the native window
 * manager and return empty text on acceptance. Poll and query again to observe
 * the applied rectangle. */
typedef void (NILWV_CALL *nilwv_window_bounds_v1_fn)(
    nilwv_context_v1 *, int64_t, int64_t, int64_t, int64_t, int64_t, nilwv_result_v1 *);

/* Set the minimum client width and height in logical pixels, from 0 through
 * 16384. Zero clears that axis. The provider may cap a requested floor to
 * the monitor's available size. Resizability and visibility are unchanged.
 * Ordinary handle and owner thread rules apply. Returns number=1 on success. */
typedef void (NILWV_CALL *nilwv_set_minimum_window_size_v1_fn)(
    nilwv_context_v1 *, int64_t, int64_t, int64_t, nilwv_result_v1 *);

#endif

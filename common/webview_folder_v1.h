/* Optional folder selection extension for the checked WebView provider ABI.
 * Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT
 */
#ifndef NILWEBVIEW_FOLDER_V1_H
#define NILWEBVIEW_FOLDER_V1_H
#ifndef NILWEBVIEW_PROVIDER_V1_H
#error "Include the checked WebView provider ABI before folder selection"
#endif

#define NILWV_FOLDER_SELECTION_TIMEOUT_MS UINT32_C(300000)
#define NILWV_SELECT_FOLDER_V1_SYMBOL "nilwebview_provider_v1_select_folder"
#define NILWV_SELECT_FILE_V1_SYMBOL "nilwebview_provider_v1_select_file"
#define NILWV_SAVE_FILE_V1_SYMBOL "nilwebview_provider_v1_save_file"
#define NILWV_FILE_TITLE_MAX_BYTES UINT32_C(256)
#define NILWV_FILE_NAME_MAX_BYTES UINT32_C(255)
#define NILWV_FILE_FILTERS_MAX_BYTES UINT32_C(16384)

enum nilwv_folder_selection_event_v1 {
    NILWV_EVENT_FOLDER_SELECTION_COMPLETED = 11,
    NILWV_EVENT_FOLDER_SELECTION_FAILED = 12,
    NILWV_EVENT_FILE_SELECTION_COMPLETED = 13,
    NILWV_EVENT_FILE_SELECTION_FAILED = 14
};

/* The optional export leaves the base ABI table and capability bits intact.
 * Only the owning UI thread may call it, with a shown parent window. Returns
 * a positive operation ID. Emit folder events only after accepting a call.
 * Completed carries a JSON string with the absolute local path, or JSON null
 * on user dismissal. Failed carries a failure kind and detail. Closing the
 * parent discards the operation and any unconsumed result. */
typedef void (NILWV_CALL *nilwv_select_folder_v1_fn)(
    nilwv_context_v1 *, int64_t, nilwv_text_v1, nilwv_result_v1 *);

/* Same lifetime and concurrency as folder selection. The second text value is
 * a JSON array of {"name": text, "extensions": [text]} filters; [] is unfiltered.
 * Completion contains one absolute local path or JSON null, never file data. */
typedef void (NILWV_CALL *nilwv_select_file_v1_fn)(
    nilwv_context_v1 *, int64_t, nilwv_text_v1, nilwv_text_v1, nilwv_result_v1 *);

/* Select a Save As destination without writing any file. The text arguments
 * are the title, a single suggested basename, and filters as above. Completion
 * and failure reuse the file events and the same checked operation identity. */
typedef void (NILWV_CALL *nilwv_save_file_v1_fn)(
    nilwv_context_v1 *, int64_t, nilwv_text_v1, nilwv_text_v1, nilwv_text_v1, nilwv_result_v1 *);

#endif

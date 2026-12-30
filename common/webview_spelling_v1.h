/* Native spelling wordlists for the checked WebView provider ABI.
 * Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT */
#ifndef NILWEBVIEW_SPELLING_V1_H
#define NILWEBVIEW_SPELLING_V1_H
#ifndef NILWEBVIEW_PROVIDER_V1_H
#error "Include the provider ABI before the spelling extension"
#endif

#define NILWV_SPELLING_WORDS_V1_SYMBOL "nilwebview_provider_v1_spelling_words"
#define NILWV_SPELLING_WORDS_MAX_BYTES UINT64_C(65536)
#define NILWV_SPELLING_WORD_MAX_BYTES UINT64_C(128)
#define NILWV_SPELLING_WORDS_MAX_ENTRIES UINT64_C(1024)

enum nilwv_spelling_words_command_v1 {
    NILWV_SPELLING_WORDS_REPLACE = 1,
    NILWV_SPELLING_WORDS_TAKE = 2
};

/* REPLACE installs a bounded UTF-8 list with one word per line and enables
 * learning while there is capacity. The empty list is valid. The caller
 * owns durable state and supplies the whole current list. TAKE requires an
 * empty argument and consumes one word chosen through the native menu, or
 * returns empty text if none is queued. Neither command performs file I/O.
 * Both require an existing window configured for native spelling. */
typedef void (NILWV_CALL *nilwv_spelling_words_v1_fn)(
    nilwv_context_v1 *, int64_t, int64_t, nilwv_text_v1, nilwv_result_v1 *);
#endif

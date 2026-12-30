/* Optional single-grant microphone lease for the checked WebView ABI.
 * Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT
 */
#ifndef NILWEBVIEW_MICROPHONE_V1_H
#define NILWEBVIEW_MICROPHONE_V1_H
#ifndef NILWEBVIEW_PROVIDER_V1_H
#error "Include the checked WebView provider ABI before microphone control"
#endif

#define NILWV_MICROPHONE_V1_SYMBOL "nilwebview_provider_v1_microphone"
#define NILWV_MICROPHONE_URI_MAX_BYTES UINT32_C(2048)
#define NILWV_MICROPHONE_PROMPT_MS UINT32_C(4000)
#define NILWV_MICROPHONE_RECORD_MS UINT32_C(22500)
#define NILWV_MICROPHONE_SESSION_MS UINT32_C(300000)
#define NILWV_MICROPHONE_RENEW_PENDING 0

enum nilwv_microphone_command_v1 {
    NILWV_MICROPHONE_REVOKE = 0,
    NILWV_MICROPHONE_ARM = 1,
    NILWV_MICROPHONE_QUERY = 2,
    NILWV_MICROPHONE_ARM_SESSION = 3,
    NILWV_MICROPHONE_ARM_RENEWABLE_SESSION = 4,
    NILWV_MICROPHONE_RENEW_SESSION = 5,
    NILWV_MICROPHONE_RENEWAL_SUPPORTED = 6,
};

enum nilwv_microphone_state_v1 {
    NILWV_MICROPHONE_IDLE = 0,
    NILWV_MICROPHONE_ARMED = 1,
    NILWV_MICROPHONE_GRANTED = 2,
    NILWV_MICROPHONE_ENDED = 3,
};

/* Only the owning UI thread may arm a shown window, once per surface.
 * Arm takes the exact absolute URI of a host-controlled, frame-free
 * document. A URI is not requesting-frame evidence. The host must prevent
 * this document from embedding frames. Only one audio-only permission
 * request may use the lease. ARM_SESSION grants at most five minutes with
 * the same rules. ARM_RENEWABLE_SESSION additionally pins the continuously
 * shown native presentation and its transient owner chain. The trusted page
 * must expose nilwebviewMicrophoneTrackLive(), returning true only while the
 * original audio track is live. RENEW_SESSION runs that proof and validates
 * the native capture and presentation again before extending a live lease.
 * Call again on the same handle after RENEW_PENDING to collect the result.
 * A stopped, replaced, hidden, or expired capture needs a fresh arm on a new
 * surface and a fresh user gesture. RENEWAL_SUPPORTED returns 1 when these
 * commands are implemented. Only the arm commands take a document. */
typedef void (NILWV_CALL *nilwv_microphone_v1_fn)(
    nilwv_context_v1 *, int64_t, int64_t, nilwv_text_v1, nilwv_result_v1 *);

#endif

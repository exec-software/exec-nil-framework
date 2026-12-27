/* Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT */
// A deterministic provider for the hosted routes. Keep handles outside i32,
// make every position distinguishable, and never depend on a running compositor.
#include <cstdint>
#include <cstring>

using H = std::int64_t;
using I = std::int32_t;
constexpr H session = 4294967303LL, frame = session + 1, event = session + 2;

extern "C" {
int nd_abi_version(I *out) {
#ifdef NIL_DISPLAY_BAD_ABI
  *out = 2;
#else
  *out = 1;
#endif
  return 0;
}
const char *nd_last_error() { return "fixture refusal"; }
int nd_open_session(H *out) { *out = session; return 0; }
int nd_close_session(H h) { return h == session ? 0 : -2; }
int nd_output_count(H h, I *out) { *out = 3; return h == session ? 0 : -2; }
int nd_output_at(H h, I i, H *out) { *out = session + 3; return h == session && i == 2 ? 0 : -4; }
int nd_output_field(H h, const char *key, H *out) {
  *out = 1600;
  return h == session + 3 && !std::strcmp(key, "width") ? 0 : -4;
}
int nd_set_role(H, I, I, I, I, I) { return -5; }
int nd_begin_frame(H h, H *out) { *out = frame; return h == session + 3 ? 0 : -2; }
#if defined(NIL_DISPLAY_LAYERS) || defined(NIL_DISPLAY_SAVE_ONLY)
int nd_save_layer(H h, H *out) { *out = session + 4; return h == frame ? 0 : -2; }
#endif
#ifdef NIL_DISPLAY_LAYERS
int nd_begin_layer(H output, H layer, H *out) {
  *out = session + 5;
  return output == session + 3 && layer == session + 4 ? 0 : -2;
}
#endif
int nd_submit_frame(H h) { return h == frame || h == session + 5 ? 0 : -2; }
int nd_push_fill(H, I, I, I, I, I) { return -5; }
int nd_push_line(H, I, I, I, I, I, I) { return -5; }
int nd_push_corner_marks(H, I, I, I, I, I, I) { return -5; }
int nd_push_ring(H, I, I, I, I, I) { return -5; }
int nd_push_bar(H h, I x, I y, I w, I height, I amount, I track, I fill) {
  return h == frame && x == -1 && y == 2 && w == 3 && height == 4 &&
         amount == 5 && track == 6 && fill == 7 ? 0 : -4;
}
int nd_push_text(H h, I x, I y, const char *text, I size, I role) {
  return h == frame && x == 9 && y == 8 && !std::strcmp(text, "hello") && size == 7 && role == 6 ? 0 : -4;
}
int nd_push_content(H, I, I, I, I, H) { return -5; }
int nd_poll(H h, H *out) { *out = 0; return h == session ? 0 : -2; }
int nd_wait(H h, I timeout, H *out) { *out = event; return h == session && timeout == 0 ? 0 : -4; }
int nd_event_field(H h, const char *key, H *out) {
  *out = -12;
  return h == event && !std::strcmp(key, "scroll_x") ? 0 : -4;
}
int nd_release_event(H h) { return h == event ? 0 : -2; }
} // extern "C"

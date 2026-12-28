/* Optional startup graphics policy for the checked WebView ABI.
 * Copyright (C) 2026 Execute Software. SPDX-License-Identifier: MIT
 */
#ifndef NILWEBVIEW_GRAPHICS_V1_H
#define NILWEBVIEW_GRAPHICS_V1_H
#ifndef NILWEBVIEW_PROVIDER_V1_H
#error "Include the checked WebView provider ABI before graphics control"
#endif

#define NILWV_DISABLE_GRAPHICS_ACCELERATION_V1_SYMBOL "nilwebview_provider_v1_disable_graphics_acceleration"

/* Opt the context's web content out of hardware acceleration and WebGL.
 * Call on the context owner thread, before creating its first window. With
 * no call the provider retains its platform defaults. */
typedef void (NILWV_CALL *nilwv_disable_graphics_acceleration_v1_fn)(nilwv_context_v1 *, nilwv_result_v1 *);

#endif

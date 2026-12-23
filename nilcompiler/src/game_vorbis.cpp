/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
// Ogg Vorbis decoding, apart from game_runtime.cpp because the decoder
// defines short macros of its own.
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#if defined(__linux__) || defined(__APPLE__)
#include <alloca.h>
#else
#include <malloc.h>
#endif

namespace {
#if defined(__GNUC__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-function"
#pragma GCC diagnostic ignored "-Wunused-value"
#pragma GCC diagnostic ignored "-Wsign-compare"
#endif
#define STB_VORBIS_NO_STDIO
#define STB_VORBIS_NO_PUSHDATA_API
#include "../third_party/stb/stb_vorbis.c"
#if defined(__GNUC__)
#pragma GCC diagnostic pop
#endif
} // namespace

namespace ny::game {
bool decode_vorbis(const std::string &file, std::vector<std::int16_t> &samples, int &channels, int &rate, std::string &error) {
  int problem = 0;
  auto *stream = stb_vorbis_open_memory(reinterpret_cast<const unsigned char *>(file.data()), int(file.size()), &problem, nullptr);
  if (!stream) { error = "the Ogg file holds no readable Vorbis sound"; return false; }
  const auto info = stb_vorbis_get_info(stream);
  channels = info.channels < 2 ? 1 : 2; rate = int(info.sample_rate);
  if (rate < 8000 || rate > 192000) { stb_vorbis_close(stream); error = "the sound's sample rate is outside 8 to 192 kHz"; return false; }
  std::int16_t part[8192];
  for (int frames; (frames = stb_vorbis_get_samples_short_interleaved(stream, channels, part, 8192)) > 0;) {
    samples.insert(samples.end(), part, part + frames * channels);
    if (samples.size() / std::size_t(channels) > std::size_t(rate) * 600) {
      stb_vorbis_close(stream); error = "a sound can last at most ten minutes"; return false;
    }
  }
  stb_vorbis_close(stream);
  if (samples.empty()) { error = "the sound is empty"; return false; }
  return true;
}
} // namespace ny::game

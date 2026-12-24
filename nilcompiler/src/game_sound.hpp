/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#pragma once
// Sound decoding and mixing for nil.std.game. No platform code: a platform
// only asks for finished 48 kHz stereo samples.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

namespace ny::game {
constexpr int sound_rate = 48000;
constexpr std::size_t max_sound_frames = std::size_t(sound_rate) * 600, max_voices = 64;

struct Sound { std::vector<std::int16_t> samples; std::size_t frames() const { return samples.size() / 2; } };

// Converts any rate, one or two channels, to 48 kHz stereo.
inline std::shared_ptr<Sound> resample(const std::int16_t *data, std::size_t frames, int channels, int rate) {
  auto sound = std::make_shared<Sound>();
  const auto count = std::size_t(double(frames) * sound_rate / rate);
  sound->samples.resize(count * 2);
  for (std::size_t frame = 0; frame < count; ++frame) {
    const double at = double(frame) * rate / sound_rate;
    const auto first = std::min(std::size_t(at), frames - 1), second = std::min(first + 1, frames - 1);
    const double part = at - double(first);
    for (int side = 0; side < 2; ++side) {
      const int channel = std::min(side, channels - 1);
      sound->samples[frame * 2 + side] = std::int16_t(std::lround(
          data[first * channels + channel] * (1 - part) + data[second * channels + channel] * part));
    }
  }
  return sound;
}

// RIFF WAVE with 8, 16 or 24 bit integer or 32 bit floating samples.
inline std::shared_ptr<Sound> decode_wave(const std::string &file, std::string &error) {
  auto word = [&](std::size_t at, int bytes) {
    std::uint32_t value = 0;
    for (int byte = 0; byte < bytes; ++byte) value |= std::uint32_t(std::uint8_t(file[at + byte])) << (8 * byte);
    return value;
  };
  int format = 0, channels = 0, rate = 0, bits = 0;
  for (std::size_t at = 12; at + 8 <= file.size();) {
    const std::size_t size = std::min<std::size_t>(word(at + 4, 4), file.size() - at - 8), body = at + 8;
    if (file.compare(at, 4, "fmt ") == 0 && size >= 16) {
      format = int(word(body, 2)); channels = int(word(body + 2, 2)); rate = int(word(body + 4, 4)); bits = int(word(body + 14, 2));
      if (format == 0xfffe && size >= 26) format = int(word(body + 24, 2));
    } else if (file.compare(at, 4, "data") == 0) {
      const bool integer = format == 1 && (bits == 8 || bits == 16 || bits == 24), real = format == 3 && bits == 32;
      if ((!integer && !real) || channels < 1 || channels > 2 || rate < 8000 || rate > 192000) break;
      const std::size_t step = std::size_t(bits / 8), count = size / step / channels * channels, frames = count / channels;
      if (!frames) { error = "the sound is empty"; return nullptr; }
      if (double(frames) / rate > 600) { error = "a sound can last at most ten minutes"; return nullptr; }
      std::vector<std::int16_t> samples(count);
      for (std::size_t index = 0; index < count; ++index) {
        const auto from = body + index * step;
        if (real) {
          const auto raw = word(from, 4); float value; std::memcpy(&value, &raw, 4);
          samples[index] = std::int16_t(std::lround((std::isfinite(value) ? std::clamp(value, -1.0f, 1.0f) : 0) * 32767));
        } else if (bits == 8) samples[index] = std::int16_t((int(std::uint8_t(file[from])) - 128) * 256);
        else samples[index] = std::int16_t(word(from + step - 2, 2));
      }
      return resample(samples.data(), frames, channels, rate);
    }
    at = body + size + (size & 1);
  }
  error = "the WAV file must hold mono or stereo PCM sound";
  return nullptr;
}

class Voices {
public:
  // Returns the voice's slot and serial, which together identify it.
  std::int64_t play(std::shared_ptr<Sound> sound, float volume, bool loop) {
    std::lock_guard<std::mutex> guard(lock_);
    Voice *free = nullptr;
    for (auto &voice : voices_) if (!voice.sound) { free = &voice; break; }
    // With every voice busy, the oldest effect gives way. Looping music stays.
    if (!free) for (auto &voice : voices_)
      if (!voice.loop && (!free || voice.serial < free->serial)) free = &voice;
    if (!free) return 0;
    *free = Voice{std::move(sound), 0, volume, volume, loop, false, ++serial_};
    return free->serial;
  }
  void change(std::int64_t serial, float volume, bool stop) {
    std::lock_guard<std::mutex> guard(lock_);
    for (auto &voice : voices_) if (voice.sound && voice.serial == serial) {
      voice.target = stop ? 0 : volume; voice.stopping = voice.stopping || stop;
    }
  }
  void forget(const Sound *sound) {
    std::lock_guard<std::mutex> guard(lock_);
    for (auto &voice : voices_) if (voice.sound.get() == sound) voice = {};
  }
  bool playing(std::int64_t serial) {
    std::lock_guard<std::mutex> guard(lock_);
    for (auto &voice : voices_) if (voice.sound && voice.serial == serial) return !voice.stopping;
    return false;
  }
  void pause(bool paused) { std::lock_guard<std::mutex> guard(lock_); paused_ = paused; }
  void clear() { std::lock_guard<std::mutex> guard(lock_); for (auto &voice : voices_) voice = {}; }

  static void mix(void *self, float *samples, std::size_t frames) { static_cast<Voices *>(self)->mix(samples, frames); }
  void mix(float *samples, std::size_t frames) {
    std::fill(samples, samples + frames * 2, 0.0f);
    std::lock_guard<std::mutex> guard(lock_);
    if (paused_) return;
    for (auto &voice : voices_) {
      if (!voice.sound) continue;
      const auto &data = voice.sound->samples;
      // Volume moves over about 5 ms, so changes and stops do not click.
      const float most = 1.0f / (0.005f * sound_rate);
      for (std::size_t frame = 0; frame < frames; ++frame) {
        voice.volume += std::clamp(voice.target - voice.volume, -most, most);
        samples[frame * 2] += data[voice.at * 2] / 32768.0f * voice.volume;
        samples[frame * 2 + 1] += data[voice.at * 2 + 1] / 32768.0f * voice.volume;
        const bool ended = ++voice.at == voice.sound->frames();
        if (ended) voice.at = 0;
        if ((ended && !voice.loop) || (voice.stopping && voice.volume <= 0)) { voice = {}; break; }
      }
    }
    // Leaves ordinary levels alone and rounds off what would clip.
    for (std::size_t index = 0; index < frames * 2; ++index) {
      const float value = samples[index], size = std::fabs(value);
      if (size > 0.8f) samples[index] = std::copysign(0.8f + 0.2f * std::tanh((size - 0.8f) / 0.2f), value);
    }
  }

private:
  struct Voice {
    std::shared_ptr<Sound> sound;
    std::size_t at = 0;
    float volume = 0, target = 0;
    bool loop = false, stopping = false;
    std::int64_t serial = 0;
  };
  std::mutex lock_;
  Voice voices_[max_voices];
  std::int64_t serial_ = 0;
  bool paused_ = false;
};
} // namespace ny::game

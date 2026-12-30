// The shared core of nil.std.game against a real window: exact colors, the
// canvas and camera, files, limits and error reports. Takes a directory for
// its files. Exit code 77 means there is no usable display.
#include "../nilcompiler/src/game_runtime.hpp"
#include "../nilcompiler/src/game_sound.hpp"

#include <cmath>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>

using ny::game::Context;
static int checks = 0, failures = 0;
static void check(bool passed, const std::string &what) {
  ++checks;
  if (!passed) { ++failures; std::cerr << "FAIL " << what << '\n'; }
}
static void good(const ny::game::Result &result, const std::string &what) { check(bool(result), what + ": " + result.error); }
static void fails(const ny::game::Result &result, const std::string &part) {
  check(!result && result.error.find(part) != std::string::npos, "expected '" + part + "', got '" + result.error + "'");
}

// One second of a steady level, as a mono 16 bit WAV file.
static std::string wave(int rate, int level) {
  std::string data;
  auto put = [&](std::uint32_t value, int bytes) { while (bytes--) { data.push_back(char(value & 255)); value >>= 8; } };
  data += "RIFF"; put(36 + rate * 2, 4); data += "WAVEfmt "; put(16, 4); put(1, 2); put(1, 2); put(rate, 4); put(rate * 2, 4);
  put(2, 2); put(16, 2); data += "data"; put(rate * 2, 4);
  for (int index = 0; index < rate; ++index) put(std::uint32_t(level), 2);
  return data;
}

static void mixing() {
  std::string error;
  auto sound = ny::game::decode_wave(wave(24000, 16384), error);
  check(sound && sound->frames() == 48000, "a sound is converted to 48 kHz");
  check(!ny::game::decode_wave("RIFF....WAVEfmt ", error), "a cut off WAV file is refused");
  if (!sound) return;
  ny::game::Voices voices;
  float samples[960];
  const auto voice = voices.play(sound, 0.5f, false);
  voices.mix(samples, 480);
  check(std::fabs(samples[100] - 0.25f) < 0.001f && samples[100] == samples[101], "one voice plays at its volume on both sides");
  voices.play(sound, 0.5f, true);
  voices.mix(samples, 480);
  check(std::fabs(samples[100] - 0.5f) < 0.001f, "voices add up");
  voices.change(voice, 0, true);
  voices.mix(samples, 480);
  check(samples[0] > 0.45f && std::fabs(samples[959] - 0.25f) < 0.001f, "a stopped voice fades instead of clicking");
  check(!voices.playing(voice), "a stopped voice is over");
  voices.pause(true); voices.mix(samples, 480);
  check(samples[0] == 0 && samples[959] == 0, "a paused game is silent");
  voices.pause(false);
  for (int count = 0; count < 200; ++count) voices.play(sound, 1, false);
  voices.mix(samples, 480);
  bool bounded = true;
  for (float sample : samples) bounded = bounded && std::isfinite(sample) && std::fabs(sample) <= 1;
  check(bounded, "many loud voices stay within range");
}

int main(int count, char **arguments) {
  if (count != 2) return 2;
  mixing();
  const std::string directory = arguments[1], sound_path = directory + "/tone.wav", text_path = directory + "/not-a-picture.png";
  std::ofstream(sound_path, std::ios::binary) << wave(8000, 0);
  std::ofstream(text_path, std::ios::binary) << "this is text";

  Context game;
  fails(game.open(std::string("Test\0extra", 10), 320, 180), "window title cannot contain NUL");
  if (!ny::game::available()) { std::cout << "no game provider here\n"; return failures ? 1 : 77; }
  fails(game.open("", 320, 180), "needs a title");
  fails(game.open("Test", 4, 180), "canvas must be");
  const auto opened = game.open("Test", 320, 180);
  if (!opened) { std::cout << opened.error << '\n'; return failures ? 1 : 77; }
  const auto window = opened.number;
  fails(game.open("Second", 320, 180), "one game window");
  fails(game.load(window, "image", directory + "/missing.png"), "cannot find the file");
  fails(game.load(window, "image", text_path), "not a PNG or JPEG");
  fails(game.load(window, "sound", text_path), "not a WAV or Ogg");
  fails(game.load(window, "font", text_path), "not a TrueType");
  fails(game.load(window, "sound", sound_path + '\0' + ".extra"), "asset path cannot contain NUL");
  const auto tone = game.load(window, "sound", sound_path);
  good(tone, "load a sound");
  check(std::fabs(game.read(tone.number, "length", 0).real - 1) < 0.001, "a sound knows its length");
  const auto voice = game.play(tone.number, 1, 0);
  good(voice, "play"); good(game.set_volume(voice.number, 0.5), "volume"); good(game.stop(voice.number), "stop");
  good(game.stop(voice.number), "stop twice");

  auto pixel = [&](int x, int y) { return unsigned(game.read(window, "pixel", (std::int64_t(x) << 16) | y).real); };
  for (int frame = 0; frame < 3; ++frame) {
    good(game.begin_frame(window, 0x204060FF, frame == 0), "first frame on demand, then continuous");
    fails(game.begin_frame(window, 0), "end this frame");
    fails(game.begin_frame(window, 0, true), "end this frame");
    good(game.shape(window, "rectangle", 10, 10, 40, 40, 0, 0xFF0000FF), "rectangle");
    good(game.shape(window, "circle", 100, 50, 20, 0, 0, 0x00FF00FF), "circle");
    good(game.shape(window, "line", 0, 170, 320, 170, 6, 0xFFFF00FF), "line");
    good(game.shape(window, "rectangle", 200, 10, 40, 40, 0, 0xFFFFFF80), "half opaque");
    good(game.text(window, 0, "Text \xD0\x98\xD0\xB3\xD1\x80\xD0\xB0", 160, 100, 40, 1, 0xFFFFFFFF), "text");
    check(pixel(30, 30) == 0xFF0000, "rectangle color"); check(pixel(5, 30) == 0x204060, "background beside it");
    check(pixel(100, 50) == 0x00FF00, "circle color"); check(pixel(83, 33) == 0x204060, "a circle has no corners");
    check(pixel(5, 170) == 0xFFFF00, "line color");
    const auto mixed = pixel(220, 30);
    check(std::abs(int(mixed >> 16) - 0x90) < 3 && std::abs(int(mixed & 255) - 0xB0) < 3, "opacity blends with what is below");
    bool written = false;
    for (int x = 60; x < 260; ++x) written = written || pixel(x, 120) == 0xFFFFFF;
    check(written, "text is drawn");
    good(game.end_frame(window), "end");
  }
  const double wide = game.text_width(window, 0, "Width", 40).real, narrow = game.text_width(window, 0, "Width", 20).real;
  check(wide > 60 && std::fabs(wide - narrow * 2) < 0.01, "text width follows its height");
  check(game.read(window, "elapsed", 0).real <= 0.1 && game.read(window, "frames", 0).real == 3, "time and frames");

  // Keep one texture bound and read no pixels until all the clips have
  // changed. Otherwise an incidental flush could hide a batching error.
  auto fill = [&](std::int64_t color) {
    good(game.shape(window, "rectangle", 0, 0, 320, 180, 0, color), "fill canvas");
  };
  good(game.begin_frame(window, 0x000000FF), "begin clipped frame");
  fill(0x404040FF);
  good(game.push_clip(window, 20, 20, 100, 60), "parent clip");
  fill(0xFF0000FF);
  good(game.push_clip(window, 70, 50, 100, 60), "overlapping child clip");
  fill(0x00FF00FF);
  good(game.pop_clip(window), "restore parent clip");
  good(game.shape(window, "rectangle", 0, 0, 50, 150, 0, 0x0000FFFF), "draw in parent");
  good(game.push_clip(window, 200, 100, 30, 40), "disjoint child clip");
  fill(0xFFFFFFFF);
  good(game.pop_clip(window), "pop disjoint clip");
  good(game.push_clip(window, 30, 30, 0, 40), "empty child clip");
  fill(0xFFFFFFFF);
  good(game.pop_clip(window), "pop empty clip");
  good(game.pop_clip(window), "restore full canvas");
  good(game.shape(window, "rectangle", 180, 20, 40, 30, 0, 0xFFFF00FF), "draw outside former parent");
  check(pixel(10, 30) == 0x404040 && pixel(90, 100) == 0x404040, "parent clips left and bottom");
  check(pixel(60, 60) == 0xFF0000 && pixel(80, 30) == 0xFF0000, "child clips left and top");
  check(pixel(100, 60) == 0x00FF00 && pixel(140, 60) == 0x404040, "child intersects parent");
  check(pixel(30, 40) == 0x0000FF && pixel(30, 100) == 0x404040, "pop restores parent");
  check(pixel(210, 110) == 0x404040, "a disjoint clip draws nothing");
  check(pixel(200, 30) == 0xFFFF00, "last pop restores canvas");
  good(game.end_frame(window), "end clipped frame");

  fails(game.push_clip(window, 0, 0, 1, 1), "draw between");
  fails(game.begin_frame(window, 0), "draw between");
  fails(game.pop_clip(window), "draw between");
  fails(game.begin_frame(window, 0), "draw between");
  good(game.begin_frame(window, 0), "begin invalid clips");
  fails(game.push_clip(window, NAN, 0, 1, 1), "clip");
  fails(game.push_clip(window, 0, 0, -1, 1), "clip");
  fails(game.pop_clip(window), "clip");
  fails(game.end_frame(window), "clip");
  good(game.begin_frame(window, 0), "begin unbalanced clips");
  good(game.push_clip(window, 0, 0, 1, 1), "leave a clip in place");
  fails(game.end_frame(window), "clip");
  good(game.begin_frame(window, 0), "begin after unbalanced clips");
  fill(0x00FFFFFF);
  check(pixel(200, 60) == 0x00FFFF, "unbalanced clip is discarded at frame end");
  for (int depth = 0; depth < 64; ++depth) good(game.push_clip(window, 0, 0, 1, 1), "clip within limit");
  fails(game.push_clip(window, 0, 0, 1, 1), "clip");
  for (int depth = 0; depth < 64; ++depth) good(game.pop_clip(window), "pop within limit");
  fails(game.end_frame(window), "clip");

  // The camera moves and enlarges the world, and the pointer is read through it.
  good(game.camera(window, 1000, 1000, 2, 0), "camera");
  good(game.begin_frame(window, 0x000000FF), "begin");
  good(game.shape(window, "rectangle", 990, 990, 20, 20, 0, 0xFF00FFFF), "in view");
  check(pixel(160, 90) == 0xFF00FF && pixel(142, 72) == 0xFF00FF && pixel(130, 90) == 0, "the camera centers and enlarges");
  good(game.push_clip(window, 150, 80, 20, 20), "canvas clip over a zoomed world");
  good(game.shape(window, "rectangle", 990, 990, 20, 20, 0, 0xFFFF00FF), "draw through camera and clip");
  good(game.pop_clip(window), "pop camera clip");
  check(pixel(160, 90) == 0xFFFF00 && pixel(142, 72) == 0xFF00FF, "camera does not move or enlarge the clip");
  check(std::fabs(game.read(window, "world_x", 0).real - (1000 + (game.read(window, "pointer_x", 0).real - 160) / 2)) < 0.001, "pointer in the world");
  good(game.end_frame(window), "end");

  // A frame keeps its first mistake and reports it once.
  good(game.begin_frame(window, 0), "begin");
  fails(game.key(window, "banana", 0), "no key named"); fails(game.shape(window, "star", 0, 0, 1, 1, 0, 0), "cannot draw");
  good(game.push_clip(window, 0, 0, 10, 10), "an earlier error survives an unbalanced clip");
  fails(game.sprite(window, 12345, 0, 0, 1, 1, 0, 0), "not a loaded picture"); fails(game.shape(window, "line", NAN, 0, 1, 1, 0, 0), "ordinary numbers");
  fails(game.end_frame(window), "no key named 'banana'");
  good(game.begin_frame(window, 0), "begin after a mistake"); good(game.end_frame(window), "end after a mistake");
  fails(game.shape(window, "line", 0, 0, 1, 1, 1, 0), "between the beginning and the end");
  fails(game.begin_frame(window, 0), "between the beginning and the end");
  fails(game.camera(window, 0, 0, 0, 0), "zoom"); game.begin_frame(window, 0); game.begin_frame(window, 0); game.end_frame(window);

  good(game.release(tone.number), "release"); fails(game.release(tone.number), "not a loaded"); fails(game.play(tone.number, 1, 0), "not a loaded sound");
  good(game.close(window), "close");
  fails(game.close(window), "closed"); fails(game.begin_frame(window, 0), "closed");
  fails(game.begin_frame(window, 0, true), "closed");
  const auto again = game.open("Again", 64, 64);
  good(again, "a closed game can open another window"); check(again.number != window, "old handles stay closed");
  std::cout << checks << " game checks, " << failures << " failed\n";
  return failures ? 1 : 0;
}

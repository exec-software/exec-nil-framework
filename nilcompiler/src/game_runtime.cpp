/*
 * Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
 * SPDX-License-Identifier: MIT
 */
#include "game_runtime.hpp"
#include "game_platform.hpp"
#include "game_renderer.hpp"
#include "game_sound.hpp"

#include <algorithm>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <map>
#include <set>
#include <thread>

#if defined(__GNUC__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-function"
#pragma GCC diagnostic ignored "-Wsign-compare"
#pragma GCC diagnostic ignored "-Wmissing-field-initializers"
#elif defined(_MSC_VER)
#pragma warning(push, 0)
#endif
#define STB_IMAGE_IMPLEMENTATION
#define STB_IMAGE_STATIC
#define STBI_ONLY_PNG
#define STBI_ONLY_JPEG
#define STBI_NO_STDIO
#define STBI_MAX_DIMENSIONS 4096
#include "../third_party/stb/stb_image.h"
#define STB_TRUETYPE_IMPLEMENTATION
#define STBTT_STATIC
#include "../third_party/stb/stb_truetype.h"
#if defined(__GNUC__)
#pragma GCC diagnostic pop
#elif defined(_MSC_VER)
#pragma warning(pop)
#endif

namespace ny::game {
bool decode_vorbis(const std::string &file, std::vector<std::int16_t> &samples, int &channels, int &rate, std::string &error);

namespace {
using Clock = std::chrono::steady_clock;
constexpr std::size_t max_file_bytes = 32 * 1024 * 1024, max_assets = 4096, max_text_bytes = 16384;
constexpr int atlas_size = 1024;
constexpr double max_coordinate = 1e7, max_step = 0.1;

const unsigned char builtin_font[] = {
#include "../third_party/noto/noto_sans_subset.inc"
};

Result failure(const std::string &message) { Result result; result.error = "game: " + message; return result; }
Result success(std::int64_t value = 1) { Result result; result.number = value; return result; }
Result amount(double value) { Result result; result.real = value; return result; }
bool sane(double value) { return std::isfinite(value) && std::fabs(value) <= max_coordinate; }
template <typename... Numbers> bool sane(double first, Numbers... rest) { return sane(first) && sane(rest...); }

struct Image {
  int width = 0, height = 0;
  bool smooth = true;
  std::vector<std::uint8_t> pixels; // kept, because a driver can lose textures
  unsigned texture = 0;
};
struct Font { std::string file; stbtt_fontinfo info{}; };
struct Asset {
  enum class Kind { image, sound, font } kind;
  std::shared_ptr<Image> image;
  std::array<int, 4> part{}; // x, y, width and height within the image
  std::shared_ptr<Sound> sound;
  std::shared_ptr<Font> font;
};
struct Glyph { int x = 0, y = 0, width = 0, height = 0, left = 0, top = 0; };
struct Pointer { std::int64_t id; double x, y; };
// Values exposed by nil.std.game. Positions remain in surface pixels until
// the entire platform batch, including any resize, has been processed.
// Kinds 1..4 match the pointer-only history. Keep coordinates in pixels
// until the last surface change of this batch has been applied.
enum class Action { press = 1, move, release, cancel, scroll, key, text, preedit };
struct PointerEvent { Action kind; std::int64_t id; double x, y; };
struct Event {
  Action kind;
  std::int64_t id = 0;
  double x = 0, y = 0, lines = 0;
  std::string text = {};
  bool shift = false, control = false, alt = false;
};
struct Press { bool down = false, pressed = false, released = false; };

bool read_file(const std::string &path, std::string &content, std::string &error) {
  std::error_code code;
  const auto name = std::filesystem::u8path(path);
  const auto size = std::filesystem::is_regular_file(name, code) ? std::filesystem::file_size(name, code) : 0;
  if (code || !std::filesystem::is_regular_file(name, code)) { error = "cannot find the file '" + path + "'"; return false; }
  if (!size || size > max_file_bytes) { error = "the file '" + path + "' is empty or larger than 32 MiB"; return false; }
  std::ifstream input(name, std::ios::binary);
  content.resize(std::size_t(size));
  if (!input.read(&content[0], std::streamsize(size))) { error = "cannot read the file '" + path + "'"; return false; }
  return true;
}

// Reads one character and moves past it. Damaged text shows a replacement.
int next_character(const std::string &text, std::size_t &at) {
  const auto first = static_cast<unsigned char>(text[at++]);
  if (first < 0x80) return first;
  if (first < 0xc2 || first > 0xf4) return 0xfffd;
  const int more = first >= 0xf0 ? 3 : first >= 0xe0 ? 2 : 1;
  int value = more == 3 ? first & 7 : more == 2 ? first & 15 : first & 31;
  for (int index = 0; index < more; ++index) {
    if (at >= text.size() || (static_cast<unsigned char>(text[at]) & 0xc0) != 0x80) return 0xfffd;
    value = (value << 6) | (static_cast<unsigned char>(text[at++]) & 63);
  }
  if ((more == 2 && value < 0x800) || (more == 3 && value < 0x10000) ||
      (value >= 0xd800 && value <= 0xdfff) || value > 0x10ffff) return 0xfffd;
  return value;
}

// Clipboard text may include tabs and line breaks. Keyboard commands
// travel separately from committed text. Both paths require intact UTF-8.
bool valid_text(const std::string &text, bool clipboard = false) {
  for (std::size_t i = 0; i < text.size();) {
    const auto start = i;
    const auto scalar = next_character(text, i);
    if (clipboard && (scalar == '\n' || scalar == '\r' || scalar == '\t')) continue;
    if (scalar < 32 || (scalar >= 127 && scalar < 160) ||
        (scalar == 0xfffd && text.compare(start, i - start, "\xef\xbf\xbd") != 0)) return false;
  }
  return true;
}

const std::set<std::string> &key_names() {
  static const std::set<std::string> names = [] {
    std::set<std::string> all{"left", "right", "up", "down", "space", "enter", "escape", "tab", "backspace", "delete",
                              "shift", "control", "alt", "home", "end", "pageup", "pagedown"};
    for (char letter = 'a'; letter <= 'z'; ++letter) all.insert(std::string(1, letter));
    for (char digit = '0'; digit <= '9'; ++digit) all.insert(std::string(1, digit));
    for (int number = 1; number <= 12; ++number) all.insert("f" + std::to_string(number));
    return all;
  }();
  return names;
}
} // namespace

struct Context::State {
  std::unique_ptr<Platform> platform;
  Renderer renderer;
  Voices voices;
  std::int64_t window = 0, next_handle = 1;
  std::map<std::int64_t, Asset> assets;
  std::map<std::int64_t, std::int64_t> sounding; // voice handle to the mixer's serial
  std::shared_ptr<Font> builtin;

  double width = 0, height = 0;                 // the game's canvas
  double scale = 1, left = 0, top = 0;          // canvas to surface
  int surface_width = 0, surface_height = 0;
  double camera_x = 0, camera_y = 0, zoom = 1, turn = 0;
  bool responsive = false, custom_camera = false;
  std::vector<std::array<double, 4>> clips; // surface pixels, intersected with the parent
  std::string problem; // the frame's first mistake
  bool in_frame = false, drawable = false, closing = false, suspended = false, told = false;

  std::map<std::string, Press> keys;
  std::vector<Pointer> pointers;
  std::vector<PointerEvent> pointer_events;
  std::vector<Event> inputs;
  std::size_t committed_bytes = 0;
  bool input_full = false;
  Press touch;
  // Keep surface pixels until prepare() fits this frame. A resize and a
  // press can arrive in the same batch.
  double pointer_px = 0, pointer_py = 0;
  bool pointer_known = false;
  double canvas_x(double pixels) const { return (pixels - left) / scale; }
  double canvas_y(double pixels) const { return (pixels - top) / scale; }

  Clock::time_point last{};
  double elapsed = 0, total = 0;
  std::int64_t frames = 0;

  unsigned atlas = 0;
  int shelf_x = 1, shelf_y = 1, shelf_height = 0;
  std::map<std::tuple<const Font *, int, int>, Glyph> glyphs;

  ~State() { if (platform) platform->stop_sound(); }

  // Drawing and input calls keep the first mistake, so a game can check once
  // per frame instead of after every call.
  Result note(const Result &result) {
    if (problem.empty()) problem = result.error;
    return result;
  }
  Result reported() {
    Result result; result.error = std::move(problem); problem.clear();
    return result;
  }
  Result check(std::int64_t handle) const {
    return platform && handle == window ? success() : failure("the window is closed or belongs to another program");
  }
  Result drawing(std::int64_t handle) const {
    if (auto valid = check(handle); !valid) return valid;
    return in_frame ? success() : failure("draw between the beginning and the end of a frame");
  }
  std::array<double, 4> canvas() const { return {left, top, width * scale, height * scale}; }

  void fit() {
    if (!surface_width || !surface_height) return;
    if (responsive) {
      const double density = platform->density();
      scale = density >= 0.25 && density <= 16 ? density : 1.0;
      width = surface_width / scale;
      height = surface_height / scale;
      if (!custom_camera) { camera_x = width / 2; camera_y = height / 2; }
      return;
    }
    scale = std::min(surface_width / width, surface_height / height);
    left = (surface_width - width * scale) / 2; top = (surface_height - height * scale) / 2;
  }
  // World units to surface pixels, through the camera.
  Corner place(double x, double y) const {
    const double dx = (x - camera_x) * zoom, dy = (y - camera_y) * zoom, c = std::cos(-turn), s = std::sin(-turn);
    return {left + (width / 2 + dx * c - dy * s) * scale, top + (height / 2 + dx * s + dy * c) * scale};
  }
  Corner world(double x, double y) const {
    const double dx = (x - width / 2) / zoom, dy = (y - height / 2) / zoom, c = std::cos(turn), s = std::sin(turn);
    return {camera_x + dx * c - dy * s, camera_y + dx * s + dy * c};
  }
  std::array<Corner, 4> box(double x, double y, double box_width, double box_height, double angle) const {
    const double c = std::cos(angle), s = std::sin(angle), w = box_width / 2, h = box_height / 2;
    std::array<Corner, 4> corners;
    const double xs[] = {-w, w, w, -w}, ys[] = {-h, -h, h, h};
    for (int index = 0; index < 4; ++index)
      corners[index] = place(x + xs[index] * c - ys[index] * s, y + xs[index] * s + ys[index] * c);
    return corners;
  }

  void overflow() {
    if (input_full) return;
    input_full = true;
    if (inputs.size() == 4096) inputs.pop_back();
    inputs.push_back({Action::cancel});
  }

  void record(Event event) {
    if (input_full) return;
    if (inputs.size() == 4096 || event.text.size() > max_text_bytes - committed_bytes) return overflow();
    committed_bytes += event.text.size();
    // Reading the held keys at dispatch time loses a modifier released
    // later in this same batch, including Shift during a pointer press.
    event.shift = keys["shift"].down;
    event.control = keys["control"].down;
    event.alt = keys["alt"].down;
    inputs.push_back(std::move(event));
  }

  void record_pointer(Action kind, std::int64_t id, double x, double y) {
    record({kind, id, x, y});
    // An incomplete gesture must never activate a control. Bound the frame
    // history even if the program stops polling for an extended period.
    constexpr std::size_t limit = 4096;
    if (pointer_events.size() < limit) pointer_events.push_back({kind, id, x, y});
    else pointer_events.back() = {Action::cancel, 0, 0, 0};
  }

  void cancel_input() {
    for (auto &[name, key] : keys) if (key.down) { key.down = false; key.released = true; }
    if (touch.down) touch.released = true;
    touch.down = false;
    pointers.clear();
    record_pointer(Action::cancel, 0, 0, 0);
  }

  void take(const std::vector<Input> &events) {
    for (const auto &event : events) {
      switch (event.kind) {
      case Input::Kind::key: {
        if (suspended || !key_names().count(event.name)) break;
        auto &key = keys[event.name];
        if (event.down && !key.down) key.pressed = true;
        if (!event.down && key.down) key.released = true;
        key.down = event.down;
        if (event.down)
          record({Action::key, 0, 0, 0, 0, event.name});
        break;
      }
      case Input::Kind::preedit:
      case Input::Kind::text:
        if (suspended || input_full) break;
        if (event.name.size() > max_text_bytes) { overflow(); break; }
        if (event.kind == Input::Kind::preedit)
          record({Action::preedit, 0, 0, 0, 0, valid_text(event.name) ? event.name : std::string{}});
        else if (!event.name.empty() && valid_text(event.name))
          record({Action::text, 0, 0, 0, 0, event.name});
        break;
      case Input::Kind::scroll:
        if (!suspended && event.lines != 0 && sane(event.x, event.y, event.lines))
          record({Action::scroll, 0, event.x, event.y, event.lines});
        break;
      case Input::Kind::pointer: {
        if (suspended) break;
        const double x = event.x, y = event.y;
        auto found = std::find_if(pointers.begin(), pointers.end(), [&](const Pointer &one) { return one.id == event.id; });
        if (event.down && found == pointers.end() && pointers.size() >= 16) break;
        const auto kind = found == pointers.end() ? (event.down ? Action::press : Action::move)
                                                  : (event.down ? Action::move : Action::release);
        record_pointer(kind, event.id, x, y);
        // The first finger, or the mouse, is the pointer; later ones are touches.
        const bool leading = pointers.empty() || found == pointers.begin();
        if (leading) { pointer_known = true; pointer_px = x; pointer_py = y; }
        if (event.down) {
          if (found != pointers.end()) { found->x = x; found->y = y; }
          else {
            if (pointers.empty()) { touch.down = true; touch.pressed = true; }
            pointers.push_back({event.id, x, y});
          }
        } else if (found != pointers.end()) {
          pointers.erase(found);
          if (pointers.empty()) { touch.down = false; touch.released = true; }
        }
        break;
      }
      case Input::Kind::cancel: cancel_input(); break;
      case Input::Kind::redraw: break; // Surface changes are applied by prepare().
      case Input::Kind::close: closing = true; break;
      case Input::Kind::suspend: cancel_input(); suspended = true; voices.pause(true); break;
      case Input::Kind::resume: suspended = false; told = false; voices.pause(false); break;
      }
    }
  }

  // Prepares the surface; without one, drawing is accepted and discarded.
  Result prepare() {
    bool recreated = false;
    drawable = platform->surface(surface_width, surface_height, recreated) && surface_width > 0 && surface_height > 0;
    if (recreated) {
      renderer.lost(); atlas = 0; glyphs.clear();
      for (auto &[handle, asset] : assets) if (asset.image) asset.image->texture = 0;
    }
    if (!drawable) return success();
    if (!renderer.ready()) {
      std::string error;
      if (!renderer.start(*platform, error)) return failure(error);
    }
    fit();
    return success();
  }

  unsigned texture(Image &image) {
    if (!image.texture)
      image.texture = renderer.texture(image.width, image.height, image.pixels.data(), image.smooth, image.smooth);
    return image.texture;
  }

  Font *font(std::int64_t handle, Result &error) {
    if (handle) {
      const auto found = assets.find(handle);
      if (found == assets.end() || found->second.kind != Asset::Kind::font) { error = failure("that is not a loaded font"); return nullptr; }
      return found->second.font.get();
    }
    if (!builtin) {
      builtin = std::make_shared<Font>();
      if (!stbtt_InitFont(&builtin->info, builtin_font, 0)) { builtin.reset(); error = failure("the built-in font is damaged"); return nullptr; }
    }
    return builtin.get();
  }
  static double line_scale(const Font &font, double height) { return stbtt_ScaleForPixelHeight(&font.info, float(height)); }
  static double line_width(const Font &font, const std::string &text, std::size_t begin, std::size_t end, double height) {
    const double factor = line_scale(font, height);
    double width = 0;
    int previous = 0;
    for (std::size_t at = begin; at < end;) {
      const int glyph = stbtt_FindGlyphIndex(&font.info, next_character(text, at));
      int advance = 0; stbtt_GetGlyphHMetrics(&font.info, glyph, &advance, nullptr);
      width += (advance + (previous ? stbtt_GetGlyphKernAdvance(&font.info, previous, glyph) : 0)) * factor;
      previous = glyph;
    }
    return width;
  }
  const Glyph *glyph(const Font &font, int index, int pixels) {
    const auto key = std::make_tuple(&font, index, pixels);
    if (const auto found = glyphs.find(key); found != glyphs.end()) return &found->second;
    if (!atlas) {
      atlas = renderer.texture(atlas_size, atlas_size, std::vector<std::uint8_t>(atlas_size * atlas_size * 4).data(), true);
      shelf_x = shelf_y = 1; shelf_height = 0;
    }
    const float factor = stbtt_ScaleForPixelHeight(&font.info, float(pixels));
    int x0, y0, x1, y1;
    stbtt_GetGlyphBitmapBox(&font.info, index, factor, factor, &x0, &y0, &x1, &y1);
    Glyph made{0, 0, std::max(0, x1 - x0), std::max(0, y1 - y0), x0, y0};
    if (made.width && made.height) {
      if (made.width + 2 > atlas_size || made.height + 2 > atlas_size) return nullptr;
      if (shelf_x + made.width + 1 > atlas_size) { shelf_x = 1; shelf_y += shelf_height + 1; shelf_height = 0; }
      if (shelf_y + made.height + 1 > atlas_size) { // Full: draw what uses it, then start over.
        renderer.remove(atlas); atlas = 0; glyphs.clear();
        return glyph(font, index, pixels);
      }
      std::vector<std::uint8_t> shades(std::size_t(made.width) * made.height), rgba;
      stbtt_MakeGlyphBitmap(&font.info, shades.data(), made.width, made.height, made.width, factor, factor, index);
      rgba.reserve(shades.size() * 4);
      for (auto shade : shades) rgba.insert(rgba.end(), 4, shade);
      made.x = shelf_x; made.y = shelf_y;
      renderer.update(atlas, made.x, made.y, made.width, made.height, rgba.data());
      shelf_x += made.width + 1; shelf_height = std::max(shelf_height, made.height);
    }
    return &glyphs.emplace(key, made).first->second;
  }
};

bool available() { return platform_available(); }
Context::Context() : state_(new State) {}
Context::~Context() = default;
void Context::reset() { state_.reset(new State); }

Result Context::open(const std::string &title, std::int64_t width, std::int64_t height, bool responsive) {
  auto &state = *state_;
  if (state.platform) return failure("a program has one game window; close the first before opening another");
  if (width < 16 || height < 16 || width > 16384 || height > 16384) return failure("the canvas must be 16 to 16384 units on each side");
  if (title.empty() || title.size() > 1024) return failure("the window needs a title of at most 1024 bytes");
  std::string error;
  auto platform = open_platform(title, int(width), int(height), error);
  if (!platform) return failure(error);
  state.platform = std::move(platform);
  state.responsive = responsive;
  state.problem.clear();
  state.window = state.next_handle++;
  state.width = double(width); state.height = double(height);
  state.camera_x = state.width / 2; state.camera_y = state.height / 2;
  if (!state.platform->start_sound(&Voices::mix, &state.voices)) { /* The game plays on in silence. */ }
  return success(state.window);
}

Result Context::close(std::int64_t window) {
  if (auto valid = state_->check(window); !valid) return valid;
  const auto next = state_->next_handle;
  state_.reset(new State);
  state_->next_handle = next; // Old handles never come back to life.
  return success();
}

Result Context::load(std::int64_t window, const std::string &kind, const std::string &path) {
  auto &state = *state_;
  if (auto valid = state.check(window); !valid) return valid;
  if (state.assets.size() >= max_assets) return failure("a game can have at most 4096 pictures, sounds and fonts loaded");
  std::string content, error;
  Asset asset{};
  if (kind != "image" && kind != "pixels" && kind != "sound" && kind != "font") return failure("cannot load a '" + kind + "'");
  if (!read_file(path, content, error)) return failure(error);
  if (kind == "image" || kind == "pixels") {
    asset.kind = Asset::Kind::image;
    asset.image = std::make_shared<Image>();
    auto &image = *asset.image;
    const auto *bytes = reinterpret_cast<const stbi_uc *>(content.data());
    int channels = 0;
    if (!stbi_info_from_memory(bytes, int(content.size()), &image.width, &image.height, &channels))
      return failure("'" + path + "' is not a PNG or JPEG picture");
    if (image.width > 4096 || image.height > 4096) return failure("the picture '" + path + "' is larger than 4096 pixels on a side");
    std::unique_ptr<stbi_uc, void (*)(void *)> pixels(stbi_load_from_memory(bytes, int(content.size()), &image.width, &image.height, &channels, 4), stbi_image_free);
    if (!pixels) return failure("the picture '" + path + "' is damaged");
    image.smooth = kind == "image";
    image.pixels.assign(pixels.get(), pixels.get() + std::size_t(image.width) * image.height * 4);
    for (std::size_t at = 0; at < image.pixels.size(); at += 4)
      for (int part = 0; part < 3; ++part) image.pixels[at + part] = std::uint8_t(image.pixels[at + part] * image.pixels[at + 3] / 255);
    asset.part = {0, 0, image.width, image.height};
  } else if (kind == "sound") {
    asset.kind = Asset::Kind::sound;
    if (content.compare(0, 4, "RIFF") == 0 && content.size() > 44) asset.sound = decode_wave(content, error);
    else if (content.compare(0, 4, "OggS") == 0) {
      std::vector<std::int16_t> samples; int channels = 0, rate = 0;
      if (decode_vorbis(content, samples, channels, rate, error))
        asset.sound = resample(samples.data(), samples.size() / std::size_t(channels), channels, rate);
    } else error = "'" + path + "' is not a WAV or Ogg Vorbis sound";
    if (!asset.sound || asset.sound->samples.empty()) return failure(error.empty() ? "the sound '" + path + "' is empty" : error);
  } else {
    asset.kind = Asset::Kind::font;
    asset.font = std::make_shared<Font>();
    asset.font->file = std::move(content);
    const auto *bytes = reinterpret_cast<const unsigned char *>(asset.font->file.data());
    const int offset = asset.font->file.size() > 12 ? stbtt_GetFontOffsetForIndex(bytes, 0) : -1;
    if (offset < 0 || !stbtt_InitFont(&asset.font->info, bytes, offset)) return failure("'" + path + "' is not a TrueType or OpenType font");
  }
  const auto handle = state.next_handle++;
  state.assets.emplace(handle, std::move(asset));
  return success(handle);
}

Result Context::region(std::int64_t handle, std::int64_t x, std::int64_t y, std::int64_t width, std::int64_t height) {
  auto &state = *state_;
  const auto found = state.assets.find(handle);
  if (found == state.assets.end() || !found->second.image) return failure("that is not a loaded picture");
  if (state.assets.size() >= max_assets) return failure("a game can have at most 4096 pictures, sounds and fonts loaded");
  const auto &part = found->second.part;
  if (x < 0 || y < 0 || width < 1 || height < 1 || x > part[2] || y > part[3] || width > part[2] - x || height > part[3] - y)
    return failure("that part lies outside the picture");
  Asset asset = found->second;
  asset.part = {part[0] + int(x), part[1] + int(y), int(width), int(height)};
  const auto made = state.next_handle++;
  state.assets.emplace(made, std::move(asset));
  return success(made);
}

Result Context::release(std::int64_t handle) {
  auto &state = *state_;
  const auto found = state.assets.find(handle);
  if (found == state.assets.end()) return failure("that is not a loaded picture, sound or font");
  auto &asset = found->second;
  // Other parts of the same picture keep it alive.
  if (asset.image && asset.image.use_count() == 1 && asset.image->texture && state.renderer.ready()) state.renderer.remove(asset.image->texture);
  if (asset.sound) state.voices.forget(asset.sound.get());
  if (asset.font) for (auto at = state.glyphs.begin(); at != state.glyphs.end();)
    at = std::get<0>(at->first) == asset.font.get() ? state.glyphs.erase(at) : std::next(at);
  state.assets.erase(found);
  return success();
}

Result Context::begin_frame(std::int64_t window, std::int64_t background, bool on_demand) {
  auto &state = *state_;
  if (auto valid = state.check(window); !valid) return valid;
  if (state.in_frame) return failure("end this frame before beginning another");
  if (!state.problem.empty()) return state.reported();
  for (auto &[name, key] : state.keys) key.pressed = key.released = false;
  state.touch.pressed = state.touch.released = false;
  state.pointer_events.clear();
  state.inputs.clear();
  state.input_full = false;
  state.committed_bytes = 0;
  std::vector<Input> events;
  // Always paint the first frame. A platform wait can time out for internal
  // housekeeping. An empty wake must not start a frame or advance the clock.
  // The first poll itself may resume a previously hidden window.
  bool slept = state.suspended && state.told;
  const bool wait = on_demand && state.frames != 0 && !state.closing;
  do {
    state.platform->poll(events, wait);
  } while (wait && events.empty());
  state.take(events);
  // A hidden game gets one frame in which to save, then sleeps until it returns.
  while (state.suspended && state.told && !state.closing) {
    slept = true; events.clear();
    state.platform->poll(events, true);
    state.take(events);
  }
  state.told = state.suspended;
  if (state.closing) return success(0);
  if (auto ready = state.prepare(); !ready) return ready;
  const auto now = Clock::now();
  const double step = state.frames && !slept ? std::chrono::duration<double>(now - state.last).count() : 0;
  state.last = now;
  state.elapsed = std::min(step, max_step); state.total += state.elapsed; ++state.frames;
  if (state.drawable) {
    const auto color = std::uint32_t(background);
    state.renderer.begin(state.surface_width, state.surface_height, state.canvas(),
        {float(color >> 24) / 255, float((color >> 16) & 255) / 255, float((color >> 8) & 255) / 255, 1});
  }
  state.in_frame = true;
  return success();
}

Result Context::end_frame(std::int64_t window) {
  auto &state = *state_;
  if (auto valid = state.drawing(window); !valid) return valid;
  state.in_frame = false;
  if (!state.clips.empty()) {
    state.clips.clear();
    state.note(failure("pop every clip before ending the frame"));
  }
  if (state.drawable) { state.renderer.flush(); state.platform->present(); }
  // Without a display to wait for, do not use a whole processor core.
  const auto shortest = state.drawable ? std::chrono::microseconds(4000) : std::chrono::microseconds(16000);
  std::this_thread::sleep_until(state.last + shortest);
  return state.problem.empty() ? success() : state.reported();
}

Result Context::push_clip(std::int64_t window, double x, double y, double width, double height) {
  auto &state = *state_;
  if (auto valid = state.drawing(window); !valid) return state.note(valid);
  if (!sane(x, y, width, height) || width < 0 || height < 0)
    return state.note(failure("a clip needs finite coordinates and nonnegative dimensions"));
  if (state.clips.size() >= 64) return state.note(failure("a frame supports 64 nested clips"));
  const auto parent = state.clips.empty() ? state.canvas() : state.clips.back();
  const double right = parent[0] + parent[2], bottom = parent[1] + parent[3];
  const double left = std::clamp(state.left + x * state.scale, parent[0], right);
  const double top = std::clamp(state.top + y * state.scale, parent[1], bottom);
  const double edge_x = std::clamp(state.left + (x + width) * state.scale, left, right);
  const double edge_y = std::clamp(state.top + (y + height) * state.scale, top, bottom);
  state.clips.push_back({left, top, edge_x - left, edge_y - top});
  if (state.drawable) state.renderer.clip(state.clips.back());
  return success();
}

Result Context::pop_clip(std::int64_t window) {
  auto &state = *state_;
  if (auto valid = state.drawing(window); !valid) return state.note(valid);
  if (state.clips.empty()) return state.note(failure("there is no clip to pop"));
  state.clips.pop_back();
  if (state.drawable) state.renderer.clip(state.clips.empty() ? state.canvas() : state.clips.back());
  return success();
}

Result Context::camera(std::int64_t window, double x, double y, double zoom, double angle) {
  auto &state = *state_;
  if (auto valid = state.check(window); !valid) return state_->note(valid);
  if (!sane(x, y, angle) || !(zoom >= 0.001 && zoom <= 1000)) return state_->note(failure("the camera needs ordinary numbers and a zoom from 0.001 to 1000"));
  state.camera_x = x; state.camera_y = y; state.zoom = zoom; state.turn = angle;
  state.custom_camera = true;
  return success();
}

Result Context::sprite(std::int64_t window, std::int64_t image, double x, double y, double width, double height,
                       double angle, std::int64_t color) {
  auto &state = *state_;
  if (auto valid = state.drawing(window); !valid) return state_->note(valid);
  const auto found = state.assets.find(image);
  if (found == state.assets.end() || !found->second.image) return state_->note(failure("that is not a loaded picture"));
  if (!sane(x, y, width, height, angle)) return state_->note(failure("a sprite's position, size and angle must be ordinary numbers"));
  if (!state.drawable) return success();
  auto &picture = *found->second.image;
  const auto &part = found->second.part;
  // Half a pixel in, so that neighbors on a sprite sheet do not bleed.
  const bool whole = part[2] == picture.width && part[3] == picture.height;
  const double inset = whole ? 0 : picture.smooth ? 0.5 : 0.01;
  state.renderer.quad(state.texture(picture), state.box(x, y, width, height, angle),
      {(part[0] + inset) / picture.width, (part[1] + inset) / picture.height,
       (part[0] + part[2] - inset) / picture.width, (part[1] + part[3] - inset) / picture.height}, std::uint32_t(color));
  return success();
}

Result Context::shape(std::int64_t window, const std::string &kind, double x1, double y1, double x2, double y2,
                      double thickness, std::int64_t color) {
  auto &state = *state_;
  if (auto valid = state.drawing(window); !valid) return state_->note(valid);
  if (!sane(x1, y1, x2, y2, thickness)) return state_->note(failure("a shape's position and size must be ordinary numbers"));
  if (kind != "rectangle" && kind != "circle" && kind != "line") return state_->note(failure("cannot draw a '" + kind + "'"));
  if (!state.drawable) return success();
  const unsigned white = state.renderer.white();
  if (kind == "line") {
    const double dx = x2 - x1, dy = y2 - y1;
    state.renderer.quad(white, state.box((x1 + x2) / 2, (y1 + y2) / 2, std::hypot(dx, dy), thickness, std::atan2(dy, dx)),
                        {0, 0, 1, 1}, std::uint32_t(color));
  } else if (kind == "circle") {
    // x2 is the radius. Corners reach a little past it, for a smooth edge.
    const double radius = std::fabs(x2), pixels = std::max(0.01, radius * state.zoom * state.scale), past = 1 + 1 / pixels;
    state.renderer.quad(white, state.box(x1, y1, radius * 2 * past, radius * 2 * past, 0), {-past, -past, past, past}, std::uint32_t(color), true);
  } else state.renderer.quad(white, state.box(x1 + x2 / 2, y1 + y2 / 2, x2, y2, 0), {0, 0, 1, 1}, std::uint32_t(color));
  return success();
}

Result Context::text(std::int64_t window, std::int64_t font, const std::string &text, double x, double y, double height,
                     std::int64_t alignment, std::int64_t color) {
  auto &state = *state_;
  if (auto valid = state.drawing(window); !valid) return state_->note(valid);
  if (!sane(x, y, height) || height <= 0 || height > 16384) return state_->note(failure("text needs an ordinary position and a height above zero"));
  if (text.size() > max_text_bytes) return state_->note(failure("one text can have at most 16384 bytes"));
  if (alignment < 0 || alignment > 2) return state_->note(failure("text alignment is left, center or right"));
  Result error;
  const Font *face = state.font(font, error);
  if (!face) return state_->note(error);
  if (!state.drawable) return success();
  // Letters are made at the size they appear, so text is sharp on any screen.
  const double wanted = height * state.zoom * state.scale;
  const int pixels = int(std::clamp(wanted <= 48 ? std::round(wanted) : std::round(wanted / 8) * 8, 4.0, 256.0));
  const double unit = height / pixels, factor = State::line_scale(*face, height);
  int ascent = 0, descent = 0, gap = 0;
  stbtt_GetFontVMetrics(&face->info, &ascent, &descent, &gap);
  double baseline = y + ascent * factor;
  for (std::size_t begin = 0; begin <= text.size(); baseline += (ascent - descent + gap) * factor) {
    const auto end = std::min(text.find('\n', begin), text.size());
    double at_x = x;
    if (alignment) at_x -= State::line_width(*face, text, begin, end, height) / (alignment == 1 ? 2 : 1);
    int previous = 0;
    for (std::size_t at = begin; at < end;) {
      const int index = stbtt_FindGlyphIndex(&face->info, next_character(text, at));
      if (previous) at_x += stbtt_GetGlyphKernAdvance(&face->info, previous, index) * factor;
      if (const auto *glyph = state.glyph(*face, index, pixels); glyph && glyph->width && glyph->height) {
        const double w = glyph->width * unit, h = glyph->height * unit, size = atlas_size;
        state.renderer.quad(state.atlas, state.box(at_x + glyph->left * unit + w / 2, baseline + glyph->top * unit + h / 2, w, h, 0),
            {glyph->x / size, glyph->y / size, (glyph->x + glyph->width) / size, (glyph->y + glyph->height) / size}, std::uint32_t(color));
      }
      int advance = 0; stbtt_GetGlyphHMetrics(&face->info, index, &advance, nullptr);
      at_x += advance * factor; previous = index;
    }
    begin = end + 1;
  }
  return success();
}

Result Context::text_width(std::int64_t window, std::int64_t font, const std::string &text, double height) {
  auto &state = *state_;
  if (auto valid = state.check(window); !valid) return state_->note(valid);
  if (!sane(height) || height <= 0 || height > 16384 || text.size() > max_text_bytes) return state_->note(failure("text needs a height above zero and at most 16384 bytes"));
  Result error;
  const Font *face = state.font(font, error);
  if (!face) return state_->note(error);
  double widest = 0;
  for (std::size_t begin = 0; begin <= text.size();) {
    const auto end = std::min(text.find('\n', begin), text.size());
    widest = std::max(widest, State::line_width(*face, text, begin, end, height));
    begin = end + 1;
  }
  return amount(widest);
}

Result Context::read(std::int64_t handle, const std::string &property, std::int64_t index) {
  auto &state = *state_;
  if (const auto found = state.assets.find(handle); found != state.assets.end()) {
    const auto &asset = found->second;
    if (asset.image && property == "width") return amount(asset.part[2]);
    if (asset.image && property == "height") return amount(asset.part[3]);
    if (asset.sound && property == "length") return amount(double(asset.sound->frames()) / sound_rate);
    return state_->note(failure("that has no '" + property + "'"));
  }
  if (const auto found = state.sounding.find(handle); found != state.sounding.end() && property == "playing")
    return amount(state.voices.playing(found->second) ? 1 : 0);
  if (auto valid = state.check(handle); !valid) return state_->note(valid);
  if (property == "elapsed") return amount(state.elapsed);
  if (property == "time") return amount(state.total);
  if (property == "frames") return amount(double(state.frames));
  if (property == "suspended") return amount(state.suspended);
  if (property == "canvas_width") return amount(state.width);
  if (property == "canvas_height") return amount(state.height);
  if (property == "canvas_scale") return amount(state.scale);
  if (property == "input_count") return amount(double(state.inputs.size()));
  if (property == "input_kind" || property == "input_id" || property == "input_x" ||
      property == "input_y" || property == "input_lines" || property == "input_shift" ||
      property == "input_control" || property == "input_alt") {
    if (index < 0 || std::size_t(index) >= state.inputs.size())
      return state.note(failure("there is no input event with that number"));
    const auto &event = state.inputs[std::size_t(index)];
    if (property == "input_kind") return amount(static_cast<int>(event.kind));
    if (property == "input_id") return amount(double(event.id));
    if (property == "input_lines") return amount(event.lines);
    if (property == "input_shift") return amount(event.shift);
    if (property == "input_control") return amount(event.control);
    if (property == "input_alt") return amount(event.alt);
    if (event.kind == Action::cancel || event.kind == Action::key || event.kind == Action::text ||
        event.kind == Action::preedit) return amount(0);
    return amount(property == "input_x" ? state.canvas_x(event.x) : state.canvas_y(event.y));
  }
  if (property == "pointer_events") return amount(double(state.pointer_events.size()));
  if (property == "event_kind" || property == "event_id" || property == "event_x" || property == "event_y") {
    if (index < 0 || std::size_t(index) >= state.pointer_events.size())
      return state.note(failure("there is no pointer event with that number"));
    const auto &event = state.pointer_events[std::size_t(index)];
    if (property == "event_kind") return amount(static_cast<int>(event.kind));
    if (property == "event_id") return amount(double(event.id));
    if (event.kind == Action::cancel) return amount(0);
    return amount(property == "event_x" ? state.canvas_x(event.x) : state.canvas_y(event.y));
  }
  const auto px = state.pointer_known ? state.canvas_x(state.pointer_px) : 0.0;
  const auto py = state.pointer_known ? state.canvas_y(state.pointer_py) : 0.0;
  if (property == "pointer_x") return amount(px);
  if (property == "pointer_y") return amount(py);
  if (property == "world_x") return amount(state.world(px, py).x);
  if (property == "world_y") return amount(state.world(px, py).y);
  if (property == "pointer_down") return amount(state.touch.down);
  if (property == "pointer_pressed") return amount(state.touch.pressed);
  if (property == "pointer_released") return amount(state.touch.released);
  if (property == "touches") return amount(double(state.pointers.size()));
  if (property == "touch_x" || property == "touch_y" || property == "touch_id") {
    if (index < 0 || std::size_t(index) >= state.pointers.size()) return state_->note(failure("there is no touch with that number"));
    const auto &touch = state.pointers[std::size_t(index)];
    if (property == "touch_x") return amount(state.canvas_x(touch.x));
    if (property == "touch_y") return amount(state.canvas_y(touch.y));
    return amount(double(touch.id));
  }
  if (property == "surface_width") return amount(state.surface_width);
  if (property == "surface_height") return amount(state.surface_height);
  // The drawn color at a canvas position, packed as x * 65536 + y. For tests.
  if (property == "pixel") {
    if (!state.in_frame || !state.drawable) return state_->note(failure("a pixel can be read only while drawing"));
    const int x = int(state.left + (double(index >> 16) + 0.5) * state.scale), y = int(state.top + (double(index & 65535) + 0.5) * state.scale);
    if (index < 0 || x < 0 || y < 0 || x >= state.surface_width || y >= state.surface_height) return state_->note(failure("that pixel is outside the window"));
    std::uint8_t rgba[4] = {};
    state.renderer.pixels(x, y, rgba);
    return amount(double(rgba[0]) * 65536 + double(rgba[1]) * 256 + rgba[2]);
  }
  return state_->note(failure("a window has no '" + property + "'"));
}

Result Context::event_text(std::int64_t window, std::int64_t index) {
  auto &state = *state_;
  if (auto valid = state.check(window); !valid) return state.note(valid);
  if (index < 0 || std::size_t(index) >= state.inputs.size())
    return state.note(failure("there is no input event with that number"));
  Result result;
  result.text = state.inputs[std::size_t(index)].text;
  return result;
}

Result Context::set_text_input(std::int64_t window, std::int64_t enabled) {
  auto &state = *state_;
  if (auto valid = state.check(window); !valid) return state.note(valid);
  if (enabled != 0 && enabled != 1) return state.note(failure("text input expects 0 or 1"));
  state.platform->text_input(enabled != 0);
  return success();
}

// Transient clipboard failures are recoverable. Return them directly to
// the caller so a rejected paste never invalidates the drawing frame.
Result Context::write_clipboard(std::int64_t window, const std::string &text) {
  if (auto valid = state_->check(window); !valid) return valid;
  if (text.size() > max_text_bytes || !valid_text(text, true))
    return failure("clipboard text is invalid or too large");
  if (state_->suspended || !state_->platform->write_clipboard(text))
    return failure("could not write the clipboard");
  return success();
}

Result Context::read_clipboard(std::int64_t window) {
  if (auto valid = state_->check(window); !valid) return valid;
  Result result;
  if (state_->suspended || !state_->platform->read_clipboard(result.text))
    return failure("no clipboard text available");
  if (result.text.size() > max_text_bytes || !valid_text(result.text, true))
    return failure("clipboard text is invalid or too large");
  return result;
}

Result Context::key(std::int64_t window, const std::string &name, std::int64_t edge) {
  auto &state = *state_;
  if (auto valid = state.check(window); !valid) return state_->note(valid);
  if (!key_names().count(name)) return state_->note(failure("there is no key named '" + name + "'"));
  const auto found = state.keys.find(name);
  if (found == state.keys.end()) return success(0);
  return success(edge == 0 ? found->second.down : edge == 1 ? found->second.pressed : found->second.released);
}

Result Context::play(std::int64_t sound, double volume, std::int64_t loop) {
  auto &state = *state_;
  const auto found = state.assets.find(sound);
  if (found == state.assets.end() || !found->second.sound) return state_->note(failure("that is not a loaded sound"));
  if (!(volume >= 0 && volume <= 1)) return state_->note(failure("volume goes from 0 to 1"));
  const auto serial = state.voices.play(found->second.sound, float(volume), loop != 0);
  for (auto at = state.sounding.begin(); at != state.sounding.end();)
    at = state.voices.playing(at->second) ? std::next(at) : state.sounding.erase(at);
  const auto handle = state.next_handle++;
  if (serial) state.sounding.emplace(handle, serial);
  return success(handle);
}

Result Context::set_volume(std::int64_t voice, double volume) {
  if (!(volume >= 0 && volume <= 1)) return state_->note(failure("volume goes from 0 to 1"));
  const auto found = state_->sounding.find(voice);
  if (found != state_->sounding.end()) state_->voices.change(found->second, float(volume), false);
  return success(); // A sound which already ended has no volume to change.
}

Result Context::stop(std::int64_t voice) {
  const auto found = state_->sounding.find(voice);
  if (found != state_->sounding.end()) { state_->voices.change(found->second, 0, true); state_->sounding.erase(found); }
  return success();
}
} // namespace ny::game

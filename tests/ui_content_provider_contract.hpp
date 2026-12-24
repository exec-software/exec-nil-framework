#pragma once
#include "ui_runtime.hpp"
#include <chrono>
#include <filesystem>
#include <fstream>
#include <string>
#include <thread>
#include <vector>

namespace ui_content_contract {
// 40x20 PNG and 16x24 baseline JPEG, each a single color.
const unsigned char content_png[] = {
    0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44, 0x52,
    0x00, 0x00, 0x00, 0x28, 0x00, 0x00, 0x00, 0x14, 0x08, 0x02, 0x00, 0x00, 0x00, 0x70, 0x24, 0xe8,
    0xec, 0x00, 0x00, 0x00, 0x24, 0x49, 0x44, 0x41, 0x54, 0x78, 0xda, 0x63, 0x38, 0x21, 0x27, 0x37,
    0x20, 0x88, 0x61, 0xd4, 0xe2, 0x51, 0x8b, 0x47, 0x2d, 0x1e, 0xb5, 0x78, 0xd4, 0xe2, 0x51, 0x8b,
    0x47, 0x2d, 0x1e, 0xb5, 0x78, 0xe4, 0x58, 0x0c, 0x00, 0x52, 0xe1, 0x2c, 0xae, 0x4e, 0xe1, 0x05,
    0xb0, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4e, 0x44, 0xae, 0x42, 0x60, 0x82,
};
const unsigned char content_jpeg[] = {
    0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46, 0x49, 0x46, 0x00, 0x01, 0x01, 0x00, 0x00, 0x01,
    0x00, 0x01, 0x00, 0x00, 0xff, 0xdb, 0x00, 0x43, 0x00, 0x10, 0x0b, 0x0c, 0x0e, 0x0c, 0x0a, 0x10,
    0x0e, 0x0d, 0x0e, 0x12, 0x11, 0x10, 0x13, 0x18, 0x28, 0x1a, 0x18, 0x16, 0x16, 0x18, 0x31, 0x23,
    0x25, 0x1d, 0x28, 0x3a, 0x33, 0x3d, 0x3c, 0x39, 0x33, 0x38, 0x37, 0x40, 0x48, 0x5c, 0x4e, 0x40,
    0x44, 0x57, 0x45, 0x37, 0x38, 0x50, 0x6d, 0x51, 0x57, 0x5f, 0x62, 0x67, 0x68, 0x67, 0x3e, 0x4d,
    0x71, 0x79, 0x70, 0x64, 0x78, 0x5c, 0x65, 0x67, 0x63, 0xff, 0xdb, 0x00, 0x43, 0x01, 0x11, 0x12,
    0x12, 0x18, 0x15, 0x18, 0x2f, 0x1a, 0x1a, 0x2f, 0x63, 0x42, 0x38, 0x42, 0x63, 0x63, 0x63, 0x63,
    0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63,
    0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63,
    0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0x63, 0xff, 0xc0,
    0x00, 0x11, 0x08, 0x00, 0x18, 0x00, 0x10, 0x03, 0x01, 0x22, 0x00, 0x02, 0x11, 0x01, 0x03, 0x11,
    0x01, 0xff, 0xc4, 0x00, 0x15, 0x00, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x05, 0xff, 0xc4, 0x00, 0x14, 0x10, 0x01, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xff, 0xc4,
    0x00, 0x16, 0x01, 0x01, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x05, 0x06, 0xff, 0xc4, 0x00, 0x14, 0x11, 0x01, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xff, 0xda, 0x00, 0x0c,
    0x03, 0x01, 0x00, 0x02, 0x11, 0x03, 0x11, 0x00, 0x3f, 0x00, 0x90, 0x03, 0x40, 0x94, 0x00, 0x0f,
    0xff, 0xd9,
};

// Files live in a private directory which is removed with the fixture.
struct Files {
  std::filesystem::path root;
  Files() {
    const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
    root = std::filesystem::temp_directory_path() / ("nil-ui-content-" + std::to_string(stamp));
    std::filesystem::create_directory(root);
  }
  ~Files() { std::error_code ignored; std::filesystem::remove_all(root, ignored); }
  std::string write(const std::string &name, const std::string &bytes) const {
    const auto path = root / std::filesystem::u8path(name);
    std::ofstream(path, std::ios::binary).write(bytes.data(), static_cast<std::streamsize>(bytes.size()));
    return path.u8string();
  }
};
} // namespace ui_content_contract

// Text areas, scroll areas and images. The same public-provider assertions run
// on GTK, Win32 and AppKit, so they compare behavior and never fonts.
template <class Check>
void ui_content_provider_contract(Check check) {
  using namespace ui_content_contract;
  ny::ui::Context context;
  const auto ok = [&](const ny::ui::Result &result) {
    check(static_cast<bool>(result), result.error.c_str()); return result.number;
  };
  const auto refused = [&](const ny::ui::Result &result, const char *fragment) {
    check(result.error.find(fragment) != std::string::npos,
          (std::string("expected '") + fragment + "', got '" + result.error + "'").c_str());
  };
  const auto read = [&](std::int64_t widget, const char *property) { return ok(context.read_number(widget, property)); };
  const auto await = [&](std::int64_t window, auto condition, const char *message) {
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(3);
    bool passed = false;
    do {
      check(ok(context.poll(window)) == 0, "layout and setters must not produce control events");
      if (condition()) { passed = true; break; }
      std::this_thread::sleep_for(std::chrono::milliseconds(5));
    } while (std::chrono::steady_clock::now() < deadline);
    check(passed, message);
  };

  // A toolkit may leave a framed control's own border out of its content size.
  const auto near_size = [](std::int64_t value, std::int64_t expected) {
    return value <= expected && value >= expected - 6;
  };

  // Multi-line text.
  const auto window = ok(context.window("NIL text area contract", 480, 400));
  const auto area = ok(context.widget("text_area", window, "first\r\nsecond\rthird\n"));
  check(read(area, "kind") == 8, "text area kind code");
  check(context.read_text(area).text == "first\nsecond\nthird\n", "initial line endings become single newlines");
  const std::string lines = "na\xc3\xafve \xf0\x9f\x8c\x8d\n\n  indented\tcolumn";
  ok(context.set_text(area, lines));
  check(context.read_text(area).text == lines, "empty lines, tabs and UTF-8 survive a round trip");
  ok(context.set_text(area, ""));
  check(context.read_text(area).text.empty(), "a text area can be emptied");
  // Ordinary lines: wrapping one enormous line is quadratic in some toolkits.
  std::string longest;
  while (longest.size() < 262144) longest += std::string(63, 'x') + "\n";
  ok(context.set_text(area, longest));
  check(context.read_text(area).text == longest, "the longest accepted text is stored completely");
  refused(context.set_text(area, longest + "x"), "262144");
  refused(context.widget("text_area", window, longest + "x"), "262144");
  check(context.read_text(area).text == longest, "a refused text leaves the previous one");
  ok(context.set_text(area, lines));
  refused(context.activate(area), "activate requires");
  refused(context.widget("label", area, "child"), "parent must");
  refused(context.set_number(area, "spacing", 2), "spacing requires");
  refused(context.set_number(area, "scroll_y", 0), "requires a scroll area");
  refused(context.set_number(area, "request_height", 16385), "between 0 and 16384");
  ok(context.set_number(area, "request_height", 150));
  ok(context.set_number(window, "visible", 1));
  await(window, [&] { return near_size(read(area, "height"), 150) && near_size(read(area, "width"), read(window, "width")); },
        "a text area takes its requested height and fills its column");
  ok(context.set_number(area, "request_height", 0));
  await(window, [&] { const auto height = read(area, "height"); return height > 0 && height < 120; },
        "a zero request restores the default height");
  ok(context.set_number(area, "focus", 1));
  await(window, [&] { return read(area, "focus") == 1; }, "a text area receives keyboard focus");
  ok(context.set_number(area, "sensitive", 0));
  check(read(area, "effective_sensitive") == 0, "a text area can be disabled");
  ok(context.set_text(area, "changed while disabled"));
  check(context.read_text(area).text == "changed while disabled", "a disabled text area still accepts model updates");
  ok(context.close(window));
  refused(context.read_text(area), "closed");

  const auto label_window = ok(context.window("NIL label lines contract", 300, 300));
  const auto single = ok(context.widget("label", label_window, "one"));
  const auto several = ok(context.widget("label", label_window, "one\ntwo\nthree"));
  ok(context.set_number(label_window, "visible", 1));
  await(label_window, [&] { return read(single, "height") > 0 && read(several, "height") > 2 * read(single, "height"); },
        "a label is tall enough for each of its lines");
  ok(context.close(label_window));

  // Scrolling.
  const auto list_window = ok(context.window("NIL scroll area contract", 360, 300));
  const auto list = ok(context.widget("scroll", list_window, ""));
  const auto after = ok(context.widget("label", list_window, "below the list"));
  check(read(list, "kind") == 9, "scroll area kind code");
  refused(context.set_text(list, "text"), "container");
  refused(context.set_number(list, "focus", 1), "focus");
  refused(context.set_number(list, "scroll_y", -1), "scroll position");
  refused(context.set_number(list, "scroll_max", 1), "read-only");
  refused(context.read_number(after, "scroll_max"), "requires a scroll area");
  refused(context.set_number(after, "request_width", 10), "requested size requires");
  ok(context.set_number(list, "request_height", 120));
  ok(context.set_number(list, "spacing", 4));
  std::vector<std::int64_t> rows;
  for (int index = 0; index < 40; ++index)
    rows.push_back(ok(context.widget("button", list, "Row " + std::to_string(index))));
  check(read(rows.back(), "parent") == list, "children belong to the scroll area");
  ok(context.set_number(list_window, "visible", 1));
  await(list_window, [&] { return read(list, "height") == 120 && read(list, "scroll_max") > 0; },
        "long content scrolls inside the requested height");
  check(read(list, "scroll_y") == 0, "scrolling starts at the top");
  const auto row_height = read(rows.front(), "height");
  check(row_height > 0 && read(list, "scroll_max") >= 40 * row_height + 39 * 4 - 120,
        "the limit covers every row and its spacing");
  check(read(rows.front(), "width") > 200, "rows fill the visible width");
  ok(context.set_number(list, "scroll_y", 57));
  await(list_window, [&] { return read(list, "scroll_y") == 57; }, "an exact offset is applied");
  ok(context.set_number(list, "scroll_y", 2147483647));
  await(list_window, [&] { return read(list, "scroll_y") == read(list, "scroll_max"); },
        "an offset past the end stops at the end");
  // Appending and asking for the end must include the new row, although no
  // frame has been laid out between the two calls.
  const auto before = read(list, "scroll_max");
  rows.push_back(ok(context.widget("button", list, "Appended")));
  ok(context.set_number(list, "scroll_y", 2147483647));
  await(list_window, [&] { return read(list, "scroll_max") >= before + row_height + 4 &&
      read(list, "scroll_y") == read(list, "scroll_max"); }, "a list can follow appended rows");
  for (std::size_t index = 3; index < rows.size(); ++index) ok(context.destroy_widget(rows[index]));
  await(list_window, [&] { return read(list, "scroll_max") == 0 && read(list, "scroll_y") == 0; },
        "removing rows returns to content which fits");
  ok(context.activate(rows.front()));
  auto event = ok(context.poll(list_window));
  for (int attempt = 0; !event && attempt < 200; ++attempt) {
    std::this_thread::sleep_for(std::chrono::milliseconds(5));
    event = ok(context.poll(list_window));
  }
  check(event && ok(context.event_number(event, "target")) == rows.front(), "controls inside a scroll area send events");
  ok(context.release_event(event));
  ok(context.set_number(list, "vexpand", 1));
  await(list_window, [&] { return read(list, "height") > 200; }, "a scroll area can take the remaining height");
  const auto nested = ok(context.widget("scroll", list, ""));
  const auto inner = ok(context.widget("label", nested, "nested"));
  ok(context.destroy_widget(list));
  refused(context.read_text(inner), "closed");
  check(context.read_text(after).text == "below the list", "siblings survive a removed scroll area");
  ok(context.close(list_window));

  // Images.
  const Files files;
  const std::string png(reinterpret_cast<const char *>(content_png), sizeof content_png);
  const std::string jpeg(reinterpret_cast<const char *>(content_jpeg), sizeof content_jpeg);
  auto huge = png; huge[16] = 0x7f;
  auto wide = png; wide[18] = 0x20; wide[19] = 0x01; // 8193 pixels.
  const auto image_window = ok(context.window("NIL image contract", 400, 300));
  const auto row = ok(context.widget("row", image_window, ""));
  const auto picture = ok(context.widget("image", row, "A red rectangle"));
  check(read(picture, "kind") == 10 && read(picture, "image_width") == 0, "a new image has no picture");
  check(context.read_text(picture).text == "A red rectangle", "an image keeps its description");
  refused(context.set_image(row, "unused.png"), "requires an image");
  refused(context.set_image(picture, ""), "path");
  refused(context.set_image(picture, (files.root / "missing.png").u8string()), "does not exist");
  refused(context.set_image(picture, files.root.u8string()), "regular file");
  refused(context.set_image(picture, files.write("text.png", "not an image at all, only text")), "PNG or JPEG");
  refused(context.set_image(picture, files.write("empty.png", "")), "PNG or JPEG");
  refused(context.set_image(picture, files.write("huge.png", huge)), "dimensions");
  refused(context.set_image(picture, files.write("wide.png", wide)), "dimensions");
  const auto good = files.write("caf\xc3\xa9 red.png", png);
  ok(context.set_image(picture, good));
  check(read(picture, "image_width") == 40 && read(picture, "image_height") == 20, "image dimensions");
  refused(context.set_image(picture, files.write("header-only.png", png.substr(0, 33))), "decoded");
  check(read(picture, "image_width") == 40, "a refused file keeps the previous picture");
  ok(context.set_number(picture, "hexpand", 0));
  ok(context.set_number(image_window, "visible", 1));
  await(image_window, [&] { return read(picture, "width") == 40 && read(picture, "height") == 20; },
        "an image takes its own size");
  ok(context.set_number(picture, "request_width", 100));
  await(image_window, [&] { return read(picture, "width") == 100 && read(picture, "height") == 50; },
        "one requested side keeps the proportions");
  ok(context.set_image(picture, files.write("blue.jpg", jpeg)));
  check(read(picture, "image_width") == 16 && read(picture, "image_height") == 24, "a JPEG replaces the PNG");
  await(image_window, [&] { return read(picture, "width") == 100 && read(picture, "height") == 150; },
        "a replaced picture updates the layout");
  ok(context.set_text(picture, "A blue rectangle"));
  check(context.read_text(picture).text == "A blue rectangle", "a description can change");
  refused(context.read_number(row, "image_width"), "require an image");
  // A wide column must not scale the picture past its requested height.
  const auto banner = ok(context.widget("image", image_window, "Banner"));
  ok(context.set_image(banner, good));
  ok(context.set_number(banner, "request_height", 30));
  await(image_window, [&] { return read(banner, "height") == 30 && read(banner, "width") == read(image_window, "width"); },
        "an image keeps its requested height while it fills a column");
  ok(context.destroy_widget(picture));
  for (int index = 0; index < 8; ++index) {
    const auto repeated = ok(context.widget("image", row, ""));
    ok(context.set_image(repeated, good));
  }
  ok(context.close(image_window));
}

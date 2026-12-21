// Drive exact input batches without depending on X11 timing or a touch device.
#include "../nilcompiler/src/game_platform.hpp"
#include "../nilcompiler/src/game_runtime.hpp"

#include <iostream>
#include <stdexcept>

namespace ny::game {
namespace {
std::vector<Input> batch;
class TestPlatform final : public Platform {
public:
  void poll(std::vector<Input> &events, bool) override { events.swap(batch); }
  bool surface(int &, int &, bool &) override { return false; }
  void present() override {}
  void *function(const char *) override { return nullptr; }
  bool embedded() const override { return false; }
  bool start_sound(Mixer, void *) override { return false; }
  void stop_sound() override {}
};
} // namespace

bool platform_available() { return true; }
std::unique_ptr<Platform> open_platform(const std::string &, int, int, std::string &) {
  return std::make_unique<TestPlatform>();
}
} // namespace ny::game

int main() {
  using namespace ny::game;
  auto check = [](bool ok, const char *what) {
    if (!ok) throw std::runtime_error(what);
  };
  Context game;
  const auto window = game.open("Input", 300, 200, true).number;
  auto pointer = [](int id, double x, bool down) {
    batch.push_back({Input::Kind::pointer, {}, id, x, 10, down});
  };
  auto read = [&](const char *name, int index = 0) {
    const auto result = game.read(window, name, index);
    check(bool(result), name);
    return result.real;
  };
  auto begin = [&] { check(bool(game.begin_frame(window, 0)), "begin"); };
  auto end = [&] { check(bool(game.end_frame(window)), "end"); };

  pointer(7, 10, true);
  pointer(2, 20, true);
  pointer(7, 40, true);
  pointer(2, 50, false);
  pointer(7, 60, false);
  begin();
  check(read("pointer_events") == 5, "five ordered events");
  const int kinds[] = {1, 1, 2, 3, 3}, ids[] = {7, 2, 7, 2, 7}, xs[] = {10, 20, 40, 50, 60};
  for (int i = 0; i < 5; ++i) {
    check(read("event_kind", i) == kinds[i] && read("event_id", i) == ids[i], "finger identity");
    check(read("event_x", i) == xs[i] && read("event_y", i) == 10, "positions retained");
  }
  check(read("pointer_pressed") && read("pointer_released") && !read("pointer_down"), "legacy edges");
  end();
  begin();
  check(read("pointer_events") == 0, "frame resets the event history");
  check(!game.read(window, "event_kind", -1) && !game.read(window, "event_id", 0), "invalid indices");
  check(!game.end_frame(window), "report invalid event at frame end");

  pointer(3, 10, true);
  batch.push_back({Input::Kind::cancel});
  pointer(3, 90, false);
  begin();
  check(read("event_kind", 1) == 4 && read("event_kind", 2) == 2, "late up cannot activate a cancelled press");
  check(!read("touches") && !read("pointer_down"), "cancel clears held fingers");
  end();

  for (int i = 0; i < 4200; ++i) pointer(5, i, true);
  pointer(5, 4200, false);
  begin();
  check(read("pointer_events") == 4096 && read("event_kind", 4095) == 4, "overflow cancels capture");
  check(!read("pointer_down"), "overflow still processes the final release");
  end();
  pointer(2, 12, true);
  batch.push_back({Input::Kind::suspend});
  begin();
  check(read("suspended") && !read("touches") && read("event_kind", 1) == 4, "suspend cancels capture");
  end();
  batch.push_back({Input::Kind::resume});
  begin();
  check(!read("suspended") && !read("pointer_events"), "resume starts a fresh batch");
  end();
  check(bool(game.close(window)), "close");
  std::cout << "ordered multi-touch, cancellation, overflow and suspend passed\n";
}

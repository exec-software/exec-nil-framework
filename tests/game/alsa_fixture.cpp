// Private libasound.so.2 for game_display_contract.py. Record synchronous
// lifecycle events only. The mixer thread may stop before its first write.
#include <cstdio>
#include <cstdlib>
#include <unistd.h>

static void record(const char *event) {
  auto *log = std::fopen("alsa.events", "a");
  if (!log) std::abort();
  std::fprintf(log, "%s\n", event);
  std::fclose(log);
}

__attribute__((constructor)) static void loaded() { record("load"); }

extern "C" {
int snd_lib_error_set_handler(void (*)(const char *, int, const char *, int, const char *, ...)) {
  record("global handler changed");
  return 0;
}

int snd_pcm_open(void **device, const char *, int, int) {
  record("open");
  if (std::getenv("NIL_TEST_ALSA_FAIL")) return -1;
  static int token;
  *device = &token;
  return 0;
}

int snd_pcm_set_params(void *, int, int, unsigned, unsigned, int, unsigned) {
  record("ready");
  return 0;
}

long snd_pcm_writei(void *, const void *, unsigned long frames) {
  usleep(1000);
  return static_cast<long>(frames);
}

int snd_pcm_recover(void *, int, int) { return -1; }
int snd_pcm_drop(void *) { record("drop"); return 0; }
int snd_pcm_close(void *) { record("close"); return 0; }
}

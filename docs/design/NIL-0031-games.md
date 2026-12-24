# NIL-0031: Games

**Status:** implemented for Linux and Windows.

## Goal

One source for every platform, as `nil.std.ui` gives applications. A game should
not be able to tell where it runs, so anything that could differ is either
shared code or hidden.

## Decisions

- **Shared core, thin platforms.** `game_runtime.cpp` owns drawing, pictures,
  text, mixing, limits and error text. A platform implements `game_platform.hpp`:
  a window, input events, an OpenGL function lookup and a sound output.
- **Two sizing modes.** `open-game` preserves a fixed canvas and letterboxes it.
  `open-canvas` fills the client area and derives its logical bounds from the
  current surface size and platform density. Both share one renderer.
- **Input per frame.** Games can read key and pointer state. Controls can also
  walk an ordered list of pointer changes, capture one pointer ID until release,
  and abandon the gesture if the platform cancels it.
- **Text and focus.** The combined event list preserves dispatch order across
  pointers, wheel steps, key presses and UTF-8 commits. A single frame can move
  focus and type into the next field. Backends perform keyboard layout and
  input method conversion. Applications keep the editable text and caret.
  The interpreter and native runtime copy each requested text payload.
- **Clipping.** Intersect the clip with its parent in surface pixels. Flush the
  previous batch before changing the OpenGL scissor. Clip coordinates stay
  relative to the canvas even when the camera moves.
- **Applications can wait.** After the first frame, `wait-frame` blocks for
  input, a lifecycle event or an explicit platform repaint. Providers can
  coalesce repaint requests and wake periodically for maintenance. Empty
  wakes stay inside the runtime. `next-frame` keeps its continuous behavior.
- **One pointer.** Mouse and first finger are the same thing, because most games
  treat them alike.
- **Errors once per frame.** Hundreds of calls per frame cannot each be checked.
  The runtime keeps the first mistake and `show-frame` returns it.
- **Hidden games sleep.** They get one frame in which to save, then use no
  processor time or sound.
- **OpenGL 3.3 and OpenGL ES 3.0.** One renderer and one shader serve both.
  Everything is drawn as textured quads in call order and batched by texture.
- **Bundled decoders and font.** stb_image, stb_truetype, stb_vorbis and a subset
  of Noto Sans are compiled in, so a file that works on one platform works on
  all, and text has the same width everywhere.
- **Libraries load on first use**, so programs without games depend on nothing new.

The contract is `game.v1`, separate from `ui.v1`. It is the first to pass `f64`,
which native code carries as its 64 bits.

## Arrays of records

Games hold lists of things with several fields. Native code now supports arrays
of records, which the interpreter already did. Elements are references to whole
records, stored and traced as tuple elements are.

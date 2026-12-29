# Games and application canvases

`read nil.std.game` gives Matrix and Ny programs a window to draw in, the
player's input and sound. A game is written once. It contains no code for a
platform, a screen size or a kind of input device.

Available on Linux and Windows, in the interpreter and in native code. On macOS
`games-available` is false and both window creation calls return an error.

## A complete game loop

```matrix
book example

read nil.std.core.result
read nil.std.game

needed of type T receives outcome as Result of T, text returns T begin paragraph
    consider outcome
        when Result.Ok holding found then give found
        when Result.Error holding failure then evaluate panic with failure
    end consider
end paragraph

main returns override integer begin paragraph
    value game is needed of GameWindow with outcome being (open-game with "Example", 960, 540)
    variable x as override double is 480.0
    repeat while needed of boolean with outcome being (next-frame with game, (rgb with 16, 22, 43))
        when is-key-down with game, "left" then set x to x minus 400.0 times (frame-seconds with game) end when
        when is-pointer-down with game then set x to pointer-x with game end when
        evaluate draw-circle with game, x, 270.0, 30.0, (rgb with 255, 214, 120)
        evaluate needed of boolean with outcome being (show-frame with game)
    end repeat
    evaluate needed of boolean with outcome being (close-game with game)
    give 0
end paragraph
```

`next-frame` waits for the display, reads input and clears the canvas. It gives
`no` once the player closes the window. Multiply speeds by `frame-seconds`, so
that the game runs equally fast on every display.

### Redraw on demand

For a checklist or another canvas that can sit still, replace `next-frame`
in the loop above with `wait-frame` (`wait_frame` in Ny). The first frame
starts immediately. Later calls wait for input, a window change or a repaint.
A resize updates the mapping from surface pixels to canvas units before you
read the pointer, even if it has stayed still.

Both calls take the same arguments and return `no` on close. Pair each
successful `yes` with one `show-frame`. You can switch between the two
calls at frame boundaries. Use `next-frame` while animating or checking for
background work. A timer or a change to application data alone cannot wake
`wait-frame`.

## Responsive applications

`open-canvas` (`open_canvas` in Ny) takes an initial size and returns the
same `GameWindow` as `open-game`. The drawing area fills the window. Read
`canvas-width` and `canvas-height` after starting each frame and use those
logical dimensions for both drawing and hit testing. `canvas-scale` gives
the number of surface pixels per logical unit. At 150% scaling a 600 × 360
pixel window offers 400 × 240 logical units. Pointer coordinates already
use those units.

This loop uses the `needed` helper above and draws a header clipped to the
available space.

```matrix
value game is needed of GameWindow with outcome being (open-canvas with "Checklist", 440, 568)
repeat while needed of boolean with outcome being (wait-frame with game, 0x141414FF)
    value width is canvas-width with game
    evaluate push-clip with game, 0.0, 0.0, width, 56.0
    evaluate draw-text with game, "Checklist", 16.0, 12.0, 32.0, 0xFFFFFFFF
    evaluate pop-clip with game
    evaluate needed of boolean with outcome being (show-frame with game)
end repeat
evaluate needed of boolean with outcome being (close-game with game)
```

Linux reads the X11 desktop's `Xft.dpi` setting. Windows follows the window's
monitor DPI. A change wakes a waiting canvas. The default camera keeps the
logical origin at the top left. If you call `set-camera`, your chosen world
center stays in effect across resizes.

### Clipping

`push-clip` intersects a rectangle with its parent, starting with the whole
canvas. `pop-clip` restores the parent. Clips use canvas coordinates even
when the camera moves. Zero-sized or disjoint clips draw nothing. The limit
is 64 nested clips. Negative dimensions, invalid coordinates and mismatched
pushes or pops produce a frame error. Every new frame starts unclipped.
Clipping affects drawing only. Test the visible part of a control for input.

## Fixed game canvases

The size given to `open-game` is the canvas, in units of the game's choosing,
not pixels. It is scaled to fit the window, keeping its proportions, with black
beside it where the window has another shape. Input arrives in the same units.
Text and shapes are drawn at the window's full resolution.

The window opens as large as the canvas, enlarged by the
desktop's scaling (such as 150%) and drawn at the screen's full resolution, or
as large as fits. It can be resized. F11 fills the screen and returns, as does
Alt+Enter on Windows; these keys are not reported to the game.

Positions start at the top left and y grows downward. Angles are radians,
clockwise. Positions, sizes and angles are doubles. A color is `rgb`, `rgba`, or
a number written as 0xRRGGBBAA.

| Call | Draws |
| --- | --- |
| `draw-rectangle(game, x, y, width, height, paint)` | From its top left corner. |
| `draw-circle(game, x, y, radius, paint)` | Around its center, with a smooth edge. |
| `draw-line(game, x1, y1, x2, y2, thickness, paint)` | A straight line. |
| `draw-picture(game, picture, x, y)` | Centered, one unit per pixel of the picture. |
| `draw-picture-as(game, picture, x, y, width, height, angle, tint)` | Centered, with a size, an angle, and a color multiplied in. |
| `draw-text`, `draw-text-centered`, `draw-text-right` `(game, content, x, y, height, paint)` | In the built-in font, which covers Latin, Greek and Cyrillic. |
| `draw-text-in(game, font, content, x, y, height, paint)` | In a loaded font. |

Later drawing covers earlier drawing. `set-camera(game, x, y, zoom, angle)`
changes what the canvas looks at and stays until changed; draw the world, then
set it back to the middle of the canvas to draw a score.

## Pictures, sounds and fonts

`load-picture` reads PNG and JPEG. `load-pixel-art` does too, but keeps pixels
sharp when enlarged. `picture-part` names a rectangle of a picture, such as one
frame of a sprite sheet, without copying it. `load-font` reads TrueType and
OpenType. `load-sound` reads WAV and Ogg Vorbis. Relative paths start at the
working directory.

`play-sound` plays a sound once, `play-music` until it is stopped. Both give a
`GameVoice` for `stop-voice` and `set-voice-volume`. The first valid playback
request starts audio output. Opening a window or loading a sound leaves the
device idle. If output is unavailable the game plays in silence. Reopening
the window allows a fresh attempt. While the game is hidden, sound pauses.

Everything loaded is freed by `close-game`, or earlier by `release-picture`,
`release-sound` and `release-font`.

## Input

### Pointer capture for controls

Read events from index zero up to `pointer-event-count(game)` exclusive.
`pointer-event-kind`, `pointer-event-id`, `pointer-event-x` and
`pointer-event-y` each take the window and the index. A press and release
can both arrive in one frame. Compare each kind with the following functions,
called with `nothing` in Matrix.

| Kind | Action for a checkbox |
| --- | --- |
| `pointer-press` | Remember the row under the pointer and the pointer ID. |
| `pointer-move` | Update hover or drag feedback. A move alone never activates a row. |
| `pointer-release` | For the captured ID, activate only if still inside the same row, then clear capture. |
| `pointer-cancel` | Clear all captures without activating anything. Ignore the ID and coordinates. |

The platform tracks drags outside the window. A release may therefore have
coordinates outside the canvas. Losing focus or capture, or suspending the
window, cancels input. If a frame exceeds 4,096 events, its final entry
becomes a cancellation. Applications should also cancel captures when they
rearrange their controls.

### Text, navigation and scrolling

Walk `input-event-count` once per frame when focus order matters. For example,
an application can see a tap, a commit, Tab and a second commit in a single
frame. Apply each event to the control focused at that point. This list
already includes pointer events. Use one list for a given control.

| `input-event-kind` | Data for that index |
| --- | --- |
| `pointer-press`, `pointer-move`, `pointer-release` | `input-event-id`, `input-event-x` and `input-event-y` use the same IDs and canvas coordinates as the pointer list. |
| `pointer-cancel` | Abandon pointer capture and any pending drag. |
| `input-scroll` | `input-event-lines` gives fractional wheel steps, positive down. Hit-test the viewport at `input-event-x` and `input-event-y`. |
| `input-key` | `input-event-text` gives the key name. Repeats arrive as additional presses. |
| `input-text` | `input-event-text` gives one UTF-8 commit, which can contain several characters. |
| `input-preedit` | Replace the current composition preview with `input-event-text`. An empty string removes the preview. |

All event accessors take the window and a zero-based index. Insert only
`input-text` into an editor. Use `input-key` for navigation and commands such
as Backspace and Enter. Turning key names into letters loses keyboard layout
and composition information and can insert characters twice.

`input-event-shift`, `input-event-control` and `input-event-alt` report the
modifiers at each event, even when a later event releases a modifier in
the same frame. For selection, check Shift on arrows and pointer presses.
For a shortcut such as Ctrl+C, check Control on the `c` key event and
exclude Alt so an AltGr combination can still enter text.

Call `set-text-input with game, yes` when a field gains focus and pass `no`
when it loses focus. A touch host can show the keyboard on another tap.
Linux requests XIM preedit callbacks when offered, with committed input
and Latin-1 fallbacks. Windows reads composition updates through IMM and
combines committed UTF-16 surrogate pairs. Some input methods supply only
the final commit. Draw previews separately from saved content. Remove them
on commit, cancellation and focus loss. A preview has no independent caret
or candidate list in the canvas API.
The runtime drops malformed UTF-8 and commits containing control characters.
It limits this history to 4,096 events and 16 KiB of combined key names and
text, including previews, per frame. On overflow it ends the list with a cancellation
and drops the rest of the batch. Stored input expires at the next frame.

### Plain-text clipboard

Call `write-clipboard with game, selection` on Copy or Cut. It returns
`Result of boolean, text`. Delete the selection only after a successful
write. Call `read-clipboard with game` on Paste. It returns
`Result of text, text`. Check the receiving field's length and line limits
before replacing any selection. Key events alone never access the clipboard.

Each transfer is bounded to 16,384 UTF-8 bytes. Tabs and line breaks are
accepted. Other C0 and C1 controls, DEL, malformed text and oversize
transfers fail. An unavailable or busy clipboard returns an error directly
and leaves the frame usable. Suspended and closed windows cannot transfer text.

On X11, the canvas serves its CLIPBOARD selection while it owns it. Keep
processing frames to answer other applications. Reading from a different
owner waits up to 250 ms for a direct UTF-8 text response. Incremental
transfers are unsupported. Windows uses Unicode text and normalizes CRLF
to LF on read.

### Current state

The pointer is the mouse or the first finger: `pointer-x`, `pointer-y`,
`is-pointer-down`, `was-pointer-pressed`, `was-pointer-released`.
`world-pointer-x` and `world-pointer-y` give the place under it as seen through
the camera. `touch-count`, `touch-x` and `touch-y` serve games that use several
fingers; the Linux and Windows providers currently report the mouse as one.

`is-key-down`, `was-key-pressed` and `was-key-released` take a key's name: `a`
to `z`, `0` to `9`, `f1` to `f12`, `left`, `right`, `up`, `down`, `space`,
`enter`, `escape`, `tab`, `backspace`, `delete`, `shift`, `control`, `alt`,
`home`, `end`, `pageup` and `pagedown`.
"Pressed" and "released" describe the time since the previous frame, so a quick
tap is never missed. Leaving the window releases every key.

When the window is hidden, either loop gets one frame with `is-hidden` true
to save its state. The next call waits for resume or close. On resume,
`frame-seconds` is zero for the first visible frame.

## Errors

Opening, loading, closing, clipboard transfers and all three frame calls return a `Result`. Drawing,
input and sound calls do not. The first mistake among them, such as an unknown
key or a picture already released, is kept and becomes the error of that frame's
`show-frame`.

## Limits

One window per program, and an initial size of 16 to 16,384 units a side. Files up
to 32 MiB, pictures up to 4,096 pixels a side, sounds up to ten minutes, 4,096
loaded things at a time, and 64 sounds at once; a further sound replaces the
oldest one that does not repeat. A sound is held decoded in memory, about 11 MiB
a minute.

Gamepads, 3D, custom shaders and drawing into pictures are still open work.
Applications can draw their own controls
on the canvas or use [`nil.std.ui`](ui.md) for platform widgets.

## Requirements

Linux needs X11 (or a Wayland desktop with XWayland), EGL and a driver with OpenGL
3.3 or OpenGL ES 3.0. Linux loads ALSA only when playback begins. A
drawing-only canvas works without it. Windows needs OpenGL 3.3.

## Testing

`nil.game-display` runs on a private virtual display with software drawing. The
shared core is checked by exact colors. A private audio fixture checks that
Ny and Matrix drawing leave audio idle, and that the Ny playback sample
opens the device once per window in the interpreter and in native code.
The Windows game provider has been tested under Wine only.
`nil.game-input` injects multi-touch batches and cancellations without a
display. `nil.game-wait-frame` and `nil.game-responsive` check idle behavior,
resizing, live density changes, rendered clip boundaries and pointer capture
on a private X11 server.

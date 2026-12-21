# Games

`read nil.std.game` gives Matrix and Ny programs a window to draw in, the
player's input and sound. A game is written once. It contains no code for a
platform, a screen size or a kind of input device.

Available on Linux and Windows, in the interpreter and in native code. On macOS
`games-available` is false and `open-game` returns an error.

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

## The canvas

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
`GameVoice` for `stop-voice` and `set-voice-volume`. A computer without sound
output plays the game in silence. While the game is hidden, sound pauses.

Everything loaded is freed by `close-game`, or earlier by `release-picture`,
`release-sound` and `release-font`.

## Input

The pointer is the mouse or the first finger: `pointer-x`, `pointer-y`,
`is-pointer-down`, `was-pointer-pressed`, `was-pointer-released`.
`world-pointer-x` and `world-pointer-y` give the place under it as seen through
the camera. `touch-count`, `touch-x` and `touch-y` serve games that use several
fingers; the Linux and Windows providers currently report the mouse as one.

`is-key-down`, `was-key-pressed` and `was-key-released` take a key's name: `a`
to `z`, `0` to `9`, `f1` to `f12`, `left`, `right`, `up`, `down`, `space`,
`enter`, `escape`, `tab`, `backspace`, `delete`, `shift`, `control` and `alt`.
"Pressed" and "released" describe the time since the previous frame, so a quick
tap is never missed. Leaving the window releases every key.

When the window is hidden, either loop gets one frame with `is-hidden` true
to save its state. The next call waits for resume or close. On resume,
`frame-seconds` is zero for the first visible frame.

## Errors

Opening, loading, closing and all three frame calls return a `Result`. Drawing,
input and sound calls do not. The first mistake among them, such as an unknown
key or a picture already released, is kept and becomes the error of that frame's
`show-frame`.

## Limits

One game window per program, and a canvas of 16 to 16,384 units a side. Files up
to 32 MiB, pictures up to 4,096 pixels a side, sounds up to ten minutes, 4,096
loaded things at a time, and 64 sounds at once; a further sound replaces the
oldest one that does not repeat. A sound is held decoded in memory, about 11 MiB
a minute.

Not available yet: gamepads, 3D, custom shaders, drawing into pictures, and
text input beyond single keys. A game window has no controls; use
[`nil.std.ui`](ui.md) for applications.

## Requirements

Linux needs X11 (or a Wayland desktop with XWayland), EGL, a driver with OpenGL
3.3 or OpenGL ES 3.0, and ALSA for sound. Windows needs OpenGL 3.3. All are
found when the game starts, so other programs do not depend on them.

## Testing

`nil.game-display` runs on a private virtual display with software drawing. The
shared core is checked by exact colors, and one Matrix game must print the same
in the interpreter and in native code. Windows has been run under Wine only.

// The games module, which is written in Matrix, used from Ny.
module tests.game_small

import nil.std.core.result
import nil.std.game

fn check(outcome: Result<bool, text>) -> bool
    match outcome
        Result.Ok(value) -> return value
        Result.Error(message) ->
            println(message)
            return false
    end match
end fn

fn main() -> i32
    match open_canvas("Small", 320, 180)
        Result.Error(message) -> println(message)
        Result.Ok(game) ->
            let mut frames = 0
            let mut ready = check(wait_frame(game, rgb(0, 0, 0)))
            while ready
                push_clip(game, 0.0, 0.0, canvas_width(game), canvas_height(game))
                draw_circle(game, 160.0, 90.0, 20.0, rgb(255, 0, 0))
                pop_clip(game)
                if is_key_down(game, "space") then
                    println("unexpected key")
                end if
                check(show_frame(game))
                frames = frames + 1
                ready = frames < 3 && check(next_frame(game, rgb(0, 0, 0)))
            end while
            println(frames)
            println(check(close_game(game)))
    end match
    return 0
end fn

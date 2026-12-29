// The core fixture supplies a one-second WAV. Failed device setup leaves the
// same voice API available to applications as successful playback.
module tests.game_audio

import nil.std.core.result
import nil.std.game
import nil.std.system

fn cycle(playing: bool) -> bool
    match open_canvas("Audio", 160, 90)
        Result.Error(message) ->
            println(message)
            return false
        Result.Ok(game) ->
            match load_sound(game, "tone.wav")
                Result.Error(message) ->
                    println(message)
                    return false
                Result.Ok(tone) ->
                    let rejected = play_sound(tone, 2.0)
                    if rejected.handle != 0 then return false end if
                    if playing then
                        let once = play_sound(tone, 0.5)
                        let looped = play_music(tone, 0.5)
                        if once.handle == 0 or looped.handle == 0 or once.handle == looped.handle then return false end if
                    end if
            end match
            match close_game(game)
                Result.Ok(closed) -> return closed
                Result.Error(message) ->
                    println(message)
                    return false
            end match
    end match
end fn

fn main() -> i32
    let playing = arg(0) == "play"
    println(cycle(playing))
    println(cycle(playing))
    return 0
end fn

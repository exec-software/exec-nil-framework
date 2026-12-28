import nil.std.core
import nil.std.collections
import nil.std.audio.wav
import nil.std.security.base64
import nil.std.text

fn raw(encoded: text) -> array<u8>
    return nil.std.security::decode_base64_bytes(encoded).unwrap()
end fn

fn fragmented(start: nil.std.audio::PcmStream, bytes: array<u8>, expected: text, rate: i64) -> bool
    let mut stream = start
    let mut decoded = ""
    let mut i: i32 = 0
    while i < bytes.len() do
        let fragment = [bytes[i]]
        let result = nil.std.audio::feed_pcm_stream(stream, fragment)
        if result.is_error() then return false end if
        let fed = result.unwrap()
        stream = fed.stream
        decoded = decoded + from_bytes(fed.pcm)
        i = i + 1
    end while
    let complete = nil.std.audio::finish_pcm_stream(stream)
    return complete.is_ok() and complete.unwrap() == 2 and stream.sample_rate == rate and decoded == from_bytes(raw(expected))
end fn

fn main() -> i32
    let pcm = raw("UklGRjQAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAASlVOSwMAAABvZGQAZGF0YQQAAAAAAAEA")
    let inspected = nil.std.audio::inspect_pcm_wav(pcm, 2)
    if inspected.is_error() then return 1 end if
    let info = inspected.unwrap()
    if info.sample_rate != 8000 or info.channels != 1 or info.frames != 2 or info.bits_per_sample != 16
        or info.encoding != "pcm" or info.data_bytes != 4 then return 2 end if
    if not nil.std.audio::inspect_pcm_wav(pcm, 1).is_error() then return 3 end if
    let f32_wave = nil.std.audio::inspect_pcm_wav(raw("UklGRkQAAABXQVZFZm10ICgAAAD+/wIAgLsAAADcBQAIACAAFgAgAAMAAAADAAAAAAAQAIAAAKoAOJtxZGF0YQgAAAAAAAA+AACAvg=="), 12)
    if f32_wave.is_error() or f32_wave.unwrap().encoding != "float" or f32_wave.unwrap().channels != 2 then return 4 end if
    let streaming = raw("UklGRv////9XQVZFZm10IBAAAAADAAEAwF0AAAB3AQAEACAAZGF0Yf////8AAIA+AACAwQ==")
    if not nil.std.audio::inspect_pcm_wav(streaming, 8).is_error() then return 5 end if
    let sealed = nil.std.audio::seal_streaming_pcm_wav(streaming, 8)
    if sealed.is_error() or from_bytes(sealed.unwrap()) != from_bytes(raw("UklGRiwAAABXQVZFZm10IBAAAAADAAEAwF0AAAB3AQAEACAAZGF0YQgAAAAAAIA+AACAwQ==")) then return 6 end if
    if not nil.std.audio::inspect_pcm_wav(streaming, 8).is_error() then return 7 end if
    if not nil.std.audio::inspect_pcm_wav(raw("UklGRjQAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAASlVOSwMAAABvZGQAZGF0YQQAAAAAAAE="), 8).is_error() then return 10 end if
    if not nil.std.audio::inspect_pcm_wav(raw("UklGRj4AAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQIAAAAAAA=="), 8).is_error() then return 11 end if
    if not nil.std.audio::inspect_pcm_wav(raw("UklGRiYAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQEAAAAAAA=="), 8).is_error() then return 12 end if
    if not nil.std.audio::inspect_pcm_wav(raw("UklGRiYAAABXQVZFZm10IBAAAAABAAEAsB0AAGA7AAACABAAZGF0YQIAAAAAAA=="), 8).is_error() then return 13 end if
    if not nil.std.audio::inspect_pcm_wav(raw("UklGRiYAAABXQVZFZm10IBAAAAABAAEAQB8AAAAAAAAAABAAZGF0YQIAAAAAAA=="), 8).is_error() then return 14 end if
    if not nil.std.audio::inspect_pcm_wav(raw("UklGRigAAABXQVZFZm10IBAAAAADAAEAwF0AAAB3AQAEACAAZGF0YQQAAAAAAMB/"), 8).is_error() then return 15 end if
    if not nil.std.audio::inspect_pcm_wav(raw("UklGRigAAABXQVZFZm10IBAAAAADAAEAwF0AAAB3AQAEACAAZGF0YQQAAADNzIDB"), 8).is_error() then return 16 end if
    if not nil.std.audio::inspect_pcm_wav(raw("UklGRkQAAABXQVZFZm10ICgAAAD+/wIAgLsAAADcBQAIACAAFgAgAAMAAAADAAAAAAAQAIAAAKoAOJsRZGF0YQgAAAAAAAAAAAAAAA=="), 8).is_error() then return 17 end if
    let wav = nil.std.audio::open_pcm_wav_stream(128, 8).unwrap()
    if not fragmented(wav, pcm, "AAABAA==", 8000) then return 18 end if
    if not fragmented(nil.std.audio::open_pcm_wav_stream(128, 8).unwrap(), streaming, "ACAAgA==", 24000) then return 19 end if
    let big = nil.std.audio::open_raw_pcm16_stream(16000, 2, true, 32, 8).unwrap()
    if not fragmented(big, raw("EAAwAIAAgAA="), "ACAAgA==", 16000) then return 20 end if
    let oversized = nil.std.audio::feed_pcm_stream(nil.std.audio::open_pcm_wav_stream(128, 8).unwrap(), new_u8(129, 0 as u8))
    if not oversized.is_error() then return 21 end if
    let partial = nil.std.audio::feed_pcm_stream(nil.std.audio::open_pcm_wav_stream(128, 8).unwrap(), raw("UklGRjQAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAASlVOSwMAAABvZGQAZGF0YQQAAAAAAAE="))
    if partial.is_error() or not nil.std.audio::finish_pcm_stream(partial.unwrap().stream).is_error() then return 22 end if
    let forbidden = nil.std.audio::feed_pcm_stream(nil.std.audio::open_pcm_wav_stream(128, 8).unwrap(), raw("UklGRigAAABXQVZFZm10IBAAAAADAAEAwF0AAAB3AQAEACAAZGF0YQQAAAAAAMB/"))
    if not forbidden.is_error() then return 23 end if
    println("PCM WAV bounds and streaming sizes passed")
    return 0
end fn

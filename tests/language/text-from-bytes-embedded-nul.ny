import nil.std.io
import nil.std.system
import nil.std.text

fn main() -> i32
    let path = arg(0)
    let data = from_bytes([65 as u8, 0 as u8, 66 as u8])
    let tail = from_byte(0) + "C" + from_byte(0)
    if not write_text(path, data).is_ok() then return 1 end if
    if not append_text(path, tail).is_ok() then return 2 end if
    let loaded = read_text(path).unwrap()
    if loaded != data + tail then return 3 end if
    println(loaded)
    return 0
end fn

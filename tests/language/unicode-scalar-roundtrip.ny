import nil.std.core
import nil.std.io

fn main() -> i32
    let symbol = Convert.i32_to_char(128640)
    writeln("launch " + symbol)
    println(Convert.char_to_i32(symbol))
    println(Convert.char_to_i32("λ"))
    println(Convert.char_to_i32(Convert.i32_to_char(1114111)))
    return 0
end fn

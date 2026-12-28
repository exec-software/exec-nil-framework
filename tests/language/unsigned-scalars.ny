module tests.unsigned_scalars

fn halve(word: u64) -> u64
    return word / (2 as u64)
end fn

fn main() -> i32
    let small = (-1) as u16
    let medium = (-1) as u32
    let big = (-1) as u64
    println(small)
    println(medium)
    println(big)
    println(small + (1 as u16))
    println(medium * (2 as u32))
    println(big + (1 as u64))
    println(medium >> 31)
    println(big >> 63)
    println(halve(big))
    println(big % (7 as u64))
    let high = (1 as u64) << 63
    println(high / big)
    println(high % big)
    println(high > (1 as u64))
    println(high <= big)
    println(high < (0 as u64))
    println((0 as u64) >= big)
    println(big as i64)
    println(((-1) as i32) as u64)
    println($"words {small} {medium} {big}")
    println((big as f64) > 0.0)
    println((big as f32) > 0.0)
    println(big > 0.0)
    println((big + 0.0) > 0.0)
    println((high as f32) < ((high + (549755813889 as u64)) as f32))
    println((high as f32) == ((high + (549755813888 as u64)) as f32))
    println(medium == -1)
    println(~medium)
    let rounded: f32 = big
    println(rounded > 0.0)
    let wide = if true then big else 0.0 end if
    let single = if true then big else (0 as f32) end if
    let unsigned = if true then -1 else medium end if
    let matched = match 1 { 1 -> big; _ -> 0.0; }
    let selected = switch (1 as u32) { case 1: break big; default: break 0.0; }
    println(wide > 0.0)
    println(single > 0.0)
    println(unsigned)
    println(matched > 0.0)
    println(selected > 0.0)
    println(big as text)
    return 0
end fn

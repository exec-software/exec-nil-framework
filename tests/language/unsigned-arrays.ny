module tests.unsigned_arrays
import nil.std.core
import nil.std.collections

fn main() -> i32
    let high = (1 as u64) << 63
    let maximum = (-1) as u64
    let words: array<u64> = [high]
    words.push(maximum)
    println(words[0])
    println(words[1])
    words[1] = high
    println(words[1] >> 63)

    let rows: array<array<u64>> = [words, []]
    rows[1].push(words[0])
    rows[0][1] = maximum
    println(rows[1][0])
    println(rows[0][1])
    println(words[1] > rows[1][0])

    let mut values: vec<u64> = vec<u64>.new()
    values.push(rows[1][0])
    println(values.get(0).unwrap())
    values.set(0, words[1])
    println(values.get(0).unwrap())
    println(values.get(0).unwrap() / (2 as u64))
    let filled = new_with_value<u64>(2, maximum)
    array_set<u64>(filled, 0, high)
    println(length<u64>(filled))
    println(get<u64>(filled, 0))
    println(get<u64>(filled, 1))
    return 0
end fn

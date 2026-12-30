import nil.std.text

fn main() -> i32
    # Native text excludes NUL. The interpreter fixture also covers byte zero.
    let mut i = 1
    let mut sample = ""
    while i < 256 do
        sample = sample + from_byte(i)
        i = i + 1
    end while
    let lower = to_lower(sample)
    let upper = to_upper(sample)
    i = 1
    while i < 256 do
        let mut expected_lower = i
        let mut expected_upper = i
        if i >= 65 and i <= 90 then expected_lower = i + 32 end if
        if i >= 97 and i <= 122 then expected_upper = i - 32 end if
        if byte_at(lower, i - 1) != expected_lower then return 1 end if
        if byte_at(upper, i - 1) != expected_upper then return 2 end if
        i = i + 1
    end while
    println(to_lower("abcÀ🐙Z"))
    println(to_upper("abcÀ🐙Z"))
    println(to_lower(""))
    println(to_upper("1234"))
    println(capitalize("nil"))
    println(title_case("a Hi"))
    return 0
end fn

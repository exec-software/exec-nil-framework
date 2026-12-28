module validation.split_limits
import nil.std.core
import nil.std.text

fn check(source: text, delimiter: text, limit: i64, count: i32, expected: text)
    let fields = split_n(source, delimiter, limit)
    assert_true(fields.length() == count, "field count")
    assert_true(join(fields, "|") == expected, "field boundaries and remainder")
    assert_true(join(fields, delimiter) == source, "round trip")
end fn

fn main() -> i32
    check("abc", "", 1, 1, "abc")
    check("abc", "", 2, 2, "a|bc")
    check("abc", "", 3, 3, "a|b|c")
    check("abc", "", 9223372036854775807, 3, "a|b|c")
    check("abc", "", 0, 3, "a|b|c")
    check("abc", "", -9223372036854775808, 3, "a|b|c")
    check("", "", 1, 0, "")
    check("", "", 0, 0, "")
    check("x", "", 2, 1, "x")
    assert_true(join(split("abc", ""), "|") == "a|b|c", "unlimited byte split")
    println("empty delimiter respects the part limit")

    # The byte between the two UTF-8 bytes of é is a valid split point.
    let fields = split_n("é🙂", "", 2)
    assert_true(fields.length() == 2, "multibyte count")
    assert_true(fields.get(0).unwrap().len() == 1, "single leading byte")
    assert_true(fields.get(1).unwrap().len() == 5, "remaining bytes")
    assert_true(join(fields, "") == "é🙂", "exact byte reconstruction")
    println("split preserves UTF-8 bytes")

    check("", ",", 2, 1, "")
    check("a,b,c", ",", 1, 1, "a,b,c")
    check("a,b,c", ",", 2, 2, "a|b,c")
    check("a,b,c", ",", 0, 3, "a|b|c")
    check(",,", ",", 2, 2, "|,")
    check(",,", ",", -1, 3, "||")
    check("a::b::", "::", 3, 3, "a|b|")
    check("abc", "::", 2, 1, "abc")
    println("nonempty delimiter keeps empty fields and the remainder")
    return 0
end fn

import ny.lang.datetime.std_time
import nil.std.core
import nil.std.datetime

fn main() -> i32
    let before = ny::lang::datetime::now()
    ny::lang::datetime::sleep(1)
    let after = ny::lang::datetime::now()
    println(after >= before)
    println(after - before < 5000)
    println(format_utc_iso8601(0).unwrap() == "1970-01-01T00:00:00.000Z")
    println(format_utc_iso8601(-1).unwrap() == "1969-12-31T23:59:59.999Z")
    println(format_utc_iso8601(951782400042).unwrap() == "2000-02-29T00:00:00.042Z")
    println(format_utc_iso8601(-2203891200000).unwrap() == "1900-03-01T00:00:00.000Z")
    println(format_utc_iso8601(-62135596800000).unwrap() == "0001-01-01T00:00:00.000Z")
    println(format_utc_iso8601(253402300799999).unwrap() == "9999-12-31T23:59:59.999Z")
    println(format_utc_iso8601(-62135596800001).is_error())
    println(format_utc_iso8601(253402300800000).is_error())
    println(parse_iso8601_timestamp("1970-01-01T00:00:00Z").unwrap() == 0)
    println(parse_iso8601_timestamp("1970-01-01T05:30:00.123456+05:30").unwrap() == 123)
    println(parse_iso8601_timestamp("1969-12-31T19:00:00.009-05:00").unwrap() == 9)
    println(parse_iso8601_timestamp("2000-02-29T00:00:00.042Z").unwrap() == 951782400042)
    println(parse_iso8601_timestamp("1900-02-29T00:00:00Z").is_error())
    println(parse_iso8601_timestamp("2000-01-01T00:00:60Z").is_error())
    println(parse_iso8601_timestamp("2000-01-01T00:00:00.Z").is_error())
    println(parse_iso8601_timestamp("2000-01-01T00:00:00").is_error())
    println(parse_iso8601_timestamp("2000-01-01T00:00:00+24:00").is_error())
    println(parse_iso8601_timestamp("0001-01-01T00:00:00+00:01").is_error())
    return 0
end fn

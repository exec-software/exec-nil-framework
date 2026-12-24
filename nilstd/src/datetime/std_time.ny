
# std_time.ny - Standard Time Library

module nil.std.datetime

@interop("std_time")
pub fn now() -> i64
end fn

@interop("std_time")
pub fn sleep(ms: i32)
end fn


# An interpreter monotonic clock for comparing elapsed durations. Its epoch
# is unspecified and has no relationship to wall-clock calendar time.
@interop("std_time")
pub fn monotonic_milliseconds() -> i64
end fn

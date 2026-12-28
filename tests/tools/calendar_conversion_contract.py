"""Check generic calendar conversion through text and binary NIL programs."""

from argparse import ArgumentParser
from datetime import datetime
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


MATRIX = """
book tests.calendar_conversion
read everything from nil.std.core
read arg from nil.std.system
read nil.std.datetime

source begin record
    field timestamp as text
end record

main returns override integer begin paragraph
    when (arg with 2) equals "parse" then
        value input is build source with timestamp being (arg with 0)
        value parsed is nil.std.datetime::parse_iso8601_timestamp with input.timestamp
        when parsed.is-ok with nothing then say (parsed.unwrap with nothing)
        otherwise say "invalid timestamp" end when
        give 0
    end when
    value instant is (Convert.try_to_i64 with (arg with 0)).unwrap with nothing
    value wall is (Convert.try_to_i64 with (arg with 1)).unwrap with nothing
    value local is (arg with 2) equals "local"
    value fields is nil.std.datetime::calendar_fields with instant, local
    when fields.is-error with nothing then
        say "Invalid calendar instant."
        give 0
    end when
    value stamp is fields.unwrap with nothing
    repeat for each component in [stamp.year, stamp.month, stamp.day, stamp.weekday, stamp.hour, stamp.minute, stamp.second,
        stamp.millisecond, stamp.utc-offset-seconds]
        say component
    end repeat
    value result is (nil.std.datetime::first_utc_for_local_time with wall).unwrap with nothing
    when result.is-some with nothing then say (result.unwrap with nothing)
    otherwise say "missing" end when
    give 0
end paragraph
"""

NY = """
module calendar_conversion
import nil.std.core
import nil.std.datetime
import nil.std.system
import nil.std.io

fn main() -> i32
    let instant = Convert.try_to_i64(arg(0)).unwrap()
    let wall = Convert.try_to_i64(arg(1)).unwrap()
    let converted = calendar_fields(instant, arg(2) == "local")
    if converted.is_error() then
        println("Invalid calendar instant.")
        return 0
    end if
    let stamp = converted.unwrap()
    for value in [stamp.year, stamp.month, stamp.day, stamp.weekday,
        stamp.hour, stamp.minute, stamp.second, stamp.millisecond, stamp.utc_offset_seconds] do
        println(Convert.i64_to_text(value))
    end for
    let resolved = first_utc_for_local_time(wall).unwrap()
    if resolved.is_some() then
        println(Convert.i64_to_text(resolved.unwrap()))
    else
        println("missing")
    end if
    return 0
end fn
"""


def epoch(text):
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000)


def check(options, directory):
    fixed = "EST5EDT,M3.2.0/2,M11.1.0/2"
    fold = epoch("2027-11-07T01:30:00.125Z")
    gap = epoch("2027-03-14T02:30:00.125Z")
    cases = [
        (fixed, epoch("2027-11-07T05:30:00.125Z"), fold, "local", [2027, 11, 7, 0, 1, 30, 0, 125, -14400, epoch("2027-11-07T05:30:00.125Z")]),
        (fixed, epoch("2027-11-07T06:30:00.125Z"), fold, "local", [2027, 11, 7, 0, 1, 30, 0, 125, -18000, epoch("2027-11-07T05:30:00.125Z")]),
        (fixed, epoch("2027-03-14T07:30:00.125Z"), gap, "local", [2027, 3, 14, 0, 3, 30, 0, 125, -14400, "missing"]),
        ("UTC0", -1, -1, "utc", [1969, 12, 31, 3, 23, 59, 59, 999, 0, -1]),
        ("UTC0", -62135596800001, 0, "local", ["Invalid calendar instant."]),
        ("UTC0", 253402300800000, 0, "utc", ["Invalid calendar instant."]),
    ]
    if Path("/usr/share/zoneinfo/Europe/Moscow").is_file():
        # This political fold has the same DST indicator on both sides.
        cases.append(("Europe/Moscow", epoch("2014-10-25T22:30:00Z"), epoch("2014-10-26T01:30:00Z"), "local",
                      [2014, 10, 26, 0, 1, 30, 0, 0, 10800, epoch("2014-10-25T21:30:00Z")]))
    if Path("/usr/share/zoneinfo/Pacific/Apia").is_file():
        cases.append(("Pacific/Apia", epoch("2011-12-30T10:00:00Z"), epoch("2011-12-30T12:00:00Z"), "local",
                      [2011, 12, 31, 6, 0, 0, 0, 0, 50400, "missing"]))

    for suffix, code in (("matrix", MATRIX), ("ny", NY)):
        source = directory / ("calendar." + suffix)
        source.write_text(code, encoding="utf-8")
        for artifact_kind, flags in (("text", []), ("binary", ["--emit-binary-nil"])):
            program = directory / f"{suffix}-{artifact_kind}.nil"
            subprocess.run([options.compiler, "--quiet", "--no-bundle", *flags, "-I", options.stdlib, "-o", program, source],
                           check=True, timeout=25)
            if not flags:
                expected_types = {
                    "calendar_fields": "nil::std::core::Result<nil::std::datetime::CalendarFields,text>",
                    "first_utc_for_local_time": "nil::std::core::Result<nil::std::core::Option<i64>,text>",
                }
                calls = [line.split() for line in program.read_text(encoding="utf-8").splitlines()]
                for name, result in expected_types.items():
                    emitted = [call[4] for call in calls if call[:3] == ["INTEROP_CALL", "std_time", name]]
                    assert emitted and set(emitted) == {result}, (name, emitted)
            for zone, instant, wall, mode, expected in cases:
                result = subprocess.run([options.interpreter, "--no-ai", program, "--", str(instant), str(wall), mode],
                                        check=True, capture_output=True, text=True, timeout=5, env=os.environ | {"TZ": zone})
                assert result.stdout.splitlines() == list(map(str, expected)), (suffix, artifact_kind, zone, result.stdout)
            if suffix == "matrix":
                for timestamp, expected in (
                    ("1970-01-01T00:00:00Z", "0"),
                    ("2024-02-29T01:30:00.123456789+01:30", str(epoch("2024-02-29T00:00:00.123Z"))),
                    ("2024-02-30T01:30:00Z", "invalid timestamp"),
                    ("2024-02-29T01:30:00+01.30", "invalid timestamp"),
                ):
                    result = subprocess.run([options.interpreter, "--no-ai", program, "--", timestamp, "0", "parse"],
                                            check=True, capture_output=True, text=True, timeout=5)
                    assert result.stdout.strip() == expected, (artifact_kind, timestamp, result.stdout)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for name in ("compiler", "interpreter", "stdlib"):
        parser.add_argument("--" + name, type=Path, required=True)
    options = parser.parse_args()
    with TemporaryDirectory(prefix="nil-calendar-conversion-") as scratch:
        check(options, Path(scratch))

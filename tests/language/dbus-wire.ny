module validation.dbus_wire

import nil.std.core
import nil.std.text
import nil.std.net.dbus

fn main() -> i32
    let nul = from_byte(0)
    let guid = "abcdef0123456789abcdef0123456789"
    assert_true(dbus_external_request(1000).unwrap() == nul + "AUTH EXTERNAL 31303030\r\n", "ASCII UID encoded in hexadecimal")
    assert_true(dbus_external_request(-1).is_error(), "invalid UID")
    assert_true(dbus_external_reply("OK " + guid + "\r").unwrap().is_none(), "fragmented authentication line")
    assert_true(dbus_external_reply("OK " + guid + "\r\n").unwrap().unwrap() == guid, "complete authentication line")
    assert_true(dbus_external_reply("REJECTED EXTERNAL\r\n").is_error(), "rejected authentication")
    assert_true(dbus_external_reply("OK " + guid + "\r\n" + nul).is_error(), "binary tail cannot enter authentication parsing")
    assert_true(dbus_external_reply("OK " + repeat("!", 32) + "\r\n").is_error(), "malformed address GUID")

    let one = from_byte(1)
    let two = from_byte(2)
    let prefix = "l" + two + nul + one + repeat(nul, 4) + one + repeat(nul, 7)
    let header = dbus_frame_header(prefix).unwrap()
    assert_true(header.message_type == 2 and header.serial == 1 and header.frame_bytes == 16, "fixed frame header")
    assert_true(dbus_object_path_reply(prefix, 1).is_error(), "method reply requires a reply serial")
    assert_true(dbus_frame_header(substring(prefix, 0, 15)).is_error(), "truncated fixed header")
    let version = "l" + two + nul + two + substring(prefix, 4, 12)
    assert_true(dbus_frame_header(version).is_error(), "unsupported major protocol")
    let oversize = "l" + two + nul + one + repeat(from_byte(255), 4) + substring(prefix, 8, 8)
    assert_true(dbus_frame_header(oversize).is_error(), "untrusted body length must fit the configured cap")

    let field = from_byte(5) + one + "u" + nul + one + repeat(nul, 3)
    let empty = substring(prefix, 0, 12) + from_byte(8) + repeat(nul, 3) + field
    assert_true(dbus_method_reply(empty, 1).unwrap().body == "", "empty successful method reply")
    assert_true(dbus_method_reply(empty, 2).is_error(), "same-stream method replies require the exact expected serial")
    assert_true(dbus_object_path_reply(empty, 1).is_error(), "an empty reply does not supply an object path")
    let fields = field + from_byte(8) + one + "g" + nul + one + "u" + nul
    let typed = substring(prefix, 0, 4) + from_byte(4) + repeat(nul, 3) + substring(prefix, 8, 4) +
        from_byte(15) + repeat(nul, 3) + fields + nul + one + repeat(nul, 3)
    let reply = dbus_method_reply(typed, 1).unwrap()
    assert_true(reply.signature == "u" and reply.body == one + repeat(nul, 3), "typed reply preserves the bounded wire body")
    assert_true(dbus_method_reply(substring(typed, 0, 35), 1).is_error(), "typed reply rejects a truncated body")

    assert_true(dbus_string_method_call("/sample", "local.Sample", "Read", 1, "fixture").is_ok(), "bounded method call")
    assert_true(dbus_string_method_call("relative", "local.Sample", "Read", 1, "").is_error(), "invalid object path")
    assert_true(dbus_string_method_call("/sample", "local.Sample", "Read", 0, "").is_error(), "method serial must be nonzero")
    assert_true(dbus_string_method_call("/sample", "local.Sample", "Read", 1, "left" + nul + "right").is_error(), "D-Bus strings reserve NUL")
    assert_true(dbus_string_method_call("/sample", "local.Sample", "Read", 1, repeat("x", dbus_maximum_frame_bytes)).is_error(),
        "header counts against the packet budget")
    println("D-Bus wire boundaries passed")
    return 0
end fn

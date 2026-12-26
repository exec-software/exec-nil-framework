# The harness supplies absolute provider paths and whether the layer extension is complete.
import nil.std.core.result

@intrinsic("display.v1.open_session")
fn session(path: text) -> Result<i64, text>
@intrinsic("display.v1.close_session")
fn close_session(h: i64) -> Result<i64, text>
@intrinsic("display.v1.output_count")
fn count(h: i64) -> Result<i64, text>
@intrinsic("display.v1.output_at")
fn output(h: i64, index: i64) -> Result<i64, text>
@intrinsic("display.v1.output_field")
fn field(h: i64, key: text) -> Result<i64, text>
@intrinsic("display.v1.begin_frame")
fn begin_frame(h: i64) -> Result<i64, text>
@intrinsic("display.v1.save_layer")
fn save_layer(frame: i64) -> Result<i64, text>
@intrinsic("display.v1.begin_layer")
fn begin_layer(output: i64, layer: i64) -> Result<i64, text>
@intrinsic("display.v1.push_bar")
fn bar(h: i64, x: i64, y: i64, w: i64, height: i64, fill: i64, track: i64, ink: i64) -> Result<i64, text>
@intrinsic("display.v1.push_text")
fn label(h: i64, x: i64, y: i64, content: text, size: i64, role: i64) -> Result<i64, text>
@intrinsic("display.v1.submit_frame")
fn submit(h: i64) -> Result<i64, text>
@intrinsic("display.v1.poll")
fn poll(h: i64) -> Result<i64, text>
@intrinsic("display.v1.wait")
fn wait_for_event(h: i64, timeout: i64) -> Result<i64, text>
@intrinsic("display.v1.event_field")
fn event_field(h: i64, key: text) -> Result<i64, text>
@intrinsic("display.v1.release_event")
fn release_event(h: i64) -> Result<i64, text>

fn checked(result: Result<i64, text>) -> i64
    match result
        Result.Ok(value) -> return value
        Result.Error(reason) -> panic(reason)
    end match
end fn

fn refused(result: Result<i64, text>) -> text
    match result
        Result.Ok(value) -> panic("unexpected success")
        Result.Error(reason) -> return reason
    end match
end fn

fn check(ok: bool, label: text)
    if not ok then panic(label) end if
end fn

fn main() -> i32
    check(refused(session("relative.so")) == "display: an absolute provider path is required", "relative path")
    check(refused(session("BAD_PROVIDER")) == "display: incompatible provider ABI", "version handshake")
    let s = checked(session("GOOD_PROVIDER"))
    check(s == 4294967303, "64-bit handle")
    check(checked(count(s)) == 3, "32-bit output count")
    check(refused(output(s, 4294967298)) == "display: integer outside the provider's 32-bit range", "narrowing")
    let screen = checked(output(s, 2))
    check(checked(field(screen, "width")) == 1600, "width")
    check(refused(field(screen, "unknown")) == "display: status -4: fixture refusal", "provider diagnostic")
    let frame = checked(begin_frame(screen))
    check(checked(bar(frame, -1, 2, 3, 4, 5, 6, 7)) == 0, "eight positional arguments")
    let mut layer: i64 = 0
    if HAS_LAYERS then
        check(refused(save_layer(screen)) == "display: status -2: fixture refusal", "wrong frame")
        layer = checked(save_layer(frame))
        check(layer == s + 4, "64-bit layer handle")
    else
        let unsupported = "display: status -5: layer extension unsupported"
        check(refused(save_layer(frame)) == unsupported, "missing save")
        check(refused(begin_layer(screen, 1)) == unsupported, "missing begin")
    end if
    check(checked(label(frame, 9, 8, "hello", 7, 6)) == 0, "mixed text and integers")
    check(checked(submit(frame)) == 0, "submit")
    if HAS_LAYERS then
        check(refused(begin_layer(screen, frame)) == "display: status -2: fixture refusal", "wrong layer")
        let next = checked(begin_layer(screen, layer))
        check(next == s + 5, "64-bit frame from saved layer")
        check(checked(submit(next)) == 0, "submit restored frame")
    end if
    check(checked(poll(s)) == 0, "empty queue")
    let event = checked(wait_for_event(s, 0))
    check(checked(event_field(event, "scroll_x")) == -12, "signed snapshot field")
    check(checked(release_event(event)) == 0, "release")
    check(checked(close_session(s)) == 0, "close")
    check(refused(poll(s)) == "display: no open session", "closed session")
    println("checked display provider")
    return 0
end fn

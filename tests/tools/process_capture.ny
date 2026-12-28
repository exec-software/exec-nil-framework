# Report the checked result of the supplied executable and literal arguments.
module nil.tests.process_capture
import nil.std.core
import nil.std.system
import nil.std.system.process
import nil.std.text

fn main() -> i32
    let mode = arg(0)
    let program = arg(1)
    let mut args: array<text> = []
    let mut index: i64 = 2
    while index < arg_count()
        args.push(arg(index))
        index = index + 1
    end while
    if mode == "wait" then
        let waited = nil::std::system::process::run_wait(program, args).unwrap()
        println(waited.exit_code)
        println(waited.stdout)
        println(waited.stderr)
        return 0
    end if

    let mut deadline: i64 = 15000
    if mode == "timeout" then deadline = 1000 end if
    if mode == "negative" then deadline = -1 end if
    let captured = nil::std::system::process::run(program, args, deadline)
    if captured.is_error() then
        println(captured.unwrap_error())
        return 0
    end if
    let result = captured.unwrap()
    println(result.exit_code)
    if mode == "cap" then
        println(result.stdout.len())
        println(nil::std::text::byte_at(result.stdout, 0))
        println(nil::std::text::byte_at(result.stdout, 16777215))
        println(result.stderr.len())
        println(nil::std::text::byte_at(result.stderr, 0))
        println(nil::std::text::byte_at(result.stderr, 16777215))
    else
        println(result.stdout)
        println(result.stderr)
    end if
    return 0
end fn

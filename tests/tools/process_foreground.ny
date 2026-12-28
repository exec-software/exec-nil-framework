# The parent prints its checked result only after the child has finished.
module nil.tests.process_foreground
import nil.std.core
import nil.std.system
import nil.std.system.process

fn main() -> i32
    let mut args: array<text> = []
    let mut index: i64 = 1
    while index < arg_count()
        args.push(arg(index))
        index = index + 1
    end while
    println("parent")
    let completed = nil::std::system::process::run_foreground(arg(0), args)
    if completed.is_error() then
        println("error")
        println(completed.unwrap_error())
    else
        println("exit")
        println(completed.unwrap())
    end if
    return 0
end fn

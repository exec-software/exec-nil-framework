module nil.tests.verified_rooted_snapshot

import nil.std.core
import nil.std.io.file
import nil.std.system.std_sys

fn main() -> i32
    let root = nil::std::system::arg(0)
    if nil::std::system::arg_count() == 1 then
        match nil::std::io::inspect_rooted_directory(root)
            Result.Ok(directory) ->
                println(directory.path)
                println(directory.identity)
            Result.Error(message) -> println(message)
        end match
        return 0
    end if

    let identity = nil::std::system::arg(1)
    let relative = nil::std::system::arg(2)
    let limit = nil::std::core::Convert.try_to_i64(nil::std::system::arg(3)).unwrap()
    match nil::std::io::read_verified_rooted_snapshot(root, identity, relative, limit)
        Result.Ok(snapshot) ->
            println(snapshot.modified_ms)
            println(snapshot.sha256)
            for item in snapshot.content
                println(item as i64)
            end for
        Result.Error(message) -> println(message)
    end match
    return 0
end fn

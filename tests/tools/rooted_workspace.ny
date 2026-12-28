# The Matrix companion uses the same command line and verifies the identity in slot 2.
module nil.tests.rooted_workspace

import nil.std.core
import nil.std.io.file
import nil.std.system.std_sys

fn main() -> i32
    let action = nil::std::system::arg(0)
    let root = nil::std::system::arg(1)
    let relative = nil::std::system::arg(3)
    let limit = nil::std::core::Convert.try_to_i64(nil::std::system::arg(4)).unwrap()
    if action == "list" then
        match nil::std::io::list_rooted_directory(root, relative, limit)
            Result.Ok(items) ->
                for entry in items
                    println(entry.name)
                    println(entry.kind)
                    println(entry.size)
                    println(entry.modified_ms)
                end for
                return 0
            Result.Error(message) -> println(message)
        end match
        return 1
    end if
    if action == "replace" then
        let expected = nil::std::system::arg(5)
        let bytes: array<u8> = [0 as u8, 65 as u8, 195 as u8, 169 as u8, 10 as u8]
        match nil::std::io::replace_rooted_snapshot(root, relative, expected, bytes, limit)
            Result.Ok(digest) ->
                println(digest)
                return 0
            Result.Error(message) -> println(message)
        end match
        return 1
    end if
    return 2
end fn

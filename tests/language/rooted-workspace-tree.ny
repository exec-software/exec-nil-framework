module nil.tests.rooted_workspace_tree

import nil.std.io.file
import nil.std.system.std_sys
import nil.std.text

fn rejects(root: text, identity: text, destination: text,
           files: array<nil::std::io::WorkspaceTreeFile>, reason: text) -> bool
    match nil::std::io::create_verified_rooted_tree(root, identity, destination, files)
        Result.Error(message) -> return nil::std::text::index_of(message, reason) >= 0
        Result.Ok(_) -> return false
    end match
    return false
end fn

fn main() -> i32
    let root = nil::std::system::arg(0)
    let identity = nil::std::system::arg(1)
    let mut files: array<nil::std::io::WorkspaceTreeFile> = []
    match nil::std::io::create_verified_rooted_tree(root + "/.", identity, "empty", files)
        Result.Ok(published) -> println(published.path)
        Result.Error(message) ->
            println(message)
            return 1
    end match

    match nil::std::io::create_verified_rooted_private_directory(root, identity, "private")
        Result.Ok(published) -> println(published.path + "\t" + published.identity)
        Result.Error(message) ->
            println(message)
            return 4
    end match

    let mut path_count: i64 = 0
    while path_count < 257
        files.push(nil::std::io::WorkspaceTreeFile { path: "file.txt", content: "" })
        path_count = path_count + 1
    end while
    if not rejects(root, identity, "too-many", files, "file count") then return 2 end if

    let mut content = "λ"
    for step in range(22)
        content = content + content
    end for
    let oversized: array<nil::std::io::WorkspaceTreeFile> = [
        nil::std::io::WorkspaceTreeFile { path: "first.txt", content: content },
        nil::std::io::WorkspaceTreeFile { path: "second.txt", content: content + "!" }
    ]
    if not rejects(root, identity, "too-large", oversized, "content size") then return 3 end if
    return 0
end fn

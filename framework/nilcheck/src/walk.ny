@pragma once
# Finding the files to check.
#
# The walk is iterative, over an explicit worklist, rather than recursive. A
# source tree is not deep, so recursion would work -- but a worklist cannot
# overflow a stack on a pathological tree.
#
# A symlink loop is caught by a BUDGET, not by a visited set: this said "a
# symlink loop becomes a visited check", and there is no visited set in here,
# only the counter below. So a loop costs the budget in listings before the walk
# gives up, rather than being recognised on the second visit. That is a real
# limit and it is written down rather than implied away; a visited set keyed on
# a canonical path is the fix when it starts to matter.
#
# Directories that hold build output or someone else's source are skipped by
# name. A formatter that reformatted a vendored dependency, or a scanner that
# reported a test fixture's deliberate fake token, is a tool people turn off.

module nilcheck.walk

import nil.std.core
import nil.std.collections
import nil.std.text
import nil.std.io


# Directories never descended into.
#
# By exact name, not by pattern: "build" is skipped, "rebuild" is not. A
# project that genuinely keeps source in a directory called `build` overrides
# this in its profile rather than being guessed at.
pub fn default_skipped_directories() -> vec<text>
    let mut skipped = vec_new<text>()
    skipped = vec_push(skipped, ".git")
    skipped = vec_push(skipped, ".hg")
    skipped = vec_push(skipped, ".svn")
    skipped = vec_push(skipped, ".sdk.store")
    skipped = vec_push(skipped, "build")
    skipped = vec_push(skipped, "target")
    skipped = vec_push(skipped, "node_modules")
    skipped = vec_push(skipped, "__pycache__")
    skipped = vec_push(skipped, ".venv")
    skipped = vec_push(skipped, "vendor")
    return skipped
end fn

# The extensions checked when a profile does not say otherwise.
pub fn default_extensions() -> vec<text>
    let mut kinds = vec_new<text>()
    kinds = vec_push(kinds, ".ny")
    kinds = vec_push(kinds, ".matrix")
    return kinds
end fn


fn contains_text(values: vec<text>, needle: text) -> bool
    let total = vec_length(values)
    let mut index: i32 = 0
    while index < total
        match vec_get(values, index)
            Option.None -> index = index
            Option.Some(current) ->
                if current == needle then
                    return true
                end if
        end match
        index = index + 1
    end while
    return false
end fn

# Whether a file name ends with any of the given extensions.
pub fn has_extension(name: text, extensions: vec<text>) -> bool
    let total = vec_length(extensions)
    let mut index: i32 = 0
    while index < total
        match vec_get(extensions, index)
            Option.None -> index = index
            Option.Some(suffix) ->
                if nil::std::io::ends_with(name, suffix) then
                    return true
                end if
        end match
        index = index + 1
    end while
    return false
end fn


# Every checkable file under a root, depth first, sorted within each directory.
#
# The order is reproducible because the listing is sorted at the boundary. That
# matters more than it sounds: a report whose order changed between runs cannot
# be diffed, and CI diffs reports.
pub fn source_files(root: text, extensions: vec<text>,
                    skipped: vec<text>) -> Result<vec<text>, text>
    if not directory_exists(root) then
        return Result.Error("'" + root + "' is not a directory")
    end if

    let mut found = vec_new<text>()
    let mut pending = vec_new<text>()
    pending = vec_push(pending, root)

    # Depth first, popping the worklist. `pop` is a method on vec rather than a
    # `vec_pop` free function: the free-function surface over vec is narrower
    # than the method surface, and pop, remove_at, insert, clear and contains
    # are reachable only as methods.
    #
    # The budget is not a guess. A tree needing more than this many directories
    # is a tree where something has gone wrong, and failing loudly beats
    # following a symlink loop until the process is killed.
    let mut visited: i32 = 0
    while vec_length(pending) > 0 and visited < 100000
        let current = pending.pop()
        match current
            Option.None -> visited = visited + 1
            Option.Some(directory) ->
                visited = visited + 1
                match open_listing(directory)
                    # A DIRECTORY WE CANNOT READ FAILS THE SCAN. This was
                    # `visited = visited`, a no-op: a directory blocked by
                    # permissions or sitting on a broken mount was skipped with
                    # no finding and no diagnostic, so a secret scan over a
                    # partly unreadable tree reported clean and exited 0. That is
                    # the one outcome this tool must never produce, and it
                    # contradicted this module's own reason for failing loudly.
                    #
                    # Skipping by NAME stays the way to exclude a tree, because
                    # that choice is recorded in the profile where a reader can
                    # see it.
                    Result.Error(why) ->
                        return Result.Error("cannot read '" + directory + "': " + why)
                    Result.Ok(listing) ->
                        let count = listing_count(listing)
                        let mut index: i64 = 0
                        while index < count
                            match listing_name(listing, index)
                                Option.None -> index = index
                                Option.Some(name) ->
                                    let full = combine(directory, name)
                                    if listing_is_directory(listing, index) then
                                        if not contains_text(skipped, name) then
                                            pending = vec_push(pending, full)
                                        end if
                                    elseif has_extension(name, extensions) then
                                        found = vec_push(found, full)
                                    end if
                            end match
                            index = index + 1
                        end while
                        close_listing(listing)
                end match
        end match
    end while

    if visited >= 100000 then
        return Result.Error("'" + root + "' has more directories than the walk budget allows")
    end if
    return Result.Ok(found)
end fn

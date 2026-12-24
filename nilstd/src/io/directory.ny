@schema
@pragma once
module nil.std.io

import nil.std.core
import nil.std.collections
import nil.std.io.path


# =============================================================================
# Directories
# =============================================================================
#
# A listing is read once into a snapshot and handed back as a token, the same
# way a stream is. Two reasons, and the first is the one that matters:
#
#   Re-reading the directory on every indexed call would race the filesystem.
#   An entry created between two calls shifts every index after it, so a walk
#   would silently skip or repeat entries rather than fail.
#
#   The runtime's older `dir.list` answers with an array of named structs,
#   which the native boundary does not carry at all. Carrying only numbers and
#   text means one API here covers the interpreted and the native route, and
#   this module is the same code on both.
#
# Entries arrive sorted by name. The host's own order is arbitrary and differs
# between the two routes, and those routes have their output compared, so an
# unsorted listing would fail a comparison for a reason unrelated to the
# program being checked.
#
# Names in this module carry a `directory` or `listing` word because
# `nil.std.io` is one book: `exists`, `delete`, `copy`, `move` and `size`
# already belong to files.


# --- The provider boundary ---------------------------------------------------
# Only number and text cross. A listing token is a checked integer, never a
# host handle, so a program cannot close or read something it was not handed.

@intrinsic("dir.exists")
pub fn directory_exists(path: text) -> bool
end fn

# Creates missing parents too. Answers true when the directory is present
# afterwards, which includes it having been there already -- "present" is the
# question a caller is asking, not "did I win the race to create it".
@intrinsic("dir.create_all")
pub fn create_directory_all(path: text) -> Result<bool, text>
end fn

@intrinsic("dir.open_listing")
fn _open_listing(path: text) -> i64
end fn

@intrinsic("dir.listing_count")
fn _listing_count(handle: i64) -> i64
end fn

@intrinsic("dir.listing_name")
fn _listing_name(handle: i64, index: i64) -> text
end fn

@intrinsic("dir.listing_is_directory")
fn _listing_is_directory(handle: i64, index: i64) -> bool
end fn

@intrinsic("dir.close_listing")
fn _close_listing(handle: i64) -> bool
end fn


# --- The listing -------------------------------------------------------------

# An open snapshot of one directory.
#
# `count` is captured at open time rather than asked for on each access: the
# snapshot cannot change, so re-asking would only cost a boundary crossing.
pub struct Listing
    handle: i64
    count: i64
end struct

# Open a directory and snapshot its entries.
#
# Refuses a path that is not a directory, rather than answering with an empty
# listing. `dir.list` conflates those two and a caller cannot tell "no entries"
# from "no such directory"; this does not.
pub fn open_listing(path: text) -> Result<Listing, text>
    let handle = _open_listing(path)
    if handle < 0 then
        return Result.Error("cannot list '" + path + "': not a directory, or unreadable")
    end if
    return Result.Ok(Listing { handle: handle, count: _listing_count(handle) })
end fn

pub fn listing_count(listing: Listing) -> i64
    return listing.count
end fn

# The name of one entry, without its directory. None when the index is outside
# the snapshot, so a caller that miscounts gets nothing rather than "".
pub fn listing_name(listing: Listing, index: i64) -> Option<text>
    if index < 0 or index >= listing.count then
        return Option.None
    end if
    return Option.Some(_listing_name(listing.handle, index))
end fn

pub fn listing_is_directory(listing: Listing, index: i64) -> bool
    if index < 0 or index >= listing.count then
        return false
    end if
    return _listing_is_directory(listing.handle, index)
end fn

# Release the snapshot. A listing left open is released when the runtime ends;
# closing is how a long-running program avoids holding thousands of them.
pub fn close_listing(listing: Listing) -> bool
    return _close_listing(listing.handle)
end fn


# --- Whole-directory convenience ----------------------------------------------

# Every entry name in one directory, sorted, with the snapshot already closed.
pub fn directory_names(path: text) -> Result<vec<text>, text>
    let opened = open_listing(path)
    match opened
        Result.Error(why) -> return Result.Error(why)
        Result.Ok(listing) ->
            let mut names = vec_new<text>()
            let mut index: i64 = 0
            while index < listing.count
                match listing_name(listing, index)
                    Option.Some(name) -> names = vec_push(names, name)
                    Option.None -> index = index
                end match
                index = index + 1
            end while
            close_listing(listing)
            return Result.Ok(names)
    end match
end fn

# Only the subdirectory names, sorted. A walk wants this and the file list
# separately far more often than it wants them interleaved.
pub fn subdirectory_names(path: text) -> Result<vec<text>, text>
    let opened = open_listing(path)
    match opened
        Result.Error(why) -> return Result.Error(why)
        Result.Ok(listing) ->
            let mut names = vec_new<text>()
            let mut index: i64 = 0
            while index < listing.count
                if listing_is_directory(listing, index) then
                    match listing_name(listing, index)
                        Option.Some(name) -> names = vec_push(names, name)
                        Option.None -> index = index
                    end match
                end if
                index = index + 1
            end while
            close_listing(listing)
            return Result.Ok(names)
    end match
end fn

# Only the non-directory entry names, sorted.
pub fn file_names(path: text) -> Result<vec<text>, text>
    let opened = open_listing(path)
    match opened
        Result.Error(why) -> return Result.Error(why)
        Result.Ok(listing) ->
            let mut names = vec_new<text>()
            let mut index: i64 = 0
            while index < listing.count
                if not listing_is_directory(listing, index) then
                    match listing_name(listing, index)
                        Option.Some(name) -> names = vec_push(names, name)
                        Option.None -> index = index
                    end match
                end if
                index = index + 1
            end while
            close_listing(listing)
            return Result.Ok(names)
    end match
end fn

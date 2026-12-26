@schema
@pragma once
module nil.std.io

import nil.std.core
import nil.std.io.stream


# =============================================================================
# File Operations
# =============================================================================

# Check if a file exists
@intrinsic("file.exists")
pub fn exists(path: text) -> bool
end fn

# Read entire file contents as text
@intrinsic("file.read_text")
pub fn read_text(path: text) -> Result<text, text>

# Read entire file contents as bytes
@intrinsic("file.read_bytes")
pub fn read_bytes(path: text) -> Result<array<u8>, text>

# Read one bounded, regular file without following its final path component.
# The runtime checks the caller-provided limit before allocating, rejects
# special files and observed input changes, and does not include the path in
# errors. The hard runtime ceiling is 512 MiB. On POSIX this opens once with
# required no-follow, nonblocking, and close-on-exec flags, then performs its
# checks and read through that descriptor. Windows rejects reparse points but
# cannot provide the same parent-directory descriptor guarantee. Parent-
# directory symlinks are outside this API's containment contract everywhere.
# Filenames must be non-empty, NUL-free, strict UTF-8. No Unicode normalization
# is performed; malformed encodings fail before filesystem access on all hosts.
@intrinsic("file.read_regular_bytes")
pub fn read_regular_bytes(path: text, maximum_bytes: i64) -> Result<array<u8>, text>

# The exact bytes read, their descriptor-observed modification time in Unix
# milliseconds, and lowercase SHA-256 of those returned bytes. Binary content
# remains an array on every execution route; no text encoding is assumed.
pub struct FileSnapshot
    content: array<u8>
    modified_ms: i64
    sha256: text
end struct

# Read a bounded regular file below a trusted root directory. The relative
# path uses strict UTF-8 slash-separated components; empty, dot, dot-dot,
# absolute, backslash, colon and NUL spellings are rejected. Every descendant
# component is opened relative to an already-open directory without following
# symlinks or Windows reparse points. The final handle supplies the bytes and
# metadata, with observed changes checked before returning. maximum_bytes is
# 0..512 MiB; zero admits an empty file. Errors contain no caller path values.
# This is a directory-handle containment boundary, not protection against
# privileged mount changes, hard links placed in the root, or all concurrent
# writes. sha256 always describes content, rather than a size/timestamp key.
@intrinsic("file.read_rooted_snapshot")
pub fn read_rooted_snapshot(root: text, relative: text, maximum_bytes: i64) -> Result<FileSnapshot, text>

# Linux interpreter workspace admission and rooted operations.
pub struct RootedDirectory
    path: text
    identity: text
end struct

pub struct RootedDirectoryEntry
    name: text
    kind: text
    size: i64
    modified_ms: i64
end struct

# Open an absolute root and report its physical pathname and device/inode.
@intrinsic("file.inspect_rooted_directory")
pub fn inspect_rooted_directory(root: text) -> Result<RootedDirectory, text>

# Empty relative selects the root. Returns file/directory entries sorted by
# name. A limit violation fails rather than returning an incomplete listing.
@intrinsic("file.list_rooted_directory")
pub fn list_rooted_directory(root: text, relative: text, maximum_entries: i64) -> Result<array<RootedDirectoryEntry>, text>

# Verified versions check the admission identity on the actual root descriptor.
@intrinsic("file.list_verified_rooted_directory")
pub fn list_verified_rooted_directory(root: text, root_identity: text, relative: text, maximum_entries: i64) -> Result<array<RootedDirectoryEntry>, text>

@intrinsic("file.read_verified_rooted_snapshot")
pub fn read_verified_rooted_snapshot(root: text, root_identity: text, relative: text, maximum_bytes: i64) -> Result<FileSnapshot, text>

# Compare current SHA-256 and publish replacement bytes from a staging file
# in the same directory. Success returns the replacement's lowercase SHA-256.
@intrinsic("file.replace_rooted_snapshot")
pub fn replace_rooted_snapshot(root: text, relative: text, expected_sha256: text, content: array<u8>, maximum_bytes: i64) -> Result<text, text>

@intrinsic("file.replace_verified_rooted_snapshot")
pub fn replace_verified_rooted_snapshot(root: text, root_identity: text, relative: text, expected_sha256: text, content: array<u8>, maximum_bytes: i64) -> Result<text, text>

# Write text to a file (creates or overwrites)
@intrinsic("file.write_text")
pub fn write_text(path: text, content: text) -> Result<bool, text>

# Write bytes to a file (creates or overwrites)
@intrinsic("file.write_bytes")
pub fn write_bytes(path: text, content: array<u8>) -> Result<bool, text>

# Publish bytes from a same-directory staging file, so readers never observe a
# partial destination. With replace=false publication is an atomic no-clobber
# operation and rejects every existing entry, including dangling symlinks. With
# replace=true an existing destination observed during preflight must be a
# regular file; publication never follows the destination entry. A concurrent
# namespace change after preflight can replace what was inspected, so callers
# needing directory containment must control the parent directory. Errors never
# include path contents. POSIX uses descriptor-relative staging/publication and
# publishes a fresh private 0600 inode, including on replacement; prior mode,
# owner, ACLs, and extended attributes are not preserved. Windows uses
# CREATE_NEW plus MoveFileExW and the account's default DACL. Filenames are
# non-empty, NUL-free, strict UTF-8 without normalization, converted explicitly
# to wide Windows paths independently of the host process code page. Invalid
# encodings fail before staging. Windows namespace guarantees remain weaker.
# Staging cleanup is best effort: a rare host cleanup failure can leave
# a `.ny-write-*` orphan. Successful publication is visibility-atomic, not a
# promise of parent-directory durability across sudden power loss.
@intrinsic("file.write_bytes_atomic")
pub fn write_bytes_atomic(path: text, content: array<u8>, replace: bool) -> Result<bool, text>

# Durable publication on POSIX or positively identified Windows local NTFS:
# synchronize the same parent-directory handle used for publication.
# Windows stages with an effective-user owner-only ACL, flushes bytes, renames,
# closes the writer and flushes the held directory. Existing atomic-write semantics
# remain unchanged. A failure after publication is an uncertain outcome: the
# destination may already contain the new bytes. Stop and recover before retry.
# Unsupported filesystems/platforms return Error before staging. Parent ancestry
# must be trusted; this is not encryption or a filesystem/device guarantee.
@intrinsic("file.write_bytes_durable")
pub fn write_bytes_durable(path: text, content: array<u8>, replace: bool) -> Result<bool, text>

# Synchronize an existing directory on POSIX or Windows local NTFS, without
# following its final symlink/reparse point. Ancestors are trusted. Windows
# accepts a standalone '.' for cwd; otherwise its strict DOS path rules apply.
# Errors do not include the supplied path.
@intrinsic("file.sync_directory")
pub fn sync_directory(path: text) -> Result<bool, text>

# Acquire a nonblocking exclusive advisory lock. create=true exclusively creates
# a new private backing file: POSIX 0600 or Windows owner-only ACL. false opens
# an existing private, singly-linked regular file owned by the effective user.
# Windows locks byte zero, length one, with nonblocking LockFileEx; its handle
# is not inherited and pins the final entry against rename/deletion.
# The runtime returns a context-owned token,
# never a descriptor. Invocation completion closes remaining locks. The backing
# file remains present after release; do not unlink or replace it while used.
# Lock creation does not synchronize its parent; call sync_directory as needed.
# All writers must follow the same protocol. See durable-files.md for the exact
# Windows owner-ACL and ordinary DOS pathname profiles.
@intrinsic("file.acquire_file_lock")
pub fn acquire_file_lock(path: text, create: bool) -> Result<i64, text>

# Release only a live token owned by this execution context. Stale, foreign, and
# repeated-release tokens fail. Tokens are not reused during runtime lifetime.
@intrinsic("file.release_file_lock")
pub fn release_file_lock(token: i64) -> Result<bool, text>

# Ask whether this execution context still owns a live lock token. This does
# not release/reacquire the lock or inspect its pathname. Stale, foreign,
# unknown, zero and negative tokens return Ok(false) on POSIX and Windows.
# Invocation termination can retire a token while application objects remain.
@intrinsic("file.file_lock_is_held")
pub fn file_lock_is_held(token: i64) -> Result<bool, text>

# Create a new owner-only directory: POSIX mode 0700 or a protected Windows
# effective-user ACL, applied at creation without a permission-repair window.
# An existing entry is an error and is never adopted. Success means this call
# created an owned directory matching that platform's private profile.
# A POSIX umask that removes owner permissions causes an error and can leave
# the new directory in place;
# the runtime does not change the umask or repair permissions. Windows also
# leaves the new entry if its held-handle privacy verification fails.
# Parents are not created and are trusted; creation does not
# durably publish the new name, so call sync_directory when that is needed.
# Windows rejects ambiguous DOS names, UNC/device namespaces and ADS paths.
@intrinsic("file.create_private_directory")
pub fn create_private_directory(path: text) -> Result<bool, text>

# Is this entry a private regular file: regular, owned by the effective user,
# exactly one hard link, and POSIX mode 0600 or the Windows owner-only ACL
# profile? Windows requires the exact user SID and one full-access allow ACE,
# protected explicit or inherited; extra permissions and default owner groups
# do not match. A symlink/reparse is judged as itself and answers false.
#
# Error means the entry could not be inspected, which is distinct from an
# answer of false. Both are distinct from being safe to use: this inspects a
# path, so the entry can change before it is opened. Treat it as preflight and
# diagnosis, not as a guarantee; durable writes and lock acquisition perform
# their own checked no-follow opens.
@intrinsic("file.is_private_regular_file")
pub fn is_private_regular_file(path: text) -> Result<bool, text>

# Is this entry an effective-user-owned directory with POSIX mode 0700 or the
# Windows owner-only ACL profile (inheritable by files and directories)?
# The same inspection limits as is_private_regular_file apply. Trailing
# separators are rejected except for filesystem-root paths, preserving the
# final-component no-follow rule.
@intrinsic("file.is_private_directory")
pub fn is_private_directory(path: text) -> Result<bool, text>

# Append text to a file
@intrinsic("file.append_text")
pub fn append_text(path: text, content: text) -> Result<bool, text>

# Delete a file
@intrinsic("file.delete")
pub fn delete(path: text) -> Result<bool, text>

# Copy a file
@intrinsic("file.copy")
pub fn copy(source: text, dest: text) -> Result<bool, text>

# Move/rename a file
@intrinsic("file.move")
pub fn move(source: text, dest: text) -> Result<bool, text>

# Get file size in bytes
# When the file was last written, in milliseconds since the Unix epoch.
#
# Two ordinary jobs need this and neither can be done without it. A cache
# cannot tell whether what it holds is still current without re-reading the
# file, which defeats the cache. An HTTP server cannot send Last-Modified or
# answer If-Modified-Since, so every client re-fetches every unchanged file in
# full, forever.
#
# Milliseconds rather than the host's native resolution: a filesystem
# timestamp is not reliably finer than that across platforms, and a caller
# comparing two should not be comparing precision it does not have. The error
# carries neither the path nor the reason; ask `exists` to tell an absent file
# from an unreadable one.
# Shared interpreter/native implementation: floor the host timestamp to Unix
# milliseconds without sampling the current clock. Unchanged metadata is stable
# across repeated reads. Paths are UTF-8 and cannot contain NUL.
@intrinsic("file.modified_at")
pub fn modified_at(path: text) -> Result<i64, text>

@intrinsic("file.size")
pub fn size(path: text) -> Result<i64, text>

# =============================================================================
# Native Handle Intrinsics (Private)
# =============================================================================

@intrinsic("file.handle_open")
fn handle_open(path: text, mode: i32) -> i64
end fn

@intrinsic("file.handle_read")
fn handle_read(handle: i64, buf: ptr<u8>, len: i32) -> i32
end fn

@intrinsic("file.handle_write")
fn handle_write(handle: i64, buf: ptr<u8>, len: i32) -> i32
end fn

@intrinsic("file.handle_flush")
fn handle_flush(handle: i64) -> i32
end fn

@intrinsic("file.handle_close")
fn handle_close(handle: i64) -> i32
end fn

@intrinsic("file.handle_seek")
fn handle_seek(handle: i64, offset: i64, origin: i32) -> i64
end fn

# =============================================================================
# File Struct (for file handles)
# =============================================================================

pub struct File
    handle: i64  # Opaque runtime-owned handle token
    is_open: bool
    readable: bool
    writable: bool
end struct

pub fn open_file(path: text) -> Result<File, text>
    let handle = handle_open(path, 0)
    if handle < 0 then
        return Result.Error("File not found or access denied: " + path)
    end if
    return Result.Ok(File {
        handle: handle,
        is_open: true,
        readable: true,
        writable: false
    })
end fn

pub fn create_file(path: text) -> Result<File, text>
    let handle = handle_open(path, 1)
    if handle < 0 then
        return Result.Error("Failed to create file: " + path)
    end if
    return Result.Ok(File {
        handle: handle,
        is_open: true,
        readable: false,
        writable: true
    })
end fn

pub fn append_file(path: text) -> Result<File, text>
    let handle = handle_open(path, 2)
    if handle < 0 then
        return Result.Error("Failed to open file for append: " + path)
    end if
    return Result.Ok(File {
        handle: handle,
        is_open: true,
        readable: false,
        writable: true
    })
end fn

pub fn open_read_write_file(path: text) -> Result<File, text>
    let handle = handle_open(path, 3)
    if handle < 0 then
        return Result.Error("Failed to open file for reading and writing: " + path)
    end if
    return Result.Ok(File {
        handle: handle,
        is_open: true,
        readable: true,
        writable: true
    })
end fn

impl File
    pub fn open(path: text) -> Result<File, text>
        return open_file(path)
    end fn

    pub fn create(path: text) -> Result<File, text>
        return create_file(path)
    end fn

    pub fn append(path: text) -> Result<File, text>
        return append_file(path)
    end fn

    pub fn open_read_write(path: text) -> Result<File, text>
        return open_read_write_file(path)
    end fn

end impl

# =============================================================================
# Stream Trait Implementations
# =============================================================================

impl Read for File
    fn read(mut self, buffer: ptr<u8>, len: i32) -> Result<i32, text>
        if not self.is_open then return Result.Error("Read: File not open") end if
        if not self.readable then return Result.Error("Read: File not open for reading") end if
        let handle = self.handle
        let res = handle_read(handle, buffer, len)
        if res < 0 then return Result.Error("Read failed") end if
        return Result.Ok(res)
    end fn
end impl

impl Write for File
    fn write(mut self, buffer: ptr<u8>, len: i32) -> Result<i32, text>
        if not self.is_open then return Result.Error("Write: File not open") end if
        if not self.writable then return Result.Error("Write: File not open for writing") end if
        let handle = self.handle
        let res = handle_write(handle, buffer, len)
        if res < 0 then return Result.Error("Write failed") end if
        return Result.Ok(res)
    end fn

    fn flush(mut self) -> Result<bool, text>
        if not self.is_open then return Result.Error("Flush: File not open") end if
        if not self.writable then return Result.Error("Flush: File not open for writing") end if
        let res = handle_flush(self.handle)
        if res < 0 then return Result.Error("Flush failed") end if
        return Result.Ok(true)
    end fn
end impl

impl Seek for File
    fn seek(mut self, offset: i64, origin: i32) -> Result<i64, text>
        if not self.is_open then return Result.Error("Seek: File not open") end if
        let pos = handle_seek(self.handle, offset, origin)
        if pos < 0 then return Result.Error("Seek failed") end if
        return Result.Ok(pos)
    end fn
end impl

impl Close for File
    fn close(mut self) -> Result<bool, text>
        if self.is_open then
            let res = handle_close(self.handle)
            if res < 0 then return Result.Error("Close failed") end if
            self.is_open = false
        end if
        return Result.Ok(true)
    end fn
end impl

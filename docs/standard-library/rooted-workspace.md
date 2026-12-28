# Rooted workspace access

Import `nil.std.io.file` from Matrix or Ny. On Linux, the interpreter,
bundled applications, LLVM JIT and hosted native executables can inspect a
workspace, list directories, read snapshots and conditionally save edits.
Pass the returned physical path and identity together on every verified
operation. An empty or stale identity returns an error. Other platforms
return an availability error for workspace admission, listing, verified
reads and conditional replacement.

The [Matrix example](../../tests/matrix/io/rooted-workspace.matrix) uses
verified calls. The [Ny example](../../tests/tools/rooted_workspace.ny)
shows the ordinary listing and replacement calls. For a verified read
in Ny, see [verified_rooted_snapshot.ny](../../tests/tools/verified_rooted_snapshot.ny).

| Operation | Successful result |
| --- | --- |
| `inspect_rooted_directory(root)` | `RootedDirectory` with the physical absolute `path` and `identity` of the opened directory |
| `list_verified_rooted_directory(root, root_identity, relative, maximum_entries)` | Sorted array of `RootedDirectoryEntry` values |
| `read_verified_rooted_snapshot(root, root_identity, relative, maximum_bytes)` | `FileSnapshot` with exact bytes, modification time and SHA-256 |
| `replace_verified_rooted_snapshot(root, root_identity, relative, expected_sha256, content, maximum_bytes)` | Lowercase SHA-256 of the replacement bytes |

Every operation returns a `Result`. Inspect requires an absolute root and
rejects a symlink at the final component. The physical pathname and device/inode
identity come from the opened directory. An app can persist them once the user
admits that root. Verified operations compare the identity on the same
descriptor they use to traverse descendants. This detects ordinary root
replacement at the same spelling.

Relative paths use UTF-8 slash-separated components. Empty components, dot and
parent components, absolute paths, backslashes, colons, and NUL bytes are
rejected. Relative symlinks are never followed. An empty relative path selects
the root for listing. Nonregular entries and names outside the relative path
profile are skipped during listing. Each entry supplies `name`, `kind`
(`file` or `directory`), `size` in bytes, and `modified_ms` in Unix time.
Listings accept 1–10,000 results and scan at most 65,536 entries. They fail if
either bound is exceeded. Verified reads accept singly linked regular files and
limit reads to the caller's byte bound, up to 512 MiB.

An app that already owns the root trust boundary can use `list_rooted_directory`
and `replace_rooted_snapshot` without an admission identity. These operations
otherwise use the same directory traversal and replacement rules. The existing
`read_rooted_snapshot` keeps its earlier contract.

## Comparing and replacing

Replacement requires an existing, singly linked regular file owned by the
effective user and openable for writing. It rejects set-ID and sticky modes.
The caller passes the lowercase 64-character SHA-256 observed when it read the
file. Both old and new content must fit the caller's byte limit. A conflicting
content or namespace check reports `file.replace_rooted_snapshot: content
changed`. An in-use cooperative lock reports `file.replace_rooted_snapshot:
destination is busy`.

The shared Linux implementation stages content in the target's directory and preserves its
ordinary permissions, owner, group, and access ACL. Other extended attributes
are outside the replacement contract. After staging, it hashes the current
file through its pinned descriptor, checks that the directory and target names
still resolve to the inspected objects, and atomically renames the staging
file. The staged file and its directory are synchronized. A failure reported
as `publication durability uncertain` can occur after the new file is visible.

Cooperating editors are serialized by a nonblocking advisory lock across the
comparison and rename. A writer that ignores this lock can still race the
last check and publication. Pathname trust includes the admitted root's
ancestors and its mount namespace. Device/inode identity detects ordinary
replacement while inode reuse across deletions or privileged mount changes
is outside the identity contract.

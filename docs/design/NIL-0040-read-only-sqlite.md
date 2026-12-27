# NIL-0040 · Reading an existing SQLite database

- **Status** Implemented in the shared database provider. Tested with the
  Linux ELF interpreter, Ny and Matrix.
- **Scope** The optional `sqlite-readonly` driver in `nil.std.db`.

## Problem

A desktop importer needs a consistent view of another application's data.
Opening the ordinary SQLite driver can create an empty database at the
wrong location and gives the caller permission to change existing rows.
Copying only the main file can lose committed changes in a live WAL.

## Decision

Reuse the existing database handles, parameters, results, timeouts and
cleanup rules. Expose a separate capability through `db_available`. A
caller must choose the read-only driver explicitly. An unavailable client
or failed setup returns an error without retrying through the writer.

Accept an existing canonical absolute regular file. Open the main database
with SQLite's read-only, no-follow and private-cache flags. Confirm its
access mode, disable trusted schema and extension loading, and set and
verify query-only mode. Install an authorizer before returning the handle.
Prepare without virtual tables and require a read-only statement. Allow
ordinary main-database reads and deferred read transactions. Refuse
PRAGMAs, attachments, temporary writes and schema changes. Statement
classification alone permits operations such as ATTACH.

## Tradeoffs

The stricter path and SQL rules exclude some legitimate applications.
A system client without the optional APIs can still provide ordinary
SQLite. No compiler syntax, runtime entry point, SDK layout or bootstrap
change is required. Hosts must deploy the updated provider for the new
capability.

SQLite may use locks, temporary storage and WAL or shared-memory sidecars.
The contract protects database content. It gives no guarantee that the
directory stays untouched. Callers still own consent, trusted query text,
path policy, limits and isolation from concurrent filesystem changes.
A writer or a database that needs recovery can prevent a read.

## Verification

Build the compiler, interpreter and database runtime tests, then run

```sh
cmake --build build --target nilcompiler nilinterpreter ny_database_runtime_tests
ctest --test-dir build -R '^nil\.database-(runtime|readonly)$' --output-on-failure
```

The provider test checks filenames, transaction modes, refused operations,
continued reads and unchanged source bytes and modification time. The
language test opens a disposable database from Ny and Matrix, reads a
bound row and checks that a rejected DELETE leaves the file intact.
It reports a skip if Python SQLite or the optional driver is unavailable.

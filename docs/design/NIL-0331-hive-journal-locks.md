# NIL-0331: Separate macOS live journal ownership from SQLite transactions

**Status** Implemented in the development SDK.

## Problem

Three Apple Silicon checks failed on the first write to fresh live source
journals. Hive held an exclusive lock on the database for the entire editor
session. SQLite could not acquire its own locks even to configure the first
transaction. The failure affected both source imports and the packaged SDK.

## Decision

Adopt [Hive decision 0052](../../hive/docs/adr/0052-journal-writer-lock.md).
Darwin writers hold an exclusive lock on a persistent, empty sibling with
the suffix `.hive-lock`. Only SQLite locks the database during transactions.
Linux keeps the original owner lock so previously shipped editors still
exclude new writers. Retain the same journal format and reader behavior.

## Tradeoffs

A macOS writer requires a writable private directory and creates one extra
file. Leave it in place between sessions. The operating system releases
ownership at exit, including an interrupted session. The sibling contains
no revisions and plays no part in SQLite rollback recovery.

## Verification

Run the component tests and then the framework checks in a testing-enabled
Djinn build on Linux and macOS.

```sh
python3 -B hive/tests/test_journal_locks.py
ctest --test-dir .execute/djinn-void/cmake --output-on-failure \
  -R '^hive\.(live-policy|live-journal|journal-locks|recover-cli)$'
```

The component tests exercise both lock strategies on Linux. A macOS run
is required to confirm native filesystem behavior. The framework tests
cover source and archive imports, interruption, rollback, reopening,
bounded history, and offline inspection.

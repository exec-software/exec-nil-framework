# Desktop keyring

The Linux interpreter can use the active desktop Secret Service with
`-DNIL_ENABLE_LIBSECRET_KEYRING=ON` and the libsecret development library.
Import `nil.std.security.keyring` from Matrix or Ny. Apps on interpreter
builds without the provider receive an `unavailable` status.

| Operation | Arguments | Result |
| --- | --- | --- |
| `keyring_available_begin` | none | Operation ticket |
| `keyring_lookup_begin` | application, account | Operation ticket |
| `keyring_store_begin` | application, account, secret | Operation ticket |
| `keyring_remove_begin` | application, account | Operation ticket |
| `keyring_poll` | ticket | `KeyringReply` |
| `keyring_cancel` | ticket | True if the ticket was still open |

Each call returns a `Result`. An `Error` can report invalid arguments, a
stale ticket, or exhausted capacity. The begin calls return immediately.
Poll the ticket from the application's event loop and allow the UI to
continue while an operation is pending.

| `KeyringReply.status` | Meaning |
| --- | --- |
| `pending` | The operation is still running. |
| `ready` | The operation succeeded. Only a successful lookup includes `secret`. |
| `missing` | The account has no item for lookup or removal. |
| `unavailable` | The provider, session bus, or an unlocked default collection is unavailable, or the operation reached its five-second deadline. |
| `failure` | Secret Service rejected the request or returned an invalid response. |

A terminal reply consumes the ticket. `complaint` contains a fixed diagnostic
for `unavailable` and `failure`. Account names and secret text stay out of
diagnostics. The app owns any returned secret and its lifetime.

## Keys and storage

An application namespace contains 1–128 ASCII letters, digits, periods,
underscores, or hyphens. An account contains 1–512 printable, non-space ASCII
bytes. Choose an application namespace you control. Opaque account keys such
as profile IDs and credential reference hashes keep metadata meaningful to
the app without including secret text. A stored secret is nonempty UTF-8
text of up to 8,192 bytes with no embedded NUL.

The provider reads and writes the active service's existing default collection.
It reports an absent or locked collection without invoking desktop prompts.
libsecret negotiates the encrypted session used to carry secrets over D-Bus.
Storage and persistence are managed by the desktop service.

Store replaces an entry with matching attributes. Remove targets one
matching entry. The provider declines an ambiguous lookup or removal.
Namespaces scope keys within the collection, and the desktop service
controls access to the collection.

The interpreter bounds work to 16 open tickets per VM and 16 workers per
process. Cancellation and VM teardown discard tickets and cancel outstanding
D-Bus calls. A mutation the service has already accepted may still commit,
so look up its state before retrying a cancelled or timed-out mutation.

@schema
@pragma once

module nil.std.security

import nil.std.core

# Desktop Secret Service results. Only a successful lookup has secret text.
# Status is pending, ready, missing, unavailable, or failure. Complaint is a
# fixed diagnostic for unavailable/failure with no account or secret text.
pub struct KeyringReply
    pub status: text
    pub secret: text
    pub complaint: text
end struct

# Check the active service and its default, unlocked collection.
@intrinsic("keyring.available_begin")
pub fn keyring_available_begin() -> Result<i64, text>

@intrinsic("keyring.lookup_begin")
pub fn keyring_lookup_begin(application: text, account: text) -> Result<i64, text>

@intrinsic("keyring.store_begin")
pub fn keyring_store_begin(application: text, account: text, secret: text) -> Result<i64, text>

@intrinsic("keyring.remove_begin")
pub fn keyring_remove_begin(application: text, account: text) -> Result<i64, text>

# A terminal poll consumes the ticket. Polling a stale ticket is an error.
@intrinsic("keyring.poll")
pub fn keyring_poll(ticket: i64) -> Result<KeyringReply, text>

# Drop a ticket and cancel its pending work. A write the service already
# accepted may still commit. Poll or look up state before retrying a mutation.
@intrinsic("keyring.cancel")
pub fn keyring_cancel(ticket: i64) -> Result<bool, text>

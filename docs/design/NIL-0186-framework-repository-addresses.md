# NIL-0186: Framework repository addresses

- **Status:** Implemented in SDK documentation and replay checks

## Context

The framework and eight companion repositories now use the `exec-nilf`
prefix on GitHub. Published source units still contain links written
before the rename. Changing those revisions would invalidate existing pins.

## Decision

Use [exec-software/exec-nilf](https://github.com/exec-software/exec-nilf)
for new clones, source links and the macOS SDK replay identity check.
The manual builder recognizes both generations of GitHub links in pinned
guides. It links to local pages when available and uses the new addresses
for external references. Only the manual accepts the old names as aliases.

Existing checkouts can [update their remote](../source-units.md#update-an-existing-checkout)
in place. The product name, tool commands, SDK layout and unit pins stay
unchanged.

## Verification

Run `python3 -B tests/test_nilf_docs.py` and
`python3 -B scripts/ci/test_macos_sdk_replay.py`. Check the generated SDK
manual for local links from pinned guides and current GitHub source links.

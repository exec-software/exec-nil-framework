# NIL-0289: Exercise counted text across the SDK

**Status:** Implemented for hosted Ny, Matrix and Hivemind.

## Problem

VM-only byte checks and expected native failures let applications run
differently after compilation. A successful Unicode example with a printable
character could not demonstrate whether a zero survived storage or output.

## Decision

Adopt NIL-0287 and NIL-0288 together. Replace the expected native failures
with byte-exact output and error checks. Run both languages through text and
binary NIL, bundled execution, JIT and linked code. Include the two counted
text clients in the installed SDK checks against source and compiled libraries.
Exercise Hivemind text constants and state on both hosted backends.

Test payloads and host parameters independently. A captured stream or file
body must preserve a zero and its suffix. A filename or C string parameter
containing that byte must fail before a host sees the prefix. Keep the
freestanding ABI unchanged and document that distinction in both copies
of the target guide. The historical fixed-revision replay keeps its fixtures.

## Tradeoffs

This adds process launches and a binary expected-output fixture. The fixture
detects truncation at the actual console boundary. The compiler and native
runtime must come from the same SDK. This change does not qualify a release
or change downstream pins.

## Verification

Build with `NIL_RUN_TESTS=ON ./djinn sdk --offline` and LLVM enabled. Check
`ny.routes.embedded-nul-output`, `ny.routes.checked-hex-nul-runtime`, both
`counted-native-text` fixtures, Hivemind state and expression tests, and the
static, shared and managed runtime cases. Run `scripts/check-sdk-routes.py`
with the installed SDK and exact framework revision. Use the web runtime
workflow's focused native mode for Windows and both Mac architectures.

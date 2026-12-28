# NIL-0226: Build a consistent Linux desktop SDK

**Status** Proposed for the modular framework.

## Problem

Building Djinn proved that the split sources could bootstrap the tools.
It did not prove that an application could use verified file publication,
supervised processes, TLS, calendar conversion or the desktop provider.
Replacing only the standard library left the interpreter unable to implement
the declarations. Linking a native workspace also needs the same optional
YAML dependency that was used when building the runtime archive.

## Decision

Select the compiler, interpreter, linker, debugger, standard library and
builder together using Git links and the exact revisions in
`nilf.units.json`. Keep the Web and WebView repositories separately
versioned. Use the optional provider ABI headers under `common` for
clipboard, tray, file and folder selection, window control, spelling,
microphone, graphics and preview operations. The provider negotiates
each extension. Continue to support smaller SDKs and older providers.

The component decisions cover [compiler and VM behavior](README.md),
module inspection, native linking, debugging, library operations and guarded
builds in NIL-0220 through NIL-0225. The hosted runtime checks input limits,
file identities and provider availability. Regional and Linux-specific
capabilities are explicit build choices. A failed verified operation must
never be retried as an unverified path operation.

Build native links against the selected YAML dependency. Install one SDK
license file with the Unicode table notice and the QR encoder notice when
that encoder is linked. The source notices live with the compiler. Keep
the SDK archive layout unchanged. Verify the Linux durable file evidence
including both versioned lock cases, and keep the other platform inventories
separate.

The desktop runtime and Hivemind live profiling change two shared
components. Pin combined compiler and interpreter commits so live frame
metrics and the desktop API set remain available together. Verify both
families of tests before updating the SDK.

The detached-process fixture publishes its complete PID record with a
same-directory rename. The VM can end a child immediately after seeing
the marker. Writing directly to the marker let it end the child before
the JSON was complete. A temporary file adds one rename per launch and
keeps the original process lifetime checks and deadlines intact. Set the
shared log fixture to mode `0755` explicitly so even a restrictive umask
exercises the expected refusal of a non-private log directory.

## Tradeoffs

A desktop SDK takes additional dependencies and more verification time.
A declaration check is fast but cannot find a missing VM call or provider
symbol. A relocated application test exercises the package as a user will
run it. Native Linux verification does not establish behavior on another
operating system or ABI. The component pins describe a source build and
do not publish an SDK release.

## Verification

Use a recursive checkout. On Linux install the usual build prerequisites
plus development files for OpenSSL 3, ICU, GIO, libsecret, zlib, libyaml
and static qrcodegen. For native builds provide an LLVM development package.
Run the following commands at the framework root.

```sh
python3 -IB scripts/nilf_units.py verify
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON \
  -DCMAKE_SKIP_RPATH=ON -DNIL_ENABLE_LLVM=ON -DNIL_ENABLE_OPENSSL_TLS=ON \
  -DNIL_ENABLE_LIBSECRET_KEYRING=ON -DNIL_ENABLE_ICU_IDNA=ON \
  -DNIL_ENABLE_DESKTOP_INHIBIT=ON -DNIL_ENABLE_ZLIB=ON \
  -DNIL_ENABLE_QR_PNG=ON -DNIL_ENABLE_LIBYAML=ON
cmake --build build --parallel 4
ctest --test-dir build --output-on-failure
python3 -B nilstd/tests/desktop/run.py build/bin
ctest --test-dir build --output-on-failure -R '^ny.routes.ascii-case$'
python3 -B -m unittest discover -s tests -p 'test_nilf_*.py'
./djinn setup
./djinn package --offline --all-units
```

Run the detached launch checks repeatedly with
`ctest --test-dir build -R '^process[.]logged-detached-contract$' --repeat until-fail:3`.
Verify live profiling with `ctest --test-dir build -R '^hive[.]'`.

The ASCII case test exercises every nonzero byte with both interpreter
encodings, bundles and enabled LLVM routes. The separate standard library
fixture checks embedded zero on the interpreter. Shared HTTP header scans
rely on the same byte ordering and unchanged non-ASCII bytes on each route.

Repeat the VM tests in a separate build with LLVM disabled and default
feature switches. Verify the Web suite against the tools and source library
from the same checkout. Check both host applications and the native provider
using a disposable state directory. A successful test must include an HTTP
response, a saved workspace, a restart and a working WebView.

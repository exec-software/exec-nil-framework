# Building and packaging NIL with Djinn

Use the [Execute starter kit](https://github.com/exec-software/exec) with the
CMake and CMake unit drivers. Keep the launcher in a separate, trusted
checkout. Set `DJINN` to the absolute path of its `.execute/djinn.an`
executable. See [framework prerequisites](getting-started/index.md) for
the host tools and native dependencies.

## Framework checkout

Run these commands in the framework root. The integration run builds the
tools and runs CTest.

```sh
python3 scripts/nilf_units.py init
python3 scripts/nilf_units.py verify
"$DJINN" inspect --project .
"$DJINN" check --project .
"$DJINN" ci --project .
```

The [project](../djinn.nil-framework.nildata) uses the CMake driver. Its
managed version is `v1.0.0`. CMake reads `1.0.0` from [VERSION](../VERSION).
Keep a single version file for case-insensitive filesystems. Local output
belongs in `.execute/djinn-void/`.

## Source archives

A component uses the CMake unit driver. In a compatible checkout its build
uses the parent graph. To build just the compiler target and create a source
archive, run the following in the framework root.

```sh
python3 scripts/nilf_units.py verify
"$DJINN" build --project nilcompiler
"$DJINN" package --project nilcompiler
```

The archive and staging directory are under
`nilcompiler/.execute/djinn-void/packages/`. In a separate compiler clone,
use `"$DJINN" package --project .`. The project file, version, license and
declared inputs travel together. Compare SHA-256 digests for both archives
from the same revision. Each contains a single directory named for the
component and version.

Use the [repository map](source-units.md#repository-map) to select another
component. Only components declaring a CMake target have a scoped build.
Follow the owning README for optional tools and editor projects.

## SDK boundary

`"$DJINN" package --project .` at the framework root stages CMake install
output. SDK assembly also needs the standard library, offline documentation,
platform tests and qualification records. Follow [the SDK build](../readme.md#build-the-sdk)
and [release profile](release/v1-profile.md) for a distributable SDK. A source
tag or successful local install alone does not qualify a binary release.

## NIL Framework SDK

These archives contain the Ny and Matrix tools, runtime and standard library.
The Linux x86_64 archive uses the framework’s release-candidate checks.
The macOS arm64 and x86_64 archives are development builds.

Download the archive for your host and the accompanying metadata.
`nilf.units.json` identifies the exact component commits selected by the
framework. `release-provenance.json` records the framework revision.
The Linux manifest and dependency review describe the Linux build.

Verify the files you downloaded against `SHA256SUMS` before extraction.
On Linux, run `sha256sum --ignore-missing -c SHA256SUMS` in the download
directory and check that the selected archive is listed as successful.
Use a new directory for extraction. Set `NIL_SDK` to the directory that
contains `nilcompiler` and `nilinterpreter`, then add it to your `PATH`.

See the [release guide](https://github.com/exec-software/exec-nil-framework/blob/master/release/README.md)
for supported configurations and qualification boundaries.

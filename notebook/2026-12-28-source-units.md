# Verifying a source-unit migration

The first split parent, `7666887`, pinned 21 repositories. The older drift
check counted 21 units and compared zero files. A Git submodule is a single
entry in the parent tree, even after checkout. Use the
[checkout instructions](../docs/getting-started/index.md#fetch-the-components-and-build)
and [NIL-0197](../docs/design/NIL-0197-build-inputs.md) to repeat the checks.

## Source and SDK checks

1. Select the parent commit, then initialize its submodules recursively.
   Compare each local unit HEAD and its version with the inventory.
   Check that the recorded revisions can be fetched independently.
   A newer branch tip is a separate review decision.
2. Build the SDK in a clean checkout. The source units have their own
   repositories. The installed SDK still has the tools at its root, binary
   modules in `nillib/`, sources in `nilstd/` and the manual in `docs/`.
3. Test from the installed SDK outside the framework checkout. Load a
   locked package, run it in the interpreter and compare native output.
   Install the notebook archive from the generated manual in a fresh
   environment and exercise both kernels and the Lab extension.

## Linux results and consumer notes

The LLVM build of `7666887` packaged 12 tools and 22 library modules.
WebView, Mobile, Layout and Displacer passed their locked consumer checks.
Web passed 1,151 HTTP checks and rendered isolated templates on both routes.
Dimension confirmed its core checks and both execution routes for its
Lambda, Fission and Photon placement tests. Photon also built from a
separate recursive checkout.

Two details matter when replaying older consumer scripts. The default
`nilbuild` output is a bundled executable. Request loose NIL explicitly
when a test invokes the interpreter on a file. If imported functions share
a signature, qualify the intended declaration. These checks used a
development SDK and left the consumers' selected versions unchanged.

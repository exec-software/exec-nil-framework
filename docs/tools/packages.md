# Packages

`nilbuild` can download Ny and Matrix source packages from git and add them to
a project's import paths. The design is recorded in
[NIL-0032](../design/NIL-0032-source-packages.md).

## Using a package

List packages under `dependencies` in `nil.project.nildata`:

```text
nildata 1
object
  schema is "nil.project.v1"
  name is "viewer"
  entry is "src/main.matrix"
  dependencies is an array
    item is an object
      name is "nilwebview"
      git is "https://github.com/exec-software/exec-nil-framework-webview.git"
      tag is "v1"
    end object
  end array
end object
```

Each entry has a `name`, a `git` location and exactly one of `tag` or `commit`
(a full 40-character commit). Locations use `https://`, `ssh://` or
`git@host:path`; a project may also name a local repository by path, relative
to the manifest, or by `file://` URL.

Any command that reads the project (`check`, `build`, `run`, `test`,
`describe` or `fetch`) resolves its packages first. The first resolution
downloads each package and writes `nil.lock.nildata` with the exact commit and
a digest of its files. Commit this file: later builds, on any machine, use the
locked commits.

```text
nilbuild fetch              Resolve packages and print name, commit and folder
nilbuild fetch --update     Resolve every package again, following moved tags
nilbuild build --locked     Fail instead of changing nil.lock.nildata (for CI)
```

Changing a package's entry in the project resolves that package again on the
next command. Removing every dependency leaves the lock file in place; delete
it yourself.

## The package cache

Packages are stored once per commit under `NIL_PACKAGE_CACHE` when it is set
(an absolute path). Otherwise they go under `$XDG_CACHE_HOME/nil/packages` or
`~/.cache/nil/packages`, or `%LOCALAPPDATA%\nil\packages` on Windows. Every use
checks the files against the lock's digest. If a cached copy has been changed,
the build stops; delete that commit's folder to download it again.

`git` must be on `PATH`. Git never prompts for credentials during resolution,
so private repositories need a credential helper or SSH key that works without
a prompt.

## Making a package

A package is a git repository with `nil.package.nildata` at its root:

```text
nildata 1
object
  schema is "nil.package.v1"
  name is "greet"
  description is "Friendly greetings"
  license is "MIT"
  importPaths is an array
    item is "src"
  end array
  dependencies is an array
    item is an object
      name is "words"
      git is "https://example.com/words.git"
      tag is "v2"
    end object
  end array
end object
```

`name` must match the name projects use for it. `importPaths` lists folders
inside the package that become import roots; it defaults to the package's root
folder. With the manifest above, `src/greet/package.matrix` declares
`book greet`, and a project imports it with `read greet`. Mark the paragraphs
and types other code may use as `public`.

A package's own dependencies use remote locations or `file://` URLs, never bare
paths. Tag releases so projects can name them.

## Rules

- A project may use at most 128 packages, including indirect ones.
- Each package name resolves to one location and revision. Two different
  requests for the same name stop resolution and name both.
- A project's own modules win over package modules of the same name.
- Packages may not contain symbolic links or submodules, and their import
  paths must stay inside the package.
- `http://` and `git://` locations are refused, as are git's external
  transports.
- Packages are source only. Resolution never runs code from a package; a
  package that needs a native library documents how to build it.

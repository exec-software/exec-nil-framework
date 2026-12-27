#!/usr/bin/env python3
"""Exercise nilbuild packages against local git repositories (NIL-0032).

Every repository here is local, so the contract needs git but no network.
Most cases stop at `nilbuild fetch` or `describe`; one builds and runs a
program that imports a package and its own dependency.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

GIT = ['git', '-c', 'user.name=Contract', '-c', 'user.email=contract@example.invalid',
       '-c', 'init.defaultBranch=main', '-c', 'commit.gpgsign=false', '-c', 'tag.gpgsign=false']
FAILURES = []


def git(directory, *arguments):
    return subprocess.run(GIT + list(arguments), cwd=directory, check=True,
                          capture_output=True, text=True).stdout.strip()


def nildata_list(items):
    lines = []
    for item in items:
        lines.append('    item is an object')
        for key, value in item.items():
            lines.append(f'      {key} is "{value}"')
        lines.append('    end object')
    return lines


def write_package(root, name, body, dependencies=(), import_paths=('src',), extra=None):
    root.mkdir(parents=True, exist_ok=True)
    lines = ['nildata 1', 'object', '  schema is "nil.package.v1"', f'  name is "{name}"',
             '  importPaths is an array']
    lines += [f'    item is "{path}"' for path in import_paths]
    lines.append('  end array')
    if dependencies:
        lines.append('  dependencies is an array')
        lines += nildata_list(dependencies)
        lines.append('  end array')
    lines += extra or []
    lines.append('end object')
    (root / 'nil.package.nildata').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    module = root / 'src' / name
    module.mkdir(parents=True, exist_ok=True)
    (module / 'package.matrix').write_text(body, encoding='utf-8')
    if not (root / '.git').exists():
        git(root, 'init', '-q')
    git(root, 'add', '-A')
    git(root, 'commit', '-q', '-m', 'version', '--allow-empty')
    return git(root, 'rev-parse', 'HEAD')


def write_project(root, dependencies):
    root.mkdir(parents=True, exist_ok=True)
    lines = ['nildata 1', 'object', '  schema is "nil.project.v1"', '  name is "app"',
             '  entry is "main.matrix"', '  dependencies is an array']
    lines += nildata_list(dependencies)
    lines += ['  end array', 'end object']
    (root / 'nil.project.nildata').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    if not (root / 'main.matrix').exists():
        (root / 'main.matrix').write_text('book app\n\nmain returns override integer begin paragraph\n'
                                          '    give 0\nend paragraph\n', encoding='utf-8')


class Driver:
    def __init__(self, builder, compiler, interpreter, cache):
        self.builder, self.compiler, self.interpreter = builder, compiler, interpreter
        self.environment = dict(os.environ, NIL_PACKAGE_CACHE=str(cache), GIT_CONFIG_NOSYSTEM='1')

    def __call__(self, project, *arguments):
        command = [self.builder, *arguments, '--project', str(project / 'nil.project.nildata')]
        if arguments[0] in ('build', 'run'):
            command += ['--compiler', self.compiler, '--interpreter', self.interpreter]
        return subprocess.run(command, cwd=project, env=self.environment, capture_output=True,
                              text=True, timeout=120)


def check(label, condition, detail=''):
    print(('ok   ' if condition else 'FAIL ') + label)
    if not condition:
        FAILURES.append(label)
        if detail:
            print('     ' + detail.strip().replace('\n', '\n     '))


def refused(label, result, wording):
    check(label, result.returncode != 0 and wording in result.stderr,
          f'exit {result.returncode}\n{result.stderr}{result.stdout}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--builder', required=True)
    parser.add_argument('--compiler', required=True)
    parser.add_argument('--interpreter', required=True)
    args = parser.parse_args()
    if not shutil.which('git'):
        print('git is not on PATH; packages need it; skipped')
        return 77
    with tempfile.TemporaryDirectory(prefix='nil packages ') as directory:
        root = Path(directory)
        cache = root / 'cache'
        run = Driver(args.builder, args.compiler, args.interpreter, cache)

        # A package with a dependency of its own, both tagged.
        words_url = (root / 'words').as_uri()
        write_package(root / 'words', 'words',
                      'book words\n\npublic noun receives prefix as text returns text begin paragraph\n    give prefix plus "packages"\nend paragraph\n')
        git(root / 'words', 'tag', 'v1')
        greet_body = ('book greet\nread words\n\npublic greeting receives who as text returns text begin paragraph\n'
                      '    value thing is noun with who\n    give "Hello, " plus thing plus "!"\nend paragraph\n')
        first = write_package(root / 'greet', 'greet', greet_body,
                              dependencies=[{'name': 'words', 'git': words_url, 'tag': 'v1'}])
        git(root / 'greet', 'tag', 'v1')

        app = root / 'app'
        write_project(app, [{'name': 'greet', 'git': '../greet', 'tag': 'v1'}])
        (app / 'main.matrix').write_text('book app\nread greet\n\nmain returns override integer begin paragraph\n'
                                         '    say greeting with ""\n    give 0\nend paragraph\n', encoding='utf-8')
        result = run(app, 'run')
        check('build resolves a package and its dependency, then runs', result.returncode == 0 and
              result.stdout.strip().endswith('Hello, packages!'), result.stderr + result.stdout)
        lock = (app / 'nil.lock.nildata').read_text(encoding='utf-8')
        check('the lock records both packages with commits and digests',
              f'commit is "{first}"' in lock and 'name is "words"' in lock and lock.count('sha256:') == 2, lock)
        check('the lock keeps a local location as the manifest wrote it', 'git is "../greet"' in lock, lock)
        check('packages are stored in the cache by commit', (cache / 'git' / first / 'src' / 'greet').is_dir())

        # Moving the tag does not change a locked build; --update follows it.
        second = write_package(root / 'greet', 'greet', greet_body.replace('Hello', 'Howdy'),
                               dependencies=[{'name': 'words', 'git': words_url, 'tag': 'v1'}])
        git(root / 'greet', 'tag', '-f', 'v1')
        result = run(app, 'fetch')
        check('a moved tag keeps the locked commit', result.returncode == 0 and first in result.stdout, result.stderr)
        result = run(app, 'fetch', '--locked')
        check('--locked accepts a current lock', result.returncode == 0, result.stderr)
        result = run(app, 'fetch', '--update')
        check('fetch --update follows the moved tag', result.returncode == 0 and second in result.stdout, result.stderr)

        # --locked refuses to change the lock.
        write_project(app, [{'name': 'greet', 'git': '../greet', 'commit': first}])
        refused('--locked refuses a changed request', run(app, 'fetch', '--locked'), 'does not lock greet as requested')
        result = run(app, 'fetch')
        check('a commit request fetches that exact commit', result.returncode == 0 and first in result.stdout, result.stderr)

        # A changed cache copy is refused.
        cached = cache / 'git' / first / 'src' / 'greet' / 'package.matrix'
        cached.write_text(cached.read_text(encoding='utf-8') + '\n', encoding='utf-8')
        refused('a changed cache copy is refused', run(app, 'describe'), 'does not match the digest')
        shutil.rmtree(cache / 'git' / first)
        result = run(app, 'describe')
        check('a deleted cache copy downloads again', result.returncode == 0 and first in result.stdout, result.stderr)

        # Without a lock, a changed cached copy is replaced by a fresh download.
        cached.write_text('changed\n', encoding='utf-8')
        (app / 'nil.lock.nildata').unlink()
        result = run(app, 'fetch')
        check('resolving without a lock replaces a changed cached copy',
              result.returncode == 0 and 'replacing a changed cached copy' in result.stderr and
              'changed' not in cached.read_text(encoding='utf-8'), result.stderr)

        # Two revisions of one package conflict.
        other = root / 'other'
        write_package(other, 'other', 'book other\n', dependencies=[{'name': 'words', 'git': words_url, 'commit': '0' * 40}])
        git(other, 'tag', 'v1')
        write_project(app, [{'name': 'greet', 'git': '../greet', 'tag': 'v1'},
                            {'name': 'other', 'git': '../other', 'tag': 'v1'}])
        refused('two revisions of one package conflict', run(app, 'fetch'), 'request one revision everywhere')

        # Packages may not name local repositories, links or submodules.
        local = root / 'local'
        write_package(local, 'local', 'book local\n', dependencies=[{'name': 'words', 'git': '../words', 'tag': 'v1'}])
        git(local, 'tag', 'v1')
        write_project(app, [{'name': 'local', 'git': '../local', 'tag': 'v1'}])
        refused('a package may not name a local path', run(app, 'fetch'), 'only a project manifest may use')

        if os.name != 'nt':
            linked = root / 'linked'
            write_package(linked, 'linked', 'book linked\n')
            (linked / 'src' / 'escape').symlink_to('/etc')
            git(linked, 'add', '-A')
            git(linked, 'commit', '-q', '-m', 'link')
            git(linked, 'tag', 'v1')
            write_project(app, [{'name': 'linked', 'git': '../linked', 'tag': 'v1'}])
            refused('a package may not contain symbolic links', run(app, 'fetch'), 'symbolic link')

        escape = root / 'escape'
        write_package(escape, 'escape', 'book escape\n', import_paths=('../..',))
        git(escape, 'tag', 'v1')
        write_project(app, [{'name': 'escape', 'git': '../escape', 'tag': 'v1'}])
        refused('import paths stay inside the package', run(app, 'fetch'), 'must stay inside the package')

        renamed = root / 'renamed'
        write_package(renamed, 'renamed', 'book renamed\n')
        git(renamed, 'tag', 'v1')
        write_project(app, [{'name': 'different', 'git': '../renamed', 'tag': 'v1'}])
        refused('the requested name must match the package', run(app, 'fetch'), 'calls itself renamed')

        bare = root / 'bare'
        bare.mkdir()
        (bare / 'README').write_text('no manifest\n', encoding='utf-8')
        git(bare, 'init', '-q')
        git(bare, 'add', '-A')
        git(bare, 'commit', '-q', '-m', 'bare')
        git(bare, 'tag', 'v1')
        write_project(app, [{'name': 'bare', 'git': '../bare', 'tag': 'v1'}])
        refused('a repository without nil.package.nildata is refused', run(app, 'fetch'), 'has no nil.package.nildata')

        write_project(app, [{'name': 'greet', 'git': '../greet', 'tag': 'missing'}])
        refused('an unknown tag fails with git\'s reason', run(app, 'fetch'), 'fetching package greet failed')

        # Manifest validation needs no download.
        for label, entry, wording in [
            ('unencrypted locations are refused', {'name': 'x', 'git': 'http://example.com/x.git', 'tag': 'v1'}, 'unencrypted'),
            ('git transports are refused', {'name': 'x', 'git': 'ext::unsupported-transport', 'tag': 'v1'}, 'not an accepted git location'),
            ('option-like locations are refused', {'name': 'x', 'git': '--upload-pack=touch', 'tag': 'v1'}, 'not an accepted git location'),
            ('tag and commit are exclusive', {'name': 'x', 'git': '../greet', 'tag': 'v1', 'commit': first}, 'exactly one of tag or commit'),
            ('short commits are refused', {'name': 'x', 'git': '../greet', 'commit': first[:12]}, 'full 40-character'),
            ('revision expressions are refused as tags', {'name': 'x', 'git': '../greet', 'tag': 'v1^{}'}, 'invalid tag'),
            ('package names are checked', {'name': '../x', 'git': '../greet', 'tag': 'v1'}, 'entries need a name'),
        ]:
            write_project(app, [entry])
            refused(label, run(app, 'fetch'), wording)
        write_project(app, [{'name': 'greet', 'git': '../greet', 'tag': 'v1'},
                            {'name': 'greet', 'git': '../greet', 'tag': 'v1'}])
        refused('a package is listed once', run(app, 'fetch'), 'more than once')
        result = subprocess.run([args.builder, 'fetch', '--update', '--locked', '--project',
                                 str(app / 'nil.project.nildata')], capture_output=True, text=True)
        refused('--update and --locked are exclusive', result, 'cannot be combined')

    if FAILURES:
        print(f'{len(FAILURES)} package check(s) failed')
        return 1
    print('package contract passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())

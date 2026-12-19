#!/usr/bin/env python3
"""Install the kit without overwriting existing files or changing Git settings."""
import argparse
import hashlib
import os
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).resolve().parent
DISTRIBUTION = {
    '.gitattributes', '.gitignore', 'install.py', 'INSTALL.md', 'README.md', 'README.ru.md', 'CHANGELOG.md',
    'LICENSE', 'docs/agent-evaluation.md',
    'tests/__init__.py', 'tests/test_install.py', 'tests/test_adr.py',
    'tests/test_verify.py', 'tests/test_workplan.py', 'tests/test_playbooks.py', 'tests/test_measure.py',
    'tests/test_replay.py', 'tests/test_review.py', 'tests/test_docs.py', 'tests/test_grace.py',
}
ADR = Path('docs/adr/README.md')


def inspect_path(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f'Expected a path without symbolic links or reparse points: {path}')
    return info


def read_file(path, limit):
    info = inspect_path(path)
    if not info or not stat.S_ISREG(info.st_mode):
        raise ValueError(f'Expected a regular file at {path}')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f'Distribution size limit exceeded while reading {path}')
    return data


def sources():
    yield ROOT / 'AGENTS.md'
    for parent in (ROOT / 'docs', ROOT / 'docs/adr', ROOT / 'tests'):
        inspect_path(parent)
    yield ROOT / ADR
    for name in sorted(DISTRIBUTION):
        yield ROOT / name
    pending = [ROOT / '.agents']
    while pending:
        directory = pending.pop()
        inspect_path(directory)
        names = set()
        for entry in directory.iterdir():
            if entry.name == '__pycache__':
                continue
            key = entry.name.casefold()
            if key in names or key == '.git' or key.endswith(('.', ' ')) or any(
                    c in entry.name for c in '\\:\r\n'):
                raise ValueError(f'Nonportable filename in distribution: {entry!r}')
            names.add(key)
            info = inspect_path(entry)
            if info and stat.S_ISDIR(info.st_mode):
                pending.append(entry)
            else:
                yield entry


def payload():
    # Compare entries against the actual tree. Never open paths from the manifest.
    raw = read_file(ROOT / 'SHA256SUMS.txt', 128 * 1024).decode('utf-8')
    lines = raw.replace('\r\n', '\n').removesuffix('\n').split('\n')
    expected = set(lines)
    if len(expected) != len(lines):
        raise ValueError('Duplicate entries in SHA256SUMS.txt')
    files = {}
    remaining = 8 * 1024 * 1024
    for source in sources():
        path = source.relative_to(ROOT)
        data = read_file(source, remaining)
        remaining -= len(data)
        line = f'{hashlib.sha256(data).hexdigest()}  ./{path.as_posix()}'
        if line not in expected:
            raise ValueError(f'Missing entry or checksum mismatch for {path}')
        expected.remove(line)
        if path.as_posix() not in DISTRIBUTION:
            files[path] = data
    if expected:
        raise ValueError('Unexpected or corrupt entry in SHA256SUMS.txt')
    for name in ('.agents/PROJECT.md', '.agents/verification.json', '.agents/rules/README.md',
                 '.agents/rules/principles.md', '.agents/guides/playbooks.md',
                 '.agents/tools/verify.py', '.agents/tools/adr.py', '.agents/tools/workplan.py',
                 '.agents/tools/kit_common.py', '.agents/tools/playbooks.py',
                 '.agents/tools/evidence.py', '.agents/tools/measure.py', '.agents/tools/replay.py',
                 '.agents/tools/grace.py', '.agents/tools/grace_model.py',
                 '.agents/tools/grace_context.py', '.agents/tools/grace_logs.py',
                 '.agents/guides/grace.md',
                 '.agents/playbooks/bug-fix.json', '.agents/playbooks/feature.json',
                 '.agents/playbooks/refactoring.json'):
        if Path(name) not in files:
            raise ValueError(f'Distribution is missing {name}')
    return files


def install(target, dry_run=False, *, no_adr=False):
    files = payload()
    if no_adr:
        del files[ADR]
    requested = Path.cwd() / target
    if not requested.is_absolute():
        raise ValueError(f'Provide an absolute path for {requested}')
    target = Path(requested.anchor)
    for name in requested.parts[1:]:
        if name == '..' and not target.is_dir():
            raise ValueError(f'Missing directory before ..: {target}')
        target = target.parent if name == '..' else target / name
        info = inspect_path(target)
        if info and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f'Expected a project directory at {target}')
    docs = target / 'docs'
    if not no_adr:
        info = inspect_path(docs)
        if info and not stat.S_ISDIR(info.st_mode):
            raise ValueError(f'Check the directory {docs}')
    conflicts = [target / 'AGENTS.md', target / '.agents']
    if not no_adr:
        conflicts.extend([docs, docs / 'adr'])
    for path in conflicts:
        if path.parent.exists():
            for item in path.parent.iterdir():
                if item.name.casefold() == path.name.casefold() and not (path == docs and item.name == 'docs'):
                    raise FileExistsError(f'{item} already exists. Merge the rules manually.')
    if dry_run:
        return len(files)

    # On failure, remove only what we created and only empty directories.
    created = []
    pending = None
    shared = {target, docs, *target.parents}
    directories = {d for path in files for d in (target / path).parents}
    try:
        for directory in sorted(directories, key=lambda p: len(p.parts)):
            if directory in shared and inspect_path(directory):
                continue
            directory.mkdir()
            created.append((directory, directory.lstat()))
        for path, data in files.items():
            dest = target / path
            with dest.open('xb') as stream:
                created.append((dest, os.fstat(stream.fileno())))
                pending = dest
                if stream.write(data) != len(data):
                    raise OSError(f'Incomplete write to {dest}')
            pending = None
    except BaseException:
        for path, original in reversed(created):
            try:
                if not os.path.samestat(original, path.lstat()):
                    raise OSError(f'Object replaced at {path}')
                if stat.S_ISDIR(original.st_mode):
                    path.rmdir()
                else:
                    data = files[path.relative_to(target)]
                    current = read_file(path, len(data))
                    if current != data and not (path == pending and data.startswith(current)):
                        raise OSError(f'File changed at {path}')
                    path.unlink()
            except (OSError, ValueError) as exc:
                print(f'Check for files left after installation: {display(exc, sys.stderr)}', file=sys.stderr)
        raise
    return len(files)


def display(value, stream=None):
    stream = sys.stdout if stream is None else stream
    encoding = getattr(stream, 'encoding', None)
    codec = encoding if isinstance(encoding, str) and encoding else 'utf-8'
    text = str(value)
    try:
        return text.encode(codec, 'backslashreplace').decode(codec, 'replace')
    except (LookupError, UnicodeError):
        return text.encode('ascii', 'backslashreplace').decode('ascii')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', type=Path)
    parser.add_argument('--dry-run', action='store_true', help='check the distribution and detect conflicts without writing files')
    parser.add_argument('--no-adr', action='store_true', help='skip docs/adr if you already have a registry')
    args = parser.parse_args()
    try:
        count = install(args.target, args.dry_run, no_adr=args.no_adr)
        print('Checked' if args.dry_run else 'Copied', count, 'files.', display(args.target, sys.stdout))
        if not args.dry_run:
            print('See AGENTS.md for instructions and .agents/PROJECT.md for the project profile.')
            print('For setup and verification, see INSTALL.md in the original distribution. It stays there.')
    except (OSError, ValueError, RuntimeError, UnicodeError) as exc:
        print('BLOCKED:', display(exc, sys.stderr), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())

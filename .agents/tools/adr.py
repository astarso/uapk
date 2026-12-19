#!/usr/bin/env python3
"""Check ADR structure locally. This does not verify approvals or facts."""
import argparse
import os
import stat
from datetime import date
from pathlib import Path
import re
import sys
import subprocess
sys.dont_write_bytecode = True
from kit_common import safe_print

ROOT = Path(__file__).resolve().parents[2]
NAME = re.compile(r'([0-9]{4})-[a-z0-9]+(?:-[a-z0-9]+)*\.md\Z')
SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*\Z')
FIELDS = ('Status', 'Date', 'Implementation', 'Owner', 'Approval', 'Supersedes', 'Superseded by')
STATUSES = {'proposed', 'accepted', 'rejected', 'superseded', 'deprecated'}
IMPLEMENTATION = {'NOT_STARTED', 'IN_PROGRESS', 'IMPLEMENTED', 'VERIFIED', 'BLOCKED'}
SHA = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})\Z')
PLACEHOLDER = re.compile(r'(?:TBD|TODO|N/A|[-\u2014\u2013]+|\.{3}|…)', re.I)

def valid_sha(value):
    return bool(SHA.fullmatch(value) and value.strip('0'))


def meaningful(value):
    return bool(value.strip()) and not PLACEHOLDER.fullmatch(value.strip())

HEADINGS = ('Context', 'Alternatives', 'Decision', 'Consequences', 'Verification and implementation', 'Sources and references')


def records(folder):
    errors, result = [], {}
    for part in (folder, *folder.absolute().parents):
        if part.is_symlink() or getattr(part.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError(f'ADR path contains a symbolic link or reparse point: {part}')
    if not folder.is_dir():
        raise ValueError(f'Expected an ADR directory without symbolic links: {folder}')
    for file in sorted(folder.iterdir()):
        if not file.name.endswith('.md'):
            continue
        if file.name == 'README.md':
            continue
        if file.is_symlink() or not file.is_file():
            errors.append(f'{file.name}: expected a regular ADR file')
            continue
        m = NAME.fullmatch(file.name)
        if not m or m[1] == '0000':
            errors.append(f'{file.name}: invalid ADR filename')
            continue
        key = m[1]
        if key in result:
            errors.append(f'{file.name}: duplicate number {key}')
            continue
        text = file.read_text(encoding='utf-8')
        if not re.match(rf'^# ADR-{key}\. \S[^\n]*', text):
            errors.append(f'{file.name}: heading does not match the ADR number')
        data = {}
        # Read metadata only before the first section.
        prefix = text.split('\n## ', 1)[0]
        for field in FIELDS:
            values = re.findall(rf'^- {field}:[ \t]*(.*)$', prefix, re.M)
            if len(values) != 1 or not values[0].strip():
                errors.append(f'{file.name}: expected exactly one field named {field}')
            data[field] = values[0].strip() if values else ''
        result[key] = (file, data, text)
        status = data['Status']
        if status not in STATUSES:
            errors.append(f'{file.name}: unknown status')
        if data['Implementation'] not in IMPLEMENTATION:
            errors.append(f'{file.name}: unknown implementation state')
        try:
            if date.fromisoformat(data['Date']).isoformat() != data['Date']:
                raise ValueError
        except ValueError:
            errors.append(f'{file.name}: expected date in the format YYYY-MM-DD')
        closed = status in {'accepted', 'superseded', 'deprecated', 'rejected'}
        for heading in HEADINGS:
            sections = re.findall(rf'^## {heading}[ \t]*\n(.*?)(?=^## |\Z)', text, re.M | re.S)
            if len(sections) != 1 or not sections[0].strip() or (closed and not meaningful(sections[0])):
                errors.append(f'{file.name}: expected one nonempty section named {heading}')
        if closed:
            if not meaningful(text.partition('\n')[0].removeprefix(f'# ADR-{key}. ')):
                errors.append(f'{file.name}: provide a title')
            if re.search(r'\bTBD\b|\{\{(?:ID|TITLE|DATE)\}\}', text):
                errors.append(f'{file.name}: unresolved placeholders in a closed or accepted decision')
            for field in ('Owner', 'Approval'):
                if not meaningful(data[field]):
                    errors.append(f'{file.name}: provide a meaningful value for {field}')
        if data['Implementation'] == 'VERIFIED':
            for field in ('Verified SHA', 'Evidence'):
                values = re.findall(rf'^- {field}:[ \t]*(.*)$', prefix, re.M)
                if len(values) != 1 or not meaningful(values[0]) or (field == 'Verified SHA' and not valid_sha(values[0].strip())):
                    errors.append(f'{file.name}: VERIFIED requires a valid value for {field}')
        if status in {'proposed', 'rejected'} and data['Implementation'] == 'VERIFIED':
            errors.append(f'{file.name}: VERIFIED is incompatible with {status}')
    return result, errors


def check(folder):
    result, errors = records(folder)
    for key, (file, data, _) in result.items():
        for field, inverse in (('Supersedes', 'Superseded by'), ('Superseded by', 'Supersedes')):
            value = data[field]
            if value == '-':
                if field == 'Superseded by' and data['Status'] == 'superseded':
                    errors.append(f'{file.name}: superseded decisions must link to their successor')
                continue
            # Allow one predecessor and one successor. Describe complex links in prose.
            m = re.fullmatch(r'ADR-([0-9]{4})', value)
            if not m or m[1] == key or m[1] not in result:
                errors.append(f'{file.name}: invalid link in {field}: {value}')
                continue
            other = result[m[1]][1]
            if field == 'Supersedes' and data['Status'] in {'proposed', 'rejected'}:
                continue  # A proposal leaves the previous ADR unchanged.
            if field == 'Supersedes' and other['Status'] != 'superseded':
                errors.append(f'{file.name}: the predecessor must have status superseded')
            if field == 'Superseded by' and (data['Status'] != 'superseded' or other['Status'] not in {'accepted', 'superseded', 'deprecated'}):
                errors.append(f'{file.name}: inconsistent statuses in the supersession chain')
            if other[inverse] != f'ADR-{key}':
                errors.append(f'{file.name}: missing reciprocal link to {value}')
        seen, current = set(), key
        while current in result:
            if current in seen:
                errors.append(f'{file.name}: cycle in the supersession chain')
                break
            seen.add(current)
            link = result[current][1]['Superseded by']
            m = re.fullmatch(r'ADR-([0-9]{4})', link)
            if not m:
                break
            current = m[1]
    return result, errors


def check_history(folder, base, result):
    """Check published IDs and status transitions without assessing the meaning of the diff."""
    if not valid_sha(base):
        raise ValueError('base: expected a full SHA')
    if any(k in os.environ for k in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR',
                                     'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE')):
        raise ValueError('Remove Git directory, object-store, or index overrides from the environment')
    def git(*args):
        return subprocess.check_output(['git', '--no-replace-objects', '-C', str(folder), *args], stderr=subprocess.PIPE, timeout=30)
    root = Path(os.fsdecode(git('rev-parse', '--show-toplevel')).removesuffix('\n')).resolve()
    rel = folder.resolve().relative_to(root)
    if git('rev-parse', '--verify', base + '^{commit}').decode().strip() != base:
        raise ValueError('base must be a full commit SHA')
    git('merge-base', '--is-ancestor', base, 'HEAD')
    # Git runs in the ADR directory, but git show expects a repository-relative path.
    raw = git('ls-tree', '--full-name', '-z', '--name-only', base, '--', '.')
    allowed = {'proposed': {'proposed', 'accepted', 'rejected'},
               'accepted': {'accepted', 'superseded', 'deprecated'},
               'rejected': {'rejected'}, 'superseded': {'superseded'}, 'deprecated': {'deprecated'}}
    errors = []
    for name in os.fsdecode(raw).split('\x00'):
        path = Path(name)
        match = NAME.fullmatch(path.name)
        if path.parent != rel or not match:
            continue
        old = git('show', f'{base}:{name}').decode('utf-8')
        vals = re.findall(r'^- Status:[ \t]*(.*)$', old.split('\n## ', 1)[0], re.M)
        key = match[1]
        if len(vals) != 1 or vals[0].strip() not in allowed:
            errors.append(f'{path.name}: invalid status in the trusted baseline')
        elif key not in result or result[key][0].name != path.name:
            errors.append(f'{path.name}: published ADR deleted or renamed')
        elif result[key][1]['Status'] not in allowed[vals[0].strip()]:
            errors.append(f'{path.name}: invalid status transition from base')
    return errors


def create(folder, slug, title, lite=True):
    if not SLUG.fullmatch(slug) or not title.strip() or '\n' in title or '\r' in title:
        raise ValueError('Provide an ASCII kebab-case slug and a single-line title')
    result, errors = check(folder)
    if errors:
        raise ValueError('Fix the registry first: ' + '; '.join(errors))
    number = max((int(key) for key in result), default=0) + 1
    if number > 9999:
        raise ValueError('No four-digit IDs remain')
    key = f'{number:04d}'
    template = ROOT / '.agents/templates' / ('ADR-LITE.md' if lite else 'ADR.md')
    body = template.read_text(encoding='utf-8').replace('{{ID}}', key).replace('{{DATE}}', date.today().isoformat()).replace('{{TITLE}}', title.strip())
    file = folder / f'{key}-{slug}.md'
    with file.open('x', encoding='utf-8') as out:
        out.write(body)
    return file


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dir', type=Path, default=ROOT / 'docs/adr', help='ADR directory')
    sub = parser.add_subparsers(dest='command', required=True)
    check_cmd = sub.add_parser('check')
    check_cmd.add_argument('--base', help='Full SHA of the trusted baseline for history checks')
    sub.add_parser('list')
    new = sub.add_parser('new')
    new.add_argument('--slug', required=True)
    new.add_argument('--title', required=True)
    size = new.add_mutually_exclusive_group()
    size.add_argument('--lite', dest='lite', action='store_true', help='Short ADR (default)')
    size.add_argument('--full', dest='lite', action='store_false', help='Full ADR')
    new.set_defaults(lite=True)
    args = parser.parse_args()
    try:
        if not args.dir.is_dir():
            raise ValueError(f'Directory does not exist: {args.dir}')
        if args.command == 'new':
            safe_print(create(args.dir, args.slug, args.title, args.lite))
            return 0
        result, errors = check(args.dir)
        if args.command == 'check' and args.base is not None:
            errors.extend(check_history(args.dir, args.base, result))
        if args.command == 'list':
            for _, (file, data, _) in result.items():
                safe_print(f'{file.name}\t{data["Status"]}\t{data["Implementation"]}')
        if errors:
            for error in errors:
                safe_print(error, file=sys.stderr)
            return 1
        safe_print(f'Structure OK for {len(result)} decisions. Facts and implementation remain unverified.')
        return 0
    except (OSError, UnicodeError, ValueError, subprocess.SubprocessError) as exc:
        safe_print(str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())

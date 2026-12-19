#!/usr/bin/env python3
"""Shared validation, JSON, hashing, Git, and command helpers for KIT tools."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z')
SHA = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})\Z')
HEX64 = re.compile(r'[0-9a-f]{64}\Z')
MAX_JSON = 4 * 1024 * 1024
DEVICE = re.compile(r'(?i)(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)')
RUNTIME_MODULES = ('kit_common.py', 'workplan.py', 'playbooks.py', 'evidence.py', 'measure.py', 'replay.py',
                   'grace_logs.py', 'grace_context.py', 'grace_model.py', 'grace.py', 'verify.py')
GIT_ENV_OVERRIDES = ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY',
                     'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE')


@dataclass(frozen=True)
class Finding:
    code: str
    message: str
    where: dict[str, object] = field(default_factory=dict)

    def as_dict(self):
        return {'code': self.code, 'message': self.message, 'where': self.where}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f'Duplicate JSON key: {key}')
        result[key] = value
    return result


def read_config(path):
    require(not path.is_symlink(), f'Expected a regular file without symbolic links: {path}')
    require(path.is_file(), f'Expected a regular file: {path}')
    with path.open('rb') as f:
        raw = f.read(MAX_JSON + 1)
    require(len(raw) <= MAX_JSON, 'JSON exceeds 4 MiB')
    return raw


def repo_relative(path, root):
    try:
        resolved = Path(path).resolve(strict=True)
    except OSError:
        resolved = Path(path).resolve()
    try:
        relative = resolved.relative_to(Path(root).resolve())
    except ValueError:
        return None
    parts = []
    for part in relative.parts:
        try:
            parts.append(os.fsencode(part).decode('utf-8'))
        except (UnicodeEncodeError, UnicodeDecodeError):
            return None
    return '/'.join(parts)


def git_path_arg(path):
    return os.fsdecode(path.encode('utf-8'))


def text_path(value):
    return Path(os.fsdecode(value.encode('utf-8')))


def render_text(value, encoding=None):
    text = str(value)
    codec = encoding if isinstance(encoding, str) and encoding else 'utf-8'
    try:
        return text.encode(codec, 'backslashreplace').decode(codec, 'replace')
    except (LookupError, UnicodeError):
        return text.encode('ascii', 'backslashreplace').decode('ascii')


def safe_print(*values, file=None, **kwargs):
    stream = sys.stdout if file is None else file
    rendered = [render_text(value, getattr(stream, 'encoding', None)) for value in values]
    print(*rendered, file=stream, **kwargs)


def load(path):
    raw = read_config(path)
    try:
        data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique_pairs)
    except RecursionError as exc:
        raise ValueError('JSON nesting is too deep') from exc
    return data, hashlib.sha256(raw).hexdigest()


def keys(obj, expected, label, optional=''):
    required = set(expected.split())
    allowed = required | set(optional.split())
    require(isinstance(obj, dict) and required <= set(obj) <= allowed, f'{label}: unexpected set of fields')


def identifier(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


def nonempty(value):
    return isinstance(value, str) and bool(value.strip()) and not re.search(r'[\x00\ud800-\udfff]', value)


def relative(value):
    return (nonempty(value) and '\\' not in value and not value.startswith('/') and
            all(p and not p.endswith((' ', '.')) and p.lower() != '.git' for p in value.split('/')) and
            ':' not in value)


def literal_path(value):
    return relative(value) and not any(c in value for c in '*?[')


def strings(values, predicate, label, empty=False):
    require(isinstance(values, list) and (empty or bool(values)), f'{label}: expected a list')
    require(all(predicate(v) for v in values), f'{label}: invalid value')
    require(len(set(values)) == len(values), f'{label}: duplicate value')


def overlaps(a, b):
    return a == b or a.startswith(b + '/') or b.startswith(a + '/')


def git(root, *args):
    return subprocess.check_output(['git', '--no-replace-objects', '-C', str(root), *args],
                                   stderr=subprocess.PIPE, timeout=30)


def tracked_paths(root):
    raw = git(root, 'ls-files', '-z')
    paths = []
    for entry in raw.split(b'\x00'):
        if not entry:
            continue
        try:
            paths.append(entry.decode('utf-8'))
        except UnicodeDecodeError as exc:
            raise ValueError('Tracked filename is not UTF-8') from exc
    return paths


def validate_repo_root(root):
    root = Path(root)
    require(not any(k in os.environ for k in GIT_ENV_OVERRIDES),
            'Remove Git directory, object-store, or index overrides from the environment')
    root = root.resolve()
    try:
        top = Path(os.fsdecode(git(root, 'rev-parse', '--show-toplevel')).removesuffix('\n')).resolve()
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f'--root must point to a Git repository root: {root}') from exc
    require(top == root, '--root must point to a Git repository root')
    return root


def head(root):
    try:
        return git(root, 'rev-parse', 'HEAD').decode().strip()
    except subprocess.CalledProcessError as exc:
        raise ValueError('HEAD is missing; the repository needs at least one commit') from exc


def clean(root):
    flags = git(root, 'ls-files', '-v', '-z')
    require(not re.search(rb'(?:^|\x00)[a-zS] ', flags), 'Git index contains skip-worktree or assume-unchanged entries')
    require(not git(root, 'for-each-ref', '--count=1', 'refs/replace/'), 'Git replacement refs detected')
    return not git(root, 'status', '--porcelain=v1', '-z', '--untracked-files=all', '--ignore-submodules=none')


def git_blob_raw(root, commit, path):
    path_bytes = path.encode('utf-8')
    arg = git_path_arg(path)
    try:
        tree = git(root, '--literal-pathspecs', 'ls-tree', '-z', commit, '--', arg)
    except (OSError, subprocess.SubprocessError, ValueError, UnicodeEncodeError):
        return None
    entries = [entry for entry in tree.split(b'\x00') if entry]
    if len(entries) != 1:
        return None
    meta, sep, name = entries[0].partition(b'\t')
    fields = meta.split(b' ')
    if (sep != b'\t' or name != path_bytes or len(fields) < 3 or
            fields[1] != b'blob' or fields[0] not in (b'100644', b'100755')):
        return None
    try:
        size = int(git(root, 'cat-file', '-s', f'{commit}:{arg}').decode('ascii').strip())
    except (OSError, subprocess.SubprocessError, ValueError, UnicodeDecodeError, UnicodeEncodeError):
        return None
    if size < 0 or size > MAX_JSON:
        return None
    try:
        raw = git(root, 'cat-file', 'blob', f'{commit}:{arg}')
    except (OSError, subprocess.SubprocessError, UnicodeEncodeError):
        return None
    if len(raw) > MAX_JSON:
        return None
    return raw


def changed_paths(root, base, target):
    raw = git(root, 'diff', '--name-only', '-z', '--no-renames', '--ignore-submodules=none', base, target, '--')
    return [p for p in raw.decode('utf-8', errors='surrogateescape').split('\x00') if p]


def protected_changes(root, base, target, paths):
    # --no-renames: keep both sides of each rename visible.
    return [p for p in changed_paths(root, base, target) if any(overlaps(p, q) for q in paths)]


def utc():
    return datetime.now(timezone.utc).isoformat()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def digest_stream(f):
    h = hashlib.sha256()
    for chunk in iter(lambda: f.read(65536), b''):
        h.update(chunk)
    return h.hexdigest()


def digest_file(path):
    require(path.is_file(), f'Expected a regular file: {path}')
    with path.open('rb') as f:
        return digest_stream(f)


def sha256_json(value):
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(payload).hexdigest()


def git_tree_digest(root, commit, exclude=()):
    excluded = {path.encode('utf-8') for path in exclude}
    raw = git(root, 'ls-tree', '-r', '-z', '--full-tree', commit)
    digest = hashlib.sha256()
    for entry in raw.split(b'\x00'):
        if not entry:
            continue
        meta, sep, path = entry.partition(b'\t')
        fields = meta.split(b' ')
        require(sep == b'\t' and len(fields) >= 3, 'Malformed Git tree entry')
        if path in excluded:
            continue
        digest.update(path)
        digest.update(b'\0')
        digest.update(fields[0])
        digest.update(b'\0')
        digest.update(fields[1])
        digest.update(b'\0')
        digest.update(fields[2])
        digest.update(b'\n')
    return digest.hexdigest()


def runner_digest(tools_dir, modules=RUNTIME_MODULES):
    require(len(set(modules)) == len(modules), 'Duplicate runtime module name')
    payload = bytearray()
    for name in sorted(modules):
        path = tools_dir / name
        require(path.is_file(), f'Missing runtime module: {name}')
        payload.extend(name.encode('utf-8'))
        payload.extend(b'\0')
        payload.extend(hashlib.sha256(path.read_bytes()).hexdigest().encode('ascii'))
        payload.extend(b'\n')
    return hashlib.sha256(payload).hexdigest()


def validate_output(root, output):
    for part in output.absolute().parents:
        if part.name == '..':
            require(part.parent.is_dir(), f'Missing directory before ..: {part.parent}')
    require(not output.is_symlink(), '--out must not be a symbolic link')
    root, output = root.resolve(), output.resolve()
    require(not any(k in os.environ for k in GIT_ENV_OVERRIDES),
            'Remove Git directory, object-store, or index overrides from the environment')
    require(not output.is_relative_to(root), 'The evidence directory must be outside the repository')
    try:
        top = Path(os.fsdecode(git(root, 'rev-parse', '--show-toplevel')).removesuffix('\n')).resolve()
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f'--root must point to a Git repository with a commit: {root}') from exc
    require(top == root, '--root must point to the Git repository root')
    return root, output


def prepare_output(root, output):
    root, output = validate_output(root, output)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    return output.stat()


def validate_review_output(root, output):
    for part in output.absolute().parents:
        if part.name == '..':
            require(part.parent.is_dir(), f'Missing directory before ..: {part.parent}')
    require(not output.is_symlink(), '--out must not be a symbolic link')
    require(not any(k in os.environ for k in GIT_ENV_OVERRIDES),
            'Remove Git directory, object-store, or index overrides from the environment')
    root, output = Path(root).resolve(), output.resolve()
    require(root.is_dir(), f'--root must be an existing directory: {root}')
    try:
        top = Path(os.fsdecode(git(root, 'rev-parse', '--show-toplevel')).removesuffix('\n')).resolve()
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f'--root must point to a Git repository root: {root}') from exc
    require(top == root, '--root must point to a Git repository root')
    require(not output.is_relative_to(root), 'The review directory must be outside the repository')
    return root, output


def check_output_dir(output, directory):
    require(output.resolve(strict=True) == output and os.path.samestat(directory, output.lstat()),
            'Evidence directory replaced')


def execute(root, item, output, log_name=None):
    started = time.monotonic()
    log = output / (log_name or (item['id'] + '.log'))
    result = {'id': item['id'], 'status': 'BLOCKED', 'exit_code': None, 'reason': None,
              'argv': item['argv'], 'cwd': item['cwd'], 'requirements': item['requirements']}
    log_hash = hashlib.sha256(b'').hexdigest()
    log_stat = None
    try:
        stream = log.open('xb+')
    except OSError as exc:
        result.update(reason=f'Cannot open log: {exc}', duration_seconds=round(time.monotonic() - started, 3),
                      log=log.name, log_sha256=log_hash)
        return result, log_stat
    with stream as f:
        try:
            cwd = (root / text_path(item['cwd'])).resolve(strict=True)
            require(cwd.is_dir() and cwd.is_relative_to(root), 'cwd must be a directory inside the repository')
            require('.git' not in (p.lower() for p in cwd.relative_to(root).parts), 'cwd is inside .git')
            proc = subprocess.Popen(item['argv'], cwd=cwd, stdout=f, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, shell=False, start_new_session=(os.name == 'posix'))
            try:
                code = proc.wait(timeout=item['timeout_seconds'])
                result.update(exit_code=code, status='PASS' if code == 0 else 'FAIL')
            except subprocess.TimeoutExpired:
                if os.name == 'posix':
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                else:
                    proc.kill()
                proc.wait()
                code = proc.returncode
                if type(code) is not int or code == 0:
                    code = 1
                result.update(status='FAIL', reason='TIMEOUT', exit_code=code)
        except (OSError, ValueError) as exc:
            result.update(status='BLOCKED', exit_code=None, reason=str(exc))
        # Hash the open file even if the command replaced the path.
        try:
            f.seek(0)
            log_hash = digest_stream(f)
            log_stat = os.fstat(f.fileno())
        except OSError as exc:
            result.update(status='BLOCKED', exit_code=None, reason=f'Cannot read log: {exc}')
    result.update(duration_seconds=round(time.monotonic() - started, 3), log=log.name, log_sha256=log_hash)
    return result, log_stat

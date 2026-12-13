#!/usr/bin/env python3
"""Run project checks. PASS covers only the automated suite."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z')
SHA = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})\Z')
MAX_JSON = 4 * 1024 * 1024
DEVICE = re.compile(r'(?i)(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)')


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
    require(path.is_file(), f'Expected a regular file: {path}')
    with path.open('rb') as f:
        raw = f.read(MAX_JSON + 1)
    require(len(raw) <= MAX_JSON, 'JSON exceeds 4 MiB')
    return raw


def load(path):
    raw = read_config(path)
    return json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique_pairs), hashlib.sha256(raw).hexdigest()


def keys(obj, expected, label):
    require(isinstance(obj, dict) and set(obj) == set(expected.split()), f'{label}: unexpected set of fields')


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


def validate(policy):
    keys(policy, 'version state requirements checks protected_paths', 'Policy')
    require(type(policy['version']) is int and policy['version'] == 1, 'Unsupported version')
    require(policy['state'] in ('draft', 'configured'), 'Unknown state')
    strings(policy['protected_paths'], literal_path, 'protected_paths (no glob patterns)')
    for mandatory in ('AGENTS.md', '.agents'):
        require(mandatory in policy['protected_paths'], f'Protect {mandatory}')
    require(isinstance(policy['requirements'], list) and isinstance(policy['checks'], list), 'Expected lists of requirements and checks')
    requirements, checks = {}, {}
    for item in policy['requirements']:
        keys(item, 'id source description method', 'Requirement')
        rid = item['id']
        require(identifier(rid) and rid not in requirements, 'Invalid or duplicate requirement ID')
        require(nonempty(item['source']) and nonempty(item['description']), f'{rid}: source and description are required')
        require(item['method'] in ('machine', 'manual'), f'{rid}: invalid method')
        requirements[rid] = item
    log_names = set()
    for item in policy['checks']:
        keys(item, 'id argv cwd timeout_seconds tier requirements', 'Check')
        cid = item['id']
        require(identifier(cid) and cid not in checks, 'Invalid or duplicate check ID')
        require(not DEVICE.match(cid) and cid.lower() not in log_names, f'{cid}: invalid or duplicate log filename')
        log_names.add(cid.lower())
        require(isinstance(item['argv'], list) and item['argv'] and all(nonempty(x) for x in item['argv']), f'{cid}: argv is required')
        require(item['cwd'] == '.' or literal_path(item['cwd']), f'{cid}: invalid cwd')
        require(type(item['timeout_seconds']) is int and 1 <= item['timeout_seconds'] <= 86400, f'{cid}: invalid timeout')
        require(item['tier'] in ('fast', 'full'), f'{cid}: invalid tier')
        strings(item['requirements'], identifier, cid)
        require(all(r in requirements and requirements[r]['method'] == 'machine' for r in item['requirements']), f'{cid}: unknown or manual requirement')
        checks[cid] = item
    if policy['state'] == 'configured':
        require(requirements and checks, 'Configured policy is empty')
        require(any(c['tier'] == 'fast' for c in checks.values()), 'No fast checks')
        covered = {r for c in checks.values() for r in c['requirements']}
        require(covered == {r for r, item in requirements.items() if item['method'] == 'machine'}, 'Some automated requirements lack checks')
    return requirements, checks


def git(root, *args):
    return subprocess.check_output(['git', '--no-replace-objects', '-C', str(root), *args], stderr=subprocess.PIPE, timeout=30)


def head(root):
    return git(root, 'rev-parse', 'HEAD').decode().strip()


def clean(root):
    flags = git(root, 'ls-files', '-v', '-z')
    require(not re.search(rb'(?:^|\x00)[a-zS] ', flags), 'Git index contains skip-worktree or assume-unchanged entries')
    require(not git(root, 'for-each-ref', '--count=1', 'refs/replace/'), 'Git replacement refs detected')
    return not git(root, 'status', '--porcelain=v1', '-z', '--untracked-files=all', '--ignore-submodules=none')


def overlaps(a, b):
    return a == b or a.startswith(b + '/') or b.startswith(a + '/')


def protected_changes(root, base, target, paths):
    # --no-renames: keep both sides of each rename visible.
    raw = git(root, 'diff', '--name-only', '-z', '--no-renames', '--ignore-submodules=none', base, target, '--')
    return [p for p in raw.decode('utf-8', errors='surrogateescape').split('\x00') if p and any(overlaps(p, q) for q in paths)]


def utc():
    return datetime.now(timezone.utc).isoformat()


def digest_stream(f):
    h = hashlib.sha256()
    for chunk in iter(lambda: f.read(65536), b''):
        h.update(chunk)
    return h.hexdigest()


def digest_file(path):
    require(path.is_file(), f'Expected a regular file: {path}')
    with path.open('rb') as f:
        return digest_stream(f)


def execute(root, item, output):
    started = time.monotonic()
    log = output / (item['id'] + '.log')
    result = {'id': item['id'], 'status': 'BLOCKED', 'exit_code': None, 'reason': None,
              'argv': item['argv'], 'cwd': item['cwd'], 'requirements': item['requirements']}
    with log.open('xb+') as f:
        try:
            cwd = (root / item['cwd']).resolve(strict=True)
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
                result.update(status='FAIL', reason='TIMEOUT', exit_code=proc.returncode)
        except (OSError, ValueError) as exc:
            result['reason'] = str(exc)
        # Hash the open file even if the command replaced the path.
        f.seek(0)
        log_hash = digest_stream(f)
        log_stat = os.fstat(f.fileno())
    result.update(duration_seconds=round(time.monotonic()-started, 3), log=log.name, log_sha256=log_hash)
    return result, log_stat


def run(root, policy_path, profile, base, output):
    require(profile in ('fast', 'full'), 'Unknown profile')
    for part in output.absolute().parents:
        if part.name == '..':
            require(part.parent.is_dir(), f'Missing directory before ..: {part.parent}')
    require(not output.is_symlink(), '--out must not be a symbolic link')
    root, output = root.resolve(), output.resolve()
    require(not any(k in os.environ for k in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR')),
            'Remove Git directory or index overrides from the environment')
    require(not output.is_relative_to(root), 'The evidence directory must be outside the repository')
    require(Path(os.fsdecode(git(root, 'rev-parse', '--show-toplevel')).removesuffix('\n')).resolve() == root, '--root must point to the Git repository root')
    policy, policy_hash = load(policy_path)
    requirements, checks = validate(policy)
    target = head(root)
    require(SHA.fullmatch(target), 'Invalid HEAD')
    require(base is None or SHA.fullmatch(base), '--base: expected a full SHA')
    if base:
        require(git(root, 'rev-parse', '--verify', base + '^{commit}').decode().strip() == base, 'Invalid base')
        try:
            git(root, 'merge-base', '--is-ancestor', base, target)
        except subprocess.CalledProcessError as exc:
            raise ValueError('base must be an ancestor of the commit under test') from exc
    require(profile != 'full' or base is not None, 'The full profile requires --base')
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    directory = output.stat()
    log_stats = {}

    def check_output():
        require(output.resolve(strict=True) == output and os.path.samestat(directory, output.lstat()),
                'Evidence directory replaced')

    report = {'version': 1, 'scope': 'machine-checks-only', 'profile': profile, 'sha': target, 'base': base,
              'policy_sha256': policy_hash, 'runner_sha256': digest_file(Path(__file__)), 'started_at': utc(),
              'status': 'BLOCKED', 'reason': None, 'checks': [], 'manual_requirements': [r for r,v in requirements.items() if v['method']=='manual'],
              'protected_changes': [], 'integration_authorized': False}
    selected = [c for c in checks.values() if profile == 'full' or c['tier'] == 'fast']
    def not_run(item, reason):
        return {'id': item['id'], 'status': 'NOT_RUN', 'reason': reason, 'exit_code': None}
    try:
        if policy['state'] != 'configured':
            report['reason'] = 'POLICY_DRAFT'
        elif not clean(root):
            report['reason'] = 'DIRTY_WORKTREE'
        elif base and (changed := protected_changes(root, base, target, policy['protected_paths'])):
            report.update(reason='PROTECTED_CHANGE_REQUIRES_POLICY_REVIEW', protected_changes=changed)
        else:
            for item in selected:
                if head(root) != target or not clean(root):
                    report['reason'] = 'WORKTREE_CHANGED'
                    break
                check_output()
                result, log_stats[item['id']] = execute(root, item, output)
                report['checks'].append(result)
                if (hashlib.sha256(read_config(policy_path)).hexdigest() != policy_hash or
                        digest_file(Path(__file__)) != report['runner_sha256']):
                    report['reason'] = 'VERIFICATION_INPUT_CHANGED'
                    break
                if head(root) != target or not clean(root):
                    report['reason'] = 'WORKTREE_CHANGED'
                    break
            if not report['reason']:
                statuses = {c['status'] for c in report['checks']}
                report['status'] = 'FAIL' if 'FAIL' in statuses else 'BLOCKED' if 'BLOCKED' in statuses else 'PASS'
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        report['reason'] = f'RUNNER_ERROR: {exc}'
    check_output()
    completed = {c['id'] for c in report['checks']}
    report['checks'].extend(not_run(c, report['reason'] or 'PROFILE_EXCLUDED') for c in checks.values() if c['id'] not in completed)
    # A check may modify a previous log. Recompute the hash before trusting it.
    # The process still needs isolation.
    for check in report['checks']:
        if 'log' not in check:
            continue
        log = output / check['log']
        try:
            intact = (not log.is_symlink() and os.path.samestat(log_stats[check['id']], log.lstat()) and
                      digest_file(log) == check['log_sha256'])
        except (OSError, ValueError):
            intact = False
        if not intact:
            report['status'] = 'BLOCKED'
            report['reason'] = 'EVIDENCE_INTEGRITY_FAILURE'
            check['evidence_integrity'] = 'FAIL'
    report['finished_at'] = utc()
    check_output()
    with (output / 'report.json').open('x', encoding='utf-8', errors='backslashreplace') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write('\n')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--policy', type=Path, help='Trusted baseline policy (default: .agents/verification.json in the project under test)')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('validate')
    cmd = sub.add_parser('run')
    cmd.add_argument('--profile', choices=('fast', 'full'), required=True)
    cmd.add_argument('--base')
    cmd.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    policy = args.policy or args.root / '.agents/verification.json'
    try:
        if args.command == 'validate':
            data, _ = load(policy)
            validate(data)
            print('Valid structure. State:', data['state'], '(structural validation only)')
            if data['state'] == 'draft':
                print('Define requirements and commands, check coverage, and obtain approval for the configured state. See .agents/guides/verification.md')
            return 0 if data['state'] == 'configured' else 2
        result = run(args.root, policy, args.profile, args.base, args.out)
        for check in result['checks']:
            if check['status'] in ('FAIL', 'BLOCKED') or check.get('evidence_integrity') == 'FAIL':
                reason = 'EVIDENCE_INTEGRITY_FAILURE' if check.get('evidence_integrity') == 'FAIL' else check['reason']
                print(check['id'], reason or check['exit_code'], args.out / check['log'], file=sys.stderr)
        skipped = sum(c['status'] == 'NOT_RUN' for c in result['checks'])
        print(result['status'], result['profile'], result['reason'] or '',
              f"NOT_RUN={skipped} manual={len(result['manual_requirements'])}", args.out / 'report.json')
        return {'PASS': 0, 'FAIL': 1, 'BLOCKED': 2}[result['status']]
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print('BLOCKED:', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())

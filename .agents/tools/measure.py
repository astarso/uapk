#!/usr/bin/env python3
"""Measure checker quality on a clean tree and planted mutants."""
from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

from kit_common import (RUNTIME_MODULES, check_output_dir, clean, digest_file, execute, git, git_tree_digest,
                        head, identifier, keys, literal_path, load, read_config, require,
                        sha256_bytes, text_path)
import grace_model

BENCH_VERSION = 1
MUTANT_STATUSES = frozenset({'KILLED', 'SURVIVED', 'INVALID'})


@dataclass(frozen=True)
class Mutant:
    id: str
    mutant_class: str
    file: Path
    sha256: str


@dataclass(frozen=True)
class Bench:
    target: str
    clean: Path | None
    clean_sha256: str | None
    mutants: tuple[Mutant, ...]
    sha256: str


def _trusted_file(path, base):
    resolved_base = base.resolve()
    require(not path.is_symlink() and path.is_file(), f'Expected a regular bench file: {path}')
    resolved = path.resolve()
    require(resolved.is_relative_to(resolved_base), f'Bench file escapes the policy directory: {path}')
    return resolved


def load_bench(policy_path, measure_config):
    policy_path = Path(policy_path)
    policy_dir = policy_path.parent
    require(isinstance(measure_config, dict), 'Invalid measure configuration')
    bench_rel = measure_config.get('bench')
    require(literal_path(bench_rel), 'Invalid bench path')
    bench_path = _trusted_file(policy_dir / text_path(bench_rel), policy_dir)
    data, bench_hash = load(bench_path)
    keys(data, 'version target mutants', 'Bench', optional='clean')
    require(type(data['version']) is int and data['version'] == BENCH_VERSION, 'Invalid bench version')
    require(literal_path(data['target']), 'Bench target must be a literal repository path')
    clean_file = None
    clean_hash = None
    if 'clean' in data:
        require(literal_path(data['clean']), 'Bench clean must be a literal path')
        clean_file = _trusted_file(bench_path.parent / text_path(data['clean']), policy_dir)
        clean_hash = digest_file(clean_file)
    require(isinstance(data['mutants'], list) and data['mutants'], 'Bench mutants must be a nonempty list')
    require(len(data['mutants']) <= 1024, 'Bench exceeds 1024 mutants')
    mutants = []
    seen_lower = set()
    for item in data['mutants']:
        keys(item, 'id class file', 'Bench mutant')
        mid = item['id']
        require(identifier(mid) and mid.lower() not in seen_lower,
                'Invalid or duplicate bench mutant ID')
        require(mid.lower() not in ('acceptance', 'accepted'),
                f'{mid}: bench mutant ID is reserved (acceptance/accepted)')
        require(identifier(item['class']), f'{mid}: invalid mutant class')
        require(literal_path(item['file']), f'{mid}: invalid mutant file path')
        path = _trusted_file(bench_path.parent / text_path(item['file']), policy_dir)
        mutants.append(Mutant(mid, item['class'], path, digest_file(path)))
        seen_lower.add(mid.lower())
    return Bench(data['target'], clean_file, clean_hash, tuple(mutants), bench_hash)


def _copy_tracked(root, staged):
    raw = git(root, 'ls-files', '--stage', '-z')
    for entry in raw.split(b'\x00'):
        if not entry:
            continue
        meta, sep, path_bytes = entry.partition(b'\t')
        require(sep == b'\t', 'Malformed git index entry')
        fields = meta.split(b' ')
        require(len(fields) >= 3, 'Malformed git index entry')
        if fields[0] == b'160000':
            continue  # Gitlinks are not materialized in the staged copy.
        rel = Path(os.fsdecode(path_bytes))
        require(not rel.is_absolute() and '..' not in rel.parts, f'Unsafe tracked path: {rel}')
        source = root / rel
        destination = staged / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        info = source.lstat()
        if stat.S_ISLNK(info.st_mode):
            os.symlink(os.readlink(source), destination)
        elif stat.S_ISREG(info.st_mode):
            shutil.copy2(source, destination)
        else:
            raise ValueError(f'Unsupported tracked file type: {rel}')


@contextmanager
def staged_copy(root, output=None, *, target=None, source=None):
    with tempfile.TemporaryDirectory(prefix='uapk-measure-') as tmp:
        staged = Path(tmp) / 'root'
        staged.mkdir()
        staged = staged.resolve()
        _copy_tracked(Path(root), staged)
        if target is not None and source is not None:
            destination = staged / text_path(target)
            require(destination.parent.resolve().is_relative_to(staged),
                    'Bench target escapes the staged copy')
            destination.parent.mkdir(parents=True, exist_ok=True)
            original_mode = None
            if destination.is_symlink() or destination.exists():
                if destination.is_dir() and not destination.is_symlink():
                    raise ValueError(f'Bench target is a directory: {target}')
                if destination.is_file() and not destination.is_symlink():
                    original_mode = destination.lstat().st_mode
                destination.unlink()
            if original_mode is not None:
                shutil.copyfile(source, destination)
                os.chmod(destination, stat.S_IMODE(original_mode))
            else:
                shutil.copy2(source, destination)
        yield staged


def classify_mutant(result):
    if result.get('status') == 'PASS':
        return 'SURVIVED'
    if result.get('status') == 'FAIL':
        return 'KILLED'
    return 'INVALID'


def _observation_result(result, **extra):
    data = {'status': result['status'], 'exit_code': result['exit_code'], 'reason': result['reason'],
            'log': result['log'], 'log_sha256': result['log_sha256']}
    data.update(extra)
    return data


def measure_check(root, policy_path, policy, check_id, output, runner_sha256):
    root, policy_path, output = Path(root), Path(policy_path), Path(output)
    check = next((item for item in policy['checks'] if item['id'] == check_id), None)
    require(check is not None, f'Unknown check: {check_id}')
    require('measure' in check, f'{check_id}: measure is not configured')
    config = check['measure']
    min_kill_rate = config['min_kill_rate']
    bench = load_bench(policy_path, config)
    policy_hash = sha256_bytes(read_config(policy_path))
    require(grace_model.effective_runner_digest(Path(__file__).resolve().parent, policy_path,
                                                modules=RUNTIME_MODULES) == runner_sha256,
            'VERIFICATION_INPUT_CHANGED')
    sha = head(root)
    code_sha256 = git_tree_digest(root, sha)
    directory = output.stat()
    check_output_dir(output, directory)
    executed = []

    def input_problem():
        try:
            if head(root) != sha or not clean(root):
                return 'WORKTREE_CHANGED'
            if sha256_bytes(read_config(policy_path)) != policy_hash:
                return 'VERIFICATION_INPUT_CHANGED'
            if grace_model.effective_runner_digest(Path(__file__).resolve().parent,
                                                   policy_path) != runner_sha256:
                return 'VERIFICATION_INPUT_CHANGED'
            current = load_bench(policy_path, config)
            if current.sha256 != bench.sha256 or current.clean_sha256 != bench.clean_sha256:
                return 'VERIFICATION_INPUT_CHANGED'
            if {m.id: m.sha256 for m in current.mutants} != {m.id: m.sha256 for m in bench.mutants}:
                return 'VERIFICATION_INPUT_CHANGED'
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            return 'VERIFICATION_INPUT_CHANGED'
        return None

    with staged_copy(root, output, target=bench.target, source=bench.clean) as staged:
        clean_result, clean_stat = execute(staged, check, output, log_name='clean.log')
        executed.append((clean_result, clean_stat))
    blocked = input_problem()
    results = []
    counts = {'killed': 0, 'survived': 0, 'invalid': 0}
    observation = {'clean': _observation_result(clean_result), 'results': results,
                   'counts': counts, 'kill_rate': None}
    status, reason = 'BLOCKED', 'CLEAN_FAILED'
    if blocked is None and clean_result['status'] == 'PASS':
        for mutant in bench.mutants:
            blocked = input_problem()
            if blocked is not None:
                break
            with staged_copy(root, output, target=bench.target, source=mutant.file) as staged:
                result, log_stat = execute(staged, check, output, log_name=f'mutant-{mutant.id}.log')
            executed.append((result, log_stat))
            mutant_status = classify_mutant(result)
            results.append({'id': mutant.id, 'class': mutant.mutant_class, 'status': mutant_status,
                            'exit_code': result['exit_code'], 'reason': result['reason'],
                            'log': result['log'], 'log_sha256': result['log_sha256']})
            counts[mutant_status.lower()] += 1
            blocked = input_problem()
            if blocked is not None:
                break
        total = len(results)
        if total:
            observation['kill_rate'] = counts['killed'] / total
        if blocked is not None:
            status, reason = 'BLOCKED', blocked
        elif counts['invalid']:
            status, reason = 'BLOCKED', 'INVALID_MUTANT'
        elif observation['kill_rate'] is None or observation['kill_rate'] + 1e-12 < min_kill_rate:
            status, reason = 'FAIL', 'LOW_KILL_RATE'
        else:
            status, reason = 'PASS', None
    elif blocked is not None:
        status, reason = 'BLOCKED', blocked

    for result, log_stat in executed:
        log = output / result['log']
        try:
            intact = (log_stat is not None and not log.is_symlink() and
                      os.path.samestat(log_stat, log.lstat()) and
                      digest_file(log) == result['log_sha256'])
        except (OSError, ValueError, TypeError):
            intact = False
        if not intact:
            status, reason = 'BLOCKED', 'EVIDENCE_INTEGRITY_FAILURE'
            break
    final_problem = input_problem()
    if final_problem is not None:
        status, reason = 'BLOCKED', final_problem
    check_output_dir(output, directory)
    artifact = {
        'version': 1,
        'kind': 'measurement',
        'check': check_id,
        'sha': sha,
        'hashes': {'code_sha256': code_sha256, 'policy_sha256': policy_hash,
                   'runner_sha256': runner_sha256, 'bench_sha256': bench.sha256,
                   'clean_sha256': bench.clean_sha256,
                   'mutants': {mutant.id: mutant.sha256 for mutant in bench.mutants}},
        'observation': observation,
        'defeater': {'kind': 'measurement_replay_differs', 'check': check_id,
                     'expected_kill_rate': observation['kill_rate']},
        'min_kill_rate': min_kill_rate,
        'status': status,
        'reason': reason,
    }
    return artifact


def run_measure(root, policy_path, check_id, output):
    import verify
    return verify.run_measure(root, policy_path, check_id, output)

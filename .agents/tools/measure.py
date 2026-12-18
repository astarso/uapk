#!/usr/bin/env python3
"""Measure checker quality on a clean tree and planted mutants."""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile

from kit_common import (Finding, HEX64, check_output_dir, digest_file, execute, git, git_tree_digest, head,
                        identifier, keys, literal_path, load, nonempty, read_config, require, runner_digest,
                        RUNTIME_MODULES, sha256_bytes, strings)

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
    bench_path = _trusted_file(policy_dir / bench_rel, policy_dir)
    data, bench_hash = load(bench_path)
    keys(data, 'version target mutants', 'Bench', optional='clean')
    require(type(data['version']) is int and data['version'] == BENCH_VERSION, 'Invalid bench version')
    require(literal_path(data['target']), 'Bench target must be a literal repository path')
    clean = None
    if 'clean' in data:
        require(literal_path(data['clean']), 'Bench clean must be a literal path')
        clean = _trusted_file(bench_path.parent / data['clean'], policy_dir)
    require(isinstance(data['mutants'], list) and data['mutants'], 'Bench mutants must be a nonempty list')
    require(len(data['mutants']) <= 1024, 'Bench exceeds 1024 mutants')
    mutants = []
    seen = set()
    for item in data['mutants']:
        keys(item, 'id class file', 'Bench mutant')
        mid = item['id']
        require(identifier(mid) and mid not in seen, 'Invalid or duplicate bench mutant ID')
        require(identifier(item['class']), f'{mid}: invalid mutant class')
        require(literal_path(item['file']), f'{mid}: invalid mutant file path')
        path = _trusted_file(bench_path.parent / item['file'], policy_dir)
        mutants.append(Mutant(mid, item['class'], path, digest_file(path)))
        seen.add(mid)
    return Bench(data['target'], clean, tuple(mutants), bench_hash)


def _copy_tracked(root, staged):
    raw = git(root, 'ls-files', '-z')
    for entry in raw.split(b'\x00'):
        if not entry:
            continue
        rel = Path(os.fsdecode(entry))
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
        _copy_tracked(Path(root), staged)
        if target is not None and source is not None:
            destination = staged / target
            require(destination.parent.resolve().is_relative_to(staged.resolve()),
                    'Bench target escapes the staged copy')
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.is_symlink() or destination.exists():
                if destination.is_dir() and not destination.is_symlink():
                    raise ValueError(f'Bench target is a directory: {target}')
                destination.unlink()
            shutil.copyfile(source, destination)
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
    require(runner_digest(Path(__file__).resolve().parent, RUNTIME_MODULES) == runner_sha256,
            'VERIFICATION_INPUT_CHANGED')
    sha = head(root)
    code_sha256 = git_tree_digest(root, sha)
    directory = output.stat()
    check_output_dir(output, directory)
    executed = []

    with staged_copy(root, output, target=bench.target, source=bench.clean) as staged:
        clean_result, clean_stat = execute(staged, check, output, log_name='clean.log')
        executed.append((clean_result, clean_stat))

    observation = {'clean': _observation_result(clean_result), 'results': [],
                   'counts': {'killed': 0, 'survived': 0, 'invalid': 0}, 'kill_rate': None}
    status, reason = 'BLOCKED', 'CLEAN_FAILED'
    if clean_result['status'] == 'PASS':
        results = []
        counts = {'killed': 0, 'survived': 0, 'invalid': 0}
        for mutant in bench.mutants:
            with staged_copy(root, output, target=bench.target, source=mutant.file) as staged:
                result, log_stat = execute(staged, check, output, log_name=f'mutant-{mutant.id}.log')
            executed.append((result, log_stat))
            mutant_status = classify_mutant(result)
            results.append({'id': mutant.id, 'class': mutant.mutant_class, 'status': mutant_status,
                            'exit_code': result['exit_code'], 'reason': result['reason'],
                            'log': result['log'], 'log_sha256': result['log_sha256']})
            counts[mutant_status.lower()] += 1
        observation['results'] = results
        observation['counts'] = counts
        total = len(results)
        if total:
            kill_rate = counts['killed'] / total
            observation['kill_rate'] = kill_rate
        if counts['invalid']:
            status, reason = 'BLOCKED', 'INVALID_MUTANT'
        elif observation['kill_rate'] is None or observation['kill_rate'] + 1e-12 < min_kill_rate:
            status, reason = 'FAIL', 'LOW_KILL_RATE'
        else:
            status, reason = 'PASS', None

    for result, log_stat in executed:
        log = output / result['log']
        try:
            intact = (not log.is_symlink() and os.path.samestat(log_stat, log.lstat()) and
                      digest_file(log) == result['log_sha256'])
        except (OSError, ValueError):
            intact = False
        if not intact:
            status, reason = 'BLOCKED', 'EVIDENCE_INTEGRITY_FAILURE'
            break
    check_output_dir(output, directory)
    if (sha256_bytes(read_config(policy_path)) != policy_hash or
            runner_digest(Path(__file__).resolve().parent, RUNTIME_MODULES) != runner_sha256):
        raise RuntimeError('VERIFICATION_INPUT_CHANGED')
    artifact = {
        'version': 1,
        'kind': 'measurement',
        'check': check_id,
        'sha': sha,
        'hashes': {'code_sha256': code_sha256, 'policy_sha256': policy_hash,
                   'runner_sha256': runner_sha256, 'bench_sha256': bench.sha256,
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

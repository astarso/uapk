#!/usr/bin/env python3
"""Re-run checks recorded in evidence and verify consistency."""
import json
import os
from pathlib import Path
import subprocess

from kit_common import (Finding, RUNTIME_MODULES, SHA, check_output_dir, clean, digest_file, execute, git,
                        git_blob_raw, git_tree_digest, head, load, read_config, require,
                        sha256_bytes, utc)

# Replay validates artifact shapes before touching checks; malformed input is blocked, never a crash.
import evidence
import grace_model
import playbooks

REPLAY_VERSION = 1
_UNSET = object()


def replay_evidence(root, policy_path, evidence_path, output, runner_sha256, *,
                    policy=None, policy_hash=None, catalog=None, target=None, grace=_UNSET):
    root, policy_path, evidence_path, output = map(Path, (root, policy_path, evidence_path, output))
    require(output.is_dir(), f'Expected an existing output directory: {output}')
    directory = output.stat()
    if policy is None or policy_hash is None or catalog is None or target is None:
        import verify
        policy, policy_hash = load(policy_path)
        verify.validate(policy)
        catalog = playbooks.validate_playbook_dir(policy_path.parent / 'playbooks')
        target = head(root)
        require(SHA.fullmatch(target), 'Invalid HEAD')
    if grace is _UNSET or (grace is None and grace_model.is_grace_enabled(policy_path)):
        grace = grace_model.load_trusted_model(policy_path)
    checks = {item['id']: item for item in policy['checks']}
    starts = utc()
    report = {'version': REPLAY_VERSION, 'kind': 'replay-report', 'scope': 'replay-consistency',
              'sha': target, 'base': None, 'policy_sha256': policy_hash, 'runner_sha256': runner_sha256,
              'evidence_sha256': None, 'playbook': None, 'started_at': starts,
              'status': 'BLOCKED', 'reason': None, 'findings': [], 'records': [], 'finished_at': None}
    findings = []
    artifact = None
    evidence_hash = None
    try:
        artifact, evidence_hash = load(evidence_path)
    except (OSError, ValueError) as exc:
        findings.append(Finding('EVIDENCE_INVALID', f'Cannot load evidence: {exc}'))
    report['evidence_sha256'] = evidence_hash

    def clean_worktree():
        try:
            return head(root) == target and clean(root)
        except (OSError, ValueError, subprocess.SubprocessError):
            return False

    loaded_playbook = None
    forbidden = evidence.find_acceptance_keys(artifact)
    if forbidden is not None:
        findings.append(forbidden)
    schema = evidence.validate_run_evidence(artifact)
    findings.extend(schema)
    if forbidden is None and not schema and isinstance(artifact, dict):
        playbook_ref = artifact['playbook']
        loaded_playbook = catalog.get(playbook_ref['id'])
        report['playbook'] = {'id': playbook_ref['id'], 'sha256': playbook_ref['sha256']}
        report['base'] = artifact['base']
        if loaded_playbook is None:
            findings.append(Finding('EVIDENCE_INVALID',
                                    f"Evidence references an unknown playbook: {playbook_ref['id']}",
                                    {'playbook': playbook_ref['id']}))
        try:
            resolved = git(root, 'rev-parse', '--verify', artifact['base'] + '^{commit}').decode().strip()
            if resolved != artifact['base']:
                raise ValueError('base commit mismatch')
            git(root, 'merge-base', '--is-ancestor', artifact['base'], target)
        except (OSError, subprocess.SubprocessError, ValueError):
            findings.append(Finding('EVIDENCE_INVALID', 'Evidence base is not an ancestor commit',
                                    {'base': artifact['base']}))
        if not clean_worktree():
            findings.append(Finding('DIRTY_WORKTREE', 'Worktree must be clean for replay'))
        if loaded_playbook is not None and clean_worktree() and not findings:
            invalid_excluded = []
            for path in artifact['excluded_paths']:
                raw = git_blob_raw(root, target, path)
                if raw is None or evidence.validate_evidence_blob(raw) is None:
                    invalid_excluded.append(path)
            if invalid_excluded:
                findings.append(Finding('EVIDENCE_INVALID',
                                        'Evidence excluded_paths must reference evidence artifacts',
                                        {'paths': invalid_excluded}))
            else:
                code_sha256 = git_tree_digest(root, target, artifact['excluded_paths'])
                current = {
                    'sha': target,
                    'base': artifact.get('base'),
                    'task': artifact.get('task'),
                    'code_sha256': code_sha256,
                    'policy_sha256': policy_hash,
                    'runner_sha256': runner_sha256,
                    'playbook_id': loaded_playbook.id,
                    'playbook_sha256': loaded_playbook.sha256,
                }
                drift = evidence.drift_findings(artifact, policy, current, None)
                findings.extend(drift)
                report['hashes'] = {'code_sha256': code_sha256, 'policy_sha256': policy_hash,
                                    'runner_sha256': runner_sha256}
    if grace is not None and not findings and clean_worktree():
        grace_findings, _, _ = grace_model.check_static(root, policy, grace)
        findings.extend(grace_findings)
    if grace is not None and isinstance(artifact, dict) and \
            isinstance(artifact.get('records'), list) and not findings:
        recorded_checks = {record.get('check') for record in artifact['records']
                           if isinstance(record, dict)}
        required_checks = {scenario.check for scenario in grace.scenarios.values()}
        missing = sorted(required_checks - recorded_checks)
        if missing:
            findings.append(Finding('EVIDENCE_INVALID',
                                    'Evidence omits scenario-bound GRACE check(s): ' +
                                    ', '.join(missing), {'checks': missing}))

    executed = {}
    run_checks = isinstance(artifact, dict) and loaded_playbook is not None and not findings
    if run_checks:
        order = []
        for record in artifact['records']:
            if record['check'] not in order:
                order.append(record['check'])
        playbook_file = policy_path.parent / 'playbooks' / f'{loaded_playbook.id}.json'
        for check_id in order:
            if not clean_worktree():
                report['reason'] = 'WORKTREE_CHANGED'
                break
            check_output_dir(output, directory)
            result, log_stat = execute(root, checks[check_id], output, log_name=f'replay-{check_id}.log')
            executed[check_id] = (result, log_stat)
            check_output_dir(output, directory)
            try:
                policy_same = sha256_bytes(read_config(policy_path)) == policy_hash
            except (OSError, ValueError):
                policy_same = False
            try:
                playbook_same = sha256_bytes(read_config(playbook_file)) == loaded_playbook.sha256
            except (OSError, ValueError):
                playbook_same = False
            try:
                runner_same = (grace_model.effective_runner_digest(
                    Path(__file__).resolve().parent, policy_path) == runner_sha256)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                runner_same = False
            if (not policy_same or not runner_same or not playbook_same):
                report['reason'] = 'VERIFICATION_INPUT_CHANGED'
                break
            if not clean_worktree():
                report['reason'] = 'WORKTREE_CHANGED'
                break
        check_output_dir(output, directory)
        for check_id, (result, log_stat) in executed.items():
            log = output / result['log']
            try:
                intact = (log_stat is not None and not log.is_symlink() and
                          os.path.samestat(log_stat, log.lstat()) and
                          digest_file(log) == result['log_sha256'])
            except (OSError, ValueError):
                intact = False
            if not intact:
                report['reason'] = 'EVIDENCE_INTEGRITY_FAILURE'
                break
        try:
            if sha256_bytes(read_config(evidence_path)) != evidence_hash:
                report['reason'] = 'EVIDENCE_INTEGRITY_FAILURE'
        except (OSError, ValueError):
            report['reason'] = 'EVIDENCE_INTEGRITY_FAILURE'
        if grace is not None and report['reason'] is None:
            scenario_findings = []
            for check_id, (result, _log_stat) in executed.items():
                scenario_findings.extend(grace_model.validate_scenario_result(
                    grace, check_id, output, result))
            findings.extend(scenario_findings)

    if isinstance(artifact, dict) and isinstance(artifact.get('records'), list):
        mismatch_findings = []
        for record in artifact['records']:
            if not isinstance(record, dict):
                continue
            check_id = record.get('check')
            if not isinstance(check_id, str):
                continue
            expected = {'status': record.get('status'), 'exit_code': record.get('exit_code')}
            info = executed.get(check_id)
            if info is None:
                entry = {'requirement': record.get('requirement'), 'check': check_id,
                         'expected': expected, 'actual': None, 'match': False,
                         'log': None, 'log_sha256': None}
            else:
                result = info[0]
                actual = {'status': result['status'], 'exit_code': result['exit_code']}
                match = actual == expected
                entry = {'requirement': record.get('requirement'), 'check': check_id,
                         'expected': expected, 'actual': actual, 'match': match,
                         'log': result['log'], 'log_sha256': result['log_sha256']}
                if not match and report['reason'] is None:
                    mismatch_findings.append(Finding(
                        'REPLAY_MISMATCH',
                        f'Replay of check {check_id} differs from the recorded observation',
                        {'requirement': record.get('requirement'), 'check': check_id,
                         'expected': expected, 'actual': actual}))
            report['records'].append(entry)
        findings.extend(mismatch_findings)

    report['findings'] = [item.as_dict() for item in findings]
    if report['reason'] is None:
        if findings:
            report['status'] = 'BLOCKED'
            report['reason'] = findings[0].code
        elif executed or artifact is not None:
            report['status'] = 'PASS'
    report['finished_at'] = utc()
    check_output_dir(output, directory)
    with (output / 'report.json').open('x', encoding='utf-8', errors='backslashreplace') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write('\n')
    return report


def run_replay(root, policy_path, evidence_path, output):
    import verify
    return verify.run_replay(root, policy_path, evidence_path, output)

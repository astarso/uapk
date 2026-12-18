#!/usr/bin/env python3
"""Evidence, measurement, and review artifact schemas and drift checks."""
from kit_common import Finding, HEX64, SHA, identifier, nonempty

EVIDENCE_VERSION = 1
MEASUREMENT_VERSION = 1
REVIEW_VERSION = 1
FORBIDDEN_KEYS = frozenset({'acceptance', 'accepted'})
HASH_KEYS = ('sha', 'base', 'code_sha256', 'policy_sha256', 'runner_sha256', 'playbook_sha256')


def find_acceptance_keys(value, path='$'):
    if isinstance(value, dict):
        for key, item in value.items():
            here = f'{path}.{key}'
            if isinstance(key, str) and key.lower() in FORBIDDEN_KEYS:
                return Finding('SELF_ACCEPTANCE_FORBIDDEN',
                               f'Agent-controlled input must not declare acceptance: {here}',
                               {'path': here})
            found = find_acceptance_keys(item, here)
            if found:
                return found
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found = find_acceptance_keys(item, f'{path}[{index}]')
            if found:
                return found
    return None


def structural_defeater(check_id, status, exit_code):
    return {'kind': 'replay_differs', 'check': check_id,
            'expected_status': status, 'expected_exit_code': exit_code}


def build_record(requirement, check, result, hashes):
    return {
        'requirement': requirement,
        'check': check['id'],
        'evidence_kind': check['evidence_kind'],
        'status': result['status'],
        'exit_code': result['exit_code'],
        'reason': result['reason'],
        'observation': {
            'argv': result['argv'],
            'cwd': result['cwd'],
            'status': result['status'],
            'exit_code': result['exit_code'],
            'duration_seconds': result['duration_seconds'],
            'log': result['log'],
            'log_sha256': result['log_sha256'],
        },
        'defeater': structural_defeater(check['id'], result['status'], result['exit_code']),
        'hashes': {key: hashes[key] for key in HASH_KEYS},
    }


def build_run_evidence(task, playbook, base, sha, hashes, records, measurements):
    return {
        'version': EVIDENCE_VERSION,
        'kind': 'run-evidence',
        'task': task,
        'playbook': {'id': playbook.id, 'sha256': playbook.sha256},
        'base': base,
        'sha': sha,
        'hashes': {key: hashes[key] for key in ('code_sha256', 'policy_sha256', 'runner_sha256')},
        'records': list(records),
        'measurements': list(measurements),
    }


def _valid_observation(value):
    if not isinstance(value, dict) or set(value) != {'argv', 'cwd', 'status', 'exit_code',
                                                      'duration_seconds', 'log', 'log_sha256'}:
        return False
    return (isinstance(value['argv'], list) and all(nonempty(x) for x in value['argv']) and
            nonempty(value['cwd']) and value['status'] in ('PASS', 'FAIL', 'BLOCKED') and
            (value['exit_code'] is None or type(value['exit_code']) is int) and
            type(value['duration_seconds']) in (int, float) and value['duration_seconds'] >= 0 and
            nonempty(value['log']) and isinstance(value['log_sha256'], str) and
            HEX64.fullmatch(value['log_sha256']) is not None)


def _valid_defeater(value, check_id, status, exit_code):
    return (isinstance(value, dict) and set(value) == {'kind', 'check', 'expected_status', 'expected_exit_code'} and
            value['kind'] == 'replay_differs' and value['check'] == check_id and
            value['expected_status'] == status and value['expected_exit_code'] == exit_code)


def validate_run_evidence(data):
    findings = []
    if not isinstance(data, dict):
        return [Finding('EVIDENCE_INVALID', 'Evidence must be a JSON object')]
    if data.get('version') != EVIDENCE_VERSION or data.get('kind') != 'run-evidence':
        findings.append(Finding('EVIDENCE_INVALID', 'Unsupported evidence version or kind'))
    if not identifier(data.get('task')):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence task'))
    playbook = data.get('playbook')
    if not (isinstance(playbook, dict) and set(playbook) == {'id', 'sha256'} and identifier(playbook['id'])
            and isinstance(playbook['sha256'], str) and HEX64.fullmatch(playbook['sha256'])):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence playbook binding'))
    for field in ('base', 'sha'):
        if not (isinstance(data.get(field), str) and SHA.fullmatch(data[field])):
            findings.append(Finding('EVIDENCE_INVALID', f'Invalid evidence {field}'))
    hashes = data.get('hashes')
    if not (isinstance(hashes, dict) and set(hashes) == {'code_sha256', 'policy_sha256', 'runner_sha256'}
            and all(isinstance(v, str) and HEX64.fullmatch(v) for v in hashes.values())):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence hashes'))
    records = data.get('records')
    if not isinstance(records, list):
        return findings + [Finding('EVIDENCE_INVALID', 'Evidence records must be a list')]
    for index, record in enumerate(records):
        where = {'record': index}
        if not isinstance(record, dict):
            findings.append(Finding('EVIDENCE_INVALID', 'Evidence record must be an object', where))
            continue
        if 'observation' not in record:
            findings.append(Finding('MISSING_OBSERVATION', 'Evidence record is missing observation', where))
        if 'defeater' not in record:
            findings.append(Finding('MISSING_DEFEATER', 'Evidence record is missing defeater', where))
        required = {'requirement', 'check', 'evidence_kind', 'status', 'exit_code', 'reason',
                    'observation', 'defeater', 'hashes'}
        if not required <= set(record):
            findings.append(Finding('EVIDENCE_INVALID', 'Evidence record has missing fields', where))
            continue
        if not (identifier(record['requirement']) and identifier(record['check'])
                and identifier(record['evidence_kind'])):
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence record identifiers', where))
        if record['status'] not in ('PASS', 'FAIL', 'BLOCKED'):
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence record status', where))
        if 'observation' in record and not _valid_observation(record['observation']):
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence observation', where))
        if 'defeater' in record and not _valid_defeater(record['defeater'], record['check'],
                                                        record['status'], record['exit_code']):
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid structural defeater', where))
        record_hashes = record['hashes']
        if not (isinstance(record_hashes, dict) and set(record_hashes) == set(HASH_KEYS)
                and all(isinstance(v, str) and (HEX64.fullmatch(v) or SHA.fullmatch(v))
                        for v in record_hashes.values())):
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence record hashes', where))
            continue
        if isinstance(data.get('sha'), str) and isinstance(data.get('base'), str) and isinstance(hashes, dict):
            expected = {'sha': data['sha'], 'base': data['base'],
                        'code_sha256': hashes.get('code_sha256'), 'policy_sha256': hashes.get('policy_sha256'),
                        'runner_sha256': hashes.get('runner_sha256'),
                        'playbook_sha256': playbook.get('sha256') if isinstance(playbook, dict) else None}
            if any(record_hashes[key] != value for key, value in expected.items()):
                findings.append(Finding('EVIDENCE_INVALID',
                                        'Evidence record hashes do not match the artifact subject', where))
    if not isinstance(data.get('measurements'), list):
        findings.append(Finding('EVIDENCE_INVALID', 'Evidence measurements must be a list'))
    return findings


def hashes_equal(hashes, current, keys):
    return [key for key in keys if hashes.get(key) != current.get(key)]


def drift_findings(artifact, policy, current_hashes, ancestor_predicate=None):
    findings = []
    requirements = {item['id']: item for item in policy['requirements']}
    checks = {item['id']: item for item in policy['checks']}
    for index, record in enumerate(artifact.get('records', [])):
        where = {'record': index, 'requirement': record.get('requirement'), 'check': record.get('check')}
        rid, cid = record.get('requirement'), record.get('check')
        check = checks.get(cid)
        if rid not in requirements or check is None or rid not in check['requirements']:
            findings.append(Finding('ORPHANED_EVIDENCE',
                                    'Evidence record references an unknown or unlinked requirement or check', where))
            continue
        if record.get('evidence_kind') != check['evidence_kind']:
            findings.append(Finding('EVIDENCE_INVALID',
                                    'Evidence record kind does not match the policy check kind', where))
    if ancestor_predicate is not None and ancestor_predicate(artifact):
        return findings
    mismatched = []
    if artifact.get('sha') != current_hashes.get('sha'):
        mismatched.append('sha')
    if artifact.get('base') != current_hashes.get('base'):
        mismatched.append('base')
    if artifact.get('task') != current_hashes.get('task'):
        mismatched.append('task')
    artifact_hashes = artifact.get('hashes', {})
    for key in ('code_sha256', 'policy_sha256', 'runner_sha256'):
        if artifact_hashes.get(key) != current_hashes.get(key):
            mismatched.append(key)
    artifact_playbook = artifact.get('playbook', {})
    if artifact_playbook.get('id') != current_hashes.get('playbook_id'):
        mismatched.append('playbook_id')
    if artifact_playbook.get('sha256') != current_hashes.get('playbook_sha256'):
        mismatched.append('playbook_sha256')
    if mismatched:
        findings.append(Finding('STALE_EVIDENCE',
                                'Evidence does not match the current verification subject: ' + ', '.join(mismatched),
                                {'mismatched': mismatched, 'artifact_sha': artifact.get('sha')}))
    return findings


def coverage_findings(policy, fresh_records, profile):
    if profile != 'full':
        return []
    passed = {record.get('requirement') for record in fresh_records if record.get('status') == 'PASS'}
    findings = []
    for item in policy['requirements']:
        if item['method'] == 'machine' and item['id'] not in passed:
            findings.append(Finding('UNPROVED_REQUIREMENT',
                                    f"Machine requirement {item['id']} has no fresh passing evidence",
                                    {'requirement': item['id']}))
    return findings

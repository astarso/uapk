#!/usr/bin/env python3
"""Evidence, measurement, and review artifact schemas and drift checks."""
import json
import math

from kit_common import DEVICE, Finding, HEX64, SHA, identifier, keys, literal_path, nonempty, unique_pairs

EVIDENCE_VERSION = 1
MEASUREMENT_VERSION = 1
REVIEW_VERSION = 1
FORBIDDEN_KEYS = frozenset({'acceptance', 'accepted'})
HASH_KEYS = ('sha', 'base', 'code_sha256', 'policy_sha256', 'runner_sha256', 'playbook_sha256')
REPORT_KEYS = ('version scope profile sha base code_sha256 policy_sha256 runner_sha256 playbook task '
               'excluded_paths started_at status reason findings checks manual_requirements '
               'protected_changes integration_authorized evidence_sha256 finished_at')
EVIDENCE_KINDS_ALLOWED = frozenset({'regression', 'acceptance', 'behavior_pin', 'equivalence', 'general'})
MEASUREMENT_BLOCKED_REASONS = frozenset({
    'CLEAN_FAILED', 'INVALID_MUTANT', 'EVIDENCE_INTEGRITY_FAILURE',
    'WORKTREE_CHANGED', 'VERIFICATION_INPUT_CHANGED',
})


def _is_int(value):
    return type(value) is int


def _is_number(value):
    if type(value) is int:
        return True
    if type(value) is float:
        return math.isfinite(value)
    return False


def _valid_hash(value, length=64):
    return isinstance(value, str) and len(value) == length and \
        (HEX64.fullmatch(value) if length == 64 else SHA.fullmatch(value)) is not None


def _valid_commit_sha(value):
    return isinstance(value, str) and len(value) in (40, 64) and SHA.fullmatch(value) is not None


def find_acceptance_keys(value, path='$'):
    stack = []

    def push(container, segment):
        if isinstance(container, dict):
            stack.append(('dict', iter(container.items()), segment))
        elif isinstance(container, list):
            stack.append(('list', enumerate(container), segment))

    if not isinstance(value, (dict, list)):
        return None
    push(value, None)

    def current_path(extra=None):
        chunks = [path]
        for _kind, _iterator, segment in stack[1:]:
            chunks.append(f'.{segment[1]}' if segment[0] == 'dict' else f'[{segment[1]}]')
        if extra is not None:
            chunks.append(extra)
        return ''.join(chunks)

    while stack:
        kind, iterator, _segment = stack[-1]
        try:
            item = next(iterator)
        except StopIteration:
            stack.pop()
            continue
        if kind == 'dict':
            key, child = item
            if isinstance(key, str) and key.lower() in FORBIDDEN_KEYS:
                child_path = current_path(f'.{key}')
                return Finding('SELF_ACCEPTANCE_FORBIDDEN',
                               f'Agent-controlled input must not declare acceptance: {child_path}',
                               {'path': child_path})
        else:
            index, child = item
        if isinstance(child, (dict, list)):
            segment = ('dict', key) if kind == 'dict' else ('list', index)
            push(child, segment)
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


def build_run_evidence(task, playbook, base, sha, hashes, records, measurements, excluded_paths=()):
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
        'excluded_paths': list(excluded_paths),
    }


def _valid_observation(value):
    if not isinstance(value, dict) or set(value) != {'argv', 'cwd', 'status', 'exit_code',
                                                      'duration_seconds', 'log', 'log_sha256'}:
        return False
    status = value['status']
    exit_code = value['exit_code']
    if status not in ('PASS', 'FAIL', 'BLOCKED'):
        return False
    if status == 'PASS':
        if not (_is_int(exit_code) and exit_code == 0):
            return False
    elif status == 'FAIL':
        if not (_is_int(exit_code) and exit_code != 0):
            return False
    elif exit_code is not None:
        return False
    return (isinstance(value['argv'], list) and bool(value['argv']) and all(nonempty(x) for x in value['argv']) and
            nonempty(value['cwd']) and _is_number(value['duration_seconds']) and
            0 <= value['duration_seconds'] <= 172800 and nonempty(value['log']) and
            _valid_hash(value['log_sha256']))


def _valid_defeater(value, check_id, status, exit_code):
    return (isinstance(value, dict) and set(value) == {'kind', 'check', 'expected_status', 'expected_exit_code'} and
            value['kind'] == 'replay_differs' and value['check'] == check_id and
            value['expected_status'] == status and
            type(value['expected_exit_code']) in (int, type(None)) and
            value['expected_exit_code'] == exit_code)


def _valid_measurement_ref(value):
    if not isinstance(value, dict) or set(value) != {'check', 'artifact_sha256', 'status',
                                                      'min_kill_rate', 'kill_rate'}:
        return False
    rate = value['min_kill_rate']
    kill_rate = value['kill_rate']
    return (identifier(value['check']) and _valid_hash(value['artifact_sha256']) and
            value['status'] in ('PASS', 'FAIL', 'BLOCKED') and
            _is_number(rate) and 0 < rate <= 1 and
            (kill_rate is None or (_is_number(kill_rate) and 0 <= kill_rate <= 1)))


def validate_run_evidence(data):
    findings = []
    if not isinstance(data, dict):
        return [Finding('EVIDENCE_INVALID', 'Evidence must be a JSON object')]
    expected = {'version', 'kind', 'task', 'playbook', 'base', 'sha', 'hashes', 'records',
                'measurements', 'excluded_paths'}
    if set(data) != expected:
        return [Finding('EVIDENCE_INVALID', 'Evidence: unexpected set of fields')]
    if not (_is_int(data['version']) and data['version'] == EVIDENCE_VERSION) or data['kind'] != 'run-evidence':
        findings.append(Finding('EVIDENCE_INVALID', 'Unsupported evidence version or kind'))
    if not identifier(data['task']):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence task'))
    playbook = data['playbook']
    if not (isinstance(playbook, dict) and set(playbook) == {'id', 'sha256'} and identifier(playbook['id'])
            and _valid_hash(playbook['sha256'])):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence playbook binding'))
    for field in ('base', 'sha'):
        if not _valid_commit_sha(data[field]):
            findings.append(Finding('EVIDENCE_INVALID', f'Invalid evidence {field}'))
    hashes = data['hashes']
    if not (isinstance(hashes, dict) and set(hashes) == {'code_sha256', 'policy_sha256', 'runner_sha256'}
            and all(_valid_hash(hashes.get(key)) for key in ('code_sha256', 'policy_sha256', 'runner_sha256'))):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence hashes'))
    excluded = data['excluded_paths']
    if not (isinstance(excluded, list) and all(isinstance(x, str) and literal_path(x) for x in excluded)
            and len(set(excluded)) == len(excluded)):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence excluded_paths'))
    measurements = data['measurements']
    if not isinstance(measurements, list):
        findings.append(Finding('EVIDENCE_INVALID', 'Evidence measurements must be a list'))
    else:
        for index, item in enumerate(measurements):
            if not _valid_measurement_ref(item):
                findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence measurement reference',
                                        {'measurement': index}))
    records = data['records']
    if not isinstance(records, list) or not records:
        return findings + [Finding('EVIDENCE_INVALID', 'Evidence records must be a nonempty list')]
    required = {'requirement', 'check', 'evidence_kind', 'status', 'exit_code', 'reason',
                'observation', 'defeater', 'hashes'}
    seen = set()
    for index, record in enumerate(records):
        where = {'record': index}
        if not isinstance(record, dict):
            findings.append(Finding('EVIDENCE_INVALID', 'Evidence record must be an object', where))
            continue
        if 'observation' not in record:
            findings.append(Finding('MISSING_OBSERVATION', 'Evidence record is missing observation', where))
        if 'defeater' not in record:
            findings.append(Finding('MISSING_DEFEATER', 'Evidence record is missing defeater', where))
        if not required <= set(record):
            findings.append(Finding('EVIDENCE_INVALID', 'Evidence record has missing fields', where))
            continue
        if set(record) != required:
            findings.append(Finding('EVIDENCE_INVALID', 'Evidence record has unexpected fields', where))
            continue
        if not (identifier(record['requirement']) and identifier(record['check'])
                and isinstance(record['evidence_kind'], str)
                and record['evidence_kind'] in EVIDENCE_KINDS_ALLOWED):
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence record identifiers', where))
        if record['status'] not in ('PASS', 'FAIL', 'BLOCKED'):
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence record status', where))
        if not (record['exit_code'] is None or _is_int(record['exit_code'])):
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence record exit_code', where))
        reason = record['reason']
        if not (reason is None or nonempty(reason)):
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence record reason', where))
        if record['status'] == 'BLOCKED' and not nonempty(reason):
            findings.append(Finding('EVIDENCE_INVALID', 'BLOCKED record requires a reason', where))
        if record['status'] == 'PASS' and reason is not None:
            findings.append(Finding('EVIDENCE_INVALID', 'PASS record must not have a reason', where))
        if 'observation' in record:
            observation = record['observation']
            if not _valid_observation(observation):
                findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence observation', where))
            elif (observation['status'] != record['status'] or
                  observation['exit_code'] != record['exit_code']):
                findings.append(Finding('EVIDENCE_INVALID',
                                        'Evidence observation contradicts record status or exit code', where))
        if 'defeater' in record and not _valid_defeater(record['defeater'], record['check'],
                                                        record['status'], record['exit_code']):
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid structural defeater', where))
        record_hashes = record['hashes']
        if not (isinstance(record_hashes, dict) and set(record_hashes) == set(HASH_KEYS)
                and all(_valid_commit_sha(record_hashes.get(key)) if key in ('sha', 'base')
                        else _valid_hash(record_hashes.get(key)) for key in HASH_KEYS)):
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid evidence record hashes', where))
        elif isinstance(data['sha'], str) and isinstance(data['base'], str) and isinstance(hashes, dict):
            expected_hashes = {'sha': data['sha'], 'base': data['base'],
                               'code_sha256': hashes.get('code_sha256'),
                               'policy_sha256': hashes.get('policy_sha256'),
                               'runner_sha256': hashes.get('runner_sha256'),
                               'playbook_sha256': playbook.get('sha256') if isinstance(playbook, dict) else None}
            if any(record_hashes[key] != value for key, value in expected_hashes.items()):
                findings.append(Finding('EVIDENCE_INVALID',
                                        'Evidence record hashes do not match the artifact subject', where))
        if identifier(record['requirement']) and identifier(record['check']):
            pair = (record['requirement'], record['check'])
            if pair in seen:
                findings.append(Finding('EVIDENCE_INVALID', 'Duplicate evidence record', where))
            seen.add(pair)
    return findings


def validate_report_structure(report):
    findings = []
    if not isinstance(report, dict):
        return [Finding('REPORT_INVALID', 'Report must be a JSON object')]
    forbidden = find_acceptance_keys(report)
    if forbidden is not None:
        return [Finding('SELF_ACCEPTANCE_FORBIDDEN', forbidden.message, forbidden.where)]
    try:
        keys(report, REPORT_KEYS, 'Report')
    except ValueError as exc:
        return [Finding('REPORT_INVALID', str(exc))]
    if type(report['version']) is not int or report['version'] != 2:
        findings.append(Finding('REPORT_INVALID', 'Unsupported report version'))
    if report['scope'] != 'machine-checks-only':
        findings.append(Finding('REPORT_INVALID', 'Unsupported report scope'))
    if report['profile'] not in ('fast', 'full'):
        findings.append(Finding('REPORT_INVALID', 'Invalid report profile'))
    if not _valid_commit_sha(report['sha']):
        findings.append(Finding('REPORT_INVALID', 'Invalid report sha'))
    if report['base'] is not None and not _valid_commit_sha(report['base']):
        findings.append(Finding('REPORT_INVALID', 'Invalid report base'))
    for field in ('code_sha256', 'policy_sha256', 'runner_sha256'):
        if not _valid_hash(report[field]):
            findings.append(Finding('REPORT_INVALID', f'Invalid report {field}'))
    if report['evidence_sha256'] is not None and not _valid_hash(report['evidence_sha256']):
        findings.append(Finding('REPORT_INVALID', 'Invalid report evidence_sha256'))
    playbook = report['playbook']
    if not (isinstance(playbook, dict) and set(playbook) == {'id', 'sha256'} and
            identifier(playbook['id']) and _valid_hash(playbook['sha256'])):
        findings.append(Finding('REPORT_INVALID', 'Invalid report playbook binding'))
    if not identifier(report['task']):
        findings.append(Finding('REPORT_INVALID', 'Invalid report task'))
    excluded = report['excluded_paths']
    if not (isinstance(excluded, list) and all(isinstance(value, str) and literal_path(value)
                                              for value in excluded) and
            len(set(excluded)) == len(excluded)):
        findings.append(Finding('REPORT_INVALID', 'Invalid report excluded_paths'))
    for field in ('started_at', 'finished_at'):
        if not nonempty(report[field]):
            findings.append(Finding('REPORT_INVALID', f'Invalid report {field}'))
    status = report['status']
    reason = report['reason']
    if status not in ('PASS', 'FAIL', 'BLOCKED'):
        findings.append(Finding('REPORT_INVALID', 'Invalid report status'))
    if not (reason is None or nonempty(reason)):
        findings.append(Finding('REPORT_INVALID', 'Invalid report reason'))
    if status == 'BLOCKED' and not nonempty(reason):
        findings.append(Finding('REPORT_INVALID', 'BLOCKED report requires a reason'))
    if status == 'PASS':
        if reason is not None:
            findings.append(Finding('REPORT_INVALID', 'PASS report must not have a reason'))
        if not _valid_commit_sha(report['base']):
            findings.append(Finding('REPORT_INVALID', 'PASS report requires a valid base'))
        if not _valid_hash(report['evidence_sha256']):
            findings.append(Finding('REPORT_INVALID', 'PASS report requires evidence_sha256'))
    findings_list = report['findings']
    if not isinstance(findings_list, list):
        findings.append(Finding('REPORT_INVALID', 'Report findings must be a list'))
    else:
        for index, item in enumerate(findings_list):
            if not (isinstance(item, dict) and set(item) == {'code', 'message', 'where'} and
                    nonempty(item['code']) and nonempty(item['message']) and
                    isinstance(item['where'], dict)):
                findings.append(Finding('REPORT_INVALID', 'Invalid report finding',
                                        {'finding': index}))
        if status == 'PASS' and findings_list:
            findings.append(Finding('REPORT_INVALID', 'PASS report must not contain findings'))
    checks = report['checks']
    full_check_fields = ('id status exit_code reason argv cwd requirements duration_seconds '
                         'log log_sha256')
    if not isinstance(checks, list):
        findings.append(Finding('REPORT_INVALID', 'Report checks must be a list'))
    elif status == 'PASS':
        if not checks:
            findings.append(Finding('REPORT_INVALID', 'PASS report checks must be nonempty'))
        seen_lower = set()
        passed = 0
        for index, item in enumerate(checks):
            if not isinstance(item, dict):
                findings.append(Finding('REPORT_INVALID', 'PASS report check is not an object',
                                        {'check': index}))
                break
            cid = item.get('id')
            check_status = item.get('status')
            if not identifier(cid) or DEVICE.match(cid):
                findings.append(Finding('REPORT_INVALID', 'Invalid report check ID',
                                        {'check': index}))
                break
            if cid.lower() in seen_lower:
                findings.append(Finding('REPORT_INVALID', 'Duplicate report check ID',
                                        {'check': cid}))
                break
            seen_lower.add(cid.lower())
            if check_status == 'NOT_RUN':
                valid_not_run = (report['profile'] == 'fast' and
                                 set(item) == {'id', 'status', 'reason', 'exit_code'} and
                                 item.get('exit_code') is None and nonempty(item.get('reason')))
                if not valid_not_run:
                    findings.append(Finding('REPORT_INVALID', 'Invalid NOT_RUN report check',
                                            {'check': index}))
                    break
                continue
            try:
                keys(item, full_check_fields, 'Report check')
            except ValueError as exc:
                findings.append(Finding('REPORT_INVALID', str(exc), {'check': index}))
                break
            requirements = item['requirements']
            valid = (check_status == 'PASS' and _is_int(item['exit_code']) and
                     item['exit_code'] == 0 and item['reason'] is None and
                     isinstance(item['argv'], list) and bool(item['argv']) and
                     all(nonempty(value) for value in item['argv']) and
                     (item['cwd'] == '.' or literal_path(item['cwd'])) and
                     isinstance(requirements, list) and bool(requirements) and
                     all(identifier(value) for value in requirements) and
                     len(set(requirements)) == len(requirements) and
                     _is_number(item['duration_seconds']) and
                     0 <= item['duration_seconds'] <= 172800 and
                     item['log'] == f'{cid}.log' and _valid_hash(item['log_sha256']))
            if not valid:
                findings.append(Finding('REPORT_INVALID', 'PASS report check is not a clean PASS',
                                        {'check': index}))
                break
            passed += 1
        if passed == 0:
            findings.append(Finding('REPORT_INVALID', 'PASS report must include a passing check'))
    else:
        seen_lower = set()
        for index, item in enumerate(checks):
            if not isinstance(item, dict):
                findings.append(Finding('REPORT_INVALID', 'Invalid report check',
                                        {'check': index}))
                continue
            cid = item.get('id')
            check_status = item.get('status')
            if not identifier(cid) or DEVICE.match(cid):
                findings.append(Finding('REPORT_INVALID', 'Invalid report check ID',
                                        {'check': index}))
                continue
            if cid.lower() in seen_lower:
                findings.append(Finding('REPORT_INVALID', 'Duplicate report check ID',
                                        {'check': cid}))
                continue
            seen_lower.add(cid.lower())
            if check_status == 'NOT_RUN':
                valid = (set(item) == {'id', 'status', 'reason', 'exit_code'} and
                         item.get('exit_code') is None and nonempty(item.get('reason')))
            else:
                try:
                    keys(item, full_check_fields, 'Report check', optional='evidence_integrity')
                except ValueError:
                    valid = False
                else:
                    integrity = item.get('evidence_integrity')
                    integrity_ok = integrity is None or integrity == 'FAIL'
                    if not integrity_ok or not (check_status in ('PASS', 'FAIL', 'BLOCKED')):
                        valid = False
                    else:
                        code = item.get('exit_code')
                        reason_ok = item.get('reason') is None or nonempty(item.get('reason'))
                        if check_status == 'PASS':
                            state_ok = _is_int(code) and code == 0 and item['reason'] is None
                        elif check_status == 'FAIL':
                            state_ok = _is_int(code) and code != 0 and reason_ok
                        else:
                            state_ok = code is None and nonempty(item.get('reason'))
                        reqs = item.get('requirements')
                        valid = (state_ok and isinstance(item.get('argv'), list) and
                                 bool(item['argv']) and all(nonempty(x) for x in item['argv']) and
                                 (item.get('cwd') == '.' or literal_path(item.get('cwd'))) and
                                 isinstance(reqs, list) and bool(reqs) and
                                 all(identifier(x) for x in reqs) and
                                 len(set(reqs)) == len(reqs) and
                                 _is_number(item.get('duration_seconds')) and
                                 0 <= item['duration_seconds'] <= 172800 and
                                 item.get('log') == f'{cid}.log' and
                                 _valid_hash(item.get('log_sha256')))
            if not valid:
                findings.append(Finding('REPORT_INVALID', 'Invalid report check',
                                        {'check': index}))
    manual = report['manual_requirements']
    if not (isinstance(manual, list) and all(identifier(value) for value in manual) and
            len(set(manual)) == len(manual)):
        findings.append(Finding('REPORT_INVALID', 'Invalid report manual_requirements'))
    protected = report['protected_changes']
    if not (isinstance(protected, list) and all(isinstance(value, str) and value for value in protected) and
            len(set(protected)) == len(protected)):
        findings.append(Finding('REPORT_INVALID', 'Invalid report protected_changes'))
    elif status == 'PASS' and protected:
        findings.append(Finding('REPORT_INVALID', 'PASS report must not contain protected changes'))
    if report['integration_authorized'] is not False:
        findings.append(Finding('REPORT_INVALID', 'Report must not authorize integration'))
    return findings


def validate_evidence_blob(raw):
    try:
        data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or find_acceptance_keys(data) is not None:
        return None
    if data.get('kind') == 'measurement':
        return 'measurement' if not validate_measurement(data) else None
    if data.get('kind') == 'run-evidence':
        return 'run-evidence' if not validate_run_evidence(data) else None
    return None


def hashes_equal(hashes, current, keys):
    return [key for key in keys if hashes.get(key) != current.get(key)]


def drift_findings(artifact, policy, current_hashes, ancestor_predicate=None):
    findings = []
    requirements = {item['id']: item for item in policy['requirements']}
    checks = {item['id']: item for item in policy['checks']}
    records = artifact.get('records', []) if isinstance(artifact, dict) else []
    record_findings = []
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            continue
        where = {'record': index, 'requirement': record.get('requirement'), 'check': record.get('check')}
        rid, cid = record.get('requirement'), record.get('check')
        check = checks.get(cid) if isinstance(cid, str) else None
        if not isinstance(rid, str) or rid not in requirements or check is None or \
                rid not in check['requirements']:
            record_findings.append(Finding(
                'ORPHANED_EVIDENCE',
                'Evidence record references an unknown or unlinked requirement or check', where))
            continue
        if record.get('evidence_kind') != check['evidence_kind']:
            record_findings.append(Finding('EVIDENCE_INVALID',
                                           'Evidence record kind does not match the policy check kind', where))
        observation = record.get('observation', {})
        if isinstance(observation, dict):
            if (observation.get('argv') != check.get('argv') or
                    observation.get('cwd') != check.get('cwd') or
                    observation.get('log') != f"{check['id']}.log"):
                record_findings.append(Finding(
                    'EVIDENCE_INVALID',
                    'Evidence observation does not match the policy check configuration', where))
    if ancestor_predicate is not None and ancestor_predicate(artifact):
        return record_findings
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
    findings.extend(record_findings)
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


def _valid_result_observation(value, with_identity):
    expected = {'status', 'exit_code', 'reason', 'log', 'log_sha256'}
    if with_identity:
        expected |= {'id', 'class'}
    if not isinstance(value, dict) or set(value) != expected:
        return False
    if with_identity and not (identifier(value['id']) and identifier(value['class'])):
        return False
    status = value['status']
    exit_code = value['exit_code']
    reason = value['reason']
    if not (reason is None or nonempty(reason)):
        return False
    if type(exit_code) not in (int, type(None)):
        return False
    if with_identity:
        if status == 'KILLED':
            if not (_is_int(exit_code) and exit_code != 0):
                return False
        elif status == 'SURVIVED':
            if not (_is_int(exit_code) and exit_code == 0 and reason is None):
                return False
        elif status == 'INVALID':
            if not (exit_code is None and nonempty(reason)):
                return False
        else:
            return False
    else:
        if status == 'PASS':
            if not (_is_int(exit_code) and exit_code == 0 and reason is None):
                return False
        elif status == 'FAIL':
            if not (_is_int(exit_code) and exit_code != 0):
                return False
        elif status == 'BLOCKED':
            if not (exit_code is None and nonempty(reason)):
                return False
        else:
            return False
    return nonempty(value['log']) and _valid_hash(value['log_sha256'])


def validate_measurement(data):
    findings = []
    if not isinstance(data, dict):
        return [Finding('EVIDENCE_INVALID', 'Measurement must be a JSON object')]
    expected = {'version', 'kind', 'check', 'sha', 'hashes', 'observation', 'defeater',
                'min_kill_rate', 'status', 'reason'}
    if 'observation' not in data:
        findings.append(Finding('MISSING_OBSERVATION', 'Measurement is missing observation'))
    if 'defeater' not in data:
        findings.append(Finding('MISSING_DEFEATER', 'Measurement is missing defeater'))
    if set(data) != expected:
        return findings + [Finding('EVIDENCE_INVALID', 'Measurement: unexpected set of fields')]
    if not (_is_int(data['version']) and data['version'] == MEASUREMENT_VERSION) or data['kind'] != 'measurement':
        findings.append(Finding('EVIDENCE_INVALID', 'Unsupported measurement version or kind'))
    if not identifier(data['check']):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement check'))
    if not _valid_commit_sha(data['sha']):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement sha'))
    rate = data['min_kill_rate']
    rate_ok = _is_number(rate) and 0 < rate <= 1
    if not rate_ok:
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement min_kill_rate'))
    hashes = data['hashes']
    valid_hashes = (isinstance(hashes, dict)
                    and set(hashes) == {'code_sha256', 'policy_sha256', 'runner_sha256',
                                        'bench_sha256', 'clean_sha256', 'mutants'}
                    and all(_valid_hash(hashes.get(key))
                            for key in ('code_sha256', 'policy_sha256', 'runner_sha256', 'bench_sha256'))
                    and (hashes.get('clean_sha256') is None or _valid_hash(hashes.get('clean_sha256')))
                    and isinstance(hashes.get('mutants'), dict) and bool(hashes['mutants'])
                    and all(identifier(mid) and _valid_hash(mh) for mid, mh in hashes['mutants'].items()))
    if not valid_hashes:
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement hashes'))
    status = data['status']
    reason = data['reason']
    coverage_required = status in ('PASS', 'FAIL') or (status == 'BLOCKED' and reason == 'INVALID_MUTANT')

    observation = data['observation']
    clean_valid = results_valid = counts_valid = kill_rate_valid = observation_valid = False
    clean = None
    results = []
    kill_rate = None
    counts = {'killed': 0, 'survived': 0, 'invalid': 0}
    if not isinstance(observation, dict) or set(observation) != {'clean', 'results', 'counts', 'kill_rate'}:
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement observation'))
    else:
        observation_valid = True
        clean = observation['clean']
        clean_valid = _valid_result_observation(clean, False)
        if not clean_valid:
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement clean result'))
        raw_results = observation['results']
        results_valid = isinstance(raw_results, list) and all(
            _valid_result_observation(item, True) for item in raw_results)
        if not results_valid:
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement mutant results'))
        else:
            results = raw_results
            ids = [item['id'] for item in results]
            if len(set(ids)) != len(ids):
                findings.append(Finding('EVIDENCE_INVALID', 'Duplicate measurement mutant result'))
                results_valid = False
            if valid_hashes and clean_valid and clean.get('status') == 'PASS' and \
                    coverage_required and set(ids) != set(hashes['mutants']):
                findings.append(Finding('EVIDENCE_INVALID', 'Measurement results do not cover all mutants'))
                results_valid = False
            if valid_hashes and any(mid not in hashes['mutants'] for mid in ids):
                findings.append(Finding('EVIDENCE_INVALID', 'Unknown mutant in measurement results'))
                results_valid = False
        raw_counts = observation['counts']
        counts_valid = (isinstance(raw_counts, dict) and set(raw_counts) == {'killed', 'survived', 'invalid'}
                        and all(_is_int(v) and v >= 0 for v in raw_counts.values()))
        if not counts_valid:
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement counts'))
        else:
            counts = raw_counts
        kill_rate = observation['kill_rate']
        kill_rate_valid = kill_rate is None or (_is_number(kill_rate) and 0 <= kill_rate <= 1)
        if not kill_rate_valid:
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement kill_rate'))
        if clean_valid and results_valid and clean.get('status') != 'PASS' and results:
            findings.append(Finding('EVIDENCE_INVALID', 'Failed clean run must not have mutant results'))
        if results_valid and counts_valid:
            actual = {'killed': sum(x['status'] == 'KILLED' for x in results),
                      'survived': sum(x['status'] == 'SURVIVED' for x in results),
                      'invalid': sum(x['status'] == 'INVALID' for x in results)}
            if actual != counts:
                findings.append(Finding('EVIDENCE_INVALID', 'Measurement counts do not match results'))
                counts_valid = False
            elif results:
                expected_rate = actual['killed'] / len(results)
                if not (_is_number(kill_rate) and 0 <= kill_rate <= 1 and
                        abs(kill_rate - expected_rate) <= 1e-9):
                    findings.append(Finding('EVIDENCE_INVALID', 'Measurement kill_rate does not match results'))
                    kill_rate_valid = False
            elif kill_rate is not None:
                findings.append(Finding('EVIDENCE_INVALID', 'Measurement kill_rate must be null without results'))
                kill_rate_valid = False

    defeater = data['defeater']
    if not (isinstance(defeater, dict) and set(defeater) == {'kind', 'check', 'expected_kill_rate'}
            and defeater.get('kind') == 'measurement_replay_differs'
            and defeater.get('check') == data['check']
            and defeater.get('expected_kill_rate') == kill_rate):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement defeater'))

    if status not in ('PASS', 'FAIL', 'BLOCKED'):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement status'))
    if not (reason is None or nonempty(reason)):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement reason'))
    base_ok = observation_valid and clean_valid and results_valid and counts_valid and kill_rate_valid
    if status == 'PASS':
        if not (base_ok and clean['status'] == 'PASS' and counts['invalid'] == 0 and
                results and kill_rate is not None and rate_ok and kill_rate + 1e-12 >= rate and
                reason is None):
            findings.append(Finding('EVIDENCE_INVALID', 'PASS measurement is inconsistent'))
    elif status == 'FAIL':
        if reason != 'LOW_KILL_RATE':
            findings.append(Finding('EVIDENCE_INVALID', 'FAIL measurement must have reason LOW_KILL_RATE'))
        if not (base_ok and clean['status'] == 'PASS' and counts['invalid'] == 0 and results and
                kill_rate is not None and rate_ok and kill_rate + 1e-12 < rate):
            findings.append(Finding('EVIDENCE_INVALID', 'FAIL measurement is inconsistent'))
    elif status == 'BLOCKED':
        if not nonempty(reason):
            findings.append(Finding('EVIDENCE_INVALID', 'BLOCKED measurement requires a reason'))
        elif reason not in MEASUREMENT_BLOCKED_REASONS:
            findings.append(Finding('EVIDENCE_INVALID', 'Unknown BLOCKED measurement reason'))
        elif reason == 'CLEAN_FAILED':
            if not (base_ok and clean['status'] != 'PASS' and not results and
                    counts == {'killed': 0, 'survived': 0, 'invalid': 0} and kill_rate is None):
                findings.append(Finding('EVIDENCE_INVALID', 'CLEAN_FAILED measurement is inconsistent'))
        elif reason == 'INVALID_MUTANT':
            if not (base_ok and clean['status'] == 'PASS' and results and counts['invalid'] > 0):
                findings.append(Finding('EVIDENCE_INVALID', 'INVALID_MUTANT measurement is inconsistent'))
    return findings


def measurement_drift_findings(artifact, policy, current_hashes, benches):
    findings = []
    checks = {item['id']: item for item in policy['checks']}
    check_id = artifact.get('check')
    check = checks.get(check_id) if isinstance(check_id, str) else None
    if check is None or 'measure' not in check or check_id not in benches:
        return [Finding('ORPHANED_EVIDENCE',
                        'Measurement references a check without a measure configuration',
                        {'check': check_id})]
    bench = benches[check_id]
    mismatched = []
    hashes = artifact.get('hashes', {})
    for key in ('code_sha256', 'policy_sha256', 'runner_sha256'):
        if hashes.get(key) != current_hashes.get(key):
            mismatched.append(key)
    if hashes.get('bench_sha256') != bench.sha256:
        mismatched.append('bench_sha256')
    if hashes.get('clean_sha256') != bench.clean_sha256:
        mismatched.append('clean_sha256')
    expected_mutants = {mutant.id: mutant.sha256 for mutant in bench.mutants}
    if hashes.get('mutants') != expected_mutants:
        mismatched.append('mutants')
    if artifact.get('min_kill_rate') != check['measure']['min_kill_rate']:
        findings.append(Finding('EVIDENCE_INVALID',
                                'Measurement min_kill_rate does not match the policy',
                                {'check': check_id}))
    if mismatched:
        findings.append(Finding('STALE_EVIDENCE',
                                'Measurement does not match the current verification subject: ' + ', '.join(mismatched),
                                {'check': check_id, 'mismatched': mismatched}))
    return findings


def validate_measurements_for_policy(policy, measurements, current_hashes, benches, profile):
    if profile != 'full':
        return []
    findings = []
    for check in policy['checks']:
        if 'measure' not in check:
            continue
        cid = check['id']
        min_rate = check['measure']['min_kill_rate']
        matching = [(artifact, raw_hash) for artifact, raw_hash in measurements
                    if artifact.get('check') == cid]
        fresh_pass = False
        for artifact, _ in matching:
            if measurement_drift_findings(artifact, policy, current_hashes, benches):
                continue
            status = artifact.get('status')
            kill_rate = artifact.get('observation', {}).get('kill_rate')
            rate_ok = (_is_number(kill_rate) and 0 <= kill_rate <= 1 and
                       kill_rate + 1e-12 >= min_rate)
            if status == 'BLOCKED':
                findings.append(Finding('INVALID_MEASUREMENT', f'{cid}: measurement is BLOCKED',
                                        {'check': cid, 'reason': artifact.get('reason')}))
            elif status == 'FAIL' or (status == 'PASS' and not rate_ok):
                findings.append(Finding('LOW_KILL_RATE', f'{cid}: kill rate is below the configured threshold',
                                        {'check': cid, 'kill_rate': kill_rate, 'min_kill_rate': min_rate}))
            elif status == 'PASS':
                fresh_pass = True
        if not matching:
            findings.append(Finding('MEASUREMENT_MISSING',
                                    f'{cid}: no measurement artifact was supplied', {'check': cid}))
    return findings


def validate_review_decision(report, report_sha256, decision):
    findings = []
    for label, value in (('report', report), ('decision', decision)):
        forbidden = find_acceptance_keys(value)
        if forbidden is not None:
            findings.append(Finding('SELF_ACCEPTANCE_FORBIDDEN', forbidden.message,
                                    {'where': label, **forbidden.where}))
    if not isinstance(report, dict):
        return findings + [Finding('REVIEW_INVALID', 'Report must be a JSON object')]
    try:
        keys(report, REPORT_KEYS, 'Report')
    except ValueError as exc:
        return findings + [Finding('REVIEW_INVALID', str(exc))]
    if report['profile'] != 'full':
        findings.append(Finding('REPORT_NOT_PASS', 'Only full profile reports can be reviewed',
                                {'profile': report['profile']}))
    if report['status'] != 'PASS':
        findings.append(Finding('REPORT_NOT_PASS', f"Report status is not PASS: {report['status']!r}",
                                {'status': report['status']}))
    if report['version'] != 2 or type(report['version']) is not int:
        findings.append(Finding('REVIEW_INVALID', 'Unsupported report version'))
    if report['scope'] != 'machine-checks-only':
        findings.append(Finding('REVIEW_INVALID', 'Unsupported report scope'))
    if not _valid_commit_sha(report['sha']) or not _valid_commit_sha(report['base']):
        findings.append(Finding('REVIEW_INVALID', 'Report sha/base are invalid'))
    for field in ('code_sha256', 'policy_sha256', 'runner_sha256', 'evidence_sha256'):
        if not _valid_hash(report[field]):
            findings.append(Finding('REVIEW_INVALID', f'Report {field} is invalid'))
    playbook = report['playbook']
    if not (isinstance(playbook, dict) and set(playbook) == {'id', 'sha256'} and
            identifier(playbook['id']) and _valid_hash(playbook['sha256'])):
        findings.append(Finding('REVIEW_INVALID', 'Report playbook binding is invalid'))
    if not identifier(report['task']):
        findings.append(Finding('REVIEW_INVALID', 'Report task is invalid'))
    excluded = report['excluded_paths']
    if not (isinstance(excluded, list) and all(isinstance(x, str) and literal_path(x) for x in excluded)
            and len(set(excluded)) == len(excluded)):
        findings.append(Finding('REVIEW_INVALID', 'Report excluded_paths is invalid'))
    if not (isinstance(report['started_at'], str) and report['started_at'] and
            isinstance(report['finished_at'], str) and report['finished_at']):
        findings.append(Finding('REVIEW_INVALID', 'Report timestamps are invalid'))
    if report['reason'] is not None:
        findings.append(Finding('REVIEW_INVALID', 'PASS report must not have a reason'))
    if report['findings'] != []:
        findings.append(Finding('REVIEW_INVALID', 'PASS report must not contain findings'))
    if report['protected_changes'] != []:
        findings.append(Finding('REVIEW_INVALID', 'PASS report must not contain protected changes'))
    if report['integration_authorized'] is not False:
        findings.append(Finding('REVIEW_INVALID', 'Report must not pre-authorize integration'))
    manual_list = report['manual_requirements']
    if not isinstance(manual_list, list) or not all(identifier(x) for x in manual_list) or \
            len(set(manual_list)) != len(manual_list):
        findings.append(Finding('REVIEW_INVALID', 'Report has invalid manual_requirements'))
        manual_list = []
    checks = report['checks']
    if not isinstance(checks, list) or not checks:
        findings.append(Finding('REVIEW_INVALID', 'Report checks must be a nonempty list'))
    else:
        seen = set()
        seen_lower = set()
        for item in checks:
            if not isinstance(item, dict):
                findings.append(Finding('REVIEW_INVALID', 'Report check is not a clean PASS'))
                break
            try:
                keys(item, 'id status exit_code reason argv cwd requirements duration_seconds log log_sha256',
                     'Report check')
            except ValueError as exc:
                findings.append(Finding('REVIEW_INVALID', str(exc)))
                break
            data = item
            reqs = data['requirements']
            if (not identifier(data['id']) or DEVICE.match(data['id']) or data['status'] != 'PASS' or
                    not _is_int(data['exit_code']) or data['exit_code'] != 0 or
                    data['reason'] is not None or
                    not (isinstance(data['argv'], list) and data['argv'] and
                         all(nonempty(x) for x in data['argv'])) or
                    not (data['cwd'] == '.' or literal_path(data['cwd'])) or
                    not (isinstance(reqs, list) and reqs and all(identifier(x) for x in reqs) and
                         len(set(reqs)) == len(reqs)) or
                    not (_is_number(data['duration_seconds']) and 0 <= data['duration_seconds'] <= 172800) or
                    data['log'] != f"{data['id']}.log" or not _valid_hash(data['log_sha256'])):
                findings.append(Finding('REVIEW_INVALID', 'Report check is not a clean PASS'))
                break
            if data['id'] in seen or data['id'].lower() in seen_lower:
                findings.append(Finding('REVIEW_INVALID', 'Duplicate report check ID'))
                break
            seen.add(data['id'])
            seen_lower.add(data['id'].lower())
    if not isinstance(decision, dict):
        return findings + [Finding('REVIEW_INVALID', 'Reviewer decision must be a JSON object')]
    try:
        keys(decision, 'version kind reviewer decision report_sha256 sha base policy_sha256 '
                       'runner_sha256 manual_requirements', 'Review decision')
    except ValueError as exc:
        return findings + [Finding('REVIEW_INVALID', str(exc))]
    if not (_is_int(decision['version']) and decision['version'] == REVIEW_VERSION):
        findings.append(Finding('REVIEW_INVALID', 'Unsupported review decision version'))
    if decision['kind'] != 'review-decision':
        findings.append(Finding('REVIEW_INVALID', 'Invalid review decision kind'))
    if not nonempty(decision['reviewer']):
        findings.append(Finding('REVIEW_INVALID', 'Reviewer identity is required'))
    if decision['decision'] not in ('accepted', 'rejected'):
        findings.append(Finding('REVIEW_INVALID', 'Decision must be accepted or rejected'))
    for field in ('report_sha256', 'sha', 'base', 'policy_sha256', 'runner_sha256'):
        value = decision[field]
        valid = _valid_commit_sha(value) if field in ('sha', 'base') else _valid_hash(value)
        if not valid:
            findings.append(Finding('REVIEW_INVALID', f'Invalid decision field: {field}'))
    binding = []
    if decision.get('report_sha256') != report_sha256:
        binding.append('report_sha256')
    for field in ('sha', 'base', 'policy_sha256', 'runner_sha256'):
        if decision.get(field) != report.get(field):
            binding.append(field)
    if binding:
        findings.append(Finding('REPORT_BINDING_MISMATCH',
                                'Reviewer decision is not bound to this report: ' + ', '.join(binding),
                                {'mismatched': binding}))
    entries = {}
    items = decision['manual_requirements']
    if not isinstance(items, list):
        findings.append(Finding('REVIEW_INVALID', 'manual_requirements must be a list'))
        items = []
    for item in items:
        if not isinstance(item, dict):
            findings.append(Finding('REVIEW_INVALID', 'Manual decision must be an object'))
            continue
        try:
            keys(item, 'id decision', 'Manual requirement decision', optional='note')
        except ValueError as exc:
            findings.append(Finding('REVIEW_INVALID', str(exc)))
            continue
        mid = item['id']
        if not identifier(mid) or mid in entries:
            findings.append(Finding('REVIEW_INVALID', 'Invalid or duplicate manual requirement ID'))
            continue
        if mid not in manual_list:
            findings.append(Finding('REVIEW_INVALID', f'Unknown manual requirement: {mid}'))
            continue
        if item['decision'] not in ('accepted', 'rejected'):
            findings.append(Finding('REVIEW_INVALID', f'{mid}: invalid manual decision'))
            continue
        if 'note' in item and not isinstance(item['note'], str):
            findings.append(Finding('REVIEW_INVALID', f'{mid}: note must be a string'))
            continue
        entries[mid] = item
    if decision.get('decision') == 'accepted':
        for mid in manual_list:
            if mid not in entries:
                findings.append(Finding('MANUAL_DECISION_MISSING',
                                        f'Manual requirement {mid} has no reviewer decision',
                                        {'requirement': mid}))
            elif entries[mid]['decision'] != 'accepted':
                findings.append(Finding('MANUAL_REQUIREMENT_NOT_ACCEPTED',
                                        f'Manual requirement {mid} was not accepted by the reviewer',
                                        {'requirement': mid}))
    return findings


def build_review_record(report, report_sha256, decision):
    entries = {item['id']: item for item in decision['manual_requirements']}
    manual = []
    for mid in report.get('manual_requirements', []):
        if mid in entries:
            item = entries[mid]
            entry = {'id': mid, 'decision': item['decision']}
            if 'note' in item:
                entry['note'] = item['note']
            manual.append(entry)
    return {
        'version': REVIEW_VERSION,
        'kind': 'review-decision',
        'reviewer': decision['reviewer'],
        'decision': decision['decision'],
        'report_sha256': report_sha256,
        'sha': report['sha'],
        'base': report['base'],
        'policy_sha256': report['policy_sha256'],
        'runner_sha256': report['runner_sha256'],
        'manual_requirements': manual,
        'integration_authorized': False,
    }

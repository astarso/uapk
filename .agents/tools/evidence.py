#!/usr/bin/env python3
"""Evidence, measurement, and review artifact schemas and drift checks."""
from kit_common import Finding, HEX64, SHA, identifier, keys, nonempty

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


def _valid_result_observation(value, with_identity):
    expected = {'status', 'exit_code', 'reason', 'log', 'log_sha256'}
    if with_identity:
        expected |= {'id', 'class'}
    if not isinstance(value, dict) or set(value) != expected:
        return False
    if with_identity and not (identifier(value['id']) and identifier(value['class'])):
        return False
    allowed = ('KILLED', 'SURVIVED', 'INVALID') if with_identity else ('PASS', 'FAIL', 'BLOCKED')
    return (value['status'] in allowed and
            (value['exit_code'] is None or type(value['exit_code']) is int) and
            (value['reason'] is None or nonempty(value['reason'])) and
            nonempty(value['log']) and isinstance(value['log_sha256'], str) and
            HEX64.fullmatch(value['log_sha256']) is not None)


def validate_measurement(data):
    findings = []
    if not isinstance(data, dict):
        return [Finding('EVIDENCE_INVALID', 'Measurement must be a JSON object')]
    if data.get('version') != MEASUREMENT_VERSION or data.get('kind') != 'measurement':
        findings.append(Finding('EVIDENCE_INVALID', 'Unsupported measurement version or kind'))
    if 'observation' not in data:
        findings.append(Finding('MISSING_OBSERVATION', 'Measurement is missing observation'))
    if 'defeater' not in data:
        findings.append(Finding('MISSING_DEFEATER', 'Measurement is missing defeater'))
    if not identifier(data.get('check')):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement check'))
    if not (isinstance(data.get('sha'), str) and SHA.fullmatch(data['sha'])):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement sha'))
    rate = data.get('min_kill_rate')
    if not (type(rate) in (int, float) and 0 < rate <= 1):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement min_kill_rate'))
    hashes = data.get('hashes')
    valid_hashes = (isinstance(hashes, dict)
                    and set(hashes) == {'code_sha256', 'policy_sha256', 'runner_sha256',
                                        'bench_sha256', 'mutants'}
                    and all(isinstance(hashes.get(key), str) and HEX64.fullmatch(hashes[key])
                            for key in ('code_sha256', 'policy_sha256', 'runner_sha256', 'bench_sha256'))
                    and isinstance(hashes.get('mutants'), dict) and bool(hashes['mutants'])
                    and all(identifier(mid) and isinstance(mh, str) and HEX64.fullmatch(mh)
                            for mid, mh in hashes['mutants'].items()))
    if not valid_hashes:
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement hashes'))
    observation = data.get('observation')
    kill_rate = None
    if 'observation' in data:
        if not isinstance(observation, dict) or set(observation) != {'clean', 'results', 'counts', 'kill_rate'}:
            findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement observation'))
        else:
            kill_rate = observation['kill_rate']
            if not _valid_result_observation(observation['clean'], False):
                findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement clean result'))
            results = observation['results']
            if not isinstance(results, list) or not all(_valid_result_observation(item, True) for item in results):
                findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement mutant results'))
            else:
                ids = [item['id'] for item in results]
                if len(set(ids)) != len(ids):
                    findings.append(Finding('EVIDENCE_INVALID', 'Duplicate measurement mutant result'))
                if valid_hashes:
                    if set(ids) != set(hashes['mutants']) and observation['clean']['status'] == 'PASS':
                        findings.append(Finding('EVIDENCE_INVALID', 'Measurement results do not cover all mutants'))
                    if any(mid not in hashes['mutants'] for mid in ids):
                        findings.append(Finding('EVIDENCE_INVALID', 'Unknown mutant in measurement results'))
                counts = observation['counts']
                if not (isinstance(counts, dict) and set(counts) == {'killed', 'survived', 'invalid'}
                        and all(type(v) is int and v >= 0 for v in counts.values())):
                    findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement counts'))
                else:
                    actual = {'killed': sum(x['status'] == 'KILLED' for x in results),
                              'survived': sum(x['status'] == 'SURVIVED' for x in results),
                              'invalid': sum(x['status'] == 'INVALID' for x in results)}
                    if actual != counts:
                        findings.append(Finding('EVIDENCE_INVALID', 'Measurement counts do not match results'))
                    if results:
                        expected_rate = actual['killed'] / len(results)
                        if not (type(kill_rate) in (int, float) and abs(kill_rate - expected_rate) <= 1e-9):
                            findings.append(Finding('EVIDENCE_INVALID', 'Measurement kill_rate does not match results'))
                    elif kill_rate is not None:
                        findings.append(Finding('EVIDENCE_INVALID', 'Measurement kill_rate must be null without results'))
            if not (kill_rate is None or (type(kill_rate) in (int, float) and 0 <= kill_rate <= 1)):
                findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement kill_rate'))
            if isinstance(observation['clean'], dict) and isinstance(observation['results'], list) and \
                    observation['clean'].get('status') != 'PASS' and observation['results']:
                findings.append(Finding('EVIDENCE_INVALID', 'Failed clean run must not have mutant results'))
    defeater = data.get('defeater')
    if 'defeater' in data and not (
            isinstance(defeater, dict)
            and set(defeater) == {'kind', 'check', 'expected_kill_rate'}
            and defeater.get('kind') == 'measurement_replay_differs'
            and defeater.get('check') == data.get('check')
            and defeater.get('expected_kill_rate') == kill_rate):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement defeater'))
    status = data.get('status')
    reason = data.get('reason')
    if status not in ('PASS', 'FAIL', 'BLOCKED'):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement status'))
    if not (reason is None or nonempty(reason)):
        findings.append(Finding('EVIDENCE_INVALID', 'Invalid measurement reason'))
    if status == 'PASS' and isinstance(observation, dict) and isinstance(observation.get('clean'), dict):
        counts = observation.get('counts')
        if (observation['clean'].get('status') != 'PASS' or not isinstance(counts, dict)
                or counts.get('invalid') != 0 or kill_rate is None or not (0 < rate <= 1)
                or kill_rate + 1e-12 < rate or reason is not None):
            findings.append(Finding('EVIDENCE_INVALID', 'PASS measurement is inconsistent'))
    if status == 'FAIL' and reason != 'LOW_KILL_RATE':
        findings.append(Finding('EVIDENCE_INVALID', 'FAIL measurement must have reason LOW_KILL_RATE'))
    if status == 'BLOCKED' and not nonempty(reason):
        findings.append(Finding('EVIDENCE_INVALID', 'BLOCKED measurement requires a reason'))
    return findings


def measurement_drift_findings(artifact, policy, current_hashes, benches):
    findings = []
    checks = {item['id']: item for item in policy['checks']}
    check_id = artifact.get('check')
    check = checks.get(check_id)
    if check is None or 'measure' not in check or check_id not in benches:
        return [Finding('ORPHANED_EVIDENCE',
                        'Measurement references a check without a measure configuration',
                        {'check': check_id})]
    bench = benches[check_id]
    mismatched = []
    if artifact.get('sha') != current_hashes.get('sha'):
        mismatched.append('sha')
    hashes = artifact.get('hashes', {})
    for key in ('code_sha256', 'policy_sha256', 'runner_sha256'):
        if hashes.get(key) != current_hashes.get(key):
            mismatched.append(key)
    if hashes.get('bench_sha256') != bench.sha256:
        mismatched.append('bench_sha256')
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
            if status == 'BLOCKED':
                findings.append(Finding('INVALID_MEASUREMENT', f'{cid}: measurement is BLOCKED',
                                        {'check': cid, 'reason': artifact.get('reason')}))
            elif status == 'FAIL' or (status == 'PASS' and
                                      (kill_rate is None or kill_rate + 1e-12 < min_rate)):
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
        findings.append(Finding('REVIEW_INVALID', 'Report must be a JSON object'))
        return findings
    if report.get('status') != 'PASS':
        findings.append(Finding('REPORT_NOT_PASS',
                                f"Report status is not PASS: {report.get('status')!r}",
                                {'status': report.get('status')}))
    if report.get('integration_authorized') is not False:
        findings.append(Finding('REVIEW_INVALID', 'Report must not pre-authorize integration'))
    manual_list = report.get('manual_requirements')
    if not isinstance(manual_list, list) or not all(identifier(x) for x in manual_list) or \
            len(set(manual_list)) != len(manual_list):
        findings.append(Finding('REVIEW_INVALID', 'Report has invalid manual_requirements'))
        manual_list = []
    if not isinstance(decision, dict):
        findings.append(Finding('REVIEW_INVALID', 'Reviewer decision must be a JSON object'))
        return findings
    try:
        keys(decision, 'version kind reviewer decision report_sha256 sha base policy_sha256 '
                       'runner_sha256 manual_requirements', 'Review decision')
    except ValueError as exc:
        findings.append(Finding('REVIEW_INVALID', str(exc)))
        return findings
    if type(decision['version']) is not int or decision['version'] != REVIEW_VERSION:
        findings.append(Finding('REVIEW_INVALID', 'Unsupported review decision version'))
    if decision['kind'] != 'review-decision':
        findings.append(Finding('REVIEW_INVALID', 'Invalid review decision kind'))
    if not nonempty(decision['reviewer']):
        findings.append(Finding('REVIEW_INVALID', 'Reviewer identity is required'))
    if decision['decision'] not in ('accepted', 'rejected'):
        findings.append(Finding('REVIEW_INVALID', 'Decision must be accepted or rejected'))
    for field in ('report_sha256', 'sha', 'base', 'policy_sha256', 'runner_sha256'):
        if not (isinstance(decision[field], str) and
                (HEX64.fullmatch(decision[field]) or SHA.fullmatch(decision[field]))):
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

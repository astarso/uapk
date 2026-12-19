#!/usr/bin/env python3
"""Load, validate, and evaluate JSON playbooks for verification tasks."""
from dataclasses import dataclass, replace
import json
from pathlib import Path

from kit_common import Finding, identifier, keys, nonempty, read_config, require, sha256_bytes, strings, unique_pairs

PLAYBOOK_VERSION = 1
EVIDENCE_KINDS = frozenset({'regression', 'acceptance', 'behavior_pin', 'equivalence', 'general'})
OUTCOMES = frozenset({'PASS', 'FAIL'})
SUBJECTS = frozenset({'target', 'ancestor'})


@dataclass(frozen=True)
class EvidenceRule:
    id: str
    kind: str
    outcome: str
    subject: str
    same_check: str | None


@dataclass(frozen=True)
class Step:
    id: str
    action: str
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class Playbook:
    id: str
    title: str
    applies_when: str
    steps: tuple[Step, ...]
    required_evidence: tuple[EvidenceRule, ...]
    review_criteria: tuple[str, ...]
    sha256: str


def validate_playbook(data, expected_id=None):
    keys(data, 'version id title applies_when steps required_evidence review_criteria', 'Playbook')
    require(type(data['version']) is int and data['version'] == PLAYBOOK_VERSION, 'Invalid playbook version')
    pid = data['id']
    require(identifier(pid), 'Invalid playbook ID')
    require(expected_id is None or pid == expected_id, f'Playbook ID does not match file name: {pid}')
    require(nonempty(data['title']) and nonempty(data['applies_when']), f'{pid}: title and applies_when are required')

    require(isinstance(data['required_evidence'], list) and data['required_evidence'], f'{pid}: required_evidence must be a nonempty list')
    rules = {}
    for item in data['required_evidence']:
        keys(item, 'id kind outcome subject', 'Evidence rule', optional='same_check')
        rid = item['id']
        require(identifier(rid) and rid not in rules, f'{pid}: invalid or duplicate evidence rule ID')
        require(isinstance(item['kind'], str) and item['kind'] in EVIDENCE_KINDS,
                f'{pid}/{rid}: unknown evidence kind')
        require(isinstance(item['outcome'], str) and item['outcome'] in OUTCOMES,
                f'{pid}/{rid}: invalid outcome')
        require(isinstance(item['subject'], str) and item['subject'] in SUBJECTS,
                f'{pid}/{rid}: invalid subject')
        same = item.get('same_check')
        require(same is None or (identifier(same) and same != rid), f'{pid}/{rid}: invalid same_check reference')
        rules[rid] = EvidenceRule(rid, item['kind'], item['outcome'], item['subject'], same)
    for rid, rule in rules.items():
        if rule.same_check is not None:
            require(rule.same_check in rules, f'{pid}/{rid}: same_check target does not exist')
            require(rules[rule.same_check].kind == rule.kind, f'{pid}/{rid}: same_check must link the same kind')

    require(isinstance(data['steps'], list) and data['steps'], f'{pid}: steps must be a nonempty list')
    steps = []
    step_ids = set()
    for item in data['steps']:
        keys(item, 'id action', 'Step', optional='evidence')
        sid = item['id']
        require(identifier(sid) and sid not in step_ids, f'{pid}: invalid or duplicate step ID')
        require(nonempty(item['action']), f'{pid}/{sid}: action is required')
        refs = item.get('evidence', [])
        strings(refs, identifier, f'{pid}/{sid}: evidence', empty=True)
        require(all(ref in rules for ref in refs), f'{pid}/{sid}: unknown evidence reference')
        step_ids.add(sid)
        steps.append(Step(sid, item['action'], tuple(refs)))

    criteria = data['review_criteria']
    strings(criteria, nonempty, f'{pid}: review_criteria')
    return Playbook(pid, data['title'], data['applies_when'], tuple(steps), tuple(rules.values()), tuple(criteria), '')


def _load_file(path, expected_id):
    require(not path.is_symlink() and path.is_file(), f'Expected a regular playbook file: {path}')
    raw = read_config(path)
    try:
        data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique_pairs)
    except RecursionError as exc:
        raise ValueError('JSON nesting is too deep') from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f'Invalid playbook JSON {path}: {exc}') from exc
    playbook = validate_playbook(data, expected_id)
    return replace(playbook, sha256=sha256_bytes(raw))


def load_playbook(directory, playbook_id):
    require(identifier(playbook_id), 'Invalid playbook ID')
    directory = Path(directory)
    require(not directory.is_symlink() and directory.is_dir(), f'Missing playbook directory: {directory}')
    path = directory / f'{playbook_id}.json'
    require(not path.is_symlink() and path.is_file(), f'Unknown playbook: {playbook_id}')
    return _load_file(path, playbook_id)


def load_playbooks(directory):
    directory = Path(directory)
    require(not directory.is_symlink() and directory.is_dir(), f'Missing playbook directory: {directory}')
    result = {}
    for entry in sorted(directory.iterdir(), key=lambda p: p.name):
        if not entry.name.endswith('.json'):
            continue
        require(not entry.is_symlink() and entry.is_file(), f'Expected a regular playbook file: {entry}')
        playbook = _load_file(entry, entry.name[:-5])
        require(playbook.id not in result, f'Duplicate playbook ID: {playbook.id}')
        result[playbook.id] = playbook
    return result


def validate_playbook_dir(directory):
    playbooks = load_playbooks(directory)
    require(bool(playbooks), f'No playbooks found in {directory}')
    return playbooks


def check_required_evidence(playbook, target_records, ancestor_records):
    rules = {rule.id: rule for rule in playbook.required_evidence}
    pools = {'target': list(target_records), 'ancestor': list(ancestor_records)}

    def matches(rule):
        return [record for record in pools[rule.subject]
                if record.get('evidence_kind') == rule.kind and record.get('status') == rule.outcome]

    available = {rid: matches(rule) for rid, rule in rules.items()}
    findings = []
    for rule in playbook.required_evidence:
        candidates = available[rule.id]
        if rule.same_check is not None:
            paired_checks = {record.get('check') for record in available[rule.same_check]}
            candidates = [record for record in candidates if record.get('check') in paired_checks]
        if not candidates:
            findings.append(Finding(
                'PLAYBOOK_EVIDENCE_MISSING',
                f'{playbook.id}: required evidence {rule.id} is missing ({rule.kind} {rule.outcome} on {rule.subject})',
                {'playbook': playbook.id, 'rule': rule.id, 'kind': rule.kind,
                 'outcome': rule.outcome, 'subject': rule.subject}))
    return findings

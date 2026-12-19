#!/usr/bin/env python3
"""Structured GRACE JSONL logs, classifiers, and semantic assertions."""
from dataclasses import dataclass
from datetime import datetime
import json
import math
from pathlib import Path
import re
import stat

from kit_common import Finding, identifier, keys, nonempty, require, unique_pairs

LOG_VERSION = 1
MAX_LOG_BYTES = 16 * 1024 * 1024
MAX_LOG_LINES = 100000
LEVELS = ('debug', 'info', 'warn', 'error')
ASSERTION_KINDS = frozenset({'exists', 'absent', 'count', 'sequence'})
MAX_ASSERTIONS = 1000
MAX_EVENTS = 2048
PATH = re.compile(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\Z')


def _valid_path(value):
    return isinstance(value, str) and len(value) <= 256 and PATH.fullmatch(value) is not None


@dataclass(frozen=True)
class EventSpec:
    classifiers: dict[str, str]
    required_data: tuple[str, ...]


@dataclass(frozen=True)
class LogSchema:
    version: int
    levels: tuple[str, ...]
    events: dict[str, EventSpec]


def _validate_match(value, label):
    require(isinstance(value, dict) and value, f'{label}: match must be a nonempty object')
    for path, expected in value.items():
        require(_valid_path(path), f'{label}: invalid match path')
        valid = (expected is None or isinstance(expected, (str, bool, int)) or
                 (isinstance(expected, float) and math.isfinite(expected)))
        require(valid, f'{label}: match values must be JSON scalars')


def validate_log_schema(data):
    require(isinstance(data, dict), 'Log schema must be an object')
    keys(data, 'version levels events', 'Log schema')
    require(type(data['version']) is int and data['version'] == LOG_VERSION, 'Invalid log schema version')
    levels = data['levels']
    require(isinstance(levels, list) and levels and
            all(isinstance(value, str) and value in LEVELS for value in levels) and
            len(set(levels)) == len(levels), 'Invalid log schema levels')
    raw_events = data['events']
    require(isinstance(raw_events, dict) and 0 < len(raw_events) <= MAX_EVENTS,
            'Log schema events must be a nonempty object')
    events = {}
    for name, spec in raw_events.items():
        require(isinstance(name, str) and identifier(name), 'Invalid log schema event name')
        require(isinstance(spec, dict), f'Log event {name}: expected an object')
        try:
            keys(spec, 'classifiers required_data', 'Log event')
        except ValueError as exc:
            raise ValueError(f'Log event {name}: {exc}') from exc
        classifiers = spec['classifiers']
        require(isinstance(classifiers, dict) and 0 < len(classifiers) <= 64,
                f'Log event {name}: classifiers must be a nonempty object')
        for key, value in classifiers.items():
            require(isinstance(key, str) and identifier(key), f'Log event {name}: invalid classifier key')
            require(nonempty(value), f'Log event {name}: invalid classifier value')
        required_data = spec['required_data']
        require(isinstance(required_data, list) and len(required_data) <= 256,
                f'Log event {name}: required_data must be a list')
        require(all(_valid_path(path) for path in required_data),
                f'Log event {name}: invalid required_data path')
        require(len(set(required_data)) == len(required_data),
                f'Log event {name}: duplicate required_data path')
        events[name] = EventSpec(dict(classifiers), tuple(required_data))
    return LogSchema(data['version'], tuple(levels), events)


def validate_assertion(data, label):
    require(isinstance(data, dict), f'{label}: assertion must be an object')
    kind = data.get('assert')
    require(isinstance(kind, str) and kind in ASSERTION_KINDS, f'{label}: unknown assertion kind')
    if kind in ('exists', 'absent'):
        keys(data, 'assert event', label, optional='match')
        require(isinstance(data['event'], str) and identifier(data['event']), f'{label}: invalid event')
        if 'match' in data:
            _validate_match(data['match'], label)
    elif kind == 'count':
        keys(data, 'assert event min max', label, optional='match')
        require(isinstance(data['event'], str) and identifier(data['event']), f'{label}: invalid event')
        low, high = data['min'], data['max']
        require(type(low) is int and type(high) is int and 0 <= low <= high, f'{label}: invalid count range')
        if 'match' in data:
            _validate_match(data['match'], label)
    else:
        keys(data, 'assert steps', label)
        steps = data['steps']
        require(isinstance(steps, list) and 0 < len(steps) <= 256, f'{label}: steps must be a nonempty list')
        for index, step in enumerate(steps):
            step_label = f'{label}.steps[{index}]'
            require(isinstance(step, dict), f'{step_label}: expected an object')
            keys(step, 'event', step_label, optional='match')
            require(isinstance(step['event'], str) and identifier(step['event']),
                    f'{step_label}: invalid event')
            if 'match' in step:
                _validate_match(step['match'], step_label)
    return data


def _log_finding(label, message, line=None, **extra):
    where = dict(extra)
    if line is not None:
        where['line'] = line
    return Finding('GRACE_LOG_INVALID', f'{label}: {message}', where)


def _lookup_path(container, path):
    value = container
    for part in path.split('.'):
        if isinstance(value, dict):
            if part not in value:
                return False, None
            value = value[part]
        elif isinstance(value, list):
            if not part.isdigit() or len(part) > 9:
                return False, None
            index = int(part)
            if index >= len(value):
                return False, None
            value = value[index]
        else:
            return False, None
    return True, value


def _parse_timestamp(value):
    if not isinstance(value, str) or not value.strip():
        return False
    text = value[:-1] + '+00:00' if value.endswith('Z') else value
    try:
        parsed = datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return False
    return parsed.tzinfo is not None


def _validate_event(obj, schema, label, line):
    findings = []
    if not isinstance(obj, dict):
        return [_log_finding(label, 'log entry must be an object', line)]
    required = {'version', 'timestamp', 'level', 'event', 'classifiers', 'data'}
    optional = {'trace', 'signals'}
    if not required <= set(obj):
        return [_log_finding(label, 'log entry is missing required envelope fields', line)]
    if not set(obj) <= required | optional:
        return [_log_finding(label, 'log entry has unexpected envelope fields', line)]
    if type(obj['version']) is not int or obj['version'] != LOG_VERSION:
        findings.append(_log_finding(label, 'unsupported log envelope version', line))
    if not _parse_timestamp(obj['timestamp']):
        findings.append(_log_finding(label, 'invalid log timestamp', line))
    if obj['level'] not in schema.levels:
        findings.append(_log_finding(label, 'invalid log level', line))
    event_name = obj['event']
    if not isinstance(event_name, str) or event_name not in schema.events:
        findings.append(_log_finding(label, 'unknown log event', line))
        return findings
    spec = schema.events[event_name]
    classifiers = obj['classifiers']
    if not isinstance(classifiers, dict) or classifiers != spec.classifiers:
        findings.append(_log_finding(label, 'log classifiers do not match the declared event', line))
    data = obj['data']
    if not isinstance(data, dict):
        findings.append(_log_finding(label, 'log data must be an object', line))
    else:
        for path in spec.required_data:
            found, _ = _lookup_path(data, path)
            if not found:
                findings.append(_log_finding(label, f'log data is missing required field {path}', line))
    if 'trace' in obj and not nonempty(obj['trace']):
        findings.append(_log_finding(label, 'invalid log trace', line))
    if 'signals' in obj:
        signals = obj['signals']
        if not (isinstance(signals, list) and len(signals) <= 512 and
                all(isinstance(value, str) and nonempty(value) for value in signals) and
                len(set(signals)) == len(signals)):
            findings.append(_log_finding(label, 'invalid log signals', line))
    return findings


def _reject_constant(value):
    raise ValueError(f'Invalid JSON constant: {value}')


def parse_log_bytes(raw, schema, label='log'):
    if not isinstance(raw, bytes):
        return [], [_log_finding(label, 'log data must be bytes')]
    if len(raw) > MAX_LOG_BYTES:
        return [], [_log_finding(label, 'log exceeds size limit')]
    if not raw:
        return [], [_log_finding(label, 'log contains no events')]
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        return [], [_log_finding(label, 'log is not valid UTF-8')]
    if not text:
        return [], [_log_finding(label, 'log contains no events')]
    newlines = text.count('\n')
    line_count = newlines if text.endswith('\n') else newlines + 1
    if line_count > MAX_LOG_LINES:
        return [], [_log_finding(label, 'log exceeds line limit')]
    lines = text.split('\n')
    if lines and lines[-1] == '':
        lines.pop()
    events = []
    findings = []
    for number, line in enumerate(lines, 1):
        if line.endswith('\r'):
            line = line[:-1]
        if not line.strip():
            findings.append(_log_finding(label, 'empty log line', number))
        else:
            try:
                obj = json.loads(line, object_pairs_hook=unique_pairs,
                                 parse_constant=_reject_constant)
            except (json.JSONDecodeError, ValueError, RecursionError, OverflowError) as exc:
                findings.append(_log_finding(label, f'invalid JSON log line: {exc}', number))
            else:
                problems = _validate_event(obj, schema, label, number)
                if problems:
                    findings.extend(problems)
                else:
                    events.append(obj)
        if len(findings) >= 50:
            break
    return events, findings


def parse_log_file(path, schema, label=None):
    path = Path(path)
    label = label or path.name
    try:
        info = path.lstat()
    except OSError as exc:
        return [], [_log_finding(label, f'cannot read log file: {exc}')]
    if path.is_symlink() or not stat.S_ISREG(info.st_mode):
        return [], [_log_finding(label, 'log must be a regular file without symbolic links')]
    if info.st_size > MAX_LOG_BYTES:
        return [], [_log_finding(label, 'log exceeds size limit')]
    try:
        with path.open('rb') as stream:
            raw = stream.read(MAX_LOG_BYTES + 1)
    except OSError as exc:
        return [], [_log_finding(label, f'cannot read log file: {exc}')]
    if len(raw) > MAX_LOG_BYTES:
        return [], [_log_finding(label, 'log exceeds size limit')]
    return parse_log_bytes(raw, schema, label)


def _json_equal(actual, expected):
    if isinstance(actual, bool) or isinstance(expected, bool):
        return type(actual) is bool and type(expected) is bool and actual == expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return actual == expected
    return type(actual) is type(expected) and actual == expected


def _event_matches(event, event_name, match):
    if not isinstance(event, dict) or event.get('event') != event_name:
        return False
    for path, expected in (match or {}).items():
        found, actual = _lookup_path(event, path)
        if not found or not _json_equal(actual, expected):
            return False
    return True


def evaluate_assertions(requirement, contract_id, assertions, events, check_id):
    findings = []
    base = {'contract': contract_id, 'requirement': requirement, 'check': check_id}
    for index, assertion in enumerate(assertions):
        kind = assertion['assert']
        where = {**base, 'assertion': index, 'assert': kind}
        if kind in ('exists', 'absent', 'count'):
            event_name = assertion['event']
            where['event'] = event_name
            matching = [event for event in events
                        if _event_matches(event, event_name, assertion.get('match'))]
            if kind == 'exists':
                if not matching:
                    findings.append(Finding(
                        'GRACE_CONTRACT_FAILED',
                        f'Contract {contract_id} requires event {event_name}', where))
            elif kind == 'absent':
                if matching:
                    findings.append(Finding(
                        'GRACE_CONTRACT_FAILED',
                        f'Contract {contract_id} forbids event {event_name}', where))
            else:
                count = len(matching)
                low, high = assertion['min'], assertion['max']
                if not low <= count <= high:
                    findings.append(Finding(
                        'GRACE_CONTRACT_FAILED',
                        f'Contract {contract_id} expected {event_name} count in [{low}, {high}], got {count}',
                        {**where, 'count': count}))
        else:
            cursor = 0
            failed_step = None
            for step_index, step in enumerate(assertion['steps']):
                found = False
                while cursor < len(events):
                    event = events[cursor]
                    cursor += 1
                    if _event_matches(event, step['event'], step.get('match')):
                        found = True
                        break
                if not found:
                    failed_step = step_index
                    break
            if failed_step is not None:
                step = assertion['steps'][failed_step]
                findings.append(Finding(
                    'GRACE_CONTRACT_FAILED',
                    f'Contract {contract_id} sequence is missing {step["event"]} at step {failed_step}',
                    {**where, 'step': failed_step, 'event': step['event']}))
    return findings


def summarize_logs(events):
    by_level = {}
    by_event = {}
    classifiers = {}
    for event in events:
        level = event['level']
        by_level[level] = by_level.get(level, 0) + 1
        name = event['event']
        by_event[name] = by_event.get(name, 0) + 1
        for key, value in event['classifiers'].items():
            bucket = classifiers.setdefault(key, {})
            bucket[value] = bucket.get(value, 0) + 1
    return {
        'version': 1,
        'total': len(events),
        'by_level': {key: by_level[key] for key in sorted(by_level)},
        'by_event': {key: by_event[key] for key in sorted(by_event)},
        'classifiers': {
            key: {value: classifiers[key][value] for value in sorted(classifiers[key])}
            for key in sorted(classifiers)
        },
    }

#!/usr/bin/env python3
"""Structured GRACE JSONL logs, classifiers, and semantic assertions."""
from dataclasses import dataclass
import math
import re

from kit_common import Finding, identifier, keys, nonempty, require

LOG_VERSION = 1
MAX_LOG_BYTES = 16 * 1024 * 1024
MAX_LOG_LINES = 100000
LEVELS = ('debug', 'info', 'warn', 'error')
ASSERTION_KINDS = frozenset({'exists', 'absent', 'count', 'sequence'})
MAX_ASSERTIONS = 1000
MAX_EVENTS = 2048
PATH = re.compile(r'[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\Z')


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
        require(isinstance(path, str) and PATH.fullmatch(path), f'{label}: invalid match path')
        valid = (expected is None or isinstance(expected, (str, bool, int)) or
                 (isinstance(expected, float) and math.isfinite(expected)))
        require(valid, f'{label}: match values must be JSON scalars')


def validate_log_schema(data):
    require(isinstance(data, dict), 'Log schema must be an object')
    keys(data, 'version levels events', 'Log schema')
    require(type(data['version']) is int and data['version'] == LOG_VERSION, 'Invalid log schema version')
    levels = data['levels']
    require(isinstance(levels, list) and levels and len(set(levels)) == len(levels) and
            all(value in LEVELS for value in levels), 'Invalid log schema levels')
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
        require(all(isinstance(path, str) and PATH.fullmatch(path) for path in required_data),
                f'Log event {name}: invalid required_data path')
        require(len(set(required_data)) == len(required_data),
                f'Log event {name}: duplicate required_data path')
        events[name] = EventSpec(dict(classifiers), tuple(required_data))
    return LogSchema(data['version'], tuple(levels), events)


def validate_assertion(data, label):
    require(isinstance(data, dict), f'{label}: assertion must be an object')
    kind = data.get('assert')
    require(kind in ASSERTION_KINDS, f'{label}: unknown assertion kind')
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

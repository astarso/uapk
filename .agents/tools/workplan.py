#!/usr/bin/env python3
"""Check declared dependencies, scopes, and overlapping writes without scheduling tasks or locking resources."""
import argparse
from graphlib import TopologicalSorter, CycleError
from itertools import combinations
from pathlib import Path
import sys
sys.dont_write_bytecode = True
from kit_common import (SHA, changed_paths, identifier, keys, literal_path, load, nonempty,
                        overlaps, require, safe_print, strings)


def validate(plan):
    keys(plan, 'version base tasks', 'Plan')
    require(type(plan['version']) is int and plan['version'] == 1, 'Invalid version')
    require(isinstance(plan['base'], str) and SHA.fullmatch(plan['base']), 'base: expected a full SHA')
    require(isinstance(plan['tasks'], list) and plan['tasks'], 'Empty plan')
    require(len(plan['tasks']) <= 2048, 'Plan exceeds 2048 tasks')
    tasks = {}
    for task in plan['tasks']:
        keys(task, 'id title depends_on writes resources', 'Task', optional='playbook')
        tid = task['id']
        require(identifier(tid) and tid not in tasks and nonempty(task['title']), 'Invalid task ID or title')
        if 'playbook' in task:
            require(identifier(task['playbook']), f'{tid}: invalid playbook identifier')
        strings(task['depends_on'], identifier, tid, empty=True)
        strings(task['writes'], literal_path, f'{tid}: writes (no glob patterns)', empty=True)
        strings(task['resources'], identifier, tid, empty=True)
        tasks[tid] = task
    require(sum(len(t['writes']) + len(t['resources']) for t in tasks.values()) <= 4096,
            'Plan exceeds 4096 path and resource declarations')
    for tid, task in tasks.items():
        require(all(dep in tasks and dep != tid for dep in task['depends_on']), f'{tid}: unknown dependency or self-reference')
    ancestors = {}
    graph = {tid: task['depends_on'] for tid, task in tasks.items()}
    try:
        for tid in TopologicalSorter(graph).static_order():
            deps = set(graph[tid])
            for dep in graph[tid]:
                deps.update(ancestors[dep])
            ancestors[tid] = deps
    except CycleError as exc:
        raise ValueError(f'Dependency cycle: {exc.args[1]}') from exc
    conflicts = []
    for (a, first), (b, second) in combinations(tasks.items(), 2):
        if a in ancestors[b] or b in ancestors[a]:
            continue
        path = next(((x, y) for x in first['writes'] for y in second['writes'] if overlaps(x, y)), None)
        resources = sorted(set(first['resources']) & set(second['resources']))
        if path or resources:
            conflicts.append(f'{a} / {b}: example path={path}, resources={resources}'[:1024])
            if len(conflicts) == 200:
                conflicts.append('Output limited to the first 200 conflicts. Resolve them and run the check again.')
                break
    return conflicts


def task_by_id(plan, task_id):
    for task in plan['tasks']:
        if task['id'] == task_id:
            return task
    raise ValueError(f'Unknown task: {task_id}')


def scope_violations(root, base, target, writes):
    return [path for path in changed_paths(root, base, target)
            if not any(path == allowed or path.startswith(allowed + '/') for allowed in writes)]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('plan', type=Path)
    args = p.parse_args()
    try:
        plan, _ = load(args.plan)
        conflicts = validate(plan)
        for conflict in conflicts:
            safe_print(conflict)
        safe_print('CONFLICT' if conflicts else 'OK: checked declared scopes and dependencies only')
        return 1 if conflicts else 0
    except (OSError, ValueError, RecursionError) as exc:
        safe_print('BLOCKED:', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
